"""Retry a requested Cloud Review copy without moving the local source."""
import time

from .client import CloudError
from .core import now
from .sync import bundle


TABLE = 'local_cloud_review_uploads'


def enqueue(db, identifiers, origin):
    with db.transaction() as connection:
        connection.execute('''CREATE TABLE IF NOT EXISTS local_cloud_review_uploads (
            generation_id TEXT PRIMARY KEY REFERENCES generations(id), origin TEXT NOT NULL,
            state TEXT NOT NULL, queued_at TEXT NOT NULL, retry_at REAL NOT NULL DEFAULT 0, error TEXT)''')
        for gid in identifiers:
            if not connection.execute('SELECT 1 FROM generations WHERE id=?',(gid,)).fetchone():
                raise KeyError('Recording not found')
            connection.execute('''INSERT INTO local_cloud_review_uploads(generation_id,origin,state,queued_at)
                VALUES(?,?,'queued',?) ON CONFLICT(generation_id) DO UPDATE SET
                origin=excluded.origin,state='queued',queued_at=excluded.queued_at,retry_at=0,error=NULL
                WHERE local_cloud_review_uploads.state<>'done' OR local_cloud_review_uploads.origin<>excluded.origin''',
                (gid,origin,now()))


def statuses(db, origin):
    if not db.one("SELECT 1 FROM sqlite_master WHERE name=?",(TABLE,)):return []
    return db.all('''SELECT generation_id,state,error FROM local_cloud_review_uploads
        WHERE origin=? ORDER BY queued_at DESC LIMIT 300''',(origin,))


def upload_pending(prep, client, stop):
    db=prep.db
    if not db.one("SELECT 1 FROM sqlite_master WHERE name=?",(TABLE,)):return []
    errors=[]
    rows=db.all('''SELECT generation_id FROM local_cloud_review_uploads
        WHERE origin=? AND state<>'done' AND retry_at<=? ORDER BY queued_at,generation_id LIMIT 4''',
        (client.url,time.time()))
    for row in rows:
        if stop.is_set():break
        gid=row['generation_id']
        try:
            try:
                receipt=client.request('/api/collaboration/takes/'+gid+'/register',{})
            except CloudError as error:
                if error.status!=404:raise
                payload,paths=bundle(prep,gid,bookmark=True,include_library=False)
                key=payload['yaml']['metadata'].get('song_id')
                if not str(key).isdigit() or int(key)<1:
                    raise ValueError('Set this take’s master song ID in Preparation before uploading')
                payload['recording'].update(song_key=str(key),cloud_review=True)
                for path in paths.values():client.upload(path)
                receipt=client.request('/api/collaboration/ingest',payload)
                if receipt.get('source_sha256')!=payload['source']['sha256']:
                    raise ValueError('Cloud Review did not verify the source audio')
            if receipt.get('generation_id')!=gid:raise ValueError('Cloud Review returned a different recording')
            db.execute("UPDATE local_cloud_review_uploads SET state='done',error=NULL WHERE generation_id=? AND origin=?",
                       (gid,client.url))
        except (OSError,ValueError,KeyError,RuntimeError) as error:
            message=str(error)[:500]
            db.execute('''UPDATE local_cloud_review_uploads SET state='failed',error=?,retry_at=?
                WHERE generation_id=? AND origin=?''',(message,time.time()+60,gid,client.url))
            errors.append(gid[:12]+': '+message)
    return errors
