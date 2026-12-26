"""One-time, staged, checksum-verified Writing catalogue migration.

No media, raw YAML, generation request payloads or recording IDs are rewritten.
Stage immutable R2 payloads first, then switch the D1 catalogue transactionally.
"""
import json
import logging
import re
from .codec import canonical, sha, get_json, put_json
from .core import Conflict, now

DIGEST=re.compile(r'[a-f0-9]{64}')
def ident(song,variant):
    return sha(canonical([str(song),str(variant)]).encode())
def lyric_digest(text):
    return sha('\n'.join(line.rstrip() for line in text.splitlines() if line.strip()).encode())
def pair(v):
    return str(v['song_id']),str(v['variant_id'])

def validate(entries):
    if not entries:raise ValueError('Empty migration')
    by_id={}
    slots=set();heads={};pairs={};titles={}
    for e in entries:
        s,t=e['source'],e['target']; sid=s['input_id'];dest=ident(*pair(t))
        if sid!=ident(*pair(s)) or sid in by_id:raise ValueError('Invalid or duplicate source identity')
        for x in (s,t):
            if any(not re.fullmatch('[1-9][0-9]{0,15}',v) for v in pair(x)) or type(x['revision']) is not int or x['revision']<1:raise ValueError('Invalid catalogue identity')
        if any(not DIGEST.fullmatch(e[k]) for k in ('source_lyrics_sha256','target_lyrics_sha256')):raise ValueError('Invalid lyrics checksum')
        by_id[sid]=e
        if pairs.setdefault(pair(s),pair(t))!=pair(t):raise ValueError('Split source variant requires revision-level migration')
        if titles.setdefault(pair(t)[0],t['title'])!=t['title']:raise ValueError('Conflicting song titles')
        if not e['merge']:
            if t['input_id']!=sid:raise ValueError('Retained revision must identify its original input')
            slot=(dest,t['revision'])
            if slot in slots:raise ValueError('Duplicate destination revision')
            slots.add(slot)
            if t['is_current']:
                if dest in heads:raise ValueError('Multiple current revisions')
                heads[dest]=e
    for e in entries:
        t=e['target'];dest=ident(*pair(t))
        target=by_id.get(t['input_id'])
        if dest not in heads or not target or target['merge'] or target['target']!=t or target['target_lyrics_sha256']!=e['target_lyrics_sha256']:raise ValueError('Invalid merge destination or missing current revision')
        if e['target_variant_enabled']!=heads[dest]['target']['enabled'] or e['target_variant_name']!=heads[dest]['target']['version_name']:raise ValueError('Conflicting variant metadata')
    return by_id

async def stage(s,plan,e):
    if not DIGEST.fullmatch(plan):raise ValueError('Invalid migration identifier')
    if await s.one('SELECT 1 FROM gbr_lyric_migration_applied'):raise Conflict('Lyric migration already applied')
    old=e['source'];target=e['target'];sid=old['input_id']
    if sid!=ident(*pair(old)):raise ValueError('Invalid source ID')
    row=await s.one('SELECT * FROM gbr_cloud_writing_inputs WHERE id=?',(sid,))
    revision=await s.one('SELECT * FROM gbr_cloud_writing_revisions WHERE input_id=? AND revision=?',(sid,old['revision']))
    if not row or not revision or (row['song_key'],row['variant_key'])!=pair(old):raise Conflict('Missing source revision '+sid)
    title=await s.one('SELECT title FROM catalogue_songs WHERE song_id=?',(row['song_key'],))
    if (title['title'] if title else row['title'])!=old['title']:raise Conflict('Source song title changed: '+sid)
    payload=await get_json(s.bucket,json.loads(revision['payload_key']))
    lyrics=payload['metadata'].get('lyrics')
    if not isinstance(lyrics,str) or sha(lyrics.encode())!=e['source_lyrics_sha256']:raise Conflict('Source lyrics changed: '+sid)
    if (row['revision']==old['revision'])!=old['is_current']:raise Conflict('Current revision changed: '+sid)
    enabled=await s.one("SELECT enabled FROM gbr_cloud_input_availability WHERE kind='lyrics' AND identifier=?",(sid,))
    if bool(enabled['enabled'] if enabled else 1)!=old['enabled']:raise Conflict('Source availability changed: '+sid)
    newref=None
    if not e['merge']:
        # Only the approved whitespace edits are allowed. Preserve original R2 payload.
        candidates=(lyrics,lyrics.rstrip('\r\n'),lyrics.rstrip(),lyrics.replace('\r\n','\n').rstrip('\n'))
        newlyrics=next((v for v in candidates if sha(v.encode())==e['target_lyrics_sha256']),None)
        if newlyrics is None:raise ValueError('Target lyrics cannot be derived without changing text: '+sid)
        meta=payload['metadata']
        meta.update(song_id=pair(target)[0],variant_id=pair(target)[1],title=target['title'],lyrics=newlyrics,version_name=e['target_variant_name'] or '',version_note=target['version_note'] or '')
        # Retain every unrelated metadata field and generation control.
        payload['yaml']=''.join(k+': '+json.dumps(v,ensure_ascii=False)+'\n' for k,v in {**meta,**payload['parameters']}.items())
        newref=canonical(await put_json(s.bucket,payload))
    projection=await s.one('SELECT metadata_json FROM catalogue_variants WHERE song_id=? AND variant_id=?',pair(old))
    snapshot=canonical({'input':row,'revision':revision,'enabled':enabled,'projection':projection})
    await s.db.batch([('''INSERT INTO gbr_lyric_migration_stage VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(plan_id,source_id) DO UPDATE SET spec=excluded.spec,old_ref=excluded.old_ref,
        old_head=excluded.old_head,old_head_ref=excluded.old_head_ref,old_enabled=excluded.old_enabled,
        new_ref=excluded.new_ref,lyric_hash=excluded.lyric_hash,snapshot=excluded.snapshot,
        target_id=excluded.target_id,target_song=excluded.target_song,target_variant=excluded.target_variant,
        target_revision=excluded.target_revision,keep=excluded.keep,head=excluded.head''',
        (plan,sid,canonical(e),revision['payload_key'],row['revision'],row['payload_key'],int(old['enabled']),newref,
         lyric_digest(lyrics),snapshot,ident(*pair(target)),*pair(target),target['revision'],int(not e['merge']),int(not e['merge'] and target['is_current']),old['revision']))])
    extras=await s.db.all('SELECT * FROM gbr_cloud_writing_revisions WHERE input_id=? AND revision<>? ORDER BY revision',(sid,old['revision']))
    statements=[('DELETE FROM gbr_lyric_migration_history WHERE plan_id=? AND source_id=?',(plan,sid))]
    for extra in extras:
        frozen=await get_json(s.bucket,json.loads(extra['payload_key']))
        text=frozen['metadata'].get('lyrics')
        if not isinstance(text,str):raise Conflict('Historical lyrics unavailable: '+sid)
        frozen['metadata'].update(song_id=pair(target)[0],variant_id=pair(target)[1],title=target['title'],version_name=e['target_variant_name'] or '')
        frozen['yaml']=''.join(k+': '+json.dumps(v,ensure_ascii=False)+'\n' for k,v in {**frozen['metadata'],**frozen['parameters']}.items())
        ref=canonical(await put_json(s.bucket,frozen))
        statements.append(('INSERT INTO gbr_lyric_migration_history VALUES(?,?,?,?,?,?,?)',(plan,sid,extra['revision'],extra['payload_key'],ref,lyric_digest(text),canonical(extra))))
    await s.db.batch(statements)
    return {'source_id':sid,'verified':True,'extra_history':len(extras)}

async def check(s,plan):
    rows=await s.db.all('SELECT * FROM gbr_lyric_migration_stage WHERE plan_id=?',(plan,))
    entries=[json.loads(r['spec']) for r in rows]
    validate(entries)
    if sha(canonical(sorted(entries,key=lambda e:e['source']['input_id'])).encode())!=plan:raise Conflict('Staged entries do not match the complete approved plan')
    by_id={r['source_id']:r for r in rows}
    for e in entries:
        if e['merge'] and by_id[e['source']['input_id']]['lyric_hash']!=by_id[e['target']['input_id']]['lyric_hash']:raise Conflict('Merge lyrics differ')
    # Strict whole-catalogue snapshot. Never discard edits or unexported history.
    issues=await s.db.all("""SELECT i.id,i.song_key,i.variant_key,r.revision
       FROM gbr_cloud_writing_inputs i LEFT JOIN gbr_cloud_writing_revisions r ON r.input_id=i.id
       LEFT JOIN gbr_lyric_migration_stage m ON m.plan_id=? AND m.source_id=i.id
       LEFT JOIN gbr_lyric_migration_history h ON h.plan_id=m.plan_id AND h.source_id=i.id AND h.source_revision=r.revision
       WHERE i.song_key<>'__gbr_bench__' AND (m.source_id IS NULL OR r.payload_key IS NOT CASE WHEN r.revision=m.source_revision THEN m.old_ref ELSE h.old_ref END OR i.revision<>m.old_head
       OR i.payload_key<>m.old_head_ref OR coalesce((SELECT enabled FROM gbr_cloud_input_availability WHERE kind='lyrics' AND identifier=i.id),1)<>m.old_enabled)""",(plan,))
    active=await s.one("SELECT count(*) n FROM gbr_cloud_generation_queue q JOIN generation_runs r ON r.id=q.run_id WHERE r.status IN ('queued','running')")
    pairs=await s.one("SELECT count(*) n FROM gbr_cloud_pair_plans WHERE state IN ('active','staging')")
    if active['n'] or pairs['n']:issues.append({'issue':'Finish or cancel active generation jobs and pair plans','jobs':active['n'],'plans':pairs['n']})
    publishing=await s.one("SELECT count(*) n FROM gbr_cloud_dispatch WHERE publishing=1 AND lease_until>unixepoch()")
    if publishing['n']:issues.append({'issue':'Wait for active publishing to finish','publishing':publishing['n']})
    return rows,issues

# These queries use an immutable staging table so swaps do not cascade.
STAGE='gbr_lyric_migration_stage'
def changes(plan):
    m=f"(SELECT * FROM {STAGE} WHERE plan_id=?)"
    q=[]
    def add(sql,*args):q.append((sql,args))
    add(f"""INSERT INTO gbr_cloud_guards SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM gbr_lyric_migration_applied)
       AND NOT EXISTS(SELECT 1 FROM gbr_cloud_generation_queue q JOIN generation_runs r ON r.id=q.run_id WHERE r.status IN ('queued','running'))
       AND NOT EXISTS(SELECT 1 FROM gbr_cloud_pair_plans WHERE state IN ('active','staging'))
       AND NOT EXISTS(SELECT 1 FROM gbr_cloud_dispatch WHERE publishing=1 AND lease_until>unixepoch())
       AND NOT EXISTS(SELECT 1 FROM gbr_cloud_writing_inputs i LEFT JOIN gbr_cloud_writing_revisions r ON r.input_id=i.id
         LEFT JOIN {m} m ON m.source_id=i.id
         LEFT JOIN gbr_lyric_migration_history h ON h.plan_id=m.plan_id AND h.source_id=i.id AND h.source_revision=r.revision
         WHERE i.song_key<>'__gbr_bench__' AND (m.source_id IS NULL OR r.payload_key IS NOT CASE WHEN r.revision=m.source_revision THEN m.old_ref ELSE h.old_ref END OR i.revision<>m.old_head OR i.payload_key<>m.old_head_ref
         OR coalesce((SELECT enabled FROM gbr_cloud_input_availability WHERE kind='lyrics' AND identifier=i.id),1)<>m.old_enabled))
       AND NOT EXISTS(SELECT 1 FROM {m} m LEFT JOIN gbr_cloud_writing_revisions r ON r.input_id=m.source_id AND r.revision=m.source_revision WHERE r.input_id IS NULL OR r.payload_key<>m.old_ref)
       AND NOT EXISTS(SELECT 1 FROM gbr_lyric_migration_history h LEFT JOIN gbr_cloud_writing_revisions r ON r.input_id=h.source_id AND r.revision=h.source_revision WHERE h.plan_id=? AND (r.input_id IS NULL OR r.payload_key<>h.old_ref))
       THEN 1 ELSE 0 END""",plan,plan,plan)
    add('INSERT INTO gbr_lyric_migration_in_progress VALUES(1)')
    add('''INSERT INTO gbr_lyric_migration_history_map
        SELECT h.plan_id,h.source_id,h.source_revision,m.target_id,m.target_song,
        (SELECT max(t.target_revision) FROM gbr_lyric_migration_stage t WHERE t.plan_id=h.plan_id AND t.target_id=m.target_id)
        +row_number() OVER (PARTITION BY m.target_id ORDER BY h.source_id,h.source_revision)
        FROM gbr_lyric_migration_history h JOIN gbr_lyric_migration_stage m USING(plan_id,source_id) WHERE h.plan_id=?''',plan)
    # Save all resolved pre-migration recording identities before changing any source IDs.
    add(f"""INSERT INTO gbr_lyric_migration_recordings
       WITH identities AS MATERIALIZED (SELECT generation_id,song_key,variant_key FROM gbr_catalogue_recordings),
       mapping AS MATERIALIZED (SELECT CAST(json_extract(spec,'$.source.song_id') AS TEXT) old_song,
       CAST(json_extract(spec,'$.source.variant_id') AS TEXT) old_variant,target_song,target_variant FROM {m})
       SELECT v.generation_id,v.song_key,v.variant_key,m.target_song,m.target_variant
       FROM identities v JOIN mapping m ON v.song_key=m.old_song AND v.variant_key=m.old_variant""",plan)
    add(f"""INSERT INTO catalogue_songs SELECT DISTINCT target_song,json_extract(spec,'$.target.title'),'{{}}' FROM {m}
       WHERE keep=1 ON CONFLICT(song_id) DO UPDATE SET title=excluded.title,metadata_json=json_set(json_remove(catalogue_songs.metadata_json,'$.cluster','$.style'),'$.title',excluded.title)""",plan)
    add(f"""INSERT INTO catalogue_variants SELECT target_song,target_variant,target_song||'-'||target_variant||'.yaml',
       json_remove(json_set(coalesce(json_extract(snapshot,'$.projection.metadata_json'),'{{}}'),
       '$.title',json_extract(spec,'$.target.title'),'$.version_name',coalesce(json_extract(spec,'$.target_variant_name'),''),'$.cloud_studio',json('true')),'$.cluster','$.style')
       FROM {m} m WHERE head=1 ON CONFLICT(song_id,variant_id) DO UPDATE SET metadata_json=json_remove(excluded.metadata_json,'$.cluster','$.style')""",plan)
    add(f"""INSERT INTO gbr_cloud_writing_inputs SELECT target_id,target_song,target_variant,json_extract(spec,'$.target.title'),target_revision,new_ref,
       json_extract(snapshot,'$.revision.editor'),json_extract(snapshot,'$.revision.created_at') FROM {m} WHERE head=1
       ON CONFLICT(id) DO UPDATE SET title=excluded.title,revision=excluded.revision,payload_key=excluded.payload_key,editor=excluded.editor,updated_at=excluded.updated_at""",plan)
    add(f"""WITH mapping AS MATERIALIZED (
       SELECT source_id,source_revision,target_song,target_id,target_revision FROM {m}
       UNION ALL SELECT source_id,source_revision,target_song,target_id,target_revision FROM gbr_lyric_migration_history_map WHERE plan_id=?)
       UPDATE gbr_cloud_generation_batches AS b SET (song_key,input_id,input_revision)=
       (SELECT target_song,target_id,target_revision FROM mapping m WHERE m.source_id=b.input_id AND m.source_revision=b.input_revision)
       WHERE EXISTS(SELECT 1 FROM mapping m WHERE m.source_id=b.input_id AND m.source_revision=b.input_revision)""",plan,plan)
    add(f"""UPDATE generation_runs AS r SET (song_id,variant_id,title)=(SELECT target_song,target_variant,json_extract(spec,'$.target.title') FROM {m} m
       WHERE CAST(json_extract(spec,'$.source.song_id') AS TEXT)=r.song_id AND CAST(json_extract(spec,'$.source.variant_id') AS TEXT)=r.variant_id)
       WHERE EXISTS(SELECT 1 FROM {m} m WHERE CAST(json_extract(spec,'$.source.song_id') AS TEXT)=r.song_id AND CAST(json_extract(spec,'$.source.variant_id') AS TEXT)=r.variant_id)""",plan,plan)
    add("""INSERT INTO gbr_catalogue_recording_parents SELECT generation_id,new_song FROM gbr_lyric_migration_recordings WHERE 1
       ON CONFLICT(generation_id) DO UPDATE SET song_key=excluded.song_key""")
    add("""INSERT INTO gbr_catalogue_recording_assignments(generation_id,variant_key) SELECT generation_id,new_variant FROM gbr_lyric_migration_recordings WHERE 1
       ON CONFLICT(generation_id) DO UPDATE SET variant_key=excluded.variant_key""")
    add("""UPDATE gbr_cloud_review_takes SET song_key=(SELECT new_song FROM gbr_lyric_migration_recordings m WHERE m.generation_id=gbr_cloud_review_takes.generation_id)
       WHERE generation_id IN (SELECT generation_id FROM gbr_lyric_migration_recordings)""")
    # Copy access grants to each resulting parent before removing obsolete parents.
    add(f"""INSERT OR IGNORE INTO gbr_cloud_member_tracks SELECT DISTINCT a.username,m.target_song FROM gbr_cloud_member_tracks a JOIN {m} m
       ON a.song_key=CAST(json_extract(m.spec,'$.source.song_id') AS TEXT)""",plan)
    add(f"DELETE FROM gbr_cloud_writing_revisions WHERE input_id IN (SELECT source_id FROM {m})",plan)
    add(f"""INSERT INTO gbr_cloud_writing_revisions SELECT target_id,target_revision,new_ref,json_extract(snapshot,'$.revision.editor'),
       json_extract(snapshot,'$.revision.created_at') FROM {m} WHERE keep=1""",plan)
    add("""INSERT INTO gbr_cloud_writing_revisions SELECT m.target_id,m.target_revision,h.new_ref,json_extract(h.snapshot,'$.editor'),
       json_extract(h.snapshot,'$.created_at') FROM gbr_lyric_migration_history h JOIN gbr_lyric_migration_history_map m USING(plan_id,source_id,source_revision) WHERE h.plan_id=?""",plan)
    add(f"DELETE FROM gbr_cloud_input_availability WHERE kind='lyrics' AND identifier IN (SELECT source_id FROM {m})",plan)
    add(f"""INSERT INTO gbr_cloud_input_availability SELECT 'lyrics',target_id,json_extract(spec,'$.target_variant_enabled') FROM {m} WHERE head=1
       ON CONFLICT(kind,identifier) DO UPDATE SET enabled=excluded.enabled""",plan)
    add(f"DELETE FROM gbr_cloud_writing_inputs WHERE id IN (SELECT source_id FROM {m}) AND id NOT IN (SELECT target_id FROM {m} WHERE head=1)",plan,plan)
    add(f"""DELETE FROM catalogue_variants WHERE (song_id,variant_id) IN (SELECT CAST(json_extract(spec,'$.source.song_id') AS TEXT),CAST(json_extract(spec,'$.source.variant_id') AS TEXT) FROM {m})
       AND (song_id,variant_id) NOT IN (SELECT target_song,target_variant FROM {m} WHERE head=1)""",plan,plan)
    # Retire only fully mapped parents (never remove unrelated catalogue-only songs).
    add(f"""DELETE FROM gbr_cloud_member_tracks WHERE song_key IN (SELECT CAST(json_extract(spec,'$.source.song_id') AS TEXT) FROM {m})
       AND song_key NOT IN (SELECT song_id FROM catalogue_variants)""",plan)
    add(f"""DELETE FROM catalogue_songs WHERE song_id IN (SELECT CAST(json_extract(spec,'$.source.song_id') AS TEXT) FROM {m})
       AND song_id NOT IN (SELECT song_id FROM catalogue_variants) AND song_id NOT IN (SELECT song_key FROM gbr_catalogue_recording_parents)""",plan)
    # Refresh every recording once: even previously unresolved identities may now resolve.
    add('INSERT INTO gbr_research_changes(audio_id) SELECT DISTINCT audio_id FROM generations WHERE 1 ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq')
    add('DELETE FROM gbr_lyric_migration_in_progress')
    add('INSERT INTO gbr_lyric_migration_applied VALUES(?,?)',plan,now())
    add('DELETE FROM gbr_cloud_guards')
    return q

async def retired_projection(s,table,values):
    song=str(values.get('song_id'))
    variant=str(values.get('variant_id'))
    predicate="CAST(json_extract(m.spec,'$.source.song_id') AS TEXT)=?"
    args=[song]
    keep="t.target_song=?"
    if table=='catalogue_variants':
        predicate+=' AND m.source_id=?';args.append(ident(song,variant))
        keep+=' AND t.target_variant=?'
    args.extend([song]+([variant] if table=='catalogue_variants' else []))
    return bool(await s.one(f"""SELECT 1 FROM gbr_lyric_migration_stage m JOIN gbr_lyric_migration_applied a USING(plan_id)
       WHERE {predicate} AND NOT EXISTS(SELECT 1 FROM gbr_lyric_migration_stage t WHERE t.plan_id=m.plan_id AND t.head=1 AND {keep})""",args))

async def resolve_legacy(s,song,variant,lyrics):
    """Only exact old content resolves reused numbers; never redirect a current ID blindly."""
    if not isinstance(lyrics,str):return None
    rows=await s.db.all("""SELECT DISTINCT target_song,target_variant FROM gbr_lyric_migration_stage m
       JOIN gbr_lyric_migration_applied a ON a.plan_id=m.plan_id
       WHERE m.source_id=? AND (m.lyric_hash=? OR EXISTS(SELECT 1 FROM gbr_lyric_migration_history h WHERE h.plan_id=m.plan_id AND h.source_id=m.source_id AND h.lyric_hash=?))""",(ident(song,variant),lyric_digest(lyrics),lyric_digest(lyrics)))
    return (rows[0]['target_song'],rows[0]['target_variant']) if len(rows)==1 else None

async def resolve_missing_variant(s,song,lyrics):
    if not song or not isinstance(lyrics,str) or not lyrics.strip():return None
    digest=lyric_digest(lyrics)
    rows=await s.db.all("""SELECT DISTINCT m.target_song,m.target_variant FROM gbr_lyric_migration_stage m
       JOIN gbr_lyric_migration_applied a USING(plan_id)
       WHERE (CAST(json_extract(m.spec,'$.source.song_id') AS TEXT)=? OR m.target_song=?)
       AND (m.lyric_hash=? OR EXISTS(SELECT 1 FROM gbr_lyric_migration_history h WHERE h.plan_id=m.plan_id AND h.source_id=m.source_id AND h.lyric_hash=?))""",
       (str(song),str(song),digest,digest))
    return (rows[0]['target_song'],rows[0]['target_variant']) if len(rows)==1 else None

def router(studio,body):
    from fastapi import APIRouter,HTTPException,Request
    routes=APIRouter(prefix='/api/cloud/lyric-migration')
    def auth(request):
        if not (request.state.device or request.state.staff):raise HTTPException(403,'Use a paired Studio workstation')
    @routes.post('/stage')
    async def stage_route(request:Request):
        auth(request);v=await body(request,128*1024)
        entries=v.get('entries') or [v['entry']]
        if not isinstance(entries,list) or not 1<=len(entries)<=4:raise ValueError('Stage up to four approved entries per request')
        return {'rows':[await stage(studio(request),v['plan'],e) for e in entries]}
    @routes.post('/preview')
    async def preview_route(request:Request):
        auth(request);v=await body(request,8192);s=studio(request)
        applied=await s.one('SELECT * FROM gbr_lyric_migration_applied')
        if applied:return {'applied':applied}
        rows,issues=await check(s,v['plan'])
        history=await s.one('SELECT count(*) n FROM gbr_lyric_migration_history WHERE plan_id=?',(v['plan'],))
        return {'verified':len(rows),'retained':sum(r['keep'] for r in rows),'additional_historical_revisions':history['n'],'variants':sum(r['head'] for r in rows),'issues':issues}
    @routes.post('/apply')
    async def apply_route(request:Request):
        auth(request);v=await body(request,8192);s=studio(request);plan=v['plan']
        applied=await s.one('SELECT * FROM gbr_lyric_migration_applied')
        if applied and applied['plan_id']!=plan:raise Conflict('Different lyric migration already applied')
        if not applied:
            rows,issues=await check(s,plan)
            if issues:raise Conflict('Catalogue changed or contains unexported revisions; see preview')
            try:
                await s.db.batch(changes(plan))
            except Exception as error:
                logging.getLogger(__name__).exception('Lyric migration D1 transaction failed')
                # A lost response is not proof of rollback; the commit marker is authoritative.
                applied=await s.one('SELECT * FROM gbr_lyric_migration_applied')
                if not applied or applied['plan_id']!=plan:
                    raise HTTPException(500,'Lyric migration database transaction did not commit: '+str(error)[:500]) from error
        from .catalogue_management import refresh_public
        ids={r['generation_id'] for r in await s.db.all('SELECT generation_id FROM gbr_lyric_migration_recordings')}
        try:
            publication=await refresh_public(s,ids=ids)
        except Exception:
            logging.getLogger(__name__).exception('Lyric migration public refresh failed after database commit')
            publication={'published_updated':0,'publication_warning':'Database migration committed; public catalogue sync needs retry using --apply.'}
        return {'applied':True,'recordings':len(ids),**publication}
    return routes
