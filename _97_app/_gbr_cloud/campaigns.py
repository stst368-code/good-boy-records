"""Durable finite campaigns on the existing fenced pull scheduler."""
import json
import re
import secrets
import time
from fastapi import HTTPException, Request

from .campaign_spec import matrix, take_at, take_count, MAX_COMBINATIONS
from .codec import canonical, get_json, put_json, sha
from .core import Conflict, now
from .hosted_inputs import access_input, generation_user, parameters, read_input, recipe
from .review_ledger import SCORES, save_rating
from _gbr_render_policy import job_priority

# Claims and manual assignments must satisfy this independently of the batch target.
CLAIM_ALLOWED = """NOT EXISTS(SELECT 1 FROM gbr_cloud_campaign_items ci
 JOIN gbr_cloud_campaigns cp ON cp.id=ci.campaign_id
 WHERE ci.batch_id=q.batch_id AND (cp.state<>'active' OR NOT EXISTS(
 SELECT 1 FROM gbr_cloud_campaign_workers cw WHERE cw.campaign_id=cp.id AND cw.device_id=?)))"""
ACTIVE_ALLOWED = """NOT EXISTS(SELECT 1 FROM gbr_cloud_campaign_items ci JOIN gbr_cloud_campaigns cp ON cp.id=ci.campaign_id
 WHERE ci.batch_id=q.batch_id AND cp.state<>'active')"""
VALID_OWNER = """(p.username='simon' OR EXISTS(SELECT 1 FROM gbr_cloud_member_profiles m
 WHERE m.username=p.username AND m.enabled=1 AND m.role='studio' AND m.revision=p.member_revision))"""
WORKER_OK = """EXISTS(SELECT 1 FROM gbr_cloud_devices d LEFT JOIN gbr_cloud_worker_policy pol ON pol.device_id=d.id
 WHERE d.id=? AND d.revoked=0 AND coalesce(pol.enabled,1)=1
 AND (pol.capabilities_json IS NULL OR EXISTS(SELECT 1 FROM json_each(pol.capabilities_json) WHERE value='music_generation'))
 AND NOT(d.last_seen>? AND coalesce(json_extract(d.capabilities_json,'$.busy'),0))
 AND NOT EXISTS(SELECT 1 FROM gbr_cloud_dispatch x WHERE x.worker_id=d.id AND x.lease_until>?)
 AND NOT EXISTS(SELECT 1 FROM gbr_cloud_generation_queue x JOIN generation_runs r ON r.id=x.run_id
 WHERE x.worker_id=d.id AND x.lease_until>? AND r.status='running'))"""
RESERVATION=180


async def checked_workers(s,workers,workflow):
    if not isinstance(workers,list) or not 1<=len(workers)<=100 or any(not isinstance(x,str) for x in workers) or len(set(workers))!=len(workers):
        raise ValueError('Select at least one distinct registered generation worker')
    registered=await s.db.all("""SELECT d.id FROM gbr_cloud_generation_workers w JOIN gbr_cloud_devices d ON d.id=w.device_id
       WHERE d.revoked=0 AND w.workflow_sha256=? AND d.id IN (SELECT value FROM json_each(?))""",(workflow,canonical(workers)))
    if {r['id'] for r in registered}!=set(workers):raise ValueError('Select registered compatible workers, including offline workers')


async def create(s,profile,value):
    from .hosted_writing import stored,document
    from .hosted_generation import music_workflow
    from .worker_parameters import load
    identifier=value.get('id');purpose=value.get('purpose');name=value.get('name','')
    if not isinstance(identifier,str) or not re.fullmatch('[a-f0-9]{32}',identifier) or purpose not in ('studio','research'):
        raise ValueError('Choose a stable campaign ID and purpose')
    if not isinstance(name,str) or not name.strip() or len(name)>160:raise ValueError('Enter a campaign name')
    digest=sha(canonical(value).encode())
    prior=await s.one('SELECT request_sha256,total FROM gbr_cloud_campaigns WHERE id=?',(identifier,))
    if prior:
        if prior['request_sha256']!=digest:raise Conflict('Campaign request ID is already in use')
        return {'id':identifier,'total':prior['total']}
    workers=value.get('workers')
    workflow=music_workflow()
    await checked_workers(s,workers,workflow['sha256'])
    raw_inputs=value.get('inputs');raw_captions=value.get('captions')
    if not isinstance(raw_inputs,list) or not raw_inputs or len(raw_inputs)>500 or not isinstance(raw_captions,list) or not raw_captions or len(raw_captions)>500:
        raise ValueError('Choose 1–500 lyric and caption selections')
    reps=value.get('repetitions',1)
    if 'recipes' in value:
        raw=value['recipes']
        if not isinstance(raw,list) or not 1<=len(raw)<=MAX_COMBINATIONS:raise ValueError('Invalid recipe matrix')
        recipes=[parameters(v) for v in raw]
        recipes=list({canonical(v):v for v in recipes}.values())
    else:recipes=matrix(value.get('baseline',{}),value.get('axes',{}),value.get('pattern','cartesian'),parameters)
    total=take_count(raw_inputs,raw_captions,recipes,reps)
    order=value.get('order','song')
    if order not in ('song','caption','shuffle'):raise ValueError('Choose campaign order')
    disabled={(r['kind'],r['identifier']) for r in await s.db.all('SELECT kind,identifier FROM gbr_cloud_input_availability WHERE enabled=0')}
    inputs=[]
    for choice in raw_inputs:
        if not isinstance(choice,dict) or set(choice)!={'id','revision'}:raise ValueError('Choose exact lyric revisions')
        current,incoming=await read_input(s,choice['id'],choice['revision'])
        await access_input(s,profile,current)
        if ('lyrics',choice['id']) in disabled:raise ValueError('A selected lyric is disabled')
        inputs.append({'current':{k:current[k] for k in ('id','song_key','variant_key','revision')},
                       'incoming':recipe(incoming,current['song_key'],current['variant_key'],allow_draft=True)})
    captions=[]
    state,_=await stored(s)
    for choice in raw_captions:
        if choice is None:
            if purpose=='research':raise ValueError('Research requires an explicit caption revision')
            if any(not row['incoming']['metadata']['caption'].strip() for row in inputs):raise ValueError('Select a caption')
            captions.append(None);continue
        if not isinstance(choice,dict) or set(choice)!={'id','revision'} or not choice['revision']:raise ValueError('Choose exact caption revisions')
        if ('caption',choice['id']) in disabled:raise ValueError('A selected caption is disabled')
        doc=document(state,choice['id'],choice['revision'])
        affinity=doc.get('sample_affinity')
        if not affinity and doc['metadata'].get('source')=='custom':
            from .hosted_writing import folder
            from _gbr_writing.caption_components import sample_affinity
            affinity=sample_affinity(folder(state)[0],doc['metadata']['cluster'],doc['caption'])
        captions.append({'selection':choice,'caption':doc['caption'],'identity':doc['metadata'],'affinity':affinity})
    defaults=(await load(s))['jobs']['music_generation']
    priority=job_priority(value['priority']) if 'priority' in value else defaults['priority']
    plan={'inputs':inputs,'captions':captions,'recipes':recipes,'repetitions':reps,'order':order,'workflow':workflow,'model_catalogue':defaults['models']}
    ref=await put_json(s.bucket,plan)
    try:
        await s.db.batch([('INSERT INTO gbr_cloud_campaigns(id,purpose,name,username,member_revision,created_at,payload_key,request_sha256,workflow_sha256,total,priority) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
            (identifier,purpose,name.strip(),profile['username'],profile['revision'],now(),canonical(ref),digest,workflow['sha256'],total,priority)),
            ('INSERT INTO gbr_cloud_campaign_workers SELECT ?,value FROM json_each(?)',(identifier,canonical(workers)))])
    except Exception:
        prior=await s.one('SELECT request_sha256 FROM gbr_cloud_campaigns WHERE id=?',(identifier,))
        if not prior or prior['request_sha256']!=digest:raise
    return {'id':identifier,'total':total}


async def finish_exhausted(s):
    await s.db.batch([("""UPDATE gbr_cloud_campaigns SET state='done' WHERE state='active' AND next_ordinal=total
       AND NOT EXISTS(SELECT 1 FROM gbr_cloud_campaign_items i LEFT JOIN generation_batches b ON b.id=i.batch_id
           WHERE i.campaign_id=gbr_cloud_campaigns.id AND (i.state='reserved' OR (i.state='submitted' AND b.status IN ('queued','running'))))""",())])


async def feed(s,device,reported):
    from .hosted_generation import submit_batch
    stamp=time.time()
    if not await s.one("SELECT 1 FROM gbr_cloud_campaigns p JOIN gbr_cloud_campaign_workers w ON w.campaign_id=p.id WHERE p.state='active' AND w.device_id=? AND p.workflow_sha256=? LIMIT 1",(device,reported)):return False
    if not await s.one('SELECT 1 WHERE '+WORKER_OK,(device,stamp-30,stamp,stamp)):return False
    # Retry an expired reservation in place; ordinal/batch identities never change.
    token=secrets.token_hex(24)
    item=await s.one(f"""UPDATE gbr_cloud_campaign_items SET reservation=?,worker_id=?,lease_until=?
       WHERE (campaign_id,ordinal)=(SELECT i.campaign_id,i.ordinal FROM gbr_cloud_campaign_items i
         JOIN gbr_cloud_campaigns p ON p.id=i.campaign_id JOIN gbr_cloud_campaign_workers w ON w.campaign_id=p.id
         WHERE w.device_id=? AND p.workflow_sha256=? AND p.state='active' AND {VALID_OWNER} AND i.state='reserved' AND i.lease_until<=?
         AND NOT EXISTS(SELECT 1 FROM gbr_cloud_campaign_items h WHERE h.worker_id=? AND h.state='reserved' AND h.lease_until>?)
         ORDER BY p.priority DESC,p.created_at,i.ordinal LIMIT 1)
       RETURNING *""",(token,device,stamp+RESERVATION,device,reported,stamp,device,stamp))
    if not item:
        # The cursor and reservation are committed together under D1's serialized batch.
        candidate=await s.one(f"""SELECT p.id,p.next_ordinal FROM gbr_cloud_campaigns p JOIN gbr_cloud_campaign_workers w ON w.campaign_id=p.id
          WHERE w.device_id=? AND p.workflow_sha256=? AND p.state='active' AND p.next_ordinal<p.total AND {VALID_OWNER}
          AND NOT EXISTS(SELECT 1 FROM gbr_cloud_campaign_items h WHERE h.worker_id=? AND h.state='reserved' AND h.lease_until>?)
          ORDER BY p.priority DESC,p.created_at,p.id LIMIT 1""",(device,reported,device,stamp))
        if not candidate:
            # Idle polls should not continuously write terminal state.
            if await s.one("SELECT 1 FROM gbr_cloud_campaigns WHERE state='active' AND next_ordinal=total LIMIT 1"):
                await finish_exhausted(s)
            return False
        pid,ordinal=candidate['id'],candidate['next_ordinal']
        batch=sha((pid+'/'+str(ordinal)).encode())[:32]
        try:
            await s.db.batch([("""INSERT INTO gbr_cloud_guards SELECT CASE WHEN EXISTS(SELECT 1 FROM gbr_cloud_campaigns p
                JOIN gbr_cloud_campaign_workers w ON w.campaign_id=p.id
                WHERE p.id=? AND w.device_id=? AND p.state='active' AND p.next_ordinal=? AND p.next_ordinal<p.total
                AND NOT EXISTS(SELECT 1 FROM gbr_cloud_campaign_items h WHERE h.worker_id=? AND h.state='reserved' AND h.lease_until>?)) THEN 1 ELSE 0 END""",
                (pid,device,ordinal,device,stamp)),
                ("INSERT INTO gbr_cloud_campaign_items VALUES(?,?,?,'reserved',?,?,?,NULL)",(pid,ordinal,batch,device,token,stamp+RESERVATION)),
                ("UPDATE gbr_cloud_campaigns SET next_ordinal=next_ordinal+1 WHERE id=?",(pid,)),
                ('DELETE FROM gbr_cloud_guards',())])
        except Exception as exc:
            if 'CHECK constraint' in str(exc):return False
            raise
        item=await s.one('SELECT * FROM gbr_cloud_campaign_items WHERE reservation=?',(token,))
    if not item:return False
    plan=await s.one('SELECT * FROM gbr_cloud_campaigns WHERE id=?',(item['campaign_id'],))
    try:
        frozen=await get_json(s.bucket,json.loads(plan['payload_key']))
        source,caption,controls=take_at(frozen,item['ordinal'],plan['id'],plan['purpose'])
        await submit_batch(s,{'username':plan['username'],'revision':plan['member_revision'],'role':'studio'},
          {'id':item['batch_id'],'input':source['current']['id'],'revision':source['current']['revision'],
           'parameters':controls,'repetitions':1,'priority':plan['priority']},
          campaign={**item,'purpose':plan['purpose'],'source':source,'caption':caption,'workflow':frozen['workflow'],'model_catalogue':frozen['model_catalogue']})
        return True
    except Conflict as exc:
        # Full queue, or concurrent stop. Retry this ordinal, not the next one.
        await s.db.batch([("UPDATE gbr_cloud_campaign_items SET lease_until=0,error=? WHERE reservation=? AND state='reserved'",(str(exc)[:850],token))])
    except (ValueError,KeyError,HTTPException) as exc:
        await s.db.batch([("UPDATE gbr_cloud_campaign_items SET state='failed',error=?,lease_until=NULL WHERE reservation=? AND state='reserved'",(str(exc)[:850],token))]);await finish_exhausted(s)
    return False


async def stop(s,identifier):
    if not await s.one('SELECT 1 FROM gbr_cloud_campaigns WHERE id=?',(identifier,)):raise KeyError('Campaign unavailable')
    membership="SELECT batch_id FROM gbr_cloud_campaign_items WHERE campaign_id=?"
    runs=f"SELECT id FROM generation_runs WHERE batch_id IN ({membership}) AND status IN ('queued','running')"
    await s.db.batch([("UPDATE gbr_cloud_campaigns SET state='cancelled' WHERE id=? AND state='active'",(identifier,)),
      (f"UPDATE generation_attempts SET status='cancelled',completed_at=?,error='Campaign stopped' WHERE status='running' AND run_id IN ({runs})",(now(),identifier)),
      (f"UPDATE gbr_cloud_generation_queue SET lease=NULL,lease_until=NULL,error='Campaign stopped' WHERE run_id IN ({runs})",(identifier,)),
      (f"UPDATE generation_runs SET status='cancelled',completed_at=? WHERE id IN ({runs})",(now(),identifier)),
      (f"UPDATE generation_batches SET status='cancelled' WHERE id IN ({membership}) AND status IN ('queued','running')",(identifier,)),
      ("UPDATE gbr_cloud_campaign_items SET state='cancelled',lease_until=NULL,error='Campaign stopped' WHERE campaign_id=? AND state='reserved'",(identifier,))])
    return {'cancelled':True}


async def summaries(s):
    return await s.db.all("""SELECT p.id,p.name,p.purpose,p.created_at,p.state,p.total,p.next_ordinal,p.workflow_sha256,
      (SELECT json_group_array(device_id) FROM gbr_cloud_campaign_workers w WHERE w.campaign_id=p.id) worker_ids,
      (SELECT count(*) FROM gbr_cloud_campaign_workers w WHERE w.campaign_id=p.id) workers,
      sum(CASE WHEN b.status='succeeded' THEN 1 ELSE 0 END) completed,
      sum(CASE WHEN i.state='failed' OR b.status='failed' THEN 1 ELSE 0 END) failed,
      sum(CASE WHEN i.state='reserved' OR b.status IN ('queued','running') THEN 1 ELSE 0 END) active,
      sum(CASE WHEN i.state='cancelled' OR b.status='cancelled' THEN 1 ELSE 0 END) cancelled,
      p.total-p.next_ordinal pending,
      (SELECT error FROM gbr_cloud_campaign_items x WHERE x.campaign_id=p.id AND x.error IS NOT NULL ORDER BY x.ordinal DESC LIMIT 1) error
      FROM gbr_cloud_campaigns p LEFT JOIN gbr_cloud_campaign_items i ON i.campaign_id=p.id
      LEFT JOIN generation_batches b ON b.id=i.batch_id GROUP BY p.id ORDER BY p.created_at DESC LIMIT 100""")


def install(routes,studio,body):
    @routes.post('/campaigns')
    async def start(request:Request):
        return await create(studio(request),generation_user(request,staff=True),await body(request,2*1024**2))
    @routes.get('/campaigns')
    async def list_campaigns(request:Request):
        generation_user(request,staff=True)
        return {'plans':await summaries(studio(request))}
    @routes.post('/campaigns/{identifier}/cancel')
    async def cancel(identifier:str,request:Request):
        generation_user(request,staff=True)
        return await stop(studio(request),identifier)

    @routes.post('/campaigns/{identifier}/workers')
    async def assign(identifier:str,request:Request):
        generation_user(request,staff=True);s=studio(request)
        row=await s.one("SELECT workflow_sha256 FROM gbr_cloud_campaigns WHERE id=? AND state='active'",(identifier,))
        if not row:raise KeyError('Active campaign unavailable')
        workers=(await body(request,8192)).get('workers')
        await checked_workers(s,workers,row['workflow_sha256'])
        await s.db.batch([
          ("INSERT INTO gbr_cloud_guards SELECT CASE WHEN EXISTS(SELECT 1 FROM gbr_cloud_campaigns WHERE id=? AND state='active') THEN 1 ELSE 0 END",(identifier,)),
          ('DELETE FROM gbr_cloud_campaign_workers WHERE campaign_id=?',(identifier,)),
          ('INSERT INTO gbr_cloud_campaign_workers SELECT ?,value FROM json_each(?)',(identifier,canonical(workers))),
          ("""UPDATE gbr_cloud_generation_queue SET target_override=0,target_worker=NULL
            WHERE batch_id IN (SELECT batch_id FROM gbr_cloud_campaign_items WHERE campaign_id=?)
              AND target_worker IS NOT NULL AND target_worker NOT IN (SELECT value FROM json_each(?))""",(identifier,canonical(workers))),
          ('DELETE FROM gbr_cloud_guards',())])
        return {'workers':workers}
    @routes.get('/campaigns/{identifier}/results')
    async def results(identifier:str,request:Request,after:int=-1,reviewed:str='all'):
        profile=generation_user(request,staff=True);s=studio(request)
        if not await s.one("SELECT 1 FROM gbr_cloud_campaigns WHERE id=? AND purpose='research'",(identifier,)):
            raise KeyError('Research experiment unavailable')
        if reviewed not in ('all','pending','reviewed'):raise ValueError('Invalid research review filter')
        rows=await s.db.all("""SELECT x.generation_id,x.ordinal,g.generation_timestamp,
            r.title,r.song_id song_key,r.variant_id variant_key,r.effective_json,m.dit,m.text_encoder,m.hardware,a.duration,
            q.review_json,q.revision,signal.metrics_json
            FROM gbr_cloud_research_results x JOIN generations g ON g.id=x.generation_id
            JOIN audio a ON a.id=g.audio_id JOIN generation_metadata m ON m.generation_id=g.id
            JOIN gbr_cloud_campaign_items i ON i.campaign_id=x.campaign_id AND i.ordinal=x.ordinal
            JOIN generation_runs r ON r.batch_id=i.batch_id
            LEFT JOIN gbr_cloud_take_reviews q ON q.generation_id=x.generation_id AND q.username=?
            LEFT JOIN gbr_cloud_audio_analysis signal ON signal.audio_id=a.id
            WHERE x.campaign_id=? AND x.ordinal>? AND (?='all' OR (?='pending' AND q.revision IS NULL) OR (?='reviewed' AND q.revision IS NOT NULL))
            ORDER BY x.ordinal LIMIT 31""",(profile['username'],identifier,after,reviewed,reviewed,reviewed))
        for row in rows:
            row['parameters']=json.loads(row.pop('effective_json'))
            row['review']=json.loads(row.pop('review_json') or 'null')
            row['analysis']=json.loads(row.pop('metrics_json') or 'null')
            # Staff-only existing range-aware source/Opus playback endpoint.
            row['audio_url']='/api/preparation/audio/'+row['generation_id']
        return {'results':rows[:30],'next_after':rows[29]['ordinal'] if len(rows)>30 else None}
    @routes.post('/campaigns/research/{gid}/review')
    async def review(gid:str,request:Request):
        profile=generation_user(request,staff=True);s=studio(request)
        if not await s.one('SELECT 1 FROM gbr_cloud_research_results WHERE generation_id=?',(gid,)):
            raise KeyError('Research recording unavailable')
        value=await body(request,24*1024)
        rating={key:value.get(key) for key in SCORES}
        note=value.get('note','');revision=value.get('revision')
        if any(type(v) is not int or not 0<=v<=5 for v in rating.values()):raise ValueError('Choose 0–5 for all four ratings')
        if not isinstance(note,str) or len(note)>20000 or (revision is not None and type(revision) is not int):raise ValueError('Invalid review note or revision')
        return await save_rating(s,gid,profile,{**rating,'note':note.strip()},revision)
