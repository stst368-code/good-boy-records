"""Read-only audit of legacy showcase import decisions and recording aliases."""
from collections import Counter
import json
from pathlib import Path
import sqlite3


def snapshot(path):
    uri=Path(path).resolve(strict=True).as_uri()+'?mode=ro'
    connection=sqlite3.connect(uri,uri=True)
    connection.row_factory=sqlite3.Row
    connection.execute('PRAGMA query_only=ON')
    connection.execute('BEGIN')
    return connection


def audit(connection):
    note=connection.execute("SELECT value_json FROM platform_settings WHERE key='showcase_import'").fetchone()
    state=json.loads(note[0]) if note else {}
    rows=connection.execute("""SELECT t.id receipt,t.generation_id,t.kind,t.recipe_json,t.created_at,
        g.audio_id,a.pcm_sha256,m.parsed_json,p.status
        FROM processing_tasks t JOIN generations g ON g.id=t.generation_id
        JOIN audio a ON a.id=g.audio_id LEFT JOIN generation_metadata m ON m.generation_id=g.id
        LEFT JOIN publishing_selection p ON p.generation_id=g.id
        WHERE t.kind IN ('library_import','library_import_resolution') AND t.status='done'
        ORDER BY t.rowid""").fetchall()
    aliases={}
    for pcm in {row['pcm_sha256'] for row in rows}:
        aliases[pcm]=[dict(record) for record in connection.execute("""SELECT g.id,g.song_id,g.metadata_key,
            coalesce(p.status,'not_selected') publication_status,
            (SELECT count(*) FROM reviews r WHERE r.audio_id=g.audio_id) review_count
            FROM audio a JOIN generations g ON g.audio_id=a.id LEFT JOIN publishing_selection p ON p.generation_id=g.id
            WHERE a.pcm_sha256=? ORDER BY published_at DESC,g.rowid""",(pcm,))]
    decisions=[{'item':index+1,'decision':item['decision'],'status':item['status'],
                'receipt':item.get('result',{}).get('receipt')}
               for index,item in enumerate(state.get('items',[])) if 'decision' in item]
    sources=[]
    for row in rows:
        recipe=json.loads(row['recipe_json'])
        metadata=json.loads(row['parsed_json'] or '{}')
        sources.append({key:row[key] for key in ('receipt','generation_id','kind','created_at','audio_id','pcm_sha256','status')}
                       |{'title':metadata.get('title'),'song_id':metadata.get('song_id'),
                         'variant_id':metadata.get('variant_id'),'public_id':recipe.get('public_id'),
                         'aliases':aliases[row['pcm_sha256']]})
    history=[dict(row) for row in connection.execute("""SELECT generation_id,action,details_json,created_at
        FROM review_history WHERE action IN ('showcase_imported','showcase_identity_resolved') ORDER BY id""")]
    return {'import_status':state.get('status'),'decisions':decisions,'receipts':sources,'history':history,
            'import_progress':import_progress(state),
            'release_identities':release_identities(connection,aliases),
            'review_queue':review_queue(connection)}


def import_progress(state):
    items=state.get('items',[])
    unresolved=[]
    for index,item in enumerate(items,1):
        identity_pending=any(note.startswith('Master song identity unavailable')
                             for note in item.get('result',{}).get('notes',[]))
        issue={key:item[key] for key in ('error','sync_error') if item.get(key)}
        if item.get('status')!='done' or identity_pending or issue or item.get('cleanup_pending'):
            unresolved.append({'item':index,'title':item.get('title'),'status':item.get('status'),
                               'conflict':bool(item.get('conflict')),'identity_pending':identity_pending,
                               'cleanup_pending':len(item.get('cleanup_pending') or []),**issue})
    return {'total':len(items),'item_statuses':dict(Counter(item.get('status','unknown') for item in items)),
            'error':state.get('error'),'message':state.get('message'),'outstanding':unresolved}


def release_identities(connection,aliases):
    ids=[record['id'] for records in aliases.values() for record in records
         if record['publication_status']=='published']
    if not ids:return []
    rows=connection.execute("""SELECT g.id generation_id,
        (SELECT json_extract(recipe_json,'$.metadata') FROM processing_tasks t
         WHERE t.generation_id=g.id AND t.kind='preparation_yaml' AND t.status='done'
         ORDER BY rowid DESC LIMIT 1) saved_yaml,
        (SELECT json_extract(recipe_json,'$.display_name') FROM processing_tasks t
         WHERE t.generation_id=g.id AND t.kind='recording_metadata' AND t.status='done'
         ORDER BY rowid DESC LIMIT 1) display_name,
        (SELECT json_extract(prepared.recipe_json,'$.track') FROM processing_tasks p
         JOIN processing_tasks prepared ON prepared.id=json_extract(p.recipe_json,'$.prepared_id')
         WHERE p.generation_id=g.id AND p.kind='release_publish' AND p.status='done'
           AND prepared.kind='release_prepare' AND prepared.status='done'
         ORDER BY p.rowid DESC LIMIT 1) release
        FROM generations g WHERE g.id IN (SELECT value FROM json_each(?)) ORDER BY g.id""",
        (json.dumps(ids),)).fetchall()
    return [{'generation_id':row['generation_id'],'display_name':row['display_name'],
             'saved_yaml':identity_fields(row['saved_yaml'],('title','song_id','variant_id')),
             'release':identity_fields(row['release'],('id','displayTitle','group_title','song_id','variant_id','visibility'))}
            for row in rows]


def identity_fields(raw,fields):
    if not raw:return None
    data=json.loads(raw)
    return {field:data.get(field) for field in fields}


def review_queue(connection):
    # Keep the published-audio and saved-review checks at the audio level, as in Review.
    # This export describes database candidates before playback availability and session filters.
    rows=connection.execute("""SELECT a.id audio_id,a.pcm_sha256,a.duration,g.id generation_id,
        g.original_filename,g.created_at,g.generation_timestamp,
        coalesce(json_extract(m.parsed_json,'$.song_id'),json_extract(m.parsed_json,'$.canonical_song_id')) catalogue_song_id,
        coalesce(nullif(trim(json_extract(m.parsed_json,'$.title')),''),
                 nullif(trim(json_extract(m.parsed_json,'$.song')),''),
                 nullif(trim(json_extract(m.parsed_json,'$.song_title')),''),s.title) title
        FROM generations g JOIN audio a ON a.id=g.audio_id JOIN songs s ON s.id=g.song_id
        LEFT JOIN generation_metadata m ON m.generation_id=g.id
        WHERE NOT EXISTS(SELECT 1 FROM reviews r WHERE r.audio_id=g.audio_id)
        AND NOT EXISTS(SELECT 1 FROM generations published JOIN publishing_selection p ON p.generation_id=published.id
                       WHERE published.audio_id=g.audio_id AND p.status='published')
        ORDER BY g.rowid""")
    candidates={}
    for row in rows:
        entry=candidates.setdefault(row['audio_id'],{k:row[k] for k in ('audio_id','pcm_sha256','duration')}|{'generations':[]})
        entry['generations'].append({k:row[k] for k in ('generation_id','original_filename','created_at',
                                                       'generation_timestamp','catalogue_song_id','title')})
    sessions=[dict(row) for row in connection.execute("""SELECT id,current_generation_id,previous_generation_id,
        filters_json,updated_at FROM sessions WHERE current_generation_id IS NOT NULL OR previous_generation_id IS NOT NULL
        ORDER BY updated_at DESC LIMIT 25""")]
    return {'audio_count':len(candidates),'candidates':list(candidates.values()),'sessions':sessions}


def compare_recording(snapshot_connection,pcm):
    """Look up lifecycle by exact decoded audio identity across databases."""
    generations=[dict(row) for row in snapshot_connection.execute("""SELECT g.id,g.song_id,
        json_extract(m.parsed_json,'$.song_id') catalogue_song_id,
        json_extract(m.parsed_json,'$.variant_id') variant_id,
        json_extract(m.parsed_json,'$.title') title, p.status,p.published_at
        FROM audio a JOIN generations g ON g.audio_id=a.id
        LEFT JOIN generation_metadata m ON m.generation_id=g.id
        LEFT JOIN publishing_selection p ON p.generation_id=g.id
        WHERE a.pcm_sha256=? ORDER BY g.id""",(pcm,))]
    reviews=[dict(row) for row in snapshot_connection.execute("""SELECT r.id,r.generation_id,r.reviewer_id,
        r.audio_quality,r.composition,r.consistency,r.realism,r.revision
        FROM reviews r JOIN audio a ON a.id=r.audio_id WHERE a.pcm_sha256=? ORDER BY r.id""",(pcm,))]
    return {'generations':generations,'reviews':reviews}


def add_comparison(report,label,connection):
    comparison={}
    for pcm in dict.fromkeys(row['pcm_sha256'] for row in report['receipts']):
        comparison[pcm]=compare_recording(connection,pcm)
    report[label]=comparison
