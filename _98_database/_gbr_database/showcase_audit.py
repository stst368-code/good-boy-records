"""Read-only audit of legacy showcase import decisions and recording aliases."""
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
    return {'import_status':state.get('status'),'decisions':decisions,'receipts':sources,'history':history}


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
