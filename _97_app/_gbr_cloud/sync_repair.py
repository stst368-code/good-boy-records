"""Owner-only tools for reconciling the cloud recording inventory."""
import json
import re
import time

from fastapi import APIRouter
from starlette.requests import Request

from .codec import canonical, sha
from .core import Conflict, now
from .recording_sources import SOURCE_ONLINE, stage_source


def edit_scalars(raw, fields):
    """Update supported top-level YAML scalars and preserve all other lines."""
    eol = '\r\n' if '\r\n' in raw else '\n'
    bom = '\ufeff' if raw.startswith('\ufeff') else ''
    raw = raw.removeprefix('\ufeff')
    for key, value in fields.items():
        pattern = re.compile(r'(?m)^' + key + r':[ \t]*([^\r\n]*)')
        matches = list(pattern.finditer(raw))
        line = key + ': ' + json.dumps(value, ensure_ascii=False)
        if len(matches) > 1:
            raise ValueError('Duplicate YAML field: ' + key)
        if matches:
            match = matches[0]
            old = match[1].lstrip()
            following = raw[match.end():].lstrip('\r\n').splitlines()
            if old.startswith(('|', '>', '&', '*', '[', '{', '!')) or (
                following and following[0].startswith((' ', '\t'))
            ):
                raise ValueError('Use the desktop YAML editor for a multiline or structured ' + key)
            raw = raw[:match.start()] + line + raw[match.end():]
        else:
            raw = line + eol + raw
    return bom + raw


def router(studio, body):
    routes = APIRouter(prefix='/api/cloud/admin/sync-repair')

    async def entry(s, gid):
        row = await s.one("""SELECT t.generation_id,t.song_key,t.shared,g.audio_id,a.pcm_sha256,g.original_filename,
            c.source_json,c.manifest_key,coalesce(p.status,'not_selected') AS publication_status
            FROM gbr_cloud_review_takes t JOIN gbr_cloud_projects c USING(generation_id)
            JOIN generations g ON g.id=t.generation_id JOIN audio a ON a.id=g.audio_id
            LEFT JOIN publishing_selection p USING(generation_id) WHERE t.generation_id=?""", (gid,))
        if not row:
            raise KeyError('Recording is absent from Cloud Review')
        return row

    async def aliases(s, gid):
        return await s.db.all("""SELECT t.song_key,
            min(coalesce(json_extract(c.source_json,'$.recording.title'),s.title)) AS title,
            count(*) AS generation_rows FROM generations current
            JOIN generations g ON g.audio_id=current.audio_id
            JOIN songs s ON s.id=g.song_id JOIN gbr_cloud_review_takes t ON t.generation_id=g.id
            JOIN gbr_cloud_projects c ON c.generation_id=g.id
            WHERE current.id=? GROUP BY t.song_key ORDER BY title COLLATE NOCASE,t.song_key""", (gid,))

    @routes.get('')
    async def issues(request: Request, before: int | None = None):
        s = studio(request)
        rows = await s.db.all("""WITH conflicting AS (
            SELECT g.audio_id FROM generations g JOIN gbr_cloud_review_takes t ON g.id=t.generation_id
            WHERE NOT EXISTS(SELECT 1 FROM gbr_cloud_review_conflict_dismissals dismissed WHERE dismissed.audio_id=g.audio_id)
            GROUP BY g.audio_id HAVING count(DISTINCT t.song_key)>1
        ), worker_issues AS (
            SELECT json_extract(i.value,'$.generation_id') AS generation_id,
                   group_concat(d.name||' · '||r.phase||': '||json_extract(i.value,'$.error'),char(10)) AS message
            FROM gbr_cloud_source_sync_issues r JOIN gbr_cloud_devices d ON d.id=r.device_id,
                 json_each(r.issues_json) i WHERE d.revoked=0 GROUP BY 1
        ), inventory AS (
            SELECT t.rowid AS cursor,t.generation_id,t.song_key,t.shared,g.original_filename,
              coalesce(json_extract(c.source_json,'$.recording.title'),s.title) AS title,
              coalesce(p.status,'not_selected') AS publication_status,q.state AS upload_state,q.error,
              c.manifest_key<>'' AS manifest_ready,w.message AS worker_error,
              EXISTS(SELECT 1 FROM conflicting k WHERE k.audio_id=g.audio_id) AS conflicting_audio,
              coalesce(json_extract(c.source_json,'$.recording.song_key'),t.song_key)<>t.song_key AS mismatched_link,
              (c.source_asset<>'' AND (ca.id IS NULL OR o.sha256 IS NULL)) AS missing_object_record,
              EXISTS(SELECT 1 FROM gbr_recording_sources r JOIN gbr_source_workers w USING(device_id)
                JOIN gbr_cloud_devices d ON d.id=r.device_id
                WHERE r.generation_id=t.generation_id AND w.last_seen>? AND d.revoked=0) AS live_worker
            FROM gbr_cloud_review_takes t JOIN gbr_cloud_projects c USING(generation_id)
            JOIN generations g ON g.id=t.generation_id JOIN songs s ON s.id=g.song_id
            LEFT JOIN publishing_selection p USING(generation_id)
            LEFT JOIN gbr_source_requests q USING(generation_id)
            LEFT JOIN worker_issues w USING(generation_id)
            LEFT JOIN gbr_cloud_assets ca ON ca.id=c.source_asset LEFT JOIN gbr_cloud_objects o ON o.sha256=ca.sha256
            WHERE (? IS NULL OR t.rowid<?)
        )
        SELECT * FROM inventory WHERE conflicting_audio OR mismatched_link OR missing_object_record OR worker_error IS NOT NULL
          OR upload_state='failed' OR (upload_state IN ('queued','running') AND NOT live_worker)
        ORDER BY cursor DESC LIMIT 51""", (time.time()-SOURCE_ONLINE,before,before))
        unregistered=await s.db.all("""SELECT d.name,r.phase,r.updated_at,
              json_extract(i.value,'$.generation_id') AS generation_id,
              json_extract(i.value,'$.error') AS error
            FROM gbr_cloud_source_sync_issues r JOIN gbr_cloud_devices d ON d.id=r.device_id,
                 json_each(r.issues_json) i
            WHERE d.revoked=0 AND NOT EXISTS(SELECT 1 FROM gbr_cloud_review_takes t
                WHERE t.generation_id=json_extract(i.value,'$.generation_id'))
            ORDER BY r.updated_at DESC LIMIT 50""") if before is None else []
        return {'items':rows[:50], 'before':rows[49]['cursor'] if len(rows)>50 else None,
                'unregistered':unregistered}

    @routes.get('/{gid}')
    async def detail(gid: str, request: Request):
        s = studio(request)
        row = await entry(s,gid)
        value = {}
        problem = ''
        if row['manifest_key']:
            try:
                _, manifest = await s.manifest(gid)
                doc = manifest['yaml']
                value = {k:doc.get(k) for k in ('yaml','sha256','metadata')}
            except (KeyError, ValueError, OSError):
                problem = 'The Preparation manifest could not be read. Keep the existing reference for recovery.'
        writable = not row['shared'] and row['publication_status'] not in {'published','selected'}
        return {'song_key':row['song_key'],'filename':row['original_filename'],'yaml':value,
                'problem':problem,'writable':writable,'aliases':await aliases(s,gid)}

    @routes.post('/{gid}/stage')
    async def stage(gid: str, request: Request):
        return await stage_source(studio(request),gid)

    @routes.post('/{gid}/archive')
    async def archive(gid: str, request: Request):
        from .recording_archive import entry as archived, protected

        s = studio(request)
        row = await entry(s,gid)
        if existing:=await archived(s,gid):
            return {'archived':True,'stored_bytes':existing['size_bytes']}
        if row['shared'] or await protected(s,gid):
            raise Conflict('A shared, bookmarked or publishing recording must stay active')
        cloud = await s.one("""SELECT o.sha256,o.size_bytes,o.mime,c.manifest_key
            FROM gbr_cloud_projects c JOIN gbr_cloud_assets a ON a.id=c.source_asset
            JOIN gbr_cloud_objects o ON o.sha256=a.sha256 AND o.sha256=c.source_sha256
            WHERE c.generation_id=? AND c.manifest_key<>''""",(gid,))
        if not cloud:
            raise ValueError('Stage and verify the private R2 audio before archiving')
        # An already lossless R2 original can be archived by reference. Do
        # not make a second object or remove the playable copy.
        await s.db.batch([("""INSERT OR IGNORE INTO gbr_recording_archives
            SELECT ?,?,?,?,?, 'original',?,? FROM gbr_cloud_projects c
            JOIN gbr_cloud_review_takes t USING(generation_id) JOIN generations g ON g.id=t.generation_id
            WHERE c.generation_id=? AND c.source_sha256=? AND c.manifest_key=? AND t.shared=0
              AND (EXISTS(SELECT 1 FROM reviews r WHERE r.audio_id=g.audio_id)
                OR EXISTS(SELECT 1 FROM gbr_cloud_review_queue q WHERE q.generation_id=g.id AND q.username=? AND q.rejected=1))
              AND coalesce(json_extract(c.source_json,'$.recording.bookmarked'),0)=0
              AND NOT EXISTS(SELECT 1 FROM bookmarks b WHERE b.generation_id=g.id)
              AND NOT EXISTS(SELECT 1 FROM gbr_cloud_review_queue q WHERE q.generation_id=g.id AND q.bookmarked=1)
              AND NOT EXISTS(SELECT 1 FROM gbr_cloud_label_flags f WHERE f.generation_id=g.id AND f.resolved_at IS NULL)
              AND NOT EXISTS(SELECT 1 FROM publishing_selection p WHERE p.generation_id=g.id AND p.status IN ('published','selected'))""",
            (gid,cloud['sha256'],cloud['size_bytes'],cloud['mime'],cloud['sha256'],cloud['manifest_key'],now(),
             gid,cloud['sha256'],cloud['manifest_key'],request.state.profile['username']))])
        result=await archived(s,gid)
        if not result:
            raise Conflict('Review or reject this private take and clear any active flags before archiving')
        return {'archived':True,'stored_bytes':result['size_bytes']}

    @routes.post('/{gid}/assignment')
    async def assignment(gid: str, request: Request):
        s = studio(request)
        row = await entry(s,gid)
        if row['shared'] or row['publication_status'] in {'published','selected'}:
            raise Conflict('Resolve a shared or selected recording through its normal Studio workflow')
        payload = await body(request,4096)
        if payload.get('expected_song_key') != row['song_key']:
            raise Conflict('The song assignment changed. Reload this issue.')
        chosen = next((r for r in await aliases(s,gid) if r['song_key']==payload.get('song_key')),None)
        if not chosen:
            raise ValueError('Choose an existing assignment for this exact audio')
        previous = json.loads(row['source_json']).get('recording',{})
        audit = canonical({'old_song_key':row['song_key'],'new_song_key':chosen['song_key'],
                           'old_title':previous.get('title'),'new_title':chosen['title']})
        # Leave the original generation and recorded review identity intact.
        await s.db.batch([
            ("""INSERT INTO gbr_cloud_guards SELECT CASE WHEN EXISTS(
                SELECT 1 FROM gbr_cloud_review_takes t JOIN gbr_cloud_projects c USING(generation_id)
                WHERE t.generation_id=? AND t.song_key=? AND t.shared=0 AND c.source_json=?
                AND NOT EXISTS(SELECT 1 FROM publishing_selection p WHERE p.generation_id=t.generation_id
                                AND p.status IN ('published','selected'))) THEN 1 ELSE 0 END""",
                (gid,row['song_key'],row['source_json'])),
            ("UPDATE gbr_cloud_review_takes SET song_key=? WHERE generation_id=?", (chosen['song_key'],gid)),
            ("""UPDATE gbr_cloud_projects SET source_json=json_set(source_json,
                 '$.recording.song_key',?, '$.recording.title',?) WHERE generation_id=?""",
                (chosen['song_key'],chosen['title'],gid)),
            ("""INSERT INTO review_history(audio_id,generation_id,action,details_json,created_at)
                VALUES(?,?,'cloud_review_identity_corrected',?,?)""", (row['audio_id'],gid,audit,now())),
            ('DELETE FROM gbr_cloud_guards',()),
        ])
        return {'song_key':chosen['song_key']}

    @routes.post('/{gid}/yaml')
    async def save_yaml(gid: str, request: Request):
        s = studio(request)
        row = await entry(s,gid)
        if row['shared'] or row['publication_status'] in {'published','selected'}:
            raise Conflict('Edit a shared or selected recording through Preparation')
        request_data = await body(request,4096)
        changes = request_data.get('fields') or {}
        allowed = {'title','cluster','style'}
        if not isinstance(changes,dict) or not changes or set(changes)-allowed or any(
            not isinstance(value,str) or len(value)>500 or '\0' in value or '\n' in value or '\r' in value
            for value in changes.values()
        ):
            raise ValueError('Use a short, single-line title, genre cluster or style')
        if 'title' in changes and not changes['title'].strip():
            raise ValueError('Enter a recording title')
        head, manifest = await s.manifest(gid)
        doc = manifest['yaml']
        if request_data.get('expected_sha256') != doc['sha256']:
            raise Conflict('The YAML changed. Reload this issue.')
        changes = {k:v.strip() for k,v in changes.items()}
        metadata = doc['metadata']
        if 'style' in changes and 'style_primary' in metadata:
            changes['style_primary'] = changes['style']
        before = {k:metadata.get(k) for k in changes}
        old = doc.get('yaml') or ''
        raw = edit_scalars(old,changes)
        doc.setdefault('original_yaml',old)
        doc.update(yaml=raw,sha256=sha(raw.encode()),metadata={**metadata,**changes})
        if manifest.get('identity'):
            manifest['identity']['sha256'] = doc['sha256']
        display = sorted(allowed & changes.keys())
        overrides = manifest.setdefault('cloud_overrides',{})
        overrides['yaml'] = True
        overrides['recording_fields'] = sorted(set(overrides.get('recording_fields',[])) | set(display))
        for key in display:
            manifest['recording'][key] = changes[key]
        arguments = [value for key in display for value in ('$.recording.'+key,changes[key])]
        placeholders = ','.join('?' for _ in arguments)
        await s.update_manifest(gid,head,manifest,extra=[
            ("""INSERT INTO gbr_cloud_guards SELECT CASE WHEN EXISTS(
                SELECT 1 FROM gbr_cloud_review_takes WHERE generation_id=? AND shared=0)
                AND NOT EXISTS(SELECT 1 FROM publishing_selection WHERE generation_id=?
                    AND status IN ('published','selected')) THEN 1 ELSE 0 END""",(gid,gid)),
            ('UPDATE gbr_cloud_projects SET source_json=json_set(source_json,'+placeholders+') WHERE generation_id=?',
                (*arguments,gid)),
            ("""INSERT INTO review_history(audio_id,generation_id,action,details_json,created_at)
                VALUES(?,?,'sync_repair_yaml',?,?)""",(row['audio_id'],gid,canonical({'before':before,'after':changes}),now())),
        ])
        return {'sha256':doc['sha256'],'yaml':raw,'metadata':doc['metadata']}

    return routes
