"""Backed-up history repair and typed-value reconciliation. Never starts workers."""
from contextlib import closing
from datetime import datetime, timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import uuid

from _gbr_payloads import PayloadStore, FORMAT, PREFIX, canonical, restore_audit
from .migration import quoted, check_integrity, connect_readonly

def timestamp():
    return datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex[:8]


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.manifest-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.write('\n'); handle.flush(); os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def table_names(conn):
    return [r[0] for r in conn.execute("SELECT name FROM sqlite_schema WHERE type='table' AND name NOT GLOB 'sqlite_*' ORDER BY name")]


def row_columns(conn, table):
    return [dict(zip(('cid','name','type','notnull','default','pk','hidden'), r))
            for r in conn.execute('PRAGMA table_xinfo(' + quoted(table) + ')')]


def ordered_rows(conn, table):
    definition = conn.execute('SELECT sql FROM sqlite_schema WHERE name=?', (table,)).fetchone()[0]
    if 'WITHOUT ROWID' in definition.upper():
        keys = sorted((c for c in row_columns(conn, table) if c['pk']), key=lambda c: c['pk'])
        order = ','.join(quoted(c['name']) for c in keys)
    else:
        order = 'rowid'
    return conn.execute('SELECT * FROM ' + quoted(table) + ' ORDER BY ' + order)


def hash_value(digest, value):
    if value is None:
        tag, raw = b'n', b''
    elif isinstance(value, bytes):
        tag, raw = b'b', value
    elif isinstance(value, str):
        tag, raw = b's', value.encode('utf-8')
    elif isinstance(value, int):
        tag, raw = b'i', str(value).encode('ascii')
    else:
        tag, raw = b'f', repr(value).encode('ascii')
    digest.update(tag + str(len(raw)).encode('ascii') + b':' + raw)


def fingerprints(conn, store=None, progress=lambda message: None):
    result = {}
    for table in table_names(conn):
        digest, count = hashlib.sha256(), 0
        definition = conn.execute('SELECT sql FROM sqlite_schema WHERE name=?', (table,)).fetchone()[0]
        has_rowid = 'WITHOUT ROWID' not in definition.upper()
        cursor = conn.execute('SELECT rowid,* FROM ' + quoted(table) + ' ORDER BY rowid') if has_rowid else ordered_rows(conn, table)
        columns = [r[0] for r in cursor.description][1:] if has_rowid else [r[0] for r in cursor.description]
        for row in cursor:
            if has_rowid:
                hash_value(digest, row[0])
            for column, value in zip(columns, row[1:] if has_rowid else row):
                if table == 'review_history' and column == 'details_json' and store:
                    value = restore_audit(value, store)
                hash_value(digest, value)
            digest.update(b';'); count += 1
        result[table] = {'rows': count, 'sha256': digest.hexdigest()}
        progress('Verified ' + table + ': ' + str(count) + ' rows')
    return result


def payload_inventory(store):
    if not store.root.exists():
        return []
    result = []
    for path in sorted(store.root.glob('[0-9a-f][0-9a-f]/*.gz')):
        sha = path.stem
        if len(sha) != 64 or path.parent.name != sha[:2]:
            raise ValueError('Unexpected file in private payload store: ' + str(path))
        digest, size = hashlib.sha256(), 0
        with gzip.open(path, 'rb') as handle:
            while block := handle.read(1024 * 1024):
                digest.update(block); size += len(block)
        if digest.hexdigest() != sha:
            raise ValueError('Private payload checksum mismatch: ' + str(path))
        result.append({'format': FORMAT, 'type': 'bytes', 'sha256': sha, 'size_bytes': size,
                       'key': PREFIX + sha[:2] + '/' + sha + '.gz'})
    return result


def copy_payloads(source, target):
    entries = payload_inventory(source)
    for ref in entries:
        target.copy_from(source, ref)
    return entries


def sqlite_snapshot(database, destination):
    destination = Path(destination)
    if destination.exists():
        raise FileExistsError(destination)
    temporary = destination.with_name(destination.name + '.partial')
    remove_working_database(temporary)
    try:
        with closing(connect_readonly(database)) as src, closing(sqlite3.connect(temporary)) as dst:
            src.backup(dst)
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def remove_working_database(path):
    """Only for this tool's owned staging files, never its operational source."""
    path = Path(path)
    for suffix in ('', '-wal', '-shm', '-journal'):
        Path(str(path) + suffix).unlink(missing_ok=True)


def inspect_database(database):
    """Compact size report, excluding all actual lyric, caption and token values."""
    with closing(connect_readonly(database)) as conn:
        conn.execute('BEGIN')
        names = table_names(conn)
        report = {'database': str(Path(database).resolve()), 'tables': len(names),
                  'database_bytes': conn.execute('PRAGMA page_count').fetchone()[0] * conn.execute('PRAGMA page_size').fetchone()[0],
                  'foreign_key_violations': sum(1 for _ in conn.execute('PRAGMA foreign_key_check')),
                  'history': []}
        if {'audio', 'generations', 'reviews', 'media_files'} <= set(names):
            report['review_inventory'] = {
                'audio_total': conn.execute('SELECT COUNT(*) FROM audio').fetchone()[0],
                'generations_total': conn.execute('SELECT COUNT(*) FROM generations').fetchone()[0],
                'reviews_total': conn.execute('SELECT COUNT(*) FROM reviews').fetchone()[0],
                'unreviewed_audio': conn.execute('''SELECT COUNT(*) FROM audio a
                    WHERE NOT EXISTS(SELECT 1 FROM reviews r WHERE r.audio_id=a.id)''').fetchone()[0],
                'media_marked_missing': conn.execute("SELECT COUNT(*) FROM media_files WHERE storage_state='missing'").fetchone()[0]}
        if 'review_history' in names:
            report['history'] = [{'action': r[0], 'rows': r[1], 'payload_bytes': r[2], 'max_payload_bytes': r[3]}
                for r in conn.execute('''SELECT action,COUNT(*),COALESCE(SUM(length(CAST(details_json AS BLOB))),0),
                    COALESCE(MAX(length(CAST(details_json AS BLOB))),0) FROM review_history GROUP BY action''')]
        return report


def archive_history(conn, store, threshold=64 * 1024, progress=lambda message: None):
    if 'review_history' not in table_names(conn):
        return []
    # Do not fetch all historical JSON strings into memory at once.
    pending = list(conn.execute('''SELECT id,action,length(CAST(details_json AS BLOB)) FROM review_history
        WHERE length(CAST(details_json AS BLOB))>? ORDER BY id''', (threshold,)))
    archived = []
    for index, (row_id, action, size) in enumerate(pending, 1):
        progress('Archiving repair history ' + str(index) + '/' + str(len(pending)) + ' (' + str(size) + ' bytes)')
        # Preserve the original UTF-8 JSON, including whitespace and key order.
        if hasattr(conn, 'blobopen') and conn.execute('PRAGMA encoding').fetchone()[0] == 'UTF-8':
            with conn.blobopen('review_history', 'details_json', row_id, readonly=True) as blob:
                ref = store.put_stream(blob, 'text')
        else:
            ref = store.put(conn.execute('SELECT details_json FROM review_history WHERE id=?', (row_id,)).fetchone()[0])
        identity = conn.execute('''SELECT CASE WHEN json_valid(details_json) THEN
            json_extract(details_json,'$.cleanup_id','$.plan_path') END FROM review_history WHERE id=?''', (row_id,)).fetchone()[0]
        cleanup_id, plan_path = json.loads(identity) if identity else (None, None)
        cleanup_id = cleanup_id if isinstance(cleanup_id, str) and len(cleanup_id.encode()) <= 2048 else None
        plan_path = plan_path if isinstance(plan_path, str) and len(plan_path.encode()) <= 4096 else None
        summary = canonical({'format': 'gbr-archived-audit-v1', 'cleanup_id': cleanup_id,
                             'plan_path': plan_path, 'original': ref, 'original_bytes': size})
        conn.execute('UPDATE review_history SET details_json=? WHERE id=?', (summary, row_id))
        archived.append({'id': row_id, 'action': action, 'original_bytes': size, 'reference': ref})
    return archived


def repair_database(database, progress=lambda message: None):
    """Run with GBR stopped under its normal process lock. Originals are backed up."""
    database = Path(database).resolve(strict=True)
    store = PayloadStore.for_database(database)
    report = {'format': 'gbr-history-repair-v1', 'database': str(database), 'state': 'checking',
              'before_bytes': database.stat().st_size, 'archived': []}
    with closing(sqlite3.connect(database, timeout=5)) as conn:
        conn.execute('PRAGMA foreign_keys=ON')
        conn.execute('BEGIN IMMEDIATE')
        try:
            check_integrity(conn)
            report['before_bytes'] = conn.execute('PRAGMA page_count').fetchone()[0] * conn.execute('PRAGMA page_size').fetchone()[0]
            count = conn.execute('''SELECT COUNT(*) FROM review_history
                WHERE length(CAST(details_json AS BLOB))>?''', (64 * 1024,)).fetchone()[0]
            free_bytes = conn.execute('PRAGMA freelist_count').fetchone()[0] * conn.execute('PRAGMA page_size').fetchone()[0]
            if not count and free_bytes < 1024 * 1024:
                conn.rollback()
                if conn.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()[0]:
                    raise RuntimeError('Database pages are compact but a reader is holding the old WAL. Close DbVisualizer and run repair-database again.')
                return {**report, 'state': 'already_compact', 'after_bytes': database.stat().st_size}
            folder = database.parent / 'backups' / ('history-repair-' + timestamp())
            folder.mkdir(parents=True)
            report['backup'] = str(folder / database.name)
            progress('Saving a consistent database backup')
            sqlite_snapshot(database, folder / database.name)
            copy_payloads(store, PayloadStore(folder / '_payloads'))
            write_json(folder / 'repair.json', report)
            before = fingerprints(conn, store, progress)
            report['archived'] = archive_history(conn, store, progress=progress)
            after = fingerprints(conn, store, progress)
            if before != after:
                raise ValueError('History repair reconciliation failed; database changes were rolled back')
            check_integrity(conn)
            conn.commit()
            report.update(state='compacting', reconciliation=after)
            write_json(folder / 'repair.json', report)
        except BaseException:
            conn.rollback()
            raise
        progress('Reclaiming released database pages')
        try:
            conn.execute('VACUUM')
            if conn.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()[0]:
                raise sqlite3.OperationalError('A reader is holding the old WAL')
        except sqlite3.OperationalError as exc:
            report['state'] = 'vacuum_pending'
            write_json(folder / 'repair.json', report)
            raise RuntimeError('History is safely archived. Close DbVisualizer and other database connections, then run repair-database again to reclaim space. Backup: ' + report['backup']) from exc
        check_integrity(conn)
        report.update(state='complete', after_bytes=database.stat().st_size)
        write_json(folder / 'repair.json', report)
    return report
