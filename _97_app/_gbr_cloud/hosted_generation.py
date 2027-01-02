"""Studio-owned music batches with reproducible inputs and fenced worker attempts."""
import base64
import json
import math
from pathlib import Path
import re
import secrets
import time
import uuid

from fastapi import APIRouter, HTTPException, Request

from .codec import canonical, get_json, put_json, sha
from . import campaigns
from .core import Conflict, now
from .hosted_inputs import BENCH_INPUT, BENCH_SONG, DEFAULTS, access_input, generation_user, parameters, read_input, save_input
from .recording_sources import HEX256, MAX_SOURCE, paired
from .source_manifest import initial_bundle
from _gbr_genre_roots import normalize_genres
from _gbr_render_policy import job_priority

LEASE_SECONDS=180
WORKER_ONLINE=60
MAX_ATTEMPTS=3
KEY=re.compile('[a-f0-9]{32}')
ACTIVE="""EXISTS(SELECT 1 FROM gbr_cloud_generation_queue q JOIN generation_runs r ON r.id=q.run_id
    WHERE q.run_id=? AND q.worker_id=? AND q.lease=? AND r.status='running'
    AND q.lease_until>CAST(strftime('%s','now') AS REAL) AND """+campaigns.ACTIVE_ALLOWED+")"
MEMBER_VALID="""(b.username='simon' OR EXISTS(SELECT 1 FROM gbr_cloud_member_profiles p WHERE p.username=b.username
    AND p.enabled=1 AND p.revision=b.member_revision AND (p.role='studio' OR
    (EXISTS(SELECT 1 FROM json_each(p.permissions_json) AS permission WHERE permission.value='generate')
    AND EXISTS(SELECT 1 FROM gbr_cloud_member_tracks scope WHERE scope.username=p.username AND scope.song_key=b.song_key)))))"""


def music_workflow():
    try:
        from ._music_workflow_seed import WORKFLOW
        value=WORKFLOW
    except ModuleNotFoundError:
        root=Path(__file__).resolve().parents[2]/'_99_tools/_workers_comfyui/_workflows'
        value={'graph':json.loads((root/'music-full.json').read_text(encoding='utf-8')),
               'bindings':json.loads((root/'music-bindings.json').read_text(encoding='utf-8'))}
    return {**value,'sha256':sha(canonical(value).encode())}


async def batch_state(studio,identifier):
    row=await studio.one("""SELECT b.id,b.username,b.song_key,b.input_id,b.input_revision,
        g.status,g.created_at, (SELECT title FROM generation_runs WHERE batch_id=b.id LIMIT 1) title,
        (SELECT count(*) FROM generation_runs WHERE batch_id=b.id) takes,
        (SELECT count(*) FROM generation_runs WHERE batch_id=b.id AND status='succeeded') completed,
        (SELECT count(*) FROM generation_runs WHERE batch_id=b.id AND status='failed') failed
        FROM gbr_cloud_generation_batches b JOIN generation_batches g ON g.id=b.id WHERE b.id=?""",(identifier,))
    if not row:raise KeyError('Hosted generation batch is unavailable')
    return row


def refresh_batch(identifier):
    return ("""UPDATE generation_batches SET status=CASE
        WHEN EXISTS(SELECT 1 FROM generation_runs WHERE batch_id=? AND status='running') THEN 'running'
        WHEN EXISTS(SELECT 1 FROM generation_runs WHERE batch_id=? AND status='queued') THEN 'queued'
        WHEN EXISTS(SELECT 1 FROM generation_runs WHERE batch_id=? AND status='failed') THEN 'failed'
        WHEN EXISTS(SELECT 1 FROM generation_runs WHERE batch_id=? AND status='succeeded') THEN 'succeeded'
        ELSE 'cancelled' END WHERE id=?""",(identifier,)*5)


async def submit_batch(studio,profile,value,*,snapshot=None,bench=None,pair_plan=None,pair_worker=None,campaign=None):
    identifier=value.get('id')
    if not isinstance(identifier,str) or not KEY.fullmatch(identifier):
        raise ValueError('Generation batch needs a stable request ID')
    repetitions=value.get('repetitions',1)
    if type(repetitions) is not int or not 1<=repetitions<=100:
        raise ValueError('Choose between 1 and 100 takes')
    controls=parameters(value.get('parameters',{}))
    worker=value.get('worker_id') or None
    if worker and (not isinstance(worker,str) or (not pair_plan and not KEY.fullmatch(worker)) or not await studio.one(
            'SELECT 1 FROM gbr_cloud_generation_workers w JOIN gbr_cloud_devices d ON d.id=w.device_id WHERE w.device_id=? AND d.revoked=0',(worker,))):
        raise ValueError('Choose a registered generation worker')
    name=profile['username']
    # Desktop requests identify their Writing revision by the supplied snapshot.
    revision=value.get('revision') if snapshot is None else None
    caption_selection=value.get('caption_selection')
    hash_parts=[name,value.get('input'),revision,repetitions,controls,worker,snapshot]
    if 'priority' in value:hash_parts.append({'priority':job_priority(value['priority'])})
    if caption_selection:hash_parts.append(caption_selection)
    if value.get('lyrics_recording'):hash_parts.append({'lyrics_recording':value['lyrics_recording']})
    if bench is not None:hash_parts.append(bench)
    if campaign:hash_parts.append({'campaign':campaign['campaign_id'],'ordinal':campaign['ordinal']})
    request_hash=sha(canonical(hash_parts).encode())
    existing=await studio.one('SELECT request_sha256 FROM gbr_cloud_generation_batches WHERE id=?',(identifier,))
    if existing:
        if existing['request_sha256']!=request_hash:raise Conflict('This generation request ID is already in use')
        return await batch_state(studio,identifier)
    standalone=bench is not None and not value.get('input')
    if campaign:
        current=campaign['source']['current'];incoming=campaign['source']['incoming']
    elif standalone:
        current={'id':BENCH_INPUT,'song_key':BENCH_SONG,'variant_key':'0','revision':0}
        incoming={'metadata':{'title':bench['edited']['title'],'language':'en'},'parameters':{}}
    else:
        current,incoming=await read_input(studio,value.get('input'),value.get('revision'))
        await access_input(studio,profile,current)
        disabled=await studio.one("SELECT 1 FROM gbr_cloud_input_availability WHERE kind='lyrics' AND identifier=? AND enabled=0",(current['id'],))
        if disabled:raise ValueError('This lyric variant is disabled for generation')
    if campaign:pass
    elif snapshot is not None:incoming=normalize_genres(snapshot)
    else:
        # Current catalogue title / variant label may have changed since the
        # immutable Writing revision. Freeze the current display identity on new runs.
        from .hosted_inputs import recipe
        incoming=recipe({'metadata':incoming['metadata'],'parameters':incoming['parameters']},current['song_key'],current['variant_key'],allow_draft=True)
    if value.get('lyrics_recording'):
        if not isinstance(value['lyrics_recording'],str):raise ValueError('Choose a recorded lyric source')
        if profile['role'] not in ('owner','studio'):raise HTTPException(403,'Staff can select recorded lyrics')
        from .recording_settings import recording_settings
        from .hosted_inputs import recipe
        recorded=await recording_settings(studio,value['lyrics_recording'])
        if (recorded['song_key'],recorded['variant_key'])!=(current['song_key'],current['variant_key']) or recorded['lyrics'] is None:
            raise ValueError('Original lyrics are unavailable for this variant')
        metadata={**incoming['metadata'],'lyrics':recorded['lyrics'],'language':recorded['language'] or incoming['metadata'].get('language','en'),
                  'censor_ignores':recorded['censor_ignores']}
        incoming=recipe({'metadata':metadata,'parameters':incoming['parameters']},current['song_key'],current['variant_key'],allow_draft=True)

    if bench is not None:
        from .hosted_inputs import recipe
        incoming=recipe({'metadata':{**incoming['metadata'],**bench['edited']},'parameters':incoming['parameters']},current['song_key'],current['variant_key'])
        if not 30<=controls.get('duration',0)<=60:raise ValueError('Test Bench duration must be 30–60 seconds')
    affinity=None
    caption_identity=None
    if campaign and campaign['caption']:
        from .hosted_inputs import recipe
        caption=campaign['caption'];caption_identity=caption['identity'];affinity=caption.get('affinity')
        metadata={**incoming['metadata'],'caption':caption['caption'],'cluster':caption_identity['cluster'],'style':caption_identity.get('style','')}
        incoming=recipe({'metadata':metadata,'parameters':incoming['parameters']},current['song_key'],current['variant_key'])
        incoming['caption_selection']=caption['selection']
    elif caption_selection:
        if profile['role'] not in ('owner','studio'):raise HTTPException(403,'Staff can select independent captions')
        from .hosted_inputs import recipe
        if not isinstance(caption_selection,dict):raise ValueError('Choose a caption version')
        if set(caption_selection)=={'recording'}:
            if not isinstance(caption_selection['recording'],str):raise ValueError('Choose a recorded caption source')
            from .recording_settings import recording_settings
            recorded=await recording_settings(studio,caption_selection['recording'])
            if not recorded['caption_enabled']:raise ValueError('This caption is disabled for generation')
            caption={'caption':recorded['caption'],'metadata':{'cluster':recorded['cluster'],'style':recorded['style']}}
        elif set(caption_selection)=={'id','revision'}:
            from .hosted_writing import stored,document
            state,_=await stored(studio)
            caption=document(state,caption_selection['id'],caption_selection['revision'])
            caption_identity=caption['metadata']
            if caption['metadata'].get('source')=='custom':
                affinity=caption.get('sample_affinity')
                if not affinity:
                    from .hosted_writing import folder
                    from _gbr_writing.caption_components import sample_affinity
                    affinity=sample_affinity(folder(state)[0],caption['metadata']['cluster'],caption['caption'])
            if await studio.one("SELECT 1 FROM gbr_cloud_input_availability WHERE kind='caption' AND identifier=? AND enabled=0",(caption_selection['id'],)):
                raise ValueError('This caption is disabled for generation')
        else:raise ValueError('Choose a caption version')
        metadata={**incoming['metadata'],'caption':caption['caption'],'cluster':caption['metadata']['cluster'],'style':caption['metadata'].get('style','')}
        incoming=recipe({'metadata':metadata,'parameters':incoming['parameters']},current['song_key'],current['variant_key'])
        if 'id' in caption_selection:incoming['caption_selection']=caption_selection
        elif recorded.get('caption_id'):incoming['caption_selection']={'id':recorded['caption_id'],'revision':None}

    # A legacy or recorded caption is independent of its lyric set. Resolve
    # exact catalogue content if its source did not supply a usable ID.
    if bench is None and not caption_identity:
        from .hosted_writing import stored
        from .catalogue_management import caption_index
        state,_=await stored(studio);catalogue,index=caption_index(state)
        selected=(incoming.get('caption_selection') or {}).get('id')
        text=incoming['metadata'].get('caption') or ''
        matches=index.get(sha(' '.join(text.split()).encode()),set())
        cid=selected if selected in catalogue and selected in matches else next(iter(matches)) if len(matches)==1 else None
        if cid:
            if await studio.one("SELECT 1 FROM gbr_cloud_input_availability WHERE kind='caption' AND identifier=? AND enabled=0",(cid,)):
                raise ValueError('This caption is disabled for generation')
            row=catalogue[cid];caption_identity=row
            incoming['caption_selection']={'id':cid,'revision':None}
        elif text.strip():
            # Legacy inline/recorded captions are authoring inputs too. Make
            # them durable custom objects before any full generation is queued.
            from .identity_repair import ensure_caption
            cid,caption_identity=await ensure_caption(studio,text,incoming['metadata'].get('cluster'),incoming['metadata'].get('style'),selected=selected)
            incoming['caption_selection']={'id':cid,'revision':None}
            incoming['metadata']['cluster']=caption_identity['cluster']
        else:
            incoming.pop('caption_selection',None)

    if not incoming['metadata']['caption'].strip():
        raise ValueError('Choose an independent caption before queuing this lyric set (it has no legacy saved caption)')
    key=current['song_key'];variant=current['variant_key']
    # A Writing input is authoritative even if the derived catalogue rows
    # were lost during an earlier migration. Restore them, never replace them.
    if bench is None:
        meta=incoming['metadata'];projection=canonical({k:v for k,v in meta.items() if k not in ('lyrics','caption')})
        await studio.db.batch([('INSERT OR IGNORE INTO catalogue_songs VALUES(?,?,?)',(key,meta['title'],projection)),
            ('INSERT OR IGNORE INTO catalogue_variants VALUES(?,?,?,?)',(key,variant,key+'-'+variant+'.yaml',projection))])
    title=incoming['metadata']['title'];stamp=now()
    workflow=campaign['workflow'] if campaign else music_workflow()
    from .worker_parameters import load
    defaults=(await load(studio))['jobs']['music_generation']
    priority=job_priority(value['priority']) if 'priority' in value else defaults['lab_priority' if bench is not None else 'priority']
    effective={**DEFAULTS,**incoming['parameters'],**controls}
    # Blank checkpoint selections mean per-worker discovery, not the frozen
    # checkpoint from an unrelated historical lyric set. Remix sends explicit values.
    for role in ('dit','text_encoder','vae'):
        effective[role]=('auto-smallest' if bench.get('mode')=='fast' else 'auto') if bench is not None else controls.get(role) or 'auto'
    for role in ('sampler','scheduler'):
        effective[role]=controls.get(role) or DEFAULTS[role]
    selection=incoming.get('caption_selection') or {}
    if selection.get('id'):
        # Store the ID/revision in the frozen source YAML as well as lineage.
        incoming['metadata']['caption_template_id']=selection['id']
        incoming['yaml']+='caption_template_id: '+json.dumps(selection['id'])+'\n'
        if selection.get('revision'):
            incoming['metadata']['caption_revision']=selection['revision']
            incoming['yaml']+='caption_revision: '+json.dumps(selection['revision'])+'\n'
    source=incoming['yaml'].encode();source_id=sha(source)
    ref=await put_json(studio.bucket,{**incoming,'parameters':effective,'workflow':workflow,'model_catalogue':campaign['model_catalogue'] if campaign else defaults['models']})
    raw_params=canonical(effective)
    jobs=[]
    for index in range(repetitions):
        seeds={k:str(secrets.randbits(64)) if effective[k]=='auto' else effective[k] for k in ('encoder_seed','sampler_seed')}
        jobs.append({'id':sha((identifier+'/'+str(index)).encode())[:32],**seeds})
    plan=canonical(jobs)
    max_pending=defaults['max_submission']
    native_source=source.decode() if len(source)<=16000 else ''
    refs=[]
    if not native_source:
        from .codec import pack
        payload,compressed=pack(source,'bytes')
        await studio.bucket.put(payload['key'],compressed,'application/gzip')
        refs.append(("""INSERT OR IGNORE INTO _gbr_payload_refs SELECT 'source_documents',rowid,'raw_bytes',?
                     FROM source_documents WHERE sha256=? AND length(raw_bytes)=0""",(canonical(payload),source_id)))
    placeholder=canonical(await put_json(studio.bucket,{'metadata':{},'parameters':{},'yaml':''})) if standalone else None
    try:
        await studio.db.batch([
            ("""INSERT INTO gbr_cloud_guards SELECT CASE WHEN
            NOT EXISTS(SELECT 1 FROM gbr_cloud_generation_batches WHERE id=?) AND
            (SELECT count(*) FROM gbr_cloud_generation_queue q JOIN generation_runs r ON r.id=q.run_id
                WHERE r.status IN ('queued','running'))+?<=? THEN 1 ELSE 0 END""",(identifier,repetitions,max_pending)),
            *([("INSERT INTO gbr_cloud_guards SELECT CASE WHEN EXISTS(SELECT 1 FROM gbr_cloud_pair_plans p JOIN gbr_cloud_pair_items i ON i.plan_id=p.id WHERE p.id=? AND p.state='active' AND i.batch_id=? AND i.state='reserved' AND i.worker_id=? AND i.lease_until>? AND NOT "+PAIR_TESTED+") THEN 1 ELSE 0 END",(pair_plan,identifier,pair_worker,time.time()))] if pair_plan else []),
            *([("""INSERT INTO gbr_cloud_guards SELECT CASE WHEN EXISTS(SELECT 1 FROM gbr_cloud_campaign_items i
              JOIN gbr_cloud_campaigns p ON p.id=i.campaign_id JOIN gbr_cloud_campaign_workers w ON w.campaign_id=p.id
              WHERE i.batch_id=? AND i.reservation=? AND i.state='reserved' AND i.lease_until>? AND p.state='active'
                AND w.device_id=i.worker_id AND """+campaigns.VALID_OWNER+") THEN 1 ELSE 0 END",
             (identifier,campaign['reservation'],time.time()))] if campaign else []),
            ('INSERT OR IGNORE INTO source_documents VALUES(?,CAST(? AS BLOB),NULL,?)',(source_id,native_source,stamp)),
            *refs,
            ("INSERT INTO generation_batches VALUES(?,?,'queued',?,?)",
             (identifier,stamp,canonical({'input_id':current['id'],'revision':current['revision'],'repetitions':repetitions}),
              canonical({'execution':'hosted_comfyui','workflow_sha256':workflow['sha256'],'parameters':effective}))),
            *([('INSERT OR IGNORE INTO gbr_cloud_writing_inputs VALUES(?,?,?,?,?,?,?,?)',(BENCH_INPUT,BENCH_SONG,'0','Test Bench',0,placeholder,'system',stamp))] if standalone else []),
            ('INSERT INTO gbr_cloud_generation_batches VALUES(?,?,?,?,?,?,?,?,?,?)',
             (identifier,name,profile['revision'],key,current['id'],current['revision'],request_hash,canonical(ref),
              worker,time.time())),
            *([('INSERT INTO gbr_cloud_bench VALUES(?,?)',(identifier,canonical(bench['baseline'])))] if bench is not None else []),
            ("""INSERT INTO generation_batch_inputs VALUES(?,?,?,'Cloud Studio','validated','[]')""",
             (identifier,current['id'],source_id)),
            ("""INSERT INTO generation_runs(id,batch_id,source_sha256,song_id,variant_id,title,cluster,style,
                template_id,template_sha256,status,requested_json,effective_json,created_at,request_id)
                SELECT json_extract(value,'$.id'),?,?,?,?,?,?,?,'gbr-music-full',?,'queued',?,
                json_set(?,'$.encoder_seed',json_extract(value,'$.encoder_seed'),'$.sampler_seed',json_extract(value,'$.sampler_seed')),
                ?,json_extract(value,'$.id') FROM json_each(?)""",
             (identifier,source_id,key,variant,title,incoming['metadata']['cluster'],incoming['metadata']['style'],
              workflow['sha256'],raw_params,raw_params,stamp,plan)),
            *([("INSERT OR IGNORE INTO gbr_catalogue_caption_identity VALUES(?,?,?,?)",(selection['id'],caption_identity['cluster'],caption_identity['style'],caption_identity['version']))] if caption_identity else []),
            *([("INSERT INTO gbr_catalogue_run_captions SELECT id,? FROM generation_runs WHERE batch_id=?",(incoming['caption_selection']['id'],identifier))] if incoming.get('caption_selection') else []),
            ("""INSERT INTO gbr_cloud_generation_queue(run_id,batch_id,ordinal,priority)
                SELECT json_extract(value,'$.id'),?,key,? FROM json_each(?)""",(identifier,priority,plan)),
            *([("INSERT INTO gbr_cloud_run_affinity SELECT id,?,? FROM generation_runs WHERE batch_id=?",(affinity['score'],canonical(affinity),identifier))] if affinity else []),
            *([("UPDATE gbr_cloud_pair_items SET state='submitted',lease_until=NULL WHERE batch_id=?",(identifier,))] if pair_plan else []),
            *([("UPDATE gbr_cloud_campaign_items SET state='submitted',lease_until=NULL,error=NULL WHERE batch_id=? AND reservation=?",(identifier,campaign['reservation']))] if campaign else []),
            ('DELETE FROM gbr_cloud_guards',()),
        ])
    except Exception as error:
        if 'CHECK constraint' not in str(error):raise
        existing=await studio.one('SELECT request_sha256 FROM gbr_cloud_generation_batches WHERE id=?',(identifier,))
        if existing and existing['request_sha256']==request_hash:return await batch_state(studio,identifier)
        if existing:raise Conflict('This generation request ID is already in use') from error
        raise Conflict('The hosted generation queue is full. Retry after pending takes finish') from error
    return await batch_state(studio,identifier)


async def workers(studio):
    rows=await studio.db.all("""SELECT d.id,d.name,w.gpu,w.workflow_sha256,w.last_seen>? AS online,inv.inventory_json,
        EXISTS(SELECT 1 FROM gbr_cloud_generation_queue q JOIN generation_runs r ON r.id=q.run_id
            WHERE q.worker_id=d.id AND q.lease_until>? AND r.status='running') busy
        FROM gbr_cloud_generation_workers w JOIN gbr_cloud_devices d ON d.id=w.device_id
        LEFT JOIN gbr_cloud_worker_inventory inv ON inv.device_id=d.id
        WHERE d.revoked=0 AND NOT EXISTS(SELECT 1 FROM gbr_cloud_worker_policy p WHERE p.device_id=d.id AND
          (p.enabled=0 OR (p.capabilities_json IS NOT NULL AND NOT EXISTS(SELECT 1 FROM json_each(p.capabilities_json) WHERE value='music_generation'))))
        ORDER BY online DESC,d.name""",(time.time()-WORKER_ONLINE,time.time()))
    for row in rows:
        inventory=json.loads(row.pop('inventory_json') or '{}')
        row['samplers']=inventory.get('samplers',[])
        row['schedulers']=inventory.get('schedulers',[])
    return rows


async def queue_rows(studio,devices):
    stamp=time.time()
    rows=await studio.db.all("""SELECT r.id,r.title,'generation' kind,r.created_at,r.started_at,q.batch_id,q.ordinal,r.cluster,r.style,q.error,
        CASE WHEN r.status='running' AND q.lease_until>? THEN 'running' ELSE 'waiting' END status,
        CASE WHEN q.lease_until>? THEN q.worker_id END worker_id,q.priority,
        CASE WHEN q.target_override THEN q.target_worker ELSE b.target_worker END target_worker_id,
        r.template_sha256 workflow_sha256,(SELECT ci.campaign_id FROM gbr_cloud_campaign_items ci WHERE ci.batch_id=q.batch_id) campaign_id,
        EXISTS(SELECT 1 FROM gbr_cloud_campaign_items ci JOIN gbr_cloud_campaigns cp ON cp.id=ci.campaign_id WHERE ci.batch_id=q.batch_id AND cp.purpose='research') research,EXISTS(SELECT 1 FROM gbr_cloud_bench lab WHERE lab.id=b.id) bench,q.progress_json,json_extract(q.progress_json,'$.phase') detail,
        json_extract(r.effective_json,'$.duration') duration,json_extract(r.effective_json,'$.sampler_steps') steps,
        (SELECT a.started_at FROM generation_attempts a WHERE a.id=q.attempt_id) attempt_started_at
        FROM gbr_cloud_generation_queue q JOIN generation_runs r ON r.id=q.run_id
        JOIN gbr_cloud_generation_batches b ON b.id=q.batch_id
        WHERE r.status IN ('queued','running')
        ORDER BY status<>'running',q.priority DESC,
              coalesce((SELECT position FROM gbr_cloud_job_slots WHERE queue='music' AND job=q.run_id),b.created),
              coalesce((SELECT subposition FROM gbr_cloud_job_slots WHERE queue='music' AND job=q.run_id),q.ordinal)""",(stamp,stamp))
    # Estimate against finished takes on this specific worker and workflow,
    # scaled by matching requested audio duration and sampling steps.
    timings=await studio.db.all("""SELECT q.worker_id,r.template_sha256,
        avg((julianday(r.completed_at)-julianday(a.started_at))*86400.0 /
            (json_extract(r.effective_json,'$.duration')*json_extract(r.effective_json,'$.sampler_steps'))) factor,
        count(*) samples
        FROM gbr_cloud_generation_queue q JOIN generation_runs r ON r.id=q.run_id
        JOIN generation_attempts a ON a.id=q.attempt_id WHERE r.status='succeeded' AND a.status='succeeded'
        AND r.completed_at>a.started_at AND json_extract(r.effective_json,'$.duration')>0
        AND json_extract(r.effective_json,'$.sampler_steps')>0
        GROUP BY q.worker_id,r.template_sha256""")
    factors={(t['worker_id'],t['template_sha256']):t for t in timings}
    assignments={}
    for w in await studio.db.all("SELECT campaign_id,device_id FROM gbr_cloud_campaign_workers"):
        assignments.setdefault(w['campaign_id'],set()).add(w['device_id'])
    for row in rows:
        workflow=row.pop('workflow_sha256')
        if row['research']:row['title']='[Research] '+row['title']
        row['editable']=row['status']=='waiting'
        row['cancellable']=True
        row['progress']=json.loads(row.pop('progress_json') or '{}')
        row['options']=[{'id':node['id'],'warnings':[]} for node in devices
                        if (not row['campaign_id'] or node['id'] in assignments.get(row['campaign_id'],set())) and node.get('music_workflow')==workflow and node.get('generation_online') and ('test_bench' if row['bench'] else 'music_generation') in node.get('capabilities',[])]
        if row['status']=='running':
            row['started_at']=row['attempt_started_at'] or row['started_at']
            timing=factors.get((row['worker_id'],workflow))
            if timing and timing['factor'] and row['duration'] and row['steps']:
                row['progress']['estimated_seconds']=round(timing['factor']*row['duration']*row['steps'])
                row['progress']['eta_samples']=timing['samples']
        elif row['target_worker_id'] and not any(o['id']==row['target_worker_id'] for o in row['options']):
            row['detail']='Assigned worker unavailable or excluded. Choose Automatic or another worker.'
        elif not row['options']:
            row['detail']='No live enabled worker for '+('Test Bench' if row['bench'] else 'Studio music')+'.'
        else:
            row['detail']='Waiting for a compatible worker to become available.'
    return rows


# Keep recent outcomes separate from the active queue. Use the existing
# (status, created_at) index and bound each search before merging the results.
# No per-job requests or writes are needed to inspect terminal states.
RECENT_GENERATION_OUTCOMES=500


async def recent_queue_outcomes(studio):
    select="""SELECT r.id,r.title,'generation' kind,r.status,r.created_at,r.completed_at,
        r.cluster,r.style,q.batch_id,q.ordinal,q.worker_id,q.priority,q.error,
        q.generation_id FROM generation_runs r
        JOIN gbr_cloud_generation_queue q ON q.run_id=r.id
        WHERE r.status=? ORDER BY r.created_at DESC LIMIT ?"""
    rows=await studio.db.all("SELECT * FROM ("+ ") UNION ALL SELECT * FROM (".join(
        [select]*3)+") ORDER BY created_at DESC LIMIT ?",
        ('failed',RECENT_GENERATION_OUTCOMES,'cancelled',RECENT_GENERATION_OUTCOMES,
         'succeeded',RECENT_GENERATION_OUTCOMES,RECENT_GENERATION_OUTCOMES))
    for row in rows:
        row.update(editable=False,cancellable=False,options=[],detail=row['error'])
    return rows


async def schedule_run(studio,identifier,body):
    if not body or set(body)-{'worker_id','priority','allow_low_power'}:
        raise ValueError('Choose a generation worker or priority')
    row=await studio.one("""SELECT r.template_sha256,q.priority,q.target_worker,q.target_override
        FROM generation_runs r JOIN gbr_cloud_generation_queue q ON q.run_id=r.id WHERE r.id=?""",(identifier,))
    if not row:raise KeyError('Hosted generation job not found')
    priority=job_priority(body['priority']) if 'priority' in body else row['priority']
    worker=body.get('worker_id',row['target_worker'])
    if worker and not await studio.one("""SELECT 1 FROM gbr_cloud_generation_workers w
        JOIN gbr_cloud_devices d ON w.device_id=d.id WHERE d.id=? AND d.revoked=0 AND w.workflow_sha256=?""",
        (worker,row['template_sha256'])):
        raise ValueError('Choose a compatible paired generation worker')
    if worker and await studio.one("""SELECT 1 FROM gbr_cloud_generation_queue q JOIN gbr_cloud_campaign_items i ON i.batch_id=q.batch_id WHERE q.run_id=? AND NOT EXISTS(SELECT 1 FROM gbr_cloud_campaign_workers w WHERE w.campaign_id=i.campaign_id AND w.device_id=?)""",(identifier,worker)):
        raise ValueError('Worker is not assigned to this campaign')
    result=await studio.one("""UPDATE gbr_cloud_generation_queue SET priority=?,target_worker=?,target_override=?
        WHERE run_id=? AND EXISTS(SELECT 1 FROM generation_runs WHERE id=? AND status IN ('queued','running'))
          AND (lease_until IS NULL OR lease_until<=?) RETURNING run_id""",
        (priority,worker,int('worker_id' in body or row['target_override']),identifier,identifier,time.time()))
    if not result:raise Conflict('Only waiting generation jobs can be assigned or reprioritised')
    return {'id':identifier,'target_worker_id':worker,'priority':priority}


async def cancel_runs(studio,identifier,*,batch=False):
    # D1 serializes the cancellation with completion's guarded commit. Never
    # change completed runs or allow an old lease to publish after cancellation.
    predicate='q.batch_id=?' if batch else 'q.run_id=?'
    rows=await studio.db.all(f'SELECT q.run_id,q.batch_id FROM gbr_cloud_generation_queue q WHERE {predicate}',(identifier,))
    if not rows:raise KeyError('Hosted generation not found')
    batch_id=rows[0]['batch_id']
    select=f"SELECT q.run_id FROM gbr_cloud_generation_queue q JOIN generation_runs r ON r.id=q.run_id WHERE {predicate} AND r.status IN ('queued','running')"
    await studio.db.batch([
        (f"UPDATE generation_attempts SET status='cancelled',completed_at=?,error='Cancelled in Studio' WHERE status='running' AND run_id IN ({select})",(now(),identifier)),
        (f"UPDATE gbr_cloud_generation_queue SET lease=NULL,lease_until=NULL,error='Cancelled in Studio' WHERE run_id IN ({select})",(identifier,)),
        (f"UPDATE generation_runs SET status='cancelled',completed_at=? WHERE id IN ({select})",(now(),identifier)),
        refresh_batch(batch_id),
    ])
    return {'id':identifier,'status':'cancelled'}


async def claim(studio,device,value,*,allow_feed=True):
    reported=value.get('workflow_sha256');gpu=value.get('gpu')
    if not isinstance(reported,str) or not HEX256.fullmatch(reported) or not isinstance(gpu,str) or not 1<=len(gpu)<=240:
        raise ValueError('A ComfyUI GPU and compatible workflow are required')
    stamp=time.time()
    # Older images accepted the job but could not serialize the VAE field
    # after diffusion. Fail closed before taking a generation lease.
    if value.get('parameter_schema')!=2:
        await studio.db.batch([("UPDATE gbr_cloud_generation_workers SET last_seen=0 WHERE device_id=? AND last_seen>0",(device,)),
            ("UPDATE gbr_cloud_worker_inventory SET inventory_json=json_set(inventory_json,'$.status','incompatible','$.reason','Update GBR worker: VAE-safe parameter schema required') WHERE device_id=? AND json_extract(inventory_json,'$.status')<>'incompatible'",(device,))])
        return {'job':None,'poll_after':40,'reason':'Update the GBR worker image: VAE-safe parameter schema required'}
    # An empty queue must not run the six-statement claim transaction per poll.
    pending=await studio.one("""SELECT 1 FROM generation_runs r JOIN gbr_cloud_generation_queue q ON q.run_id=r.id
        WHERE r.status='queued' AND r.template_sha256=? UNION ALL
        SELECT 1 FROM generation_runs r JOIN gbr_cloud_generation_queue q ON q.run_id=r.id
        WHERE r.status='running' AND coalesce(q.lease_until,0)<=? AND r.template_sha256=? LIMIT 1""",(reported,stamp,reported))
    if not pending:
        await studio.db.batch([("""INSERT INTO gbr_cloud_generation_workers VALUES(?,?,?,?) ON CONFLICT(device_id) DO UPDATE SET
           workflow_sha256=excluded.workflow_sha256,last_seen=excluded.last_seen,gpu=excluded.gpu
           WHERE gbr_cloud_generation_workers.last_seen<? OR gbr_cloud_generation_workers.workflow_sha256<>excluded.workflow_sha256
             OR gbr_cloud_generation_workers.gpu<>excluded.gpu""",(device,reported,stamp,gpu,stamp-20))])
        if allow_feed and (await campaigns.feed(studio,device,reported) or (reported==music_workflow()['sha256'] and await feed_pair_plan(studio,device))):
            return await claim(studio,device,value,allow_feed=False)
        return {'job':None,'poll_after':15}
    token=secrets.token_hex(24);attempt=uuid.uuid4().hex
    await studio.db.batch([
        ("""INSERT INTO gbr_cloud_generation_workers VALUES(?,?,?,?) ON CONFLICT(device_id) DO UPDATE SET
            workflow_sha256=excluded.workflow_sha256,last_seen=excluded.last_seen,gpu=excluded.gpu""",(device,reported,stamp,gpu)),
        (f"""UPDATE gbr_cloud_generation_queue SET
            attempt_id=CASE WHEN worker_id=? AND attempt_id IS NOT NULL THEN attempt_id ELSE ? END,
            progress_json=CASE WHEN worker_id=? THEN progress_json ELSE '{{}}' END,
            worker_id=?,lease=?,lease_until=?,error=NULL
            WHERE run_id=(SELECT q.run_id FROM gbr_cloud_generation_queue q
              JOIN gbr_cloud_generation_batches b ON b.id=q.batch_id JOIN generation_runs r ON r.id=q.run_id
              WHERE (r.status='queued' OR (r.status='running' AND coalesce(q.lease_until,0)<=?))
                AND r.template_sha256=? AND coalesce(CASE WHEN q.target_override THEN q.target_worker ELSE b.target_worker END,?)=?
                AND {MEMBER_VALID}
                AND {campaigns.CLAIM_ALLOWED}
                AND NOT EXISTS(SELECT 1 FROM gbr_cloud_worker_policy p WHERE p.device_id=? AND
                     (p.enabled=0 OR (p.capabilities_json IS NOT NULL AND NOT EXISTS(SELECT 1 FROM json_each(p.capabilities_json) WHERE value=CASE WHEN EXISTS(SELECT 1 FROM gbr_cloud_bench lab WHERE lab.id=b.id) THEN 'test_bench' ELSE 'music_generation' END))))
                AND NOT EXISTS(SELECT 1 FROM gbr_cloud_devices d WHERE d.id=? AND d.last_seen>? AND coalesce(json_extract(d.capabilities_json,'$.busy'),0))
                AND NOT EXISTS(SELECT 1 FROM gbr_cloud_generation_queue held JOIN generation_runs rr ON rr.id=held.run_id
                               WHERE held.worker_id=? AND held.lease_until>? AND rr.status='running')
                AND NOT EXISTS(SELECT 1 FROM gbr_cloud_dispatch WHERE worker_id=? AND lease_until>?)
              ORDER BY q.priority DESC,
              coalesce((SELECT position FROM gbr_cloud_job_slots WHERE queue='music' AND job=q.run_id),b.created),
              coalesce((SELECT subposition FROM gbr_cloud_job_slots WHERE queue='music' AND job=q.run_id),q.ordinal) LIMIT 1)""",
         (device,attempt,device,device,token,stamp+LEASE_SECONDS,stamp,reported,device,device,device,device,device,stamp-30,device,stamp,device,stamp)),
        ("""UPDATE generation_attempts SET status='interrupted',completed_at=?,error='Worker lease expired'
            WHERE status='running' AND run_id=(SELECT run_id FROM gbr_cloud_generation_queue WHERE lease=?)
              AND id<>(SELECT attempt_id FROM gbr_cloud_generation_queue WHERE lease=?)""",(now(),token,token)),
        ("""INSERT OR IGNORE INTO generation_attempts(id,run_id,stage,status,execution_mode,actual_models_json,started_at)
            SELECT attempt_id,run_id,'diffusion','running','hosted_comfyui','{}',?
            FROM gbr_cloud_generation_queue WHERE lease=?""",(now(),token)),
        ("""UPDATE generation_runs SET status='running',started_at=coalesce(started_at,?)
            WHERE id=(SELECT run_id FROM gbr_cloud_generation_queue WHERE lease=?)""",(now(),token)),
        ("UPDATE generation_batches SET status='running' WHERE id=(SELECT batch_id FROM gbr_cloud_generation_queue WHERE lease=?)",(token,)),
    ])
    row=await studio.one("""SELECT q.run_id,q.batch_id,q.attempt_id,q.lease,r.effective_json,r.source_sha256,b.payload_key
        FROM gbr_cloud_generation_queue q JOIN generation_runs r ON r.id=q.run_id
        JOIN gbr_cloud_generation_batches b ON b.id=q.batch_id WHERE q.lease=?""",(token,))
    if not row:
        if allow_feed and (await campaigns.feed(studio,device,reported) or (reported==music_workflow()['sha256'] and await feed_pair_plan(studio,device))):return await claim(studio,device,value,allow_feed=False)
        return {'job':None,'poll_after':10}
    frozen=await get_json(studio.bucket,json.loads(row.pop('payload_key')))
    normalize_genres(frozen)
    effective=normalize_genres(json.loads(row.pop('effective_json')))
    return {'job':{**row,**frozen,'parameters':{**frozen['parameters'],**effective}}}


async def leased(studio,identifier,device,token):
    args=(identifier,device,token)
    row=await studio.one("""SELECT q.*,r.title,r.song_id,r.variant_id,r.effective_json,r.source_sha256,b.payload_key
        FROM gbr_cloud_generation_queue q JOIN generation_runs r ON r.id=q.run_id
        JOIN gbr_cloud_generation_batches b ON b.id=q.batch_id
        WHERE q.run_id=? AND """+ACTIVE,(identifier,*args))
    if not token or not row:
        raise Conflict('The generation attempt lease expired or moved to another worker')
    return row,args


async def complete(studio,gid,device,token,value):
    saved=await studio.one("""SELECT generation_id FROM gbr_cloud_generation_queue q JOIN generation_runs r ON r.id=q.run_id
        WHERE q.run_id=? AND q.worker_id=? AND q.lease=? AND r.status='succeeded'""",(gid,device,token))
    if saved:
        return {'run_id':gid,'generation_id':saved['generation_id'],'status':'succeeded'}
    row,args=await leased(studio,gid,device,token)
    source=value.get('source') or {};pcm=value.get('pcm_sha256')
    digest=source.get('sha256');size=source.get('size');duration=source.get('duration')
    if not isinstance(digest,str) or not HEX256.fullmatch(digest) or not isinstance(pcm,str) or not HEX256.fullmatch(pcm):
        raise ValueError('Generation output needs verified file and PCM checksums')
    if type(size) is not int or not 0<size<=MAX_SOURCE or type(duration) not in (float,int) or not math.isfinite(duration) or not 0<duration<=3600:
        raise ValueError('Invalid generated audio length')
    if source.get('sample_rate')!=44100 or source.get('channels')!=2:
        raise ValueError('Generation output must be canonical stereo FLAC')
    obj=await studio.one('SELECT key,size_bytes FROM gbr_cloud_objects WHERE sha256=?',(digest,))
    if not obj or obj['size_bytes']!=size or await studio.bucket.object_size(obj['key'])!=size:raise ValueError('The generated audio has not verified in R2')
    frozen=await get_json(studio.bucket,json.loads(row['payload_key']))
    expected=json.loads(row['effective_json']);stamp=now()
    generation=sha(('cloud-generation:'+gid).encode());song=sha(str(row['song_id']).encode())
    audio=await studio.one('SELECT id FROM audio WHERE pcm_sha256=?',(pcm,))
    aid=audio['id'] if audio else pcm
    hardware=value.get('hardware') or {};models=value.get('models') or {}
    if not isinstance(hardware,dict) or not isinstance(models,dict) or len(canonical([hardware,models]).encode())>12000:
        raise ValueError('Invalid worker provenance')
    if await studio.one('SELECT 1 FROM gbr_cloud_bench WHERE id=?',(row['batch_id'],)):
        if duration>90:raise ValueError('Test Bench output exceeded the short trial limit')
        artifact=sha((gid+'/audio.flac').encode())
        await studio.db.batch([
            ("INSERT INTO gbr_cloud_guards SELECT CASE WHEN "+ACTIVE+" THEN 1 ELSE 0 END",args),
            ("""INSERT OR IGNORE INTO generation_artifacts(id,run_id,kind,sha256,uri,size_bytes,metadata_json)
                VALUES(?,?,'audio',?,?,?,?)""",(artifact,gid,digest,'r2://gbr-studio-data/'+obj['key'],size,canonical({'bench':True,'duration':duration,'attempt_id':row['attempt_id']}))),
            ("UPDATE generation_attempts SET status='succeeded',completed_at=?,actual_models_json=? WHERE id=?",(stamp,canonical(models),row['attempt_id'])),
            ("UPDATE generation_runs SET status='succeeded',completed_at=? WHERE id=?",(stamp,gid)),
            ("UPDATE gbr_cloud_generation_queue SET lease_until=NULL,error=NULL WHERE run_id=?",(gid,)),
            refresh_batch(row['batch_id']),('DELETE FROM gbr_cloud_guards',())])
        return {'run_id':gid,'generation_id':None,'status':'succeeded'}
    experiment=await studio.one("""SELECT p.id,p.purpose,i.ordinal FROM gbr_cloud_campaign_items i JOIN gbr_cloud_campaigns p ON p.id=i.campaign_id WHERE i.batch_id=?""",(row['batch_id'],))
    research=bool(experiment and experiment['purpose']=='research')
    metadata={**frozen['metadata'],**expected,'song_id':row['song_id'],'variant_id':row['variant_id'],
              'gbr_run_id':gid,'gbr_attempt_id':row['attempt_id'],'gbr_source_sha256':row['source_sha256'],
              'generation_source':'gbr_hosted_comfyui','generation_timestamp':stamp,'hardware':hardware,
              'model_revision':models.get('revision')}
    if experiment:
        metadata.update(generation_purpose=experiment['purpose'],campaign_id=experiment['id'],campaign_ordinal=experiment['ordinal'])
    selection=frozen.get('caption_selection') or {}
    if not selection.get('id') and metadata.get('caption'):
        # Pre-upgrade queued jobs may have no caption ID. Preserve the finished
        # recording even if its legacy root needs a human decision.
        from .identity_repair import ensure_caption
        try:
            cid,info=await ensure_caption(studio,metadata['caption'],metadata.get('cluster'),metadata.get('style'))
            selection={'id':cid}
            await studio.db.batch([('INSERT OR IGNORE INTO gbr_catalogue_caption_identity VALUES(?,?,?,?)',(cid,info['cluster'],info['style'],info['version']))])
        except ValueError:
            pass
    if selection.get('id'):
        metadata['caption_template_id']=selection['id']
        if selection.get('revision'):metadata['caption_revision']=selection['revision']
    for role in ('dit','text_encoder','vae'):
        if models.get(role):metadata[role]=models[role]
    normalize_genres(metadata)
    yaml=value.get('completed_yaml')
    if not isinstance(yaml,str) or len(yaml.encode())>200*1024:
        raise ValueError('Missing or oversized completed generation YAML')
    waveform=value.get('waveform')
    if not isinstance(waveform,dict) or waveform.get('source_sha256')!=digest:
        raise ValueError('The waveform belongs to a different output')
    source_info={'sha256':digest,'size':size,'duration':duration,'sample_rate':44100,'channels':2}
    recording={'generation_id':generation,'audio_id':aid,'title':row['title'],'song_key':row['song_id'],
               'song_id':row['song_id'],'variant_id':row['variant_id'],'style':metadata['style'],
               'cluster':metadata['cluster'],'cloud_review':not research,'generation_purpose':'research' if research else 'studio',**({'caption_id':selection['id'],'caption_revision':selection.get('revision')} if selection.get('id') else {})}
    payload=initial_bundle(recording,source_info,metadata,yaml,waveform)
    if value.get('audio_analysis') is not None:payload['audio_analysis']=value['audio_analysis']
    yaml_raw=yaml.encode();checksum=sha(yaml_raw);name=generation[:20]+'.flac'
    payload['records']=[
        {'table':'songs','values':{'id':song,'title':row['title'],'genre':metadata['style'] or 'Genre unspecified','cluster':metadata['cluster']}},
        {'table':'audio','values':{'id':aid,'pcm_sha256':pcm,'duration':duration,'sample_rate':44100,
                                   'channels':2,'bit_depth':24,'created_at':stamp}},
        {'table':'generations','values':{'id':generation,'audio_id':aid,'song_id':song,'metadata_key':gid,
            'generation_timestamp':stamp,'original_filename':name,'original_directory':'Cloud Studio',
            'source':'gbr_hosted_comfyui','workflow':frozen['workflow']['sha256'],'created_at':stamp}},
        {'table':'generation_metadata','values':{'generation_id':generation,'yaml_sha256':checksum,'raw_yaml':yaml,
            'raw_yaml_bytes':{'bytes_base64':base64.b64encode(yaml_raw).decode()},'parsed_json':canonical(metadata),
            'embedded_json':canonical({'models':models,'workflow_sha256':frozen['workflow']['sha256']}),
            'metadata_status':'valid','model':metadata['model'],'dit':models.get('dit',metadata['dit']),
            'text_encoder':models.get('text_encoder',metadata['text_encoder']),
            **{k:metadata[k] for k in ('encoder_cfg','encoder_seed','top_k','sampler','scheduler','sampler_cfg','sampler_seed','sampler_steps')},
            'generation_duration':metadata['duration'],'hardware':str(hardware.get('gpu_name') or '')[:240]}},
    ]
    elapsed=value.get('compute_seconds')
    timing=[]
    if type(elapsed) in (int,float) and math.isfinite(elapsed) and 0<=elapsed<=24*3600:
        timing.append(("""INSERT OR IGNORE INTO generation_timing_spans(id,attempt_id,stage,started_at,completed_at,
            duration_seconds,includes_children) SELECT id||'-comfy',id,'comfy_execution',started_at,?,?,0
            FROM generation_attempts WHERE id=?""",(stamp,elapsed,row['attempt_id'])))
    artifact=sha((gid+'/audio.flac').encode())
    finish=[
        *([('INSERT INTO gbr_cloud_research_results VALUES(?,?,?)',(generation,experiment['id'],experiment['ordinal']))] if research else []),
        ('INSERT OR IGNORE INTO gbr_cloud_review_takes(generation_id,song_key,created_at) VALUES(?,?,?)',
         (generation,row['song_id'],stamp)),
        ("""INSERT OR IGNORE INTO generation_artifacts(id,run_id,kind,sha256,uri,size_bytes,metadata_json)
            VALUES(?,?,'audio',?,?,?,?)""",
         (artifact,gid,digest,'r2://gbr-studio-data/'+obj['key'],size,
          canonical({'attempt_id':row['attempt_id'],'cloud_generation_id':generation}))),
        ('INSERT OR IGNORE INTO generation_output_links VALUES(?,?,?)',(gid,generation,artifact)),
        *([('INSERT OR IGNORE INTO gbr_catalogue_run_captions VALUES(?,?)',(gid,selection['id']))] if selection.get('id') else []),
        ('INSERT OR IGNORE INTO gbr_catalogue_recording_assignments(generation_id,variant_key,caption_id) VALUES(?,?,?)',(generation,row['variant_id'],selection.get('id'))),
        ("UPDATE generation_attempts SET status='succeeded',completed_at=?,actual_models_json=? WHERE id=?",
         (stamp,canonical(models),row['attempt_id'])),
        *timing,
        ("UPDATE generation_runs SET status='succeeded',completed_at=? WHERE id=?",(stamp,gid)),
        ("UPDATE gbr_cloud_generation_queue SET generation_id=?,lease_until=NULL,error=NULL WHERE run_id=?",(generation,gid)),
        refresh_batch(row['batch_id']),
        ('DELETE FROM gbr_pending_review_dirty WHERE generation_id=?',(generation,)),
    ]
    await studio.ingest(payload,select=False,gate=('SELECT 1 WHERE '+ACTIVE,args),finish=finish)
    return {'run_id':gid,'generation_id':generation,'status':'succeeded'}


# Untested pairs are catalogue identities, not title strings or model seeds.
# A queued/running or previously executed pair is already tried.
PAIR_TESTED = """(
 EXISTS(SELECT 1 FROM generation_runs r LEFT JOIN gbr_catalogue_run_captions rc ON rc.run_id=r.id
 WHERE r.song_id=i.song_key AND r.variant_id=i.variant_key
 AND coalesce(rc.caption_id,r.template_id)=i.caption_id
 AND (r.status IN ('queued','running','succeeded') OR r.started_at IS NOT NULL)
 AND NOT EXISTS(SELECT 1 FROM gbr_cloud_campaign_items ci JOIN gbr_cloud_campaigns cp ON cp.id=ci.campaign_id WHERE ci.batch_id=r.batch_id AND cp.purpose='research'))
 OR (i.song_key,i.variant_key,i.caption_id) IN
 (SELECT cr.song_key,cr.variant_key,cr.caption_id FROM gbr_catalogue_recordings cr
  WHERE cr.song_key IS NOT NULL AND cr.variant_key IS NOT NULL AND cr.caption_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM gbr_cloud_research_results x WHERE x.generation_id=cr.generation_id))
 OR EXISTS(SELECT 1 FROM generation_metadata m WHERE json_valid(m.parsed_json)
 AND CAST(json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.song_id') AS TEXT)=i.song_key
 AND CAST(json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.variant_id') AS TEXT)=i.variant_key
 AND coalesce(json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.caption_template_id'),json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.template_id'))=i.caption_id
 AND NOT EXISTS(SELECT 1 FROM gbr_cloud_projects c WHERE c.generation_id=m.generation_id))
)"""

async def start_pair_plan(studio,profile,value):
    from .hosted_writing import stored,listing
    identifier=value.get('id');inputs=value.get('inputs');captions=value.get('captions')
    if not isinstance(identifier,str) or not KEY.fullmatch(identifier) or not isinstance(inputs,list) or not isinstance(captions,list) or not inputs or not captions:
        raise ValueError('Select lyrics and caption variants')
    # Bound plan creation, not the number of jobs kept in flight.
    if len(inputs)*len(captions)>10000:raise ValueError('Select at most 10,000 candidate pairs per plan')
    existing=await studio.one('SELECT state FROM gbr_cloud_pair_plans WHERE id=?',(identifier,))
    if existing and existing['state']!='staging':return {'id':identifier}
    controls=parameters(value.get('parameters',{}))
    inputs_by_id={r['id']:r for r in await studio.db.all("SELECT * FROM gbr_cloud_writing_inputs WHERE id IN (SELECT value FROM json_each(?))",(canonical([r['id'] for r in inputs]),))}
    disabled={(r['kind'],r['identifier']) for r in await studio.db.all("SELECT kind,identifier FROM gbr_cloud_input_availability WHERE enabled=0")}
    selected=[]
    for entry in inputs:
        row=inputs_by_id.get(entry['id'])
        await access_input(studio,profile,row)
        if row['revision']!=entry['revision']:raise Conflict('A lyric variant has changed; refresh selections')
        if ('lyrics',entry['id']) in disabled:raise ValueError('A lyric variant is disabled')
        selected.append(row)
    state,_=await stored(studio)
    caption_rows={r['id']:r for r in listing(state)['captions']}
    caption_docs=[]
    for entry in captions:
        row=caption_rows.get(entry['id'])
        if not row:raise ValueError('A caption variant is unavailable')
        revision=entry.get('revision') or row['revision']
        record=state['captions'].get(entry['id'])
        if revision!=row['revision'] and (not record or revision not in record['versions']):raise Conflict('A caption revision is unavailable')
        if ('caption',entry['id']) in disabled:raise ValueError('A caption is disabled')
        caption_docs.append((row['id'],revision))
    items=[]
    for row in selected:
        for cid,revision in caption_docs:
            items.append([row['song_key'],row['variant_key'],cid,row['id'],row['revision'],revision,sha((identifier+'/'+str(len(items))).encode())[:32]])
    ref=await put_json(studio.bucket,{'parameters':controls,**({'priority':job_priority(value['priority'])} if 'priority' in value else {})})
    # Each SQL insert is bounded; the plan cannot be claimed until fully staged.
    await studio.db.batch([("INSERT OR IGNORE INTO gbr_cloud_pair_plans VALUES(?,?,?,?, 'staging',?,?)",(identifier,profile['username'],profile['revision'],now(),canonical(ref),len(items)))])
    for index in range(0,len(items),250):
        await studio.db.batch([("""INSERT OR IGNORE INTO gbr_cloud_pair_items(plan_id,ordinal,song_key,variant_key,caption_id,input_id,input_revision,caption_revision,batch_id)
          SELECT ?,?+key,json_extract(value,'$[0]'),json_extract(value,'$[1]'),json_extract(value,'$[2]'),json_extract(value,'$[3]'),json_extract(value,'$[4]'),json_extract(value,'$[5]'),json_extract(value,'$[6]') FROM json_each(?)""",(identifier,index,canonical(items[index:index+250])))])
    await studio.db.batch([("UPDATE gbr_cloud_pair_plans SET state='active' WHERE id=? AND state='staging'",(identifier,))])
    return {'id':identifier,'candidates':len(items)}

async def feed_pair_plan(studio,device):
    stamp=time.time()
    if not await studio.one("SELECT 1 FROM gbr_cloud_pair_plans WHERE state='active' LIMIT 1"):return False
    allowed_worker=await studio.one("""SELECT 1 FROM gbr_cloud_devices d LEFT JOIN gbr_cloud_worker_policy p ON p.device_id=d.id
      WHERE d.id=? AND d.revoked=0 AND coalesce(p.enabled,1)=1 AND (p.capabilities_json IS NULL OR EXISTS(SELECT 1 FROM json_each(p.capabilities_json) WHERE value='music_generation'))
      AND NOT (d.last_seen>? AND coalesce(json_extract(d.capabilities_json,'$.busy'),0))
      AND NOT EXISTS(SELECT 1 FROM gbr_cloud_dispatch held WHERE held.worker_id=d.id AND held.lease_until>?)
      AND NOT EXISTS(SELECT 1 FROM gbr_cloud_generation_queue q JOIN generation_runs r ON r.id=q.run_id
        JOIN gbr_cloud_generation_batches b ON b.id=q.batch_id
        WHERE (r.status='running' AND q.worker_id=d.id AND q.lease_until>?)
        OR (r.status='queued' AND (CASE WHEN q.target_override THEN q.target_worker ELSE b.target_worker END)=d.id))
      AND NOT EXISTS(SELECT 1 FROM gbr_cloud_pair_items i WHERE i.worker_id=d.id AND i.state='reserved' AND i.lease_until>?)""",(device,stamp-30,stamp,stamp,stamp))
    if not allowed_worker:return False
    # Skip tested candidates in bounded chunks before selecting one. The
    # UPDATE also fences concurrent free-worker polls and duplicate plans.
    await studio.db.batch([("""UPDATE gbr_cloud_pair_items SET state='pending',worker_id=NULL,lease_until=NULL WHERE state='reserved' AND lease_until<=?""",(stamp,)),
        ("""UPDATE gbr_cloud_pair_items AS i SET state='skipped' WHERE (plan_id,ordinal) IN (SELECT plan_id,ordinal FROM gbr_cloud_pair_items WHERE state='pending' AND plan_id IN (SELECT id FROM gbr_cloud_pair_plans WHERE state='active') ORDER BY plan_id,ordinal LIMIT 100) AND """+PAIR_TESTED,())])
    item=await studio.one("""UPDATE gbr_cloud_pair_items SET state='reserved',worker_id=?,lease_until=? WHERE (plan_id,ordinal)=(
      SELECT i.plan_id,i.ordinal FROM gbr_cloud_pair_items i JOIN gbr_cloud_pair_plans p ON p.id=i.plan_id
      WHERE p.state='active' AND i.state='pending' AND (i.plan_id,i.ordinal) IN (SELECT plan_id,ordinal FROM gbr_cloud_pair_items WHERE state='pending' AND plan_id IN (SELECT id FROM gbr_cloud_pair_plans WHERE state='active') ORDER BY plan_id,ordinal LIMIT 100) AND NOT """+PAIR_TESTED+"""
      AND NOT EXISTS(SELECT 1 FROM gbr_cloud_pair_items other JOIN gbr_cloud_pair_plans op ON op.id=other.plan_id WHERE other.song_key=i.song_key AND other.variant_key=i.variant_key AND other.caption_id=i.caption_id AND other.batch_id<>i.batch_id AND other.state='reserved' AND other.lease_until>? AND op.state='active')
      AND NOT EXISTS(SELECT 1 FROM gbr_cloud_pair_items held WHERE held.worker_id=? AND held.state='reserved' AND held.lease_until>?)
      ORDER BY p.created_at,i.ordinal LIMIT 1) RETURNING *""",(device,stamp+180,stamp,device,stamp))
    if not item:
        await studio.db.batch([("""UPDATE gbr_cloud_pair_plans SET state='done' WHERE state='active'
          AND NOT EXISTS(SELECT 1 FROM gbr_cloud_pair_items i LEFT JOIN generation_batches b ON b.id=i.batch_id WHERE i.plan_id=gbr_cloud_pair_plans.id AND (i.state IN ('pending','reserved') OR b.status IN ('queued','running')))""",())])
        return False
    plan=await studio.one('SELECT * FROM gbr_cloud_pair_plans WHERE id=?',(item['plan_id'],))
    try:
        if plan['username']!='simon' and not await studio.one("SELECT 1 FROM gbr_cloud_member_profiles WHERE username=? AND enabled=1 AND revision=? AND role='studio'",(plan['username'],plan['member_revision'])):raise ValueError('Plan owner no longer has generation access')
        params=await get_json(studio.bucket,json.loads(plan['payload_key']))
        await submit_batch(studio,{'username':plan['username'],'revision':plan['member_revision'],'role':'studio'},{
            'id':item['batch_id'],'input':item['input_id'],'revision':item['input_revision'],
            'caption_selection':{'id':item['caption_id'],'revision':item['caption_revision']},
            'parameters':params['parameters'],'worker_id':None,'repetitions':1,**({'priority':params['priority']} if 'priority' in params else {})},pair_plan=plan['id'],pair_worker=device)
        return True
    except Conflict as exc:
        await studio.db.batch([("UPDATE gbr_cloud_pair_items SET state='pending',worker_id=NULL,lease_until=NULL,error=? WHERE batch_id=? AND state='reserved'",(str(exc),item['batch_id']))])
        return False
    except (ValueError,KeyError,HTTPException) as exc:
        await studio.db.batch([("UPDATE gbr_cloud_pair_items SET state='failed',error=?,lease_until=NULL WHERE batch_id=? AND state='reserved'",(str(exc),item['batch_id']))])
        return False


def router(studio,body):
    routes=APIRouter(prefix='/api/cloud-generation')
    campaigns.install(routes,studio,body)

    @routes.post('/pair-plans')
    async def create_plan(request:Request):
        profile=generation_user(request,staff=True)
        return await start_pair_plan(studio(request),profile,await body(request,1024**2))

    @routes.get('/pair-plans')
    async def list_plans(request:Request):
        generation_user(request,staff=True)
        return {'plans':await studio(request).db.all("""SELECT p.id,p.state,p.total,p.created_at,
          sum(i.state='pending') pending,sum(i.state='skipped') skipped,sum(i.state='failed' OR b.status='failed') failed,
          sum(b.status='succeeded') completed,sum(b.status IN ('queued','running') OR i.state='reserved') active,
          (SELECT error FROM gbr_cloud_pair_items e WHERE e.plan_id=p.id AND e.error IS NOT NULL ORDER BY e.ordinal LIMIT 1) error
          FROM gbr_cloud_pair_plans p LEFT JOIN gbr_cloud_pair_items i ON i.plan_id=p.id
          LEFT JOIN generation_batches b ON b.id=i.batch_id GROUP BY p.id ORDER BY p.created_at DESC""")}

    @routes.post('/pair-plans/{identifier}/cancel')
    async def stop_plan(identifier:str,request:Request):
        generation_user(request,staff=True);s=studio(request)
        await s.db.batch([("UPDATE gbr_cloud_pair_plans SET state='cancelled' WHERE id=? AND state='active'",(identifier,))])
        for row in await s.db.all("""SELECT i.batch_id FROM gbr_cloud_pair_items i JOIN generation_batches b ON b.id=i.batch_id WHERE i.plan_id=? AND b.status IN ('queued','running')""",(identifier,)):
            await cancel_runs(s,row['batch_id'],batch=True)
        return {'cancelled':True}

    @routes.get('/writing-export')
    async def writing_export(request:Request,fields:str,history:bool=False,offset:int=0):
        from .writing_export import lyric_page
        profile=generation_user(request)
        return await lyric_page(studio(request),profile,request.state.staff,fields,history,offset)

    @routes.get('/inputs')
    async def inputs(request:Request):
        profile=generation_user(request);s=studio(request)
        rows=await s.db.all("""SELECT i.id,i.song_key,i.variant_key,coalesce(m.title,i.title) title,i.revision,i.updated_at,
            coalesce(json_extract(v.metadata_json,'$.album_name'),json_extract(m.metadata_json,'$.album_name')) album_name,
            coalesce(json_extract(v.metadata_json,'$.album_position'),json_extract(m.metadata_json,'$.album_position')) album_position,
            json_extract(v.metadata_json,'$.version_name') version_name,coalesce(json_extract(v.metadata_json,'$.do_not_release'),0) do_not_release,v.filename file,
            coalesce((SELECT enabled FROM gbr_cloud_input_availability WHERE kind='lyrics' AND identifier=i.id),1) enabled
            FROM gbr_cloud_writing_inputs i LEFT JOIN catalogue_songs m ON m.song_id=i.song_key
            LEFT JOIN catalogue_variants v ON v.song_id=i.song_key AND v.variant_id=i.variant_key
            WHERE i.song_key<>'__gbr_bench__' AND (?=1 OR EXISTS(SELECT 1 FROM gbr_cloud_member_tracks m WHERE m.username=? AND m.song_key=i.song_key))
            ORDER BY i.title COLLATE NOCASE,i.variant_key""",(request.state.staff,profile['username']))
        return {'inputs':rows}

    @routes.post('/availability')
    async def availability(request:Request):
        generation_user(request,staff=True);s=studio(request);value=await body(request,8192)
        kind,identifier,enabled=value.get('kind'),value.get('id'),value.get('enabled')
        if kind not in ('lyrics','caption') or not isinstance(identifier,str) or type(enabled) is not bool:
            raise ValueError('Choose an item and availability')
        if kind=='lyrics':
            if not await s.one('SELECT 1 FROM gbr_cloud_writing_inputs WHERE id=?',(identifier,)):
                raise ValueError('Lyric variant unavailable')
        else:
            from .hosted_writing import stored,document
            state,_=await stored(s);document(state,identifier)
        await s.db.batch([('INSERT INTO gbr_cloud_input_availability VALUES(?,?,?) ON CONFLICT(kind,identifier) DO UPDATE SET enabled=excluded.enabled',(kind,identifier,int(enabled)))])
        return {'id':identifier,'enabled':enabled}

    @routes.get('/inputs/{identifier}')
    async def input_document(identifier:str,request:Request):
        profile=generation_user(request);s=studio(request)
        row,value=await read_input(s,identifier)
        await access_input(s,profile,row)
        return {**row,**value}

    @routes.get('/inputs/{identifier}/versions')
    async def input_versions(identifier:str,request:Request):
        profile=generation_user(request);s=studio(request);row=await s.one('SELECT * FROM gbr_cloud_writing_inputs WHERE id=?',(identifier,))
        await access_input(s,profile,row)
        return {'current':row['revision'],'versions':await s.db.all('SELECT revision,editor,created_at FROM gbr_cloud_writing_revisions WHERE input_id=? ORDER BY revision DESC',(identifier,))}

    @routes.get('/inputs/{identifier}/versions/{revision}')
    async def input_version(identifier:str,revision:int,request:Request):
        profile=generation_user(request);s=studio(request);row=await s.one('SELECT * FROM gbr_cloud_writing_inputs WHERE id=?',(identifier,))
        await access_input(s,profile,row)
        version=await s.one('SELECT * FROM gbr_cloud_writing_revisions WHERE input_id=? AND revision=?',(identifier,revision))
        if not version:raise KeyError('Writing revision not found')
        data=await get_json(s.bucket,json.loads(version['payload_key']))
        from .hosted_inputs import catalogue_metadata
        metadata=await catalogue_metadata(s,row['song_key'],row['variant_key'])
        data['metadata']['do_not_release']=metadata.get('do_not_release',False)
        return {**row,**data,'viewed_revision':revision}

    @routes.post('/inputs')
    async def write_input(request:Request):
        profile=generation_user(request,staff=True)
        return await save_input(studio(request),await body(request,384*1024),profile['username'])

    @routes.post('/seed')
    async def seed_inputs(request:Request):
        device=paired(request);s=studio(request);values=(await body(request,640*1024)).get('inputs')
        if not isinstance(values,list) or not 1<=len(values)<=8:raise ValueError('Send up to eight Writing inputs')
        saved=[];issues=[]
        for index,item in enumerate(values):
            try:
                if not isinstance(item,dict):raise ValueError('Invalid Writing input')
                saved.append(await save_input(s,item,'worker:'+device,seed=True))
            except ValueError as error:
                issues.append({'index':index,'error':str(error)[:300]})
        return {'inputs':saved,'issues':issues}

    @routes.post('/bench')
    async def bench_submit(request:Request):
        profile=generation_user(request,staff=True);s=studio(request);value=await body(request,180*1024)
        edited=value.get('edited');baseline=value.get('baseline')
        fields={'title','lyrics','caption','cluster','style'}
        if not isinstance(edited,dict) or set(edited)!=fields or not isinstance(baseline,dict) or set(baseline)!=fields:
            raise ValueError('Provide the original and edited trial text')
        for doc in (edited,baseline):
            if any(not isinstance(doc[k],str) or len(doc[k])>{'title':500,'lyrics':40000,'caption':20000,'cluster':240,'style':240}[k] for k in fields):
                raise ValueError('Invalid trial text')
        mode=value.get('mode','quality')
        if mode not in ('fast','quality'):raise ValueError('Choose Fast or Quality')
        if not edited['title'].strip():edited={**edited,'title':'Untitled trial'}
        return await submit_batch(s,profile,{'id':value.get('id'),'input':value.get('input'),'revision':value.get('revision'),
            'parameters':value.get('parameters',{}),'repetitions':1,**({'priority':job_priority(value['priority'])} if 'priority' in value else {})},bench={'edited':edited,'baseline':baseline,**({'mode':mode} if mode=='fast' else {})})

    @routes.get('/bench')
    async def bench_list(request:Request):
        profile=generation_user(request,staff=True);s=studio(request)
        rows=await s.db.all("""SELECT b.id,b.input_id,b.input_revision,r.id run_id,r.title,r.status,r.effective_json,q.error,
            d.name worker,trial.baseline_json FROM gbr_cloud_bench trial JOIN gbr_cloud_generation_batches b ON b.id=trial.id
            JOIN generation_runs r ON r.batch_id=b.id JOIN gbr_cloud_generation_queue q ON q.run_id=r.id
            LEFT JOIN gbr_cloud_devices d ON d.id=q.worker_id WHERE b.username=? ORDER BY b.created DESC""",(profile['username'],))
        for row in rows:
            row['baseline']=json.loads(row.pop('baseline_json'));row['parameters']=json.loads(row.pop('effective_json'))
            row['mode']='fast' if row['parameters'].get('dit')=='auto-smallest' else 'quality'
            if row['input_id']==BENCH_INPUT:row['input_id']=row['input_revision']=None
        return {'trials':rows}

    @routes.get('/bench/{identifier}')
    async def bench_document(identifier:str,request:Request):
        profile=generation_user(request,staff=True);s=studio(request)
        row=await s.one("""SELECT b.payload_key,trial.baseline_json FROM gbr_cloud_bench trial JOIN gbr_cloud_generation_batches b ON b.id=trial.id
            WHERE b.id=? AND b.username=?""",(identifier,profile['username']))
        if not row:raise HTTPException(404,'Trial unavailable')
        frozen=await get_json(s.bucket,json.loads(row['payload_key']))
        return {'metadata':frozen['metadata'],'baseline':json.loads(row['baseline_json'])}

    @routes.api_route('/bench/{identifier}/audio',methods=['GET','HEAD'])
    async def bench_audio(identifier:str,request:Request,download:bool=False):
        profile=generation_user(request,staff=True);s=studio(request)
        row=await s.one("""SELECT o.key,o.size_bytes,o.mime,o.sha256 FROM gbr_cloud_bench trial JOIN gbr_cloud_generation_batches b ON b.id=trial.id
            JOIN generation_runs r ON r.batch_id=b.id JOIN generation_artifacts a ON a.run_id=r.id AND a.kind='audio'
            JOIN gbr_cloud_objects o ON o.sha256=a.sha256 WHERE b.id=? AND b.username=? AND r.status='succeeded'""",(identifier,profile['username']))
        if not row:raise HTTPException(404,'Trial audio is not ready')
        from starlette.responses import Response,StreamingResponse
        start=0;end=row['size_bytes']-1;status=200
        if header:=request.headers.get('range'):
            match=re.fullmatch(r'bytes=(\d*)-(\d*)',header)
            if not match or not any(match.groups()):raise HTTPException(416,'Invalid range')
            left,right=match.groups()
            if left:start=int(left);end=min(end,int(right)) if right else end
            elif right:start=max(0,row['size_bytes']-int(right))
            if start>end:raise HTTPException(416,'Invalid range')
            status=206
        headers={'Accept-Ranges':'bytes','Content-Length':str(end-start+1)}
        if download:headers['Content-Disposition']=f'attachment; filename="gbr-trial-{identifier}.flac"'
        if status==206:headers['Content-Range']=f"bytes {start}-{end}/{row['size_bytes']}"
        if request.method=='HEAD':return Response(status_code=status,media_type=row['mime'],headers=headers)
        return StreamingResponse(s.bucket.chunks(row['key'],start,end-start+1),status_code=status,media_type=row['mime'],headers=headers)

    @routes.get('/batches')
    async def list_batches(request:Request):
        profile=generation_user(request);s=studio(request)
        rows=await s.db.all("""SELECT b.id,b.username,g.status,g.created_at,
            (SELECT title FROM generation_runs WHERE batch_id=b.id LIMIT 1) title,
            (SELECT count(*) FROM generation_runs WHERE batch_id=b.id) takes,
            (SELECT count(*) FROM generation_runs WHERE batch_id=b.id AND status='succeeded') completed,
            (SELECT count(*) FROM generation_runs WHERE batch_id=b.id AND status='failed') failed
            FROM gbr_cloud_generation_batches b JOIN generation_batches g ON g.id=b.id
            WHERE NOT EXISTS(SELECT 1 FROM gbr_cloud_bench trial WHERE trial.id=b.id) AND NOT EXISTS(SELECT 1 FROM gbr_cloud_campaign_items ci JOIN gbr_cloud_campaigns cp ON cp.id=ci.campaign_id WHERE ci.batch_id=b.id AND cp.purpose='research') AND (?=1 OR b.username=?) AND (g.status IN ('queued','running') OR b.id IN (SELECT id FROM gbr_cloud_generation_batches ORDER BY created DESC LIMIT 30)) ORDER BY g.status IN ('queued','running') DESC,b.created DESC""",(request.state.staff,profile['username']))
        online=await workers(s)
        from .worker_parameters import load
        return {'batches':rows,'workers':online if request.state.staff else [],'online':sum(row['online'] for row in online),'max_submission':(await load(s))['jobs']['music_generation']['max_submission'],'workflow_sha256':music_workflow()['sha256'] if request.state.staff else None}

    @routes.get('/batches/{identifier}')
    async def details(identifier:str,request:Request):
        profile=generation_user(request);s=studio(request);batch=await batch_state(s,identifier)
        if not request.state.staff and batch['username']!=profile['username']:raise HTTPException(404,'Batch is unavailable')
        jobs=await s.db.all("""SELECT r.id,r.status,q.ordinal,q.error,q.generation_id,q.progress_json,
            d.name worker FROM generation_runs r JOIN gbr_cloud_generation_queue q ON q.run_id=r.id
            LEFT JOIN gbr_cloud_devices d ON d.id=q.worker_id WHERE q.batch_id=? ORDER BY q.ordinal""",(identifier,))
        for row in jobs:row['progress']=json.loads(row.pop('progress_json'))
        return {**batch,'jobs':jobs}

    @routes.post('/batches')
    async def enqueue(request:Request):
        profile=generation_user(request);value=await body(request,8192)
        if not request.state.staff and value.get('worker_id'):
            raise HTTPException(403,'This account uses automatic generation assignment')
        return await submit_batch(studio(request),profile,value)

    @routes.post('/batches/{identifier}/cancel')
    async def cancel_batch(identifier:str,request:Request):
        profile=generation_user(request);s=studio(request);batch=await batch_state(s,identifier)
        if not request.state.staff and batch['username']!=profile['username']:raise HTTPException(404,'Batch is unavailable')
        return await cancel_runs(s,identifier,batch=True)

    @routes.post('/takes/{identifier}/cancel')
    async def cancel_take(identifier:str,request:Request):
        profile=generation_user(request);s=studio(request)
        row=await s.one('SELECT b.username FROM gbr_cloud_generation_queue q JOIN gbr_cloud_generation_batches b ON b.id=q.batch_id WHERE q.run_id=?',(identifier,))
        if not row or not request.state.staff and row['username']!=profile['username']:raise HTTPException(404,'Take is unavailable')
        return await cancel_runs(s,identifier)

    @routes.post('/device-batches')
    async def enqueue_desktop(request:Request):
        paired(request);value=await body(request,512*1024);s=studio(request)
        # An immutable desktop snapshot goes into a versioned input; Cloud edits retain their own revision.
        incoming=value.get('source')
        if not isinstance(incoming,dict):raise ValueError('Select a Writing source on this machine')
        current=await save_input(s,incoming,'worker:'+request.state.device,seed=True)
        from .hosted_inputs import recipe
        snapshot=recipe(incoming,current['song_key'],current['variant_key'])
        profile={'username':'simon','role':'owner','revision':0}
        return await submit_batch(s,profile,{**value,'input':current['id'],'revision':current['revision']},snapshot=snapshot)

    @routes.post('/inventory')
    async def report_inventory(request:Request):
        s=studio(request);device=paired(request);value=await body(request,64*1024)
        if not isinstance(value,dict) or value.get('status') not in ('ready','unavailable','incompatible','busy','unchecked'):
            raise ValueError('Invalid ComfyUI inventory status')
        if type(value.get('reachable')) is not bool:raise ValueError('Invalid ComfyUI connectivity')
        await s.db.batch([('INSERT INTO gbr_cloud_worker_inventory VALUES(?,?,?) ON CONFLICT(device_id) DO UPDATE SET reported_at=excluded.reported_at,inventory_json=excluded.inventory_json',(device,time.time(),canonical(value)))])
        return {'accepted':True}

    @routes.post('/claim')
    async def take_job(request:Request):
        return await claim(studio(request),paired(request),await body(request,2048))

    @routes.post('/jobs/{identifier}/{action}')
    async def worker_update(identifier:str,action:str,request:Request):
        s=studio(request);device=paired(request);value=await body(request)
        token=request.headers.get('x-gbr-lease','')
        if action=='complete':return await complete(s,identifier,device,token,value)
        row,args=await leased(s,identifier,device,token)
        if action=='progress':
            data=value.get('progress') or {}
            if not isinstance(data,dict) or len(canonical(data).encode())>4000:raise ValueError('Invalid generation progress')
            updated=await s.one('UPDATE gbr_cloud_generation_queue SET lease_until=?,progress_json=? WHERE run_id=? AND '+ACTIVE+' RETURNING run_id',
                                (time.time()+LEASE_SECONDS,canonical(data),identifier,*args))
            if not updated:raise Conflict('The generation attempt moved to another worker')
            await s.db.batch([('UPDATE gbr_cloud_generation_workers SET last_seen=? WHERE device_id=?',(time.time(),device))])
            return {'renewed':True}
        if action=='fail':
            message=str(value.get('error') or 'Generation failed')[:850]
            count=await s.one('SELECT count(*) n FROM generation_attempts WHERE run_id=?',(identifier,))
            status='queued' if value.get('retryable') is True and count['n']<MAX_ATTEMPTS else 'failed'
            try:
                await s.db.batch([
                    ('INSERT INTO gbr_cloud_guards SELECT CASE WHEN '+ACTIVE+' THEN 1 ELSE 0 END',args),
                    ("UPDATE generation_attempts SET status='failed',error=?,completed_at=? WHERE id=?",(message,now(),row['attempt_id'])),
                    ('UPDATE generation_runs SET status=?,completed_at=? WHERE id=?',(status,now() if status=='failed' else None,identifier)),
                    ('UPDATE gbr_cloud_generation_queue SET worker_id=NULL,attempt_id=NULL,lease=NULL,lease_until=NULL,error=? WHERE run_id=?',(message,identifier)),
                    refresh_batch(row['batch_id']),('DELETE FROM gbr_cloud_guards',()),
                ])
            except Exception as error:
                if 'CHECK constraint' in str(error):raise Conflict('The generation attempt moved to another worker') from error
                raise
            return {'status':status}
        raise KeyError('Unknown generation worker action')

    return routes

