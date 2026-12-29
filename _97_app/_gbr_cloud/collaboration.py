"""Private review inbox for uploaded generations and track-scoped collaborators."""
import json
import re
import time
import uuid

from fastapi import APIRouter, HTTPException, Request
from _gbr_review_defects import Assessment, validated_markers

from .access import allowed, may_listen, shared_take, song_key
from .codec import canonical, sha
from .controller_api import command_response, queue_command
from .core import Conflict, now
from .members import desktop_inputs
from .recording_sources import SOURCE_ONLINE, local_audio, stage_source, stage_status
from .review_ledger import FULL_RATING_SQL, SCORES, bookmark_statements, require_full_rating, reviewer_key, save_rating, pending_publish_statements


OPEN_LABEL_FLAG = "f.generation_id=t.generation_id AND f.resolved_at IS NULL"
LABEL_QUEUE = "coalesce(p.status,'not_selected') NOT IN ('published','withdrawn') AND EXISTS(SELECT 1 FROM gbr_cloud_label_flags f WHERE " + OPEN_LABEL_FLAG + ")"
REVIEW_VISIBLE = """(EXISTS(SELECT 1 FROM gbr_cloud_projects media_c WHERE media_c.generation_id=g.id AND (media_c.source_asset<>'' OR EXISTS(SELECT 1 FROM gbr_cloud_projects cp JOIN gbr_cloud_assets ca ON ca.id=cp.source_asset JOIN gbr_cloud_objects co ON co.sha256=ca.sha256 WHERE cp.source_sha256=media_c.source_sha256 AND cp.source_sha256<>''))) OR EXISTS(SELECT 1 FROM gbr_recording_sources source WHERE source.generation_id=g.id) OR EXISTS(SELECT 1 FROM gbr_recording_archives ar WHERE ar.generation_id=g.id) OR EXISTS(SELECT 1 FROM gbr_recording_opus op WHERE op.generation_id=g.id)) AND (t.shared=1 OR NOT EXISTS(SELECT 1 FROM gbr_cloud_review_conflict_dismissals dismissed WHERE dismissed.audio_id=g.audio_id))"""
R2_SOURCE_COPY = """gbr_cloud_projects copy
    JOIN gbr_cloud_assets asset ON asset.id=copy.source_asset AND asset.sha256=copy.source_sha256
    JOIN gbr_cloud_objects object ON object.sha256=asset.sha256
    WHERE copy.source_sha256=c.source_sha256 AND copy.source_sha256<>''
      AND copy.source_asset<>'' AND copy.manifest_key<>'' AND copy.generation_id<>c.generation_id"""



def member(request, permission=None):
    profile=request.state.profile
    if not profile or (permission and not allowed(profile,permission)):
        raise HTTPException(403,'This account does not have permission for this action')
    return profile


def curator(request):
    profile=member(request)
    if profile['role'] not in ('owner','studio'):raise HTTPException(403,'A Studio curator is required')
    return profile


async def review_source_copies(studio, gid, limit):
    # Review has already authorized this recording. A matching file digest
    # allows reusing its bytes and waveform without reusing its catalogue data.
    return await studio.db.all(f'''SELECT copy.generation_id,copy.source_asset,object.key,object.size_bytes
        FROM gbr_cloud_projects c CROSS JOIN {R2_SOURCE_COPY}
        AND c.generation_id=? ORDER BY copy.generation_id LIMIT ?''', (gid,limit))


async def generation_options(studio,profile):
    inputs,online=await desktop_inputs(studio)
    granted={row['song_key'] for row in await studio.db.all(
        'SELECT song_key FROM gbr_cloud_member_tracks WHERE username=?',(profile['username'],))}
    return [(sha(canonical([entry['song_key'],entry['file']]).encode()),entry)
            for entry in inputs if entry.get('song_key') and
            (profile['role'] in ('owner','studio') or entry['song_key'] in granted)],online


def router(studio,body,media):
    routes=APIRouter(prefix='/api/collaboration')

    @routes.post('/ingest')
    async def receive(request:Request):
        if not request.state.device:raise HTTPException(403,'Upload from a paired Studio machine')
        s=studio(request);payload=await body(request)
        recording=payload['recording'];gid=recording['generation_id'];key=song_key(recording['song_key'])
        if not isinstance(gid,str) or not re.fullmatch('[0-9a-f]{64}',gid) or song_key(payload['yaml']['metadata']['song_id'])!=key:
            raise ValueError('Cloud review requires a stable recording and master track identity')
        digest=payload['source']['sha256']
        saved=await s.one('SELECT source_sha256,manifest_key FROM gbr_cloud_projects WHERE generation_id=?',(gid,))
        if not saved or not saved['manifest_key']:
            try:await s.ingest(payload,bookmark=True)
            except Conflict:
                # Another connection can finish the same upload while this one waits on R2.
                if not await s.one("SELECT 1 FROM gbr_cloud_projects WHERE generation_id=? AND source_sha256=? AND manifest_key<>''",(gid,digest)):raise
        elif saved['source_sha256']!=digest:raise Conflict('Cloud review already has a different source for this recording')
        parent=await s.one('SELECT song_key FROM gbr_catalogue_recording_parents WHERE generation_id=?',(gid,))
        if parent:key=parent['song_key']
        await s.db.batch([('INSERT OR IGNORE INTO gbr_cloud_review_takes(generation_id,song_key,created_at) VALUES(?,?,?)',
            (gid,key,now()))])
        receipt=await s.one('''SELECT c.generation_id,c.source_sha256,o.key FROM gbr_cloud_projects c
            JOIN gbr_cloud_objects o ON o.sha256=c.source_sha256 JOIN gbr_cloud_review_takes t USING(generation_id)
            WHERE c.generation_id=? AND t.song_key=?''',(gid,key))
        if not receipt or receipt['source_sha256']!=digest:raise Conflict('Cloud review identity changed during upload')
        return receipt

    @routes.post('/takes/{gid}/register')
    async def register(gid:str,request:Request):
        if not request.state.device:raise HTTPException(403,'Register from a paired Studio machine')
        s=studio(request);head,manifest=await s.manifest(gid)
        key=song_key(manifest['yaml']['metadata'].get('song_id'))
        parent=await s.one('SELECT song_key FROM gbr_catalogue_recording_parents WHERE generation_id=?',(gid,))
        if parent:key=parent['song_key']
        await s.db.batch([('INSERT OR IGNORE INTO gbr_cloud_review_takes(generation_id,song_key,created_at) VALUES(?,?,?)',
            (gid,key,now()))])
        return {'generation_id':gid,'source_sha256':head['source_sha256']}

    @routes.post('/library/index')
    async def library_index(request:Request):
        curator(request);s=studio(request)
        # Previously prepared/published recordings can predate the review inbox.
        # Index their existing cloud project, without uploading or exposing media.
        # Limit writes and avoid parsing metadata for already indexed projects.
        # The old unbounded insert could fail on a single malformed legacy row
        # or hit D1's per-query execution limits on a mature catalogue.
        rows=await s.db.all("""INSERT OR IGNORE INTO gbr_cloud_review_takes(generation_id,song_key,created_at)
            SELECT c.generation_id,coalesce((SELECT song_key FROM gbr_catalogue_recording_parents WHERE generation_id=c.generation_id),nullif(json_extract(CASE WHEN json_valid(c.source_json) THEN c.source_json ELSE '{}' END,'$.recording.song_key'),''),
                nullif(CAST(json_extract(CASE WHEN json_valid(c.source_json) THEN c.source_json ELSE '{}' END,'$.recording.song_id') AS TEXT),''),
                nullif(CAST(json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.song_id') AS TEXT),''),'local-'||g.song_id),
                coalesce(g.generation_timestamp,g.created_at,c.updated_at)
            FROM gbr_cloud_projects c JOIN generations g ON g.id=c.generation_id
            LEFT JOIN generation_metadata m ON m.generation_id=g.id
            WHERE NOT EXISTS(SELECT 1 FROM gbr_cloud_review_takes t WHERE t.generation_id=c.generation_id)
            ORDER BY c.generation_id LIMIT 100 RETURNING generation_id""")
        return {'indexed':True,'count':len(rows),'more':len(rows)==100}

    @routes.get('/takes')
    async def takes(request:Request,before:int|None=None,track:str|None=None,queue:str='all',library:bool=False,paged:bool=False):
        s=studio(request);profile=member(request);name=profile['username'];full=request.state.staff
        if queue=='label' or library:curator(request)
        if paged and (not library or queue!='all' or before is not None):raise ValueError('Paged filtering is only available in Library')
        if not may_listen(profile):return {'takes':[],'tracks':[],'next_before':None,'label_queue_count':0}
        scope='?=1 OR (t.shared=1 AND EXISTS(SELECT 1 FROM gbr_cloud_member_tracks m WHERE m.username=? AND m.song_key=t.song_key))'
        filters_sql={
            'all':'1=1',
            'unreviewed':"""r.revision IS NULL AND (legacy.id IS NULL OR json_extract(CASE WHEN json_valid(c.source_json) THEN c.source_json ELSE '{}' END,'$.recording.lineage.kind') IN ('regen','remix'))
                AND coalesce(q.skipped,0)=0 AND coalesce(disposition.rejected,q.rejected,0)=0
                AND coalesce(p.status,'not_selected') NOT IN ('rejected','published','withdrawn')
                AND coalesce(json_extract(CASE WHEN json_valid(c.source_json) THEN c.source_json ELSE '{}' END,'$.recording.released_audio'),0)=0
                AND (json_extract(CASE WHEN json_valid(c.source_json) THEN c.source_json ELSE '{}' END,'$.recording.lineage.kind') IN ('regen','remix') OR NOT EXISTS(SELECT 1 FROM generations published
                    JOIN publishing_selection public ON public.generation_id=published.id
                    JOIN audio recording ON recording.id=published.audio_id
                    WHERE public.status='published' AND recording.pcm_sha256=a.pcm_sha256))""",
            'reviewed':"r.revision IS NOT NULL OR (legacy.id IS NOT NULL AND coalesce(json_extract(CASE WHEN json_valid(c.source_json) THEN c.source_json ELSE '{}' END,'$.recording.lineage.kind'),'') NOT IN ('regen','remix'))",
            'bookmarked':'coalesce(q.bookmarked,bm.generation_id IS NOT NULL)=1',
            'skipped':'q.skipped=1',
            'rejected':'coalesce(q.rejected,0)=1 OR coalesce(disposition.rejected,0)=1',
            'label':LABEL_QUEUE,
        }
        if queue not in filters_sql:raise ValueError('Choose a review queue')
        cursor='(SELECT max(f.rowid) FROM gbr_cloud_label_flags f WHERE '+OPEN_LABEL_FLAG+')' if queue=='label' else 't.rowid'
        from .identity_sql import joins
        identity_join,identity=joins()
        take_sql=f'''SELECT {cursor} AS cursor,t.generation_id,t.song_key,t.shared,coalesce(g.generation_timestamp,g.created_at,t.created_at) created_at,a.duration,a.pcm_sha256,
            coalesce({identity['variant_key']},'1') variant_key,{identity['variant_name']} variant_name,{identity['caption_id']} caption_id,identity_caption.caption_id IS NOT NULL caption_linked,{identity['parent_exists']} parent_exists,{identity['variant_exists']} variant_exists,p.updated_at publication_revision,
            c.manifest_key<>'' AND NOT (c.source_asset='' AND EXISTS(SELECT 1 FROM gbr_recording_opus x WHERE x.generation_id=t.generation_id)) AS source_ready,
            EXISTS(SELECT 1 FROM gbr_recording_opus x WHERE x.generation_id=t.generation_id) AS compressed_archive,
            c.source_asset='' AND EXISTS(SELECT 1 FROM gbr_recording_opus x WHERE x.generation_id=t.generation_id)
                AND NOT EXISTS(SELECT 1 FROM gbr_recording_archives ar WHERE ar.generation_id=t.generation_id)
                AND NOT EXISTS(SELECT 1 FROM {R2_SOURCE_COPY}) AS regen_master_available,
            json_extract(CASE WHEN json_valid(c.source_json) THEN c.source_json ELSE '{{}}' END,'$.recording.lineage.kind') AS generation_origin,
            json_extract(CASE WHEN json_valid(c.source_json) THEN c.source_json ELSE '{{}}' END,'$.recording.lineage.source_generation_id') AS origin_generation_id,
            EXISTS(SELECT 1 FROM gbr_recording_archives archive WHERE archive.generation_id=t.generation_id) OR EXISTS(SELECT 1 FROM gbr_recording_opus x WHERE x.generation_id=t.generation_id) AS archived,
            CASE WHEN c.source_asset<>'' THEN 'cloud'
            WHEN EXISTS(SELECT 1 FROM gbr_recording_archives archive WHERE archive.generation_id=t.generation_id) OR EXISTS(SELECT 1 FROM gbr_recording_opus x WHERE x.generation_id=t.generation_id) THEN 'archive'
            WHEN EXISTS(SELECT 1 FROM {R2_SOURCE_COPY}) THEN 'cloud_copy'
            WHEN EXISTS(SELECT 1 FROM gbr_recording_sources r JOIN gbr_source_workers w USING(device_id)
                JOIN gbr_cloud_devices d ON d.id=r.device_id
                WHERE r.generation_id=t.generation_id AND w.last_seen>? AND d.revoked=0) THEN 'local'
            ELSE 'offline' END AS source_availability,
            coalesce({identity['catalogue_title']},json_extract(CASE WHEN json_valid(c.source_json) THEN c.source_json ELSE '{{}}' END,'$.recording.title'),s.title) title,
            coalesce({identity['caption_style']},nullif(json_extract(CASE WHEN json_valid(c.source_json) THEN c.source_json ELSE '{{}}' END,'$.recording.style'),''),json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{{}}' END,'$.style'),s.genre) style,
            coalesce({identity['caption_root']},CASE WHEN json_type(CASE WHEN json_valid(c.source_json) THEN c.source_json ELSE '{{}}' END,'$.recording.cluster') IN ('text','null') THEN json_extract(CASE WHEN json_valid(c.source_json) THEN c.source_json ELSE '{{}}' END,'$.recording.cluster') ELSE s.cluster END) AS cluster,
            CASE WHEN {1 if library else 0} THEN (SELECT json_group_array(display_name) FROM gbr_catalogue_bookmarks b WHERE b.generation_id=t.generation_id) ELSE '[]' END bookmark_reviewers,
            CASE WHEN {1 if library else 0} THEN (SELECT json_group_array(json_object('reviewer',u.display_name,'username',u.name_key,'audio_quality',rating.audio_quality,'composition',rating.composition,'consistency',rating.consistency,'realism',rating.realism,'note',rating.reason))
              FROM latest_reviewer_reviews rating JOIN reviewers u ON u.id=rating.reviewer_id WHERE rating.audio_id=g.audio_id) ELSE '[]' END team_ratings,
            CASE WHEN p.status='published' AND {1 if library else 0} THEN NOT EXISTS(SELECT 1 FROM processing_tasks task WHERE task.generation_id=g.id AND task.kind='release_prepare' AND task.status='done' AND nullif(json_extract(CASE WHEN json_valid(task.recipe_json) THEN task.recipe_json ELSE '{{}}' END,'$.track.artwork_url'),'') IS NOT NULL) ELSE 0 END artwork_unverified,
            coalesce(q.bookmarked,bm.generation_id IS NOT NULL) bookmarked,coalesce(q.skipped,0) skipped,CASE WHEN {1 if library else 0} THEN coalesce(disposition.rejected,q.rejected,0) ELSE coalesce(q.rejected,0) END rejected,
            coalesce(p.status,'not_selected') publication_status,r.revision review_revision,
            {FULL_RATING_SQL} AS fully_rated,
            EXISTS(SELECT 1 FROM gbr_cloud_pending_publish pending WHERE pending.generation_id=t.generation_id) publish_pending,
            coalesce(r.review_json,CASE WHEN legacy.id IS NOT NULL AND coalesce(json_extract(CASE WHEN json_valid(c.source_json) THEN c.source_json ELSE '{{}}' END,'$.recording.lineage.kind'),'') NOT IN ('regen','remix') THEN
                json_object('audio_quality',legacy.audio_quality,'composition',legacy.composition,
                    'consistency',legacy.consistency,'realism',legacy.realism,'note',legacy.reason) END) review_json,
            EXISTS(SELECT 1 FROM gbr_cloud_label_flags f WHERE {OPEN_LABEL_FLAG} AND f.username=?) label_flagged,
            CASE WHEN ? THEN (SELECT json_group_array(coalesce(member.display_name,f.username))
                FROM gbr_cloud_label_flags f LEFT JOIN gbr_cloud_member_profiles member ON member.username=f.username
                WHERE {OPEN_LABEL_FLAG}) ELSE '[]' END label_reviewers,
            CASE WHEN p.status='selected' THEN (SELECT asset.id FROM gbr_cloud_assets asset
                JOIN processing_tasks job ON job.id=json_extract(asset.metadata_json,'$.processing_task_id')
                JOIN gbr_cloud_dispatch dispatch ON dispatch.task_id=job.id
                WHERE asset.generation_id=t.generation_id AND asset.kind='master_candidate'
                  AND job.status='done' AND dispatch.revision_id=c.head_id ORDER BY job.rowid DESC LIMIT 1) END master_id
            FROM gbr_cloud_review_takes t JOIN gbr_cloud_projects c USING(generation_id)
            JOIN generations g ON g.id=t.generation_id JOIN songs s ON s.id=g.song_id JOIN audio a ON a.id=g.audio_id
            LEFT JOIN generation_metadata m ON m.generation_id=g.id
            {identity_join}
            LEFT JOIN gbr_cloud_library_dispositions disposition ON disposition.generation_id=t.generation_id
            LEFT JOIN publishing_selection p ON p.generation_id=t.generation_id
            LEFT JOIN gbr_cloud_take_reviews r ON r.generation_id=t.generation_id AND r.username=?
            LEFT JOIN gbr_cloud_review_queue q ON q.generation_id=t.generation_id AND q.username=?
            LEFT JOIN reviewers v ON v.name_key=?
            LEFT JOIN latest_reviewer_reviews legacy ON legacy.audio_id=a.id AND legacy.reviewer_id=v.id
            LEFT JOIN bookmarks bm ON bm.generation_id=t.generation_id AND bm.reviewer_id=v.id
            WHERE (? IS NULL OR t.song_key=?) AND ({scope}) AND ({filters_sql[queue]}) AND {REVIEW_VISIBLE}'''
        args=(time.time()-SOURCE_ONLINE,name,full,name,name,reviewer_key(profile),track,track,full,name,before,before)
        if queue=='unreviewed':
            # Rank before applying the cursor so older aliases cannot reappear
            # on later pages. Keep different song assignments visible.
            query=f'''WITH eligible AS ({take_sql}), ranked AS (
                SELECT eligible.*,row_number() OVER (
                    PARTITION BY CASE WHEN generation_origin IN ('regen','remix') OR pcm_sha256 IS NULL OR pcm_sha256='' THEN generation_id ELSE pcm_sha256 END,song_key
                    ORDER BY CASE source_availability WHEN 'cloud' THEN 0 WHEN 'archive' THEN 1
                        WHEN 'cloud_copy' THEN 2 WHEN 'local' THEN 3 ELSE 4 END,cursor DESC
                ) AS audio_rank FROM eligible
            )
            SELECT * FROM ranked WHERE audio_rank=1 AND (? IS NULL OR cursor<?)
            ORDER BY cursor DESC LIMIT 31'''
        else:
            query=f'''{take_sql} AND (? IS NULL OR {cursor}<?) ORDER BY {cursor} DESC LIMIT {151 if library else 31}'''
        next_cursor=None;facets=None
        if paged:
            from .library_page import page
            rows,next_cursor,facets=await page(s.db,take_sql,args[:-2],request.query_params)
        else:rows=await s.db.all(query,args)
        # Use the same eligibility predicate as the queue, without its cursor
        # or selected track. Do not populate the picker from completed history.
        filters=[] if library or before is not None else await s.db.all(f"""SELECT t.song_key AS id,max(coalesce(cs.title,s.title)) AS title,count(DISTINCT CASE WHEN json_extract(CASE WHEN json_valid(c.source_json) THEN c.source_json ELSE '{{}}' END,'$.recording.lineage.kind') IN ('regen','remix') THEN g.id ELSE coalesce(nullif(a.pcm_sha256,''),g.id) END) pending_count
            FROM gbr_cloud_review_takes t JOIN gbr_cloud_projects c USING(generation_id)
            JOIN generations g ON g.id=t.generation_id JOIN songs s ON s.id=g.song_id
            JOIN audio a ON a.id=g.audio_id LEFT JOIN catalogue_songs cs ON cs.song_id=t.song_key
            LEFT JOIN gbr_cloud_library_dispositions disposition ON disposition.generation_id=t.generation_id
            LEFT JOIN publishing_selection p ON p.generation_id=t.generation_id
            LEFT JOIN gbr_cloud_take_reviews r ON r.generation_id=t.generation_id AND r.username=?
            LEFT JOIN gbr_cloud_review_queue q ON q.generation_id=t.generation_id AND q.username=?
            LEFT JOIN reviewers v ON v.name_key=?
            LEFT JOIN latest_reviewer_reviews legacy ON legacy.audio_id=a.id AND legacy.reviewer_id=v.id
            LEFT JOIN bookmarks bm ON bm.generation_id=t.generation_id AND bm.reviewer_id=v.id
            WHERE ({scope}) AND ({filters_sql[queue]}) AND {REVIEW_VISIBLE}
            GROUP BY t.song_key ORDER BY title COLLATE NOCASE""",(name,name,reviewer_key(profile),full,name))
        for row in rows:
            row.pop('pcm_sha256',None)
            row.pop('audio_rank',None)
            row['review']=json.loads(row.pop('review_json') or 'null')
            row['label_flagged']=bool(row['label_flagged'])
            row['fully_rated']=bool(row['fully_rated'])
            row['publish_pending']=bool(row['publish_pending'])
            row['bookmark_reviewers']=json.loads(row['bookmark_reviewers'] or '[]')
            row['team_ratings']=json.loads(row['team_ratings'] or '[]')
            row['label_reviewers']=json.loads(row['label_reviewers'] or '[]')
            if not allowed(profile,'publish'):row['master_id']=None
        if paged:return {'takes':rows,'next_cursor':next_cursor,'facets':facets}
        count=await s.one('''SELECT count(*) AS total FROM gbr_cloud_review_takes t
            JOIN generations g ON g.id=t.generation_id LEFT JOIN publishing_selection p USING(generation_id)
            WHERE '''+LABEL_QUEUE+' AND '+REVIEW_VISIBLE) if full and not library else None
        limit=150 if library else 30
        return {'takes':rows[:limit],'tracks':filters,'next_before':rows[limit-1]['cursor'] if len(rows)>limit else None,
                'label_queue_count':count['total'] if count else 0}

    @routes.get('/library/exceptions')
    async def exceptions(request:Request):
        curator(request);s=studio(request)
        from .hosted_writing import stored
        from .catalogue_management import caption_matches
        state,_=await stored(s);catalogue,rows=await caption_matches(s,state)
        choices=await s.db.all("""SELECT m.song_id,m.title,v.variant_id,json_extract(v.metadata_json,'$.version_name') variant_name
           FROM catalogue_songs m LEFT JOIN catalogue_variants v USING(song_id) ORDER BY m.title,v.variant_id""")
        from _gbr_genre_roots import canonical_root
        from _gbr_writing.caption_components import catalogue as roots
        from .hosted_writing import folder
        valid_roots=set(roots(folder(state)[0]))
        issues=[]
        for row in rows:
            flags=[]
            if not row['parent_exists']:flags.append('Missing parent song')
            if not row['variant_exists']:flags.append('Missing variant')
            candidate=catalogue.get(row['caption_id'])
            if not candidate:flags.append('Caption not linked' if row.get('suggested_caption_id') else 'Missing or unlinked caption')
            elif canonical_root(candidate['cluster']) not in valid_roots:flags.append('Caption missing root')
            if row['publication_status']=='published' and not row['artwork_url']:flags.append('Published artwork missing or unverified')
            if flags:issues.append({**row,'issues':flags})
        # Report duplicate parent names, but do not merge on title alone.
        from .exception_recovery import title_key
        parents={}
        for choice in choices:
            parent=parents.setdefault(choice['song_id'],{'id':choice['song_id'],'title':choice['title'],'variants':0})
            parent['variants']+=bool(choice['variant_id'])
        groups={}
        for parent in parents.values():
            if title_key(parent['title']):groups.setdefault(title_key(parent['title']),[]).append(parent)
        return {'issues':issues,'variants':choices,'captions':list(catalogue.values()),
                'duplicate_parents':[group for group in groups.values() if len(group)>1]}

    @routes.post('/library/exceptions')
    async def repair_exceptions(request:Request):
        curator(request);s=studio(request);value=await body(request,64*1024)
        ids=value.get('ids');song=value.get('song_key');variant=value.get('variant_key');caption=value.get('caption_id')
        if not isinstance(ids,list) or not 1<=len(ids)<=40 or len(set(ids))!=len(ids):raise ValueError('Select up to 40 distinct recordings')
        if not any((song,variant,caption)):raise ValueError('Choose at least one assignment')
        if song and not await s.one('SELECT 1 FROM catalogue_songs WHERE song_id=?',(song,)):raise ValueError('Target parent unavailable')
        from .hosted_writing import stored,document
        from .catalogue_management import refresh_public
        if caption:
            state,_=await stored(s);doc=document(state,caption)
        statements=[]
        for gid in ids:
            row=await s.one('SELECT * FROM gbr_catalogue_recordings WHERE generation_id=?',(gid,))
            if not row:raise ValueError('Recording unavailable')
            if variant and not await s.one('SELECT 1 FROM catalogue_variants WHERE song_id=? AND variant_id=?',(song or row['song_key'],variant)):raise ValueError('Target variant unavailable')
            if song and song!=row['song_key']:
                # A new parent has a different access scope; do not share it automatically.
                statements.append(('UPDATE gbr_cloud_review_takes SET song_key=?,shared=0 WHERE generation_id=?',(song,gid)))
            statements.append(("""INSERT INTO gbr_catalogue_recording_assignments(generation_id,variant_key,caption_id) VALUES(?,?,?)
            ON CONFLICT(generation_id) DO UPDATE SET variant_key=coalesce(excluded.variant_key,variant_key),caption_id=coalesce(excluded.caption_id,caption_id)""",(gid,variant or ('__unassigned__' if song and song!=row['song_key'] else None),caption)))
        if caption:
            meta=doc['metadata'];statements.append(('INSERT OR IGNORE INTO gbr_catalogue_caption_identity VALUES(?,?,?,?)',(caption,meta['cluster'],meta['style'],meta['version'])))
        await s.db.batch(statements)
        return {'updated':len(ids),**await refresh_public(s,ids=set(ids))}

    @routes.post('/library/exceptions/repair-captions')
    async def recover_captions(request:Request):
        curator(request);value=await body(request,8192)
        from .catalogue_management import repair_caption_links
        return await repair_caption_links(studio(request),limit=25,restart=value.get('restart') is True,create=value.get('create') is True)

    @routes.post('/library/exceptions/recover')
    async def recover_exception(request:Request):
        profile=curator(request);s=studio(request);value=await body(request,8192)
        from .exception_recovery import recover
        return await recover(s,value.get('generation_id'),profile['username'])

    @routes.get('/takes/{gid}/generation-settings')
    async def generation_settings(gid:str,request:Request):
        curator(request)
        from .recording_settings import recording_settings
        return await recording_settings(studio(request),gid)

    @routes.post('/takes/{gid}/regen-master')
    async def regen_master(gid:str,request:Request):
        curator(request)
        from .hosted_inputs import generation_user
        from .regen_master import queue_regeneration
        return await queue_regeneration(studio(request),generation_user(request,staff=True),gid,await body(request,8192))

    @routes.get('/takes/{gid}/caption')
    async def caption(gid:str,request:Request):
        s=studio(request);profile=member(request)
        if not may_listen(profile):raise HTTPException(403,'This account cannot listen to takes')
        await shared_take(s,profile,gid)
        from .recording_settings import recording_settings
        return await recording_settings(s,gid,caption_only=True)

    @routes.api_route('/takes/{gid}/audio',methods=['GET','HEAD'])
    async def audio(gid:str,request:Request):
        s=studio(request);profile=member(request)
        if not may_listen(profile):raise HTTPException(403,'This account cannot listen to takes')
        await shared_take(s,profile,gid,allow_unindexed=True)
        head=await s.one('''SELECT c.source_asset,o.key,o.size_bytes FROM gbr_cloud_projects c
            JOIN gbr_cloud_assets a ON a.id=c.source_asset AND a.sha256=c.source_sha256
            JOIN gbr_cloud_objects o ON o.sha256=a.sha256 WHERE c.generation_id=?''',(gid,))
        if head and await s.bucket.object_size(head['key'])==head['size_bytes']:
            return await media(request,head['source_asset'])
        from .recording_archive import archived_audio
        response=await archived_audio(s,gid,request)
        if response is not None:
            return response
        for copy in await review_source_copies(s,gid,20):
            if await s.bucket.object_size(copy['key'])==copy['size_bytes']:
                return await media(request,copy['source_asset'])
        return await local_audio(s,gid,request)

    @routes.get('/takes/{gid}/waveform')
    async def waveform(gid:str,request:Request):
        s=studio(request);profile=member(request)
        if not may_listen(profile):raise HTTPException(403,'This account cannot listen to takes')
        await shared_take(s,profile,gid,allow_unindexed=True)
        head=await s.one('SELECT manifest_key FROM gbr_cloud_projects WHERE generation_id=?',(gid,))
        if head and head['manifest_key']:
            _,manifest=await s.manifest(gid)
        else:
            from .recording_archive import archived_manifest
            manifest=await archived_manifest(s,gid)
        waveform=manifest['waveform'] if manifest else {'peaks':[],'snap_points':[]}
        if waveform.get('peaks'):
            return waveform
        from .recording_archive import archived_manifest
        archived=await archived_manifest(s,gid)
        if archived and archived.get('waveform',{}).get('peaks'):return archived['waveform']
        for copy in await review_source_copies(s,gid,5):
            _,matched=await s.manifest(copy['generation_id'])
            if matched['waveform'].get('peaks'):
                return matched['waveform']
        return waveform

    @routes.api_route('/takes/{gid}/stage',methods=['GET','POST'])
    async def stage(gid:str,request:Request):
        s=studio(request);profile=member(request,'prepare');await shared_take(s,profile,gid)
        return await (stage_source(s,gid) if request.method=='POST' else stage_status(s,gid))

    @routes.post('/takes/{gid}/queue')
    async def queue_state(gid:str,request:Request):
        s=studio(request);profile=member(request,'review');await shared_take(s,profile,gid)
        value=await body(request,2048)
        field=value.get('field');enabled=value.get('enabled')
        if field not in ('bookmarked','skipped') or type(enabled) is not bool:
            raise ValueError('Choose a review queue action')
        extra=bookmark_statements(gid,profile,enabled) if field=='bookmarked' else []
        if field=='rejected' and enabled and allowed(profile,'publish'):extra.append(('DELETE FROM gbr_cloud_pending_publish WHERE generation_id=?',(gid,)))
        await s.db.batch([(f"""INSERT INTO gbr_cloud_review_queue(generation_id,username,{field})
            VALUES(?,?,?) ON CONFLICT(generation_id,username) DO UPDATE SET {field}=excluded.{field}""",
            (gid,profile['username'],int(enabled))),*extra])
        if field=='bookmarked' and value.get('include_reviewers') is True:
            names=await s.db.all('SELECT display_name FROM gbr_catalogue_bookmarks WHERE generation_id=?',(gid,))
            return {field:enabled,'bookmark_reviewers':[r['display_name'] for r in names]}
        return {field:enabled}

    async def library_state(s,gid,name):
        return await s.one("""SELECT coalesce(p.status,'not_selected') publication_status,p.updated_at publication_revision,
            coalesce(disposition.rejected,q.rejected,0) rejected FROM gbr_cloud_review_takes t LEFT JOIN publishing_selection p USING(generation_id)
            LEFT JOIN gbr_cloud_library_dispositions disposition ON disposition.generation_id=t.generation_id
            LEFT JOIN gbr_cloud_review_queue q ON q.generation_id=t.generation_id AND q.username=?
            WHERE t.generation_id=?""",(name,gid))

    async def change_library(s,gid,name,expected,target,rejected,action=None,undo=None):
        current=await library_state(s,gid,name)
        if current!=expected:raise Conflict('Recording status changed elsewhere. Refresh Library.')
        if await s.one("""SELECT 1 FROM processing_tasks WHERE generation_id=? AND kind IN ('release_prepare','release_publish')
            AND status IN ('waiting','queued','running')""",(gid,)):
            raise Conflict('Wait for active publication before changing this recording')
        if action and target=='selected' and current['publication_status'] not in ('selected','published'):
            await require_full_rating(s,gid)
        previous=dict(current)
        if current['publication_status']=='published' and target!='published':
            from .publication import withdraw_recording
            removed=await withdraw_recording(s,gid)
            previous['release']=removed.get('release')
            current=await library_state(s,gid,name)
        if target=='published' and current['publication_status']!='published':
            from .publication import restore_withdrawn
            await restore_withdrawn(s,undo['release'])
        stamp=now()
        result={'publication_status':target,'publication_revision':stamp,'rejected':int(rejected)}
        statements=[
            ("""INSERT INTO gbr_cloud_guards SELECT CASE WHEN
                coalesce((SELECT status FROM publishing_selection WHERE generation_id=?),'not_selected')=?
                AND (SELECT updated_at FROM publishing_selection WHERE generation_id=?) IS ?
                AND coalesce((SELECT rejected FROM gbr_cloud_library_dispositions WHERE generation_id=?),(SELECT rejected FROM gbr_cloud_review_queue WHERE generation_id=? AND username=?),0)=?
                THEN 1 ELSE 0 END""",(gid,current['publication_status'],gid,current['publication_revision'],gid,gid,name,current['rejected'])),
            ("""INSERT INTO publishing_selection(generation_id,status,selected_at,updated_at)
                VALUES(?,?,CASE WHEN ?='selected' THEN ? END,?) ON CONFLICT(generation_id) DO UPDATE SET
                status=excluded.status,updated_at=excluded.updated_at,selected_at=coalesce(publishing_selection.selected_at,excluded.selected_at)""",
                (gid,target,target,stamp,stamp)),
            ('INSERT INTO gbr_cloud_library_dispositions VALUES(?,?) ON CONFLICT(generation_id) DO UPDATE SET rejected=excluded.rejected',(gid,int(rejected))),
            ("""INSERT INTO gbr_cloud_review_queue(generation_id,username,rejected) VALUES(?,?,?)
                ON CONFLICT(generation_id,username) DO UPDATE SET rejected=excluded.rejected""",(gid,name,int(rejected))),
            ('DELETE FROM gbr_cloud_pending_publish WHERE generation_id=?',(gid,)),
            ('DELETE FROM gbr_cloud_guards',())]
        if action:
            statements.append(('INSERT INTO gbr_cloud_library_actions VALUES(?,?,?,?,?,?,NULL)',
                (action,gid,name,canonical(previous),canonical(result),stamp)))
        else:
            statements.append(('UPDATE gbr_cloud_library_actions SET undone_at=? WHERE id=? AND undone_at IS NULL',(stamp,undo['action'])))
            statements.append(('''UPDATE gbr_cloud_library_actions SET resulting_json=? WHERE generation_id=? AND username=?
                AND undone_at IS NULL AND json_extract(resulting_json,'$.publication_revision') IS ?
                AND json_extract(resulting_json,'$.publication_status')=? AND json_extract(resulting_json,'$.rejected')=?''',
                (canonical(result),gid,name,undo['publication_revision'],undo['publication_status'],undo['rejected'])))
        await s.db.batch(statements)
        return {**result,'action':action}

    @routes.post('/takes/{gid}/library-status')
    async def library_status(gid:str,request:Request):
        profile=curator(request);s=studio(request);await shared_take(s,profile,gid)
        value=await body(request,4096);choice=value.get('status')
        if choice not in ('unflagged','approved','published'):raise ValueError('Choose Unflagged, Approved or Published')
        expected=value.get('expected')
        if not isinstance(expected,dict):raise ValueError('Supply the displayed recording status')
        target='not_selected' if choice=='unflagged' else 'published' if choice=='published' and expected.get('publication_status')=='published' else 'selected'
        return await change_library(s,gid,profile['username'],expected,target,False,action=uuid.uuid4().hex)

    @routes.post('/library/undo/{identifier}')
    async def undo_library(identifier:str,request:Request):
        profile=curator(request);s=studio(request)
        row=await s.one('SELECT * FROM gbr_cloud_library_actions WHERE id=? AND username=? AND undone_at IS NULL',(identifier,profile['username']))
        if not row:raise Conflict('This change has already been undone or is unavailable')
        previous=json.loads(row['previous_json']);result=json.loads(row['resulting_json'])
        return {**await change_library(s,row['generation_id'],profile['username'],result,previous['publication_status'],previous['rejected'],
            undo={**previous,'action':identifier}),'generation_id':row['generation_id']}

    @routes.get('/takes/{gid}/defects')
    async def defects(gid:str,request:Request):
        s=studio(request);profile=member(request,'review');await shared_take(s,profile,gid)
        row=await s.one('SELECT revision,completed,markers_json FROM gbr_cloud_review_defects WHERE generation_id=? AND username=?',
                        (gid,profile['username']))
        if row:return {'revision':row['revision'],'completed':bool(row['completed']),'markers':json.loads(row['markers_json'])}
        return {'revision':0,'completed':False,'markers':[]}

    @routes.post('/takes/{gid}/defects')
    async def save_defects(gid:str,request:Request):
        s=studio(request);profile=member(request,'review');await shared_take(s,profile,gid)
        assessment=Assessment.model_validate(await body(request,96*1024))
        duration=await s.one('SELECT a.duration FROM generations g JOIN audio a ON a.id=g.audio_id WHERE g.id=?',(gid,))
        markers=validated_markers(assessment,duration['duration'])
        user=profile['username']
        changed=await s.one("""INSERT INTO gbr_cloud_review_defects(generation_id,username,revision,completed,markers_json,updated_at)
            SELECT ?,?,1,?,?,? WHERE coalesce((SELECT revision FROM gbr_cloud_review_defects WHERE generation_id=? AND username=?),0)=?
            ON CONFLICT(generation_id,username) DO UPDATE SET revision=gbr_cloud_review_defects.revision+1,
            completed=excluded.completed,markers_json=excluded.markers_json,updated_at=excluded.updated_at RETURNING revision""",
            (gid,user,int(assessment.completed),canonical(markers),now(),gid,user,assessment.revision))
        if not changed:raise Conflict('This enhanced review changed in another window. Reload its markers.')
        return {'revision':changed['revision'],'completed':assessment.completed,'markers':markers}

    @routes.post('/takes/{gid}/share')
    async def share(gid:str,request:Request):
        s=studio(request);take=await shared_take(s,curator(request),gid);value=await body(request,2048)
        if type(value.get('shared')) is not bool:raise ValueError('Choose whether this take is shared')
        if value['shared']:song_key(take['song_key'])
        await s.db.batch([('UPDATE gbr_cloud_review_takes SET shared=? WHERE generation_id=?',(int(value['shared']),gid))])
        return {'shared':value['shared']}

    @routes.get('/takes/{gid}/feedback')
    async def feedback(gid:str,request:Request):
        s=studio(request);await shared_take(s,curator(request),gid)
        rows=await s.db.all('''SELECT coalesce(p.display_name,r.username) reviewer,r.review_json,r.updated_at
            FROM gbr_cloud_take_reviews r LEFT JOIN gbr_cloud_member_profiles p USING(username)
            WHERE r.generation_id=? ORDER BY r.updated_at DESC''',(gid,))
        return {'reviews':[{**json.loads(row['review_json']),'reviewer':row['reviewer'],'updated_at':row['updated_at']} for row in rows]}

    @routes.post('/takes/{gid}/review')
    async def review(gid:str,request:Request):
        s=studio(request);profile=member(request,'review');await shared_take(s,profile,gid);value=await body(request,88*1024)
        rating={key:value.get(key) for key in SCORES}
        note=value.get('note','');revision=value.get('revision')
        if any(type(score) is not int or not 0<=score<=5 for score in rating.values()):
            raise ValueError('Choose a rating from 0 to 5 for each category')
        if not isinstance(note,str) or len(note)>20000 or (revision is not None and type(revision) is not int):
            raise ValueError('Invalid review note or version')
        rating['note']=note.strip()
        saved=await save_rating(s,gid,profile,rating,revision)
        state=await s.one("SELECT status FROM publishing_selection WHERE generation_id=?",(gid,))
        return {**saved,'publication_status':(state or {}).get('status','not_selected')}

    @routes.post('/takes/{gid}/label-flag')
    async def label_flag(gid:str,request:Request):
        profile=member(request)
        if not any(allowed(profile,permission) for permission in ('review','flag')):
            raise HTTPException(403,'This account cannot recommend a take')
        s=studio(request);take=await shared_take(s,profile,gid)
        enabled=(await body(request,2048)).get('enabled')
        if type(enabled) is not bool:raise ValueError('Choose whether to flag this take for the label')
        name=profile['username']
        if enabled:
            if take['status'] in ('published','withdrawn'):raise Conflict('This take is no longer awaiting review')
            await s.db.batch([('''INSERT INTO gbr_cloud_label_flags(generation_id,username,flagged_at)
                VALUES(?,?,?) ON CONFLICT(generation_id,username) DO UPDATE SET
                flagged_at=CASE WHEN resolved_at IS NULL THEN flagged_at ELSE excluded.flagged_at END,
                resolved_at=NULL,resolved_by=NULL''',(gid,name,now()))])
        else:
            await s.db.batch([('''UPDATE gbr_cloud_label_flags SET resolved_at=?,resolved_by=?
                WHERE generation_id=? AND username=? AND resolved_at IS NULL''',(now(),name,gid,name))])
        return {'label_flagged':enabled}

    @routes.post('/takes/{gid}/label-handled')
    async def label_handled(gid:str,request:Request):
        profile=curator(request);s=studio(request);await shared_take(s,profile,gid)
        await s.db.batch([('UPDATE gbr_cloud_label_flags SET resolved_at=?,resolved_by=? WHERE generation_id=? AND resolved_at IS NULL',
                          (now(),profile['username'],gid))])
        return {'handled':True}

    @routes.post('/takes/{gid}/flag')
    async def flag(gid:str,request:Request):
        profile=member(request,'flag')
        if not allowed(profile,'publish'):
            raise HTTPException(403,'Use Flag for label to recommend this take')
        s=studio(request);await shared_take(s,profile,gid)
        value=await body(request,2048)
        if 'enabled' not in value:
            return await s.select_recording(gid,{'status':'selected','expected_status':'not_selected'})
        if type(value['enabled']) is not bool:raise ValueError('Choose whether to flag for publish')
        if value['enabled']:
            stamp=now()
            await s.db.batch([("""INSERT INTO gbr_cloud_pending_publish(generation_id,username,created_at)
                SELECT ?,?,? WHERE coalesce((SELECT status FROM publishing_selection WHERE generation_id=?),'not_selected')='not_selected'
                ON CONFLICT(generation_id) DO NOTHING""",(gid,profile['username'],stamp,gid)),
                *pending_publish_statements(gid,stamp)])
        else:
            await s.db.batch([('DELETE FROM gbr_cloud_pending_publish WHERE generation_id=?',(gid,))])
        state=await s.one("""SELECT coalesce(p.status,'not_selected') publication_status,
            EXISTS(SELECT 1 FROM gbr_cloud_pending_publish WHERE generation_id=?) publish_pending
            FROM generations g LEFT JOIN publishing_selection p ON p.generation_id=g.id WHERE g.id=?""",(gid,gid))
        return {**state,'publish_pending':bool(state['publish_pending'])}

    @routes.get('/generation')
    async def generation(request:Request):
        s=studio(request);profile=member(request,'generate')
        choices,online=await generation_options(s,profile)
        rows=await s.db.all('''SELECT id,action,state,error FROM gbr_desktop_commands
            WHERE username=? AND action='generate_review' ORDER BY created DESC LIMIT 20''',(profile['username'],))
        return {'inputs':[{'id':identifier,'title':entry['title'],'version':entry['version']} for identifier,entry in choices],
                'online':online,'requests':[command_response(row,include_result=False) for row in rows]}

    @routes.post('/generation')
    async def generate(request:Request):
        s=studio(request);profile=member(request,'generate');value=await body(request,4096)
        choices,_=await generation_options(s,profile)
        chosen=next((entry for identifier,entry in choices if identifier==value.get('input')),None)
        repetitions=value.get('repetitions',1)
        if not chosen:raise HTTPException(404,'Choose an assigned track')
        if type(repetitions) is not int or not 1<=repetitions<=100:raise ValueError('Choose 1 to 100 takes')
        payload={'file':chosen['file'],'song_key':chosen['song_key'],'repetitions':repetitions,
                 'worker_id':'auto','cloud_review':True,'member_revision':profile['revision']}
        return await queue_command(s,profile['username'],value.get('id'),'generate_review',payload)

    return routes
