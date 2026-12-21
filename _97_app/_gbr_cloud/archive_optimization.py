"""Private Opus reference archives. The ledger and original provenance remain immutable."""
import hashlib
import json
import math
import time
import uuid
from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from .codec import canonical, put_json, get_json
from .core import Conflict, now
from .recording_sources import paired, HEX256
from .history import staff_only

# Reject only explicit dispositions, never merely unrated/old media. Every alias
# of the recording is checked for any user's bookmark or publication protection.
ELIGIBLE = """coalesce(p.status,'not_selected') NOT IN ('selected','published','withdrawn')
 AND coalesce(d.rejected,1)=1
 AND (p.status='rejected' OR coalesce(d.rejected, CASE WHEN EXISTS(
  SELECT 1 FROM gbr_cloud_review_queue q WHERE q.generation_id=g.id AND q.rejected=1
 ) OR EXISTS(SELECT 1 FROM latest_reviewer_reviews r WHERE r.audio_id=g.audio_id AND
    json_extract(CASE WHEN json_valid(r.flags_json) THEN r.flags_json ELSE '{}' END,'$.rejected')=1) THEN 1 ELSE 0 END)=1)
 AND NOT EXISTS(SELECT 1 FROM generations alias
   LEFT JOIN publishing_selection ap ON ap.generation_id=alias.id
   LEFT JOIN gbr_cloud_projects ac ON ac.generation_id=alias.id
   WHERE (alias.audio_id=g.audio_id OR alias.id IN (SELECT generation_id FROM gbr_cloud_projects WHERE source_sha256=c.source_sha256 AND source_sha256<>''))
   AND (ap.status IN ('selected','published') OR EXISTS(SELECT 1 FROM gbr_cloud_pending_publish pending WHERE pending.generation_id=alias.id) OR json_extract(CASE WHEN json_valid(ac.source_json) THEN ac.source_json ELSE '{}' END,'$.recording.bookmarked')=1
     OR json_extract(CASE WHEN json_valid(ac.source_json) THEN ac.source_json ELSE '{}' END,'$.recording.released_audio')=1
     OR EXISTS(SELECT 1 FROM bookmarks b WHERE b.generation_id=alias.id)
     OR EXISTS(SELECT 1 FROM gbr_cloud_review_queue q WHERE q.generation_id=alias.id AND q.bookmarked=1)
     OR EXISTS(SELECT 1 FROM gbr_cloud_label_flags f WHERE f.generation_id=alias.id AND f.resolved_at IS NULL)))
 AND c.head_id IS NULL
 AND NOT EXISTS(SELECT 1 FROM processing_tasks t WHERE t.generation_id=g.id AND t.status IN ('waiting','queued','running'))
 AND NOT EXISTS(SELECT 1 FROM gbr_recording_opus x WHERE x.generation_id=g.id)"""
BASE = """ FROM generations g JOIN gbr_cloud_projects c ON c.generation_id=g.id
 LEFT JOIN publishing_selection p ON p.generation_id=g.id
 LEFT JOIN gbr_cloud_library_dispositions d ON d.generation_id=g.id
 """
SOURCE = """ LEFT JOIN gbr_cloud_assets a ON a.id=c.source_asset
 LEFT JOIN gbr_recording_archives ar ON ar.generation_id=g.id AND ar.encoding='original'
 LEFT JOIN gbr_cloud_objects o ON o.sha256=coalesce(a.sha256,ar.object_sha256) """
# Historical reviews have their own dated rejection evidence. Only use the
# current review revision and never infer a rejection date from generation age.
REJECTION_DATE = """CASE WHEN p.status='rejected' THEN p.updated_at
 WHEN d.rejected IS NOT NULL OR EXISTS(SELECT 1 FROM gbr_cloud_review_queue q WHERE q.generation_id=g.id AND q.rejected=1) THEN NULL
 ELSE (SELECT max(r.created_at) FROM latest_reviewer_reviews r WHERE r.audio_id=g.audio_id
  AND json_extract(CASE WHEN json_valid(r.flags_json) THEN r.flags_json ELSE '{}' END,'$.rejected')=1)
 END"""
SOURCE_FIELDS = """g.id generation_id,c.source_json,c.source_sha256,c.source_asset,c.manifest_key,
 ar.manifest_key archive_manifest,ar.object_sha256 old_archive,o.key,o.sha256,o.mime,o.size_bytes,("""+REJECTION_DATE+""") updated_at"""
MATCH = "g.id=? AND ("+ELIGIBLE+")"

async def eligible(s,gid):
    return await s.one('SELECT '+SOURCE_FIELDS+BASE+SOURCE+' WHERE '+MATCH,(gid,))

def old_rejection(row):
    if not row or not row.get('updated_at'):return False
    try:
        stamp=datetime.fromisoformat(row['updated_at'].replace('Z','+00:00'))
        if stamp.tzinfo is None:stamp=stamp.replace(tzinfo=timezone.utc)
        return stamp.timestamp()<=time.time()-86400
    except (ValueError,TypeError):return False

async def opus_entry(s,gid):
    return await s.one("""SELECT x.*,o.key,o.size_bytes,'audio/ogg' mime FROM gbr_recording_opus x
      JOIN gbr_cloud_objects o ON o.sha256=x.object_sha256 WHERE x.generation_id=?""",(gid,))

async def schedule(s, *, midnight=False):
    stamp=time.time()
    # The observed clock is reset whenever a take stops being eligible. The
    # publication revision supplies a reliable historical rejection date.
    await s.db.batch([
      ("DELETE FROM gbr_archive_jobs WHERE state IN ('observed','queued','failed') AND generation_id NOT IN (SELECT g.id"+BASE+" WHERE "+ELIGIBLE+")",()),
      ("INSERT OR IGNORE INTO gbr_archive_jobs(generation_id,observed_at,state) SELECT g.id,coalesce(CAST(strftime('%s',("+REJECTION_DATE+")) AS REAL),?),'observed'"+BASE+SOURCE+" WHERE "+ELIGIBLE+" AND o.mime IN ('audio/flac','audio/x-flac')",(stamp,)),
      ('''UPDATE gbr_archive_jobs SET observed_at=CAST(strftime('%s',(SELECT p.updated_at FROM publishing_selection p WHERE p.generation_id=gbr_archive_jobs.generation_id)) AS REAL),state='observed',lease=NULL,lease_until=NULL,worker_id=NULL
          WHERE state IN ('observed','queued','failed','running') AND EXISTS(SELECT 1 FROM publishing_selection p WHERE p.generation_id=gbr_archive_jobs.generation_id AND CAST(strftime('%s',p.updated_at) AS REAL)>gbr_archive_jobs.observed_at)''',()),
      ("UPDATE gbr_archive_jobs SET state='queued',worker_id=NULL,lease=NULL,lease_until=NULL WHERE state='running' AND lease_until<?",(stamp,)),
    ])
    if midnight:
        await s.db.batch([("UPDATE gbr_archive_jobs SET state='queued',error=NULL WHERE state IN ('observed','failed') AND observed_at<=?",(stamp-86400,))])

async def claim(s,device):
    # Only regular paired processing workers, not paid dedicated music pods.
    policy=await s.one("""SELECT d.revoked,coalesce(p.enabled,1) enabled,p.capabilities_json FROM gbr_cloud_devices d
      LEFT JOIN gbr_cloud_worker_policy p ON p.device_id=d.id WHERE d.id=?""",(device,))
    if not policy or policy['revoked'] or not policy['enabled']:return None
    if policy['capabilities_json'] is not None and 'audio_render' not in json.loads(policy['capabilities_json']):return None
    candidates=await s.db.all("SELECT generation_id FROM gbr_archive_jobs WHERE state='queued' ORDER BY observed_at LIMIT 20")
    for item in candidates:
        gid=item['generation_id'];row=await eligible(s,gid)
        if not row or row['mime'] not in ('audio/flac','audio/x-flac'):
            await s.db.batch([("DELETE FROM gbr_archive_jobs WHERE generation_id=? AND state='queued'",(gid,))]);continue
        lease=uuid.uuid4().hex
        await s.db.batch([("""UPDATE gbr_archive_jobs SET state='running',worker_id=?,lease=?,lease_until=?
          WHERE generation_id=? AND state='queued'""",(device,lease,time.time()+3600,gid))])
        held=await s.one("SELECT lease FROM gbr_archive_jobs WHERE generation_id=?",(gid,))
        if held and held['lease']==lease:
            return {'generation_id':gid,'lease':lease,'sha256':row['sha256'],'size':row['size_bytes'],
                    'duration':json.loads(row['source_json'])['duration']}
    return None

async def locked(s,gid,device,lease):
    row=await s.one("""SELECT 1 FROM gbr_archive_jobs WHERE generation_id=? AND state='running'
        AND worker_id=? AND lease=? AND lease_until>?""",(gid,device,lease,time.time()))
    if not row:raise Conflict('Archive lease expired or replaced')

async def retire(s,digest):
    # Remove only an unreferenced registered object. Bench and other artifact
    # references are live; an immutable generation artifact may be retired only
    # when every linked take has its compressed reference.
    no_refs="""NOT EXISTS(SELECT 1 FROM gbr_cloud_assets a WHERE a.sha256=o.sha256)
      AND NOT EXISTS(SELECT 1 FROM gbr_recording_archives a WHERE a.object_sha256=o.sha256)
      AND NOT EXISTS(SELECT 1 FROM gbr_recording_opus a WHERE a.object_sha256=o.sha256)
      AND NOT EXISTS(SELECT 1 FROM gbr_cloud_uploads u WHERE u.sha256=o.sha256)
      AND NOT EXISTS(SELECT 1 FROM gbr_cloud_projects c WHERE c.source_sha256=o.sha256
          AND NOT EXISTS(SELECT 1 FROM gbr_recording_opus x WHERE x.generation_id=c.generation_id))
      AND NOT EXISTS(SELECT 1 FROM generation_artifacts a WHERE a.sha256=o.sha256 AND
        (a.kind<>'audio' OR NOT EXISTS(SELECT 1 FROM generation_output_links l WHERE l.artifact_id=a.id)
          OR EXISTS(SELECT 1 FROM generation_output_links l WHERE l.artifact_id=a.id AND
             NOT EXISTS(SELECT 1 FROM gbr_recording_opus x WHERE x.generation_id=l.review_generation_id))))"""
    await s.db.batch([
      ("INSERT OR IGNORE INTO gbr_archive_retired(key,sha256,size_bytes) SELECT o.key,o.sha256,o.size_bytes FROM gbr_cloud_objects o WHERE o.sha256=? AND "+no_refs,(digest,)),
      ("DELETE FROM gbr_cloud_objects AS o WHERE o.sha256=? AND "+no_refs+" AND EXISTS(SELECT 1 FROM gbr_archive_retired t WHERE t.key=o.key AND t.deleted_at IS NULL)",(digest,))])
    await cleanup(s)

async def cleanup(s):
    for row in await s.db.all("""SELECT key FROM gbr_archive_retired t WHERE deleted_at IS NULL
         AND NOT EXISTS(SELECT 1 FROM gbr_cloud_objects o WHERE o.key=t.key) LIMIT 20"""):
        await s.bucket.delete(row['key'])
        await s.db.batch([('UPDATE gbr_archive_retired SET deleted_at=? WHERE key=?',(now(),row['key']))])

# Retire historical automatic alignment stems only when their timing output
# is present and no project revision, active work, bookmark or release needs
# them. Explicit Demucs-only outputs remain available for audio editing.
STALE_STEMS = """a.kind IN ('stem_vocals','stem_accompaniment')
 AND EXISTS(SELECT 1 FROM processing_tasks t WHERE t.id=json_extract(a.metadata_json,'$.processing_task_id')
   AND t.generation_id=a.generation_id AND t.kind='lyric_alignment' AND t.status='done'
   AND CAST(strftime('%s',t.completed_at) AS REAL)<=?
   AND json_valid(t.recipe_json) AND json_type(t.recipe_json,'$.payload') IS NULL
   AND coalesce(json_extract(t.recipe_json,'$.stems_only'),0)=0
   AND EXISTS(SELECT 1 FROM gbr_cloud_assets timing WHERE timing.generation_id=t.generation_id
    AND timing.kind='lyric_alignment' AND json_extract(timing.metadata_json,'$.processing_task_id')=t.id))
 AND EXISTS(SELECT 1 FROM gbr_cloud_projects c WHERE c.generation_id=a.generation_id AND c.head_id IS NULL)
 AND NOT EXISTS(SELECT 1 FROM processing_tasks t WHERE t.generation_id=a.generation_id
   AND (t.kind='song_project' OR t.status IN ('waiting','queued','running')))
 AND NOT EXISTS(SELECT 1 FROM publishing_selection p WHERE p.generation_id=a.generation_id AND p.status IN ('selected','published'))
 AND NOT EXISTS(SELECT 1 FROM gbr_cloud_pending_publish p WHERE p.generation_id=a.generation_id)
 AND NOT EXISTS(SELECT 1 FROM bookmarks b WHERE b.generation_id=a.generation_id)
 AND NOT EXISTS(SELECT 1 FROM gbr_cloud_review_queue q WHERE q.generation_id=a.generation_id AND q.bookmarked=1)
 AND NOT EXISTS(SELECT 1 FROM gbr_cloud_label_flags f WHERE f.generation_id=a.generation_id AND f.resolved_at IS NULL)
 AND NOT EXISTS(SELECT 1 FROM generation_output_links l WHERE l.artifact_id=a.id)
 AND NOT EXISTS(SELECT 1 FROM generation_artifacts ga WHERE ga.id=a.id AND (ga.run_id IS NOT NULL OR ga.kind<>a.kind OR ga.sha256 IS NOT a.sha256))
"""

async def cleanup_alignment_stems(s):
    cutoff=time.time()-86400
    rows=await s.db.all("SELECT a.id,a.sha256 FROM gbr_cloud_assets a WHERE "+STALE_STEMS+" LIMIT 20",(cutoff,))
    for row in rows:
        # Recheck protection in the same transaction that detaches both asset
        # records. retire() performs separate shared-object reference checks.
        gate="SELECT a.id FROM gbr_cloud_assets a WHERE a.id=? AND "+STALE_STEMS
        await s.db.batch([
            ("DELETE FROM generation_artifacts WHERE id IN ("+gate+")",(row['id'],cutoff)),
            ("DELETE FROM gbr_cloud_assets WHERE id IN ("+gate+")",(row['id'],cutoff)),
        ])
        await retire(s,row['sha256'])
    return len(rows)


async def save(s,gid,value,device,*,local=False):
    if existing:=await opus_entry(s,gid):
        return {'archived':True,'original_sha256':existing['original_sha256'],'stored_bytes':existing['size_bytes'],'encoding':'opus'}
    if not local:await locked(s,gid,device,value.get('lease'))
    row=await eligible(s,gid)
    if not row:raise Conflict('Take is no longer an eligible, unprotected reject')
    original=json.loads(row['source_json']);raw_size=original['size'];digest=row['source_sha256']
    if local:
        if not old_rejection(row):raise Conflict('The cloud rejection is less than 24 hours old or has no verified date')
        source=await s.one('SELECT * FROM gbr_recording_sources WHERE generation_id=? AND device_id=?',(gid,device))
        if not source or source['sha256']!=digest or source['mime'] not in ('audio/flac','audio/x-flac'):
            raise Conflict('Register the matching FLAC on this worker first')
    elif row['mime'] not in ('audio/flac','audio/x-flac') or row['sha256']!=digest:
        raise Conflict('Cloud source changed during conversion')
    if value.get('original_sha256')!=digest:raise Conflict('Original checksum differs')
    obj_digest=value.get('object_sha256','')
    if not isinstance(obj_digest,str) or not HEX256.fullmatch(obj_digest):raise ValueError('Invalid Opus checksum')
    obj=await s.one('SELECT * FROM gbr_cloud_objects WHERE sha256=?',(obj_digest,))
    duration=value.get('duration')
    if not obj or obj['size_bytes']>=raw_size or type(duration) not in (float,int) or not math.isfinite(duration) or abs(duration-original['duration'])>max(.25,original['duration']*.002):
        raise ValueError('Opus upload must be smaller and match the recording duration')
    # The verified uploaded object must actually be Ogg Opus, not arbitrary
    # data. The paired worker also decodes every sample before uploading.
    header=b''.join([part async for part in s.bucket.chunks(obj['key'],0,min(128,obj['size_bytes']))])
    if not header.startswith(b'OggS') or b'OpusHead' not in header:raise ValueError('Expected an Ogg Opus stream')
    ref=row['manifest_key'] or row['archive_manifest']
    if not ref:
        manifest=value.get('manifest')
        expected={k:v for k,v in original.items() if k!='recording'}
        if not local or not isinstance(manifest,dict) or manifest.get('source')!=expected:
            raise Conflict('Missing verified original metadata')
        if not manifest.get('yaml',{}).get('yaml'):raise ValueError('Original generation YAML is required before archiving')
        manifest={**manifest,'recording':original['recording'],'assets':[]}
        ref=canonical(await put_json(s.bucket,manifest))
    manifest=await get_json(s.bucket,json.loads(ref))
    if not manifest.get('yaml',{}).get('yaml'):raise ValueError('Original generation YAML is required before archiving')
    gate="SELECT 1"+BASE+SOURCE+" WHERE "+MATCH+" AND c.source_sha256=? AND c.source_asset=? AND c.manifest_key=?"
    args=(gid,digest,row['source_asset'],row['manifest_key'])
    if local:
        gate+=" AND ("+REJECTION_DATE+")=?";args+=(row['updated_at'],)
    else:
        gate+=" AND EXISTS(SELECT 1 FROM gbr_archive_jobs j WHERE j.generation_id=g.id AND j.state='running' AND j.worker_id=? AND j.lease=? AND j.lease_until>? AND j.observed_at<=? AND (p.updated_at IS NULL OR CAST(strftime('%s',p.updated_at) AS REAL)<=?))"
        args+= (device,value['lease'],time.time(),time.time()-86400,time.time()-86400)
    try:
        await s.db.batch([
         ('INSERT INTO gbr_cloud_guards SELECT CASE WHEN EXISTS('+gate+') THEN 1 ELSE 0 END',args),
         ('INSERT INTO gbr_recording_opus VALUES(?,?,?,?,?,?,?)',(gid,digest,raw_size,obj_digest,ref,duration,now())),
         ("UPDATE gbr_cloud_projects SET source_asset='',manifest_key=? WHERE generation_id=?",(ref,gid)),
         ('DELETE FROM gbr_cloud_assets WHERE id=? AND generation_id=? AND kind=?',(row['source_asset'],gid,'source_audio')),
         ('DELETE FROM gbr_recording_archives WHERE generation_id=? AND object_sha256=?',(gid,row['old_archive'])),
         ("UPDATE gbr_archive_jobs SET state='done',lease=NULL,lease_until=NULL,error=NULL WHERE generation_id=?",(gid,)),
         ('DELETE FROM gbr_cloud_guards',())])
    except Exception as error:
        if 'CHECK constraint' in str(error):raise Conflict('Protection or source changed while archiving; original kept') from error
        raise
    # Commit the new playable pointer before touching the original bytes.
    # Shared assets and bench outputs stay intact.
    if row['sha256']:await retire(s,row['sha256'])
    return {'archived':True,'original_sha256':digest,'stored_bytes':obj['size_bytes'],'encoding':'opus'}

def router(studio,body):
    routes=APIRouter()
    @routes.get('/api/local-media/opus/{gid}')
    async def local_status(gid:str,request:Request):
        device=paired(request);s=studio(request)
        if not await s.one('SELECT 1 FROM gbr_recording_sources WHERE generation_id=? AND device_id=?',(gid,device)):raise HTTPException(404,'Register the original first')
        row=await opus_entry(s,gid)
        candidate=await eligible(s,gid)
        return {'archived':bool(row),'eligible':old_rejection(candidate),'rejected_unprotected':bool(candidate),'stored_bytes':row['size_bytes'] if row else None}
    @routes.post('/api/local-media/opus/{gid}/legacy')
    async def legacy(gid:str,request:Request):
        # Historic local decisions may fill a genuinely absent cloud decision,
        # but never override any existing cloud review, flag or disposition.
        s=studio(request);device=paired(request);value=await body(request)
        stamp=value.get('rejected_at')
        if not isinstance(stamp,str) or not old_rejection({'updated_at':stamp}):return {'imported':False}
        await s.db.batch([('''INSERT OR IGNORE INTO publishing_selection(generation_id,status,updated_at)
          SELECT r.generation_id,'rejected',? FROM gbr_recording_sources r JOIN generations g ON g.id=r.generation_id
          JOIN gbr_cloud_review_takes t ON t.generation_id=g.id
          WHERE r.generation_id=? AND r.device_id=? AND t.shared=0
          AND NOT EXISTS(SELECT 1 FROM publishing_selection p WHERE p.generation_id=g.id)
          AND NOT EXISTS(SELECT 1 FROM reviews v WHERE v.audio_id=g.audio_id)
          AND NOT EXISTS(SELECT 1 FROM gbr_cloud_take_reviews v WHERE v.generation_id=g.id)
          AND NOT EXISTS(SELECT 1 FROM gbr_cloud_review_queue q WHERE q.generation_id=g.id)
          AND NOT EXISTS(SELECT 1 FROM gbr_cloud_library_dispositions d WHERE d.generation_id=g.id)
          AND NOT EXISTS(SELECT 1 FROM gbr_cloud_label_flags f WHERE f.generation_id=g.id)
          AND NOT EXISTS(SELECT 1 FROM bookmarks b WHERE b.generation_id=g.id)''',(stamp,gid,device))])
        return {'imported':old_rejection(await eligible(s,gid))}
    @routes.post('/api/local-media/opus/{gid}')
    async def local_finish(gid:str,request:Request):
        return await save(studio(request),gid,await body(request),paired(request),local=True)
    @routes.post('/api/archive-optimisation/claim')
    async def pickup(request:Request):
        return {'task':await claim(studio(request),paired(request))}
    @routes.get('/api/archive-optimisation/{gid}/source')
    async def source(gid:str,request:Request):
        s=studio(request);await locked(s,gid,paired(request),request.headers.get('x-gbr-lease',''))
        row=await eligible(s,gid)
        if not row or not row['key']:raise Conflict('Source no longer eligible')
        return StreamingResponse(s.bucket.chunks(row['key'],0,row['size_bytes']),media_type=row['mime'],headers={'Content-Length':str(row['size_bytes'])})
    @routes.post('/api/archive-optimisation/{gid}/complete')
    async def finish(gid:str,request:Request):
        return await save(studio(request),gid,await body(request),paired(request))
    @routes.post('/api/archive-optimisation/{gid}/fail')
    async def fail(gid:str,request:Request):
        s=studio(request);device=paired(request);value=await body(request)
        await locked(s,gid,device,value.get('lease'))
        await s.db.batch([("UPDATE gbr_archive_jobs SET state='failed',error=?,lease=NULL,lease_until=NULL WHERE generation_id=? AND worker_id=? AND lease=?",(str(value.get('error','Conversion failed'))[:500],gid,device,value.get('lease')))])
        return {'failed':True}
    @routes.post('/api/site/archive-optimisation')
    async def queue(request:Request):
        staff_only(request);s=studio(request);await schedule(s,midnight=True)
        return {'queued':(await s.one("SELECT count(*) n FROM gbr_archive_jobs WHERE state='queued'"))['n']}
    @routes.get('/api/site/storage')
    async def storage(request:Request):
        staff_only(request);s=studio(request)
        categories=await s.db.all("""SELECT category,count(*) objects,sum(size_bytes) bytes FROM (
           SELECT o.size_bytes,CASE WHEN EXISTS(SELECT 1 FROM gbr_recording_opus x WHERE x.object_sha256=o.sha256) THEN 'Compressed reference audio'
           WHEN EXISTS(SELECT 1 FROM gbr_cloud_assets a WHERE a.sha256=o.sha256 AND a.kind='source_audio')
                OR EXISTS(SELECT 1 FROM gbr_recording_archives a WHERE a.object_sha256=o.sha256) THEN 'Original audio'
           WHEN EXISTS(SELECT 1 FROM gbr_cloud_assets a WHERE a.sha256=o.sha256 AND a.kind LIKE '%stem%') THEN 'Stems'
           WHEN EXISTS(SELECT 1 FROM gbr_cloud_assets a WHERE a.sha256=o.sha256 AND a.kind LIKE '%master%') THEN 'Masters'
           WHEN o.mime LIKE 'image/%' THEN 'Artwork' WHEN o.mime LIKE 'video/%' THEN 'Video'
           WHEN o.mime LIKE 'audio/%' THEN 'Other audio' ELSE 'Metadata and other registered assets' END category
           FROM gbr_cloud_objects o) GROUP BY category ORDER BY bytes DESC""")
        stats=await s.one("""SELECT count(*) recordings,coalesce(sum(x.original_size),0) original_bytes,
           coalesce(sum(o.size_bytes),0) compressed_bytes FROM gbr_recording_opus x JOIN gbr_cloud_objects o ON o.sha256=x.object_sha256""")
        jobs=await s.db.all('SELECT state,count(*) count FROM gbr_archive_jobs GROUP BY state')
        retired=await s.one("SELECT coalesce(sum(size_bytes),0) bytes FROM gbr_archive_retired WHERE deleted_at IS NOT NULL")
        recent=await s.db.all('''SELECT j.generation_id,j.state,j.error,g.title,d.name worker
          FROM gbr_archive_jobs j JOIN generations gen ON gen.id=j.generation_id JOIN songs g ON g.id=gen.song_id
          LEFT JOIN gbr_cloud_devices d ON d.id=j.worker_id
          WHERE j.state IN ('queued','running','failed') ORDER BY CASE j.state WHEN 'running' THEN 0 WHEN 'failed' THEN 1 ELSE 2 END,j.observed_at LIMIT 100''')
        return {'categories':categories,'archive':stats,'jobs':jobs,'recent':recent,'reclaimed_bytes':retired['bytes']}
    @routes.get('/api/site/storage-inventory')
    async def inventory(request:Request,bucket:str='private',cursor:str=''):
        staff_only(request);s=studio(request)
        target={'private':s.bucket,'public':s.public}.get(bucket)
        if target is None:raise ValueError('Choose a configured bucket')
        return await target.inventory(cursor)
    return routes
