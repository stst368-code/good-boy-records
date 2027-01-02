"""Cloud catalogue and leased playback for recordings held by paired workers."""
import json
import math
import re
import time
import uuid

from fastapi import APIRouter, HTTPException, Request

from _gbr_genre_roots import canonical_root
from .access import song_key
from .codec import canonical, sha
from .controller_api import (
    SOURCE_KIND, claim_range, cleanup_ranges, complete_range, fail_range, stream_recording,
)
from .core import Conflict, now

SOURCE_ONLINE = 30
SOURCE_LEASE_SECONDS = 180
MAX_SOURCE = 2 * 1024**3
MIMES = frozenset({'audio/flac','audio/x-flac','audio/mpeg','audio/wav','audio/x-wav',
                   'audio/ogg','audio/aiff','audio/x-aiff','audio/mp4','audio/aac','audio/opus'})
HEX256 = re.compile('[a-f0-9]{64}')
ID = re.compile('[A-Za-z0-9][A-Za-z0-9_.-]{0,127}')


def paired(request):
    device=request.state.device
    if not device:
        raise HTTPException(403,'A paired recording worker is required')
    return device


def catalogue_entry(value):
    if not isinstance(value,dict):
        raise ValueError('Invalid recording catalogue entry')
    for key in ('generation_id','audio_id','song_id'):
        if not isinstance(value.get(key),str) or not ID.fullmatch(value[key]):
            raise ValueError('Invalid recording identity')
    for key in ('pcm_sha256','sha256'):
        if not HEX256.fullmatch(str(value.get(key,''))):
            raise ValueError('Invalid recorded checksum')
    if value.get('mime') not in MIMES or not re.fullmatch(r'\d{1,22}',str(value.get('mtime_ns',''))):
        raise ValueError('Invalid recording format or date')
    if type(value.get('size')) is not int or not 1<=value['size']<=MAX_SOURCE:
        raise ValueError('Invalid recording size')
    duration=value.get('duration')
    if type(duration) not in (int,float) or not math.isfinite(duration) or not 0<duration<=24*3600:
        raise ValueError('Invalid recording duration')
    if type(value.get('sample_rate')) is not int or not 1<=value['sample_rate']<=384000:
        raise ValueError('Invalid recording sample rate')
    if type(value.get('channels')) is not int or not 1<=value['channels']<=32:
        raise ValueError('Invalid recording channel count')
    clean={name:value[name] for name in ('generation_id','audio_id','song_id','pcm_sha256','sha256','size',
                                         'duration','sample_rate','channels','mime','mtime_ns')}
    clean['mtime_ns']=str(clean['mtime_ns'])
    clean['released_audio']=value.get('released_audio') is True
    for name,maximum in [('title',500),('style',240),('cluster',240),('original_filename',500),
                         ('created_at',50),('generation_timestamp',50),('metadata_key',240)]:
        field=value.get(name) or ''
        if not isinstance(field,str) or len(field)>maximum:
            raise ValueError('Invalid recording '+name.replace('_',' '))
        clean[name]=field
    clean['cluster']=canonical_root(clean['cluster'])
    if '/' in clean['original_filename'] or '\\' in clean['original_filename'] or not clean['metadata_key']:
        raise ValueError('Recording catalogue accepts a filename and stable metadata key')
    try:
        clean['song_key']=song_key(value.get('song_key'))
    except ValueError:
        clean['song_key']='local-'+sha(clean['song_id'].encode())[:32]
    files=value.get('files',[])
    if not isinstance(files,list) or len(files)>64:raise ValueError('Invalid linked recording files')
    clean['files']=[]
    for item in files:
        if not isinstance(item,dict) or not ID.fullmatch(str(item.get('id',''))) or not ID.fullmatch(str(item.get('kind',''))):
            raise ValueError('Invalid linked file identity')
        if not isinstance(item.get('name'),str) or any(char in item['name'] for char in ('/','\\')) or len(item['name'])>220:
            raise ValueError('Invalid linked filename')
        if not re.fullmatch(r'[a-z0-9.+-]+/[a-z0-9.+-]+',str(item.get('mime',''))) or not re.fullmatch(r'\d{1,22}',str(item.get('mtime_ns',''))):
            raise ValueError('Invalid linked format or timestamp')
        if type(item.get('size')) is not int or not 0<item['size']<=MAX_SOURCE:
            raise ValueError('Invalid linked file size')
        clean['files'].append({key:item[key] for key in ('id','kind','name','size','mtime_ns','mime')})
    return clean


async def register_source(studio,device,entry):
    row=catalogue_entry(entry)
    gid,aid,sid=(row[name] for name in ('generation_id','audio_id','song_id'))
    digest,size=row['sha256'],row['size']
    existing=await studio.one("""SELECT g.audio_id,g.song_id,g.metadata_key,c.source_sha256,
        coalesce(t.song_key,px.song_key) song_key FROM generations g LEFT JOIN gbr_cloud_projects c ON c.generation_id=g.id
        LEFT JOIN gbr_cloud_review_takes t ON t.generation_id=g.id LEFT JOIN gbr_catalogue_recording_parents px ON px.generation_id=g.id WHERE g.id=?""",(gid,))
    if existing and (existing['audio_id'],existing['song_id'],existing['metadata_key'])!=(aid,sid,row['metadata_key']):
        raise Conflict('The recording has a different identity in Cloud Studio')
    if existing and existing['source_sha256'] and existing['source_sha256']!=digest:
        raise Conflict('Cloud Studio already uses another byte representation of this take')
    stamp=row['created_at'] or now()
    key=existing['song_key'] if existing and existing['song_key'] and not existing['song_key'].startswith('local-') else row['song_key']
    title=row['title'] or row['original_filename'] or 'Untitled take'
    summary={'generation_id':gid,'audio_id':aid,'title':title,'song_key':key,
             'style':row['style'],'cluster':row['cluster']}
    source={name:row[name] for name in ('sha256','size','duration','sample_rate','channels')}
    await studio.db.batch([
        ('INSERT OR IGNORE INTO songs(id,title,genre,cluster) VALUES(?,?,?,?)',
         (sid,title,row['style'] or 'Genre unspecified',row['cluster'] or None)),
        ('INSERT OR IGNORE INTO audio(id,pcm_sha256,duration,sample_rate,channels,created_at) VALUES(?,?,?,?,?,?)',
         (aid,row['pcm_sha256'],row['duration'],row['sample_rate'],row['channels'],stamp)),
        ("""INSERT OR IGNORE INTO generations(id,audio_id,song_id,metadata_key,generation_timestamp,
            original_filename,original_directory,created_at)
            SELECT ?,id,?,?,?,?,?,? FROM audio WHERE id=? AND pcm_sha256=?""",
         (gid,sid,row['metadata_key'],row['generation_timestamp'] or None,row['original_filename'],
          'Paired worker',stamp,aid,row['pcm_sha256'])),
        ("""INSERT OR IGNORE INTO gbr_cloud_projects(generation_id,source_sha256,source_asset,
            source_json,manifest_key,updated_at) SELECT id,?,'',?,'',? FROM generations WHERE id=?""",
         (digest,canonical({**source,'recording':summary}),now(),gid)),
        ("""UPDATE gbr_cloud_projects SET source_json=json_set(source_json,'$.recording.released_audio',?)
            WHERE generation_id=? AND source_sha256=? AND ?""",
         (int(row['released_audio']),gid,digest,int(row['released_audio']))),
        ("""INSERT INTO gbr_cloud_review_takes(generation_id,song_key,created_at)
            SELECT generation_id,?,? FROM gbr_cloud_projects WHERE generation_id=?
            ON CONFLICT(generation_id) DO UPDATE SET song_key=excluded.song_key
            WHERE gbr_cloud_review_takes.song_key GLOB 'local-*' AND excluded.song_key NOT GLOB 'local-*'""",
         (key,stamp,gid)),
        ("""INSERT OR IGNORE INTO generation_metadata(generation_id,parsed_json,embedded_json,metadata_status)
            SELECT id,?,'{}','catalogued' FROM generations WHERE id=?""",
         (canonical({'title':title,'cluster':row['cluster'],'style':row['style'],
                     'song_id':None if key.startswith('local-') else key}),gid)),
        ("""INSERT INTO gbr_recording_sources
            SELECT generation_id,?,?,?,?,? FROM gbr_cloud_projects WHERE generation_id=? AND source_sha256=?
            ON CONFLICT(generation_id,device_id) DO UPDATE SET sha256=excluded.sha256,
                size_bytes=excluded.size_bytes,mime=excluded.mime,mtime_ns=excluded.mtime_ns""",
         (device,digest,size,row['mime'],row['mtime_ns'],gid,digest)),
        ("""INSERT INTO gbr_recording_files SELECT generation_id,device_id,? FROM gbr_recording_sources
            WHERE generation_id=? AND device_id=?
            ON CONFLICT(generation_id,device_id) DO UPDATE SET files_json=excluded.files_json""",
         (canonical(row['files']),gid,device)),
        ('DELETE FROM gbr_pending_review_dirty WHERE generation_id=?',(gid,)),
    ])
    known=await studio.one('SELECT sha256 FROM gbr_recording_sources WHERE generation_id=? AND device_id=?',(gid,device))
    if not known:
        raise Conflict('The recording needs identity reconciliation before it can be shared')
    return gid


async def local_audio(studio,gid,request):
    row=await studio.one("""SELECT s.*,w.last_seen FROM gbr_recording_sources s
        JOIN gbr_source_workers w USING(device_id) JOIN gbr_cloud_devices d ON d.id=s.device_id
        JOIN gbr_cloud_projects c USING(generation_id)
        WHERE s.generation_id=? AND s.sha256=c.source_sha256 AND d.revoked=0 AND w.last_seen>?
        ORDER BY w.last_seen DESC,s.device_id LIMIT 1""",(gid,time.time()-SOURCE_ONLINE))
    if not row:
        raise HTTPException(503,'This take is only on an offline recording worker')
    return await stream_recording(studio,row['device_id'],{
        'kind':SOURCE_KIND,'generation_id':gid,'size':row['size_bytes'],
        'mime':row['mime'],'mtime_ns':row['mtime_ns'],'sha256':row['sha256'],
    },request)


async def stage_status(studio,gid):
    head=await studio.one('SELECT manifest_key FROM gbr_cloud_projects WHERE generation_id=?',(gid,))
    if not head:
        raise KeyError('Recording not found')
    if await studio.one("SELECT 1 FROM gbr_recording_opus x JOIN gbr_cloud_projects c USING(generation_id) WHERE x.generation_id=? AND c.source_asset=''",(gid,)):
        return {'state':'compressed','has_worker':False}
    if head['manifest_key']:
        return {'state':'ready'}
    source=await studio.one('SELECT 1 FROM gbr_recording_sources WHERE generation_id=? LIMIT 1',(gid,))
    state=await studio.one('SELECT state,error FROM gbr_source_requests WHERE generation_id=?',(gid,))
    return {**(state or {'state':'local'}),'has_worker':bool(source)}


async def stage_source(studio,gid):
    current=await stage_status(studio,gid)
    if current['state']=='ready':
        return current
    if current['state']=='compressed':
        raise Conflict('This is a compressed reference. Regenerate the original using Remix before Preparation.')
    from .recording_archive import restore_project
    if await restore_project(studio,gid):
        return {'state':'ready'}
    if not current['has_worker']:
        raise Conflict('No paired worker has a registered copy of this take')
    await studio.db.batch([("""INSERT INTO gbr_source_requests(generation_id,state,updated_at) VALUES(?,'queued',?)
        ON CONFLICT(generation_id) DO UPDATE SET state='queued',worker_id=NULL,lease=NULL,
            lease_until=NULL,error=NULL,updated_at=excluded.updated_at WHERE gbr_source_requests.state='failed'""",
        (gid,time.time()))])
    return await stage_status(studio,gid)


async def source_lease(studio,gid,device,request):
    token=request.headers.get('x-gbr-lease','')
    query="""SELECT 1 FROM gbr_source_requests WHERE generation_id=? AND worker_id=? AND lease=?
        AND state='running' AND lease_until>CAST(strftime('%s','now') AS REAL)"""
    args=(gid,device,token)
    if not token or not await studio.one(query,args):
        raise Conflict('The source transfer belongs to another worker')
    return query,args


def router(studio,body):
    routes=APIRouter(prefix='/api/local-media')

    @routes.post('/catalogue')
    async def catalogue(request:Request):
        host=paired(request);s=studio(request)
        rows=(await body(request,1024*1024)).get('takes')
        if not isinstance(rows,list) or not 1<=len(rows)<=16:
            raise ValueError('Send up to 16 source entries per request')
        indexed=[];conflicts=[]
        for row in rows:
            try:indexed.append(await register_source(s,host,row))
            except (Conflict,ValueError) as error:
                if not isinstance(row,dict) or not isinstance(row.get('generation_id'),str):
                    raise
                conflicts.append({'id':row['generation_id'],'error':str(error)})
        return {'indexed':indexed,'conflicts':conflicts}

    @routes.post('/sync-issues')
    async def sync_issues(request:Request):
        host=paired(request)
        value=await body(request,256*1024)
        phase=value.get('phase')
        rows=value.get('issues')
        if not isinstance(phase,str) or phase not in {'preparation','catalogue'} or not isinstance(rows,list) or len(rows)>200:
            raise ValueError('Invalid source sync issue report')
        issues=[]
        for row in rows:
            if not isinstance(row,dict) or not isinstance(row.get('generation_id'),str) or not HEX256.fullmatch(row['generation_id']):
                raise ValueError('Invalid source sync issue reference')
            if not isinstance(row.get('error'),str) or not row['error']:
                raise ValueError('Invalid source sync issue description')
            issues.append({'generation_id':row['generation_id'],'error':row['error'][:500]})
        await studio(request).db.batch([("""INSERT INTO gbr_cloud_source_sync_issues VALUES(?,?,?,?)
            ON CONFLICT(device_id,phase) DO UPDATE SET issues_json=excluded.issues_json,
                updated_at=excluded.updated_at""",(host,phase,canonical(issues),now()))])
        return {'reported':len(issues)}

    @routes.post('/poll')
    async def poll(request:Request):
        host=paired(request);s=studio(request);stamp=time.time()
        value=await body(request,2048);lease=uuid.uuid4().hex
        sql=[("""INSERT INTO gbr_source_workers(device_id,last_seen) VALUES(?,?)
                 ON CONFLICT(device_id) DO UPDATE SET last_seen=excluded.last_seen
                 WHERE gbr_source_workers.last_seen<?""",(host,stamp,stamp-8))]
        if value.get('stream') is True:
            sql.append(claim_range(host,lease,stamp,source=True))
        if value.get('stage') is True:
            sql.append(("""UPDATE gbr_source_requests SET state='running',worker_id=?,lease=?,lease_until=?,updated_at=?
                WHERE generation_id=(SELECT q.generation_id FROM gbr_source_requests q
                    JOIN gbr_recording_sources r USING(generation_id)
                    WHERE r.device_id=? AND (q.state='queued' OR (q.state='running' AND q.lease_until<=?))
                    ORDER BY q.updated_at,q.generation_id LIMIT 1)""",
                (host,lease,stamp+SOURCE_LEASE_SECONDS,stamp,host,stamp)))
        await s.db.batch(sql)
        streams=await s.db.all('SELECT id,media_json,byte_start,byte_count,lease FROM gbr_desktop_ranges WHERE lease=?',(lease,))
        stage=await s.one("""SELECT q.generation_id,q.lease,r.sha256 FROM gbr_source_requests q
            JOIN gbr_recording_sources r USING(generation_id) WHERE q.lease=? AND r.device_id=?""",(lease,host))
        if value.get('cleanup') is True:
            await cleanup_ranges(s,stamp)
        return {'streams':streams,'stage':stage}

    @routes.post('/unavailable')
    async def unavailable(request:Request):
        host=paired(request);s=studio(request);takes=(await body(request,16*1024)).get('takes')
        if not isinstance(takes,list) or not 1<=len(takes)<=100 or any(
            not isinstance(gid,str) or not ID.fullmatch(gid) for gid in takes
        ):
            raise ValueError('Send up to 100 recording IDs')
        await s.db.batch([('DELETE FROM gbr_recording_sources WHERE generation_id=? AND device_id=?',(gid,host))
                          for gid in set(takes)])
        return {'updated':True}

    @routes.put('/ranges/{identifier}')
    async def receive_range(identifier:str,request:Request):
        return await complete_range(studio(request),paired(request),identifier,request,source=True)

    @routes.post('/ranges/{identifier}/failed')
    async def reject_range(identifier:str,request:Request):
        return await fail_range(studio(request),paired(request),identifier,request,source=True)

    @routes.post('/stage/{gid}/renew')
    async def renew(gid:str,request:Request):
        host=paired(request);s=studio(request)
        query,args=await source_lease(s,gid,host,request)
        result=await s.one('UPDATE gbr_source_requests SET lease_until=? WHERE generation_id=? AND EXISTS('+query+') RETURNING generation_id',
                           (time.time()+SOURCE_LEASE_SECONDS,gid,*args))
        if not result:
            raise Conflict('The source transfer belongs to another worker')
        return {'renewed':True}

    @routes.post('/stage/{gid}/failed')
    async def failed(gid:str,request:Request):
        s=studio(request);query,args=await source_lease(s,gid,paired(request),request)
        value=await body(request,2048);message=str(value.get('error') or 'The source worker could not stage the recording')[:400]
        await s.db.batch([("UPDATE gbr_source_requests SET state='failed',error=?,updated_at=? WHERE generation_id=? AND EXISTS("+query+")",
                           (message,time.time(),gid,*args))])
        return {'state':'failed'}

    @routes.api_route('/migrate/{gid}/waveform',methods=['GET','POST'])
    async def migrate_waveform(gid:str,request:Request):
        host=paired(request);s=studio(request)
        head=await s.one("""SELECT c.* FROM gbr_cloud_projects c JOIN gbr_recording_sources r USING(generation_id)
            WHERE c.generation_id=? AND r.device_id=? AND c.source_sha256=r.sha256""",(gid,host))
        if not head:raise HTTPException(404,'Register the original first')
        from .recording_archive import entry
        from .archive_optimization import opus_entry
        from .codec import get_json,put_json
        opus=await opus_entry(s,gid)
        archive=opus or await entry(s,gid)
        ref=head['manifest_key'] or (archive or {}).get('manifest_key')
        if not ref:return {'needed':False}
        manifest=await get_json(s.bucket,json.loads(ref))
        if manifest.get('waveform',{}).get('peaks'):return {'needed':False}
        if request.method=='GET':return {'needed':True}
        waveform=await body(request)
        if waveform.get('source_sha256')!=head['source_sha256'] or not isinstance(waveform.get('peaks'),list) or not waveform['peaks']:
            raise ValueError('Expected waveform from the exact original recording')
        manifest['waveform']=waveform
        if head['manifest_key']:
            await s.update_manifest(gid,head,manifest)
        else:
            # Only the derived waveform is updated, never the original audio or YAML.
            fresh=canonical(await put_json(s.bucket,manifest))
            table='gbr_recording_opus' if opus else 'gbr_recording_archives'
            await s.db.batch([('UPDATE '+table+' SET manifest_key=? WHERE generation_id=? AND manifest_key=?',(fresh,gid,ref))])
        return {'needed':False,'updated':True}

    @routes.post('/migrate/{gid}')
    async def migrate(gid:str,request:Request):
        """Upload an original without staging it for Preparation or changing reviews."""
        host=paired(request);s=studio(request);value=await body(request)
        head=await s.one("""SELECT c.* FROM gbr_cloud_projects c JOIN gbr_recording_sources r USING(generation_id)
            WHERE c.generation_id=? AND r.device_id=? AND r.sha256=c.source_sha256""",(gid,host))
        if not head:raise HTTPException(404,'Register the original first')
        if head['source_asset'] and head['manifest_key']:
            obj=await s.one('SELECT o.key,o.size_bytes FROM gbr_cloud_assets a JOIN gbr_cloud_objects o ON o.sha256=a.sha256 WHERE a.id=? AND a.sha256=?',(head['source_asset'],head['source_sha256']))
            if not obj or await s.bucket.object_size(obj['key'])!=obj['size_bytes']:raise Conflict('Original object is still unavailable in R2')
            return {'ready':True}
        if head['manifest_key'] or head['head_id']:raise Conflict('Cloud project already has a manifest; original not replaced')
        from .recording_archive import entry
        from .archive_optimization import opus_entry
        for archive in (await entry(s,gid),await opus_entry(s,gid)):
            if archive and await s.bucket.object_size(archive['key'])==archive['size_bytes']:return {'ready':True}
        summary=json.loads(head['source_json'])
        if value.get('source')!={k:v for k,v in summary.items() if k!='recording'} or value.get('recording',{}).get('generation_id')!=gid:
            raise Conflict('Original differs from registered recording')
        from .source_manifest import metadata_records
        payload={**value,'recording':summary['recording'],'assets':[],'records':metadata_records(gid,value.get('yaml'))}
        gate=("SELECT 1 FROM gbr_cloud_projects c JOIN gbr_recording_sources r USING(generation_id) WHERE c.generation_id=? AND r.device_id=? AND r.sha256=c.source_sha256 AND c.manifest_key='' AND c.head_id IS NULL",(gid,host))
        return await s.ingest(payload,select=False,gate=gate)

    @routes.post('/stage/{gid}/complete')
    async def complete(gid:str,request:Request):
        host=paired(request);s=studio(request);gate=await source_lease(s,gid,host,request)
        value=await body(request)
        head=await s.one('SELECT * FROM gbr_cloud_projects WHERE generation_id=?',(gid,))
        if not head:
            raise KeyError('Take is unavailable')
        if head['manifest_key']:
            query,args=gate
            await s.db.batch([("UPDATE gbr_source_requests SET state='ready',updated_at=? WHERE generation_id=? AND EXISTS("+query+")",
                               (time.time(),gid,*args))])
            return {'state':'ready'}
        if value.get('source')!={k:v for k,v in json.loads(head['source_json']).items() if k!='recording'}:
            raise Conflict('The staged audio does not match the catalogue')
        summary=json.loads(head['source_json'])['recording']
        if value.get('recording',{}).get('generation_id')!=gid:
            raise Conflict('The staged project is for another take')
        from .source_manifest import metadata_records
        value={**value,'recording':summary,'assets':[],'records':metadata_records(gid,value.get('yaml'))}
        finish=[("UPDATE gbr_source_requests SET state='ready',updated_at=? WHERE generation_id=?",(time.time(),gid))]
        await s.ingest(value,select=False,gate=gate,finish=finish)
        return {'state':'ready'}

    return routes
