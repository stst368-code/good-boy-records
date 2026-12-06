"""Private, immutable database payloads. Standard library only; no network calls."""
import base64
from contextlib import closing
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile
import zipfile
import zlib

FORMAT = 'gbr-payload-v1'
PREFIX = 'gbr/v2/payloads/sha256/'


def sync_directory(path):
    if os.name != 'nt':
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def reference(value):
    return (isinstance(value, dict) and value.get('format') == FORMAT
            and value.get('type') in {'text', 'bytes'}
            and isinstance(value.get('size_bytes'), int) and value['size_bytes'] >= 0
            and isinstance(value.get('sha256'), str)
            and re.fullmatch('[0-9a-f]{64}', value['sha256']) is not None
            and value.get('key') == PREFIX + value['sha256'][:2] + '/' + value['sha256'] + '.gz')


class PayloadStore:
    def __init__(self, root):
        self.root = Path(root).resolve()

    @classmethod
    def for_database(cls, path):
        return cls(Path(path).resolve().parent / '_payloads')

    def path(self, ref):
        if not reference(ref):
            raise ValueError('Invalid database payload reference')
        path = self.root / ref['sha256'][:2] / (ref['sha256'] + '.gz')
        if not path.resolve().is_relative_to(self.root) or path.is_symlink():
            raise ValueError('Database payload path escapes its private store')
        return path

    def put(self, value):
        kind = 'bytes' if isinstance(value, bytes) else 'text'
        raw = value if kind == 'bytes' else value.encode('utf-8')
        return self.put_stream(io.BytesIO(raw), kind)

    def put_stream(self, source, kind='text'):
        if kind not in {'text', 'bytes'}:
            raise ValueError('Unsupported payload type')
        self.root.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix='.payload-', dir=self.root)
        digest, size = hashlib.sha256(), 0
        try:
            with os.fdopen(fd, 'wb') as handle:
                with gzip.GzipFile(filename='', fileobj=handle, mode='wb', mtime=0) as archive:
                    while block := source.read(1024 * 1024):
                        digest.update(block); size += len(block); archive.write(block)
                handle.flush(); os.fsync(handle.fileno())
            sha = digest.hexdigest()
            ref = {'format': FORMAT, 'type': kind, 'sha256': sha, 'size_bytes': size,
                   'key': PREFIX + sha[:2] + '/' + sha + '.gz'}
            destination = self.path(ref)
            destination.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(temporary, destination)
            except FileExistsError:
                pass
            self.verify(ref)
            sync_directory(destination.parent)
            sync_directory(self.root)
            sync_directory(self.root.parent)
            return ref
        finally:
            Path(temporary).unlink(missing_ok=True)

    def verify(self, ref):
        digest, size = hashlib.sha256(), 0
        try:
            with gzip.open(self.path(ref), 'rb') as handle:
                while block := handle.read(1024 * 1024):
                    digest.update(block); size += len(block)
                    if size > ref['size_bytes']:
                        raise ValueError('Database payload exceeds its declared size: ' + ref['sha256'])
        except (OSError, EOFError, zlib.error) as exc:
            raise ValueError('Database payload is missing or damaged: ' + ref['sha256']) from exc
        if size != ref['size_bytes'] or digest.hexdigest() != ref['sha256']:
            raise ValueError('Database payload checksum mismatch: ' + ref['sha256'])
        return self.path(ref)

    def read(self, ref):
        try:
            with gzip.open(self.path(ref), 'rb') as handle:
                raw = handle.read(ref['size_bytes'] + 1)
        except (OSError, EOFError, zlib.error) as exc:
            raise ValueError('Database payload is missing or damaged: ' + ref['sha256']) from exc
        if len(raw) != ref['size_bytes'] or hashlib.sha256(raw).hexdigest() != ref['sha256']:
            raise ValueError('Database payload checksum mismatch: ' + ref['sha256'])
        return raw if ref['type'] == 'bytes' else raw.decode('utf-8')

    def copy_from(self, other, ref):
        source = other.verify(ref)
        if self.root == other.root:
            return self.verify(ref)
        destination = self.path(ref)
        destination.parent.mkdir(parents=True, exist_ok=True)
        if not destination.exists():
            fd, temporary = tempfile.mkstemp(prefix='.payload-', dir=destination.parent)
            try:
                with os.fdopen(fd, 'wb') as target, source.open('rb') as handle:
                    shutil.copyfileobj(handle, target, 1024 * 1024)
                    target.flush(); os.fsync(target.fileno())
                try:
                    os.link(temporary, destination)
                except FileExistsError:
                    pass
            finally:
                Path(temporary).unlink(missing_ok=True)
        self.verify(ref)
        sync_directory(destination.parent)
        sync_directory(self.root)
        return destination


def references(value):
    if reference(value):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from references(item)
    elif isinstance(value, list):
        for item in value:
            yield from references(item)


def json_references(value):
    if not isinstance(value, str) or FORMAT not in value:
        return []
    try:
        return list(references(json.loads(value)))
    except (ValueError, TypeError):
        return []


def audit_value(value, store):
    if isinstance(value, dict) and set(value) == {'bytes'}:
        value = base64.b64decode(value['bytes'], validate=True)
    if isinstance(value, (str, bytes)):
        size = len(value.encode('utf-8')) if isinstance(value, str) else len(value)
        if size > 1024:
            return store.put(value)
        if isinstance(value, bytes):
            return {'bytes': base64.b64encode(value).decode('ascii')}
    return value


def cleanup_audit(group, cleanup_id, plan_path, store):
    """Keep meaningful changes, not three complete copies of each metadata row."""
    changes = []
    for update in group['updates']:
        changes.append({'table': update['table'], 'id': update['id'],
                        'guard_sha256': hashlib.sha256(canonical(update['guard']).encode()).hexdigest(),
                        'before': {k: audit_value(v, store) for k, v in update['before'].items()},
                        'after': {k: audit_value(v, store) for k, v in update['after'].items()}})
    details = {'format': 'gbr-cleanup-audit-v2', 'cleanup_id': cleanup_id,
               'plan_path': str(plan_path), 'notes': group['notes'], 'changes': changes,
               'files': [{k: v for k, v in item.items() if k not in {'content', 'diff'}}
                         for item in group['files']]}
    return bounded_audit(details, store)


def bounded_audit(details, store, limit=16 * 1024):
    encoded = canonical(details)
    if len(encoded.encode('utf-8')) <= limit:
        return encoded
    original = store.put(encoded)
    files = details.get('files', [])
    cleanup_id, plan_path = details.get('cleanup_id'), details.get('plan_path')
    cleanup_id = cleanup_id if isinstance(cleanup_id, str) and len(cleanup_id.encode()) <= 2048 else None
    plan_path = plan_path if isinstance(plan_path, str) and len(plan_path.encode()) <= 4096 else None
    summary = {'format': 'gbr-archived-audit-v1', 'original': original,
               'cleanup_id': cleanup_id, 'plan_path': plan_path,
               'change_count': len(details.get('changes', [])), 'file_count': len(files) if isinstance(files, list) else files}
    return canonical(summary)


def restore_audit(value, store):
    if not isinstance(value, str) or 'gbr-archived-audit-v1' not in value:
        return value
    try:
        details = json.loads(value)
    except ValueError:
        return value
    if isinstance(details, dict) and details.get('format') == 'gbr-archived-audit-v1' and reference(details.get('original')):
        return store.read(details['original'])
    return value


def bundle_snapshot(snapshot, store):
    """Make downloaded backups self-contained after payloads leave SQLite."""
    snapshot = Path(snapshot)
    # An empty/missing archive must not turn a damaged reference into an
    # apparently successful plain-SQLite backup. Follow nested audit references.
    pending, visited = [], set()
    with closing(sqlite3.connect(snapshot.resolve().as_uri() + '?mode=ro', uri=True)) as conn:
        if conn.execute("SELECT 1 FROM sqlite_schema WHERE name='review_history'").fetchone():
            for value, in conn.execute("SELECT details_json FROM review_history WHERE instr(details_json,?)>0", (FORMAT,)):
                pending.extend(json_references(value))
    while pending:
        ref = pending.pop()
        identity = (ref['sha256'], ref['type'])
        if identity in visited:
            continue
        visited.add(identity)
        value = store.read(ref)
        if isinstance(value, str):
            pending.extend(json_references(value))
    paths = sorted(store.root.glob('[0-9a-f][0-9a-f]/*.gz')) if store.root.exists() else []
    if not paths:
        return snapshot
    target = snapshot.with_suffix('.zip')
    if target.exists():
        raise FileExistsError(target)
    fd, temporary = tempfile.mkstemp(prefix='.backup-', dir=snapshot.parent)
    os.close(fd)
    try:
        with zipfile.ZipFile(temporary, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            archive.write(snapshot, 'gbr.sqlite3')
            for path in paths:
                digest, size = hashlib.sha256(), 0
                with gzip.open(path, 'rb') as handle:
                    while block := handle.read(1024 * 1024):
                        digest.update(block); size += len(block)
                sha = digest.hexdigest()
                ref = {'format': FORMAT, 'type': 'bytes', 'sha256': sha, 'size_bytes': size,
                       'key': PREFIX + sha[:2] + '/' + sha + '.gz'}
                if store.path(ref) != path:
                    raise ValueError('Backup payload checksum does not match its file name')
                archive.write(path, '_payloads/' + path.relative_to(store.root).as_posix(), compress_type=zipfile.ZIP_STORED)
            archive.writestr('RESTORE.txt', 'Extract gbr.sqlite3 and the complete _payloads folder together.\n'
                             'Stop GBR before restoring. Keep those files beside each other.\n'
                             'Audio and artwork require their separate project/media backup.\n')
        os.replace(temporary, target)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return target
