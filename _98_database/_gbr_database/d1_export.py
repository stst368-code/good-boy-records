"""Verified, private D1/R2 migration packages. Does not contact Cloudflare."""
from contextlib import closing
import hashlib
import json
import math
from pathlib import Path
import sqlite3

from _gbr_payloads import PayloadStore, canonical, restore_audit
from .maintenance import (copy_payloads, fingerprints, hash_value, payload_inventory,
                          remove_working_database, row_columns, sqlite_snapshot, table_names, timestamp, write_json)
from .migration import check_integrity, connect_readonly, file_hash, quoted

MAX_STATEMENT_BYTES = 90_000
MAX_DATABASE_BYTES = 10_000_000_000
MAX_IMPORT_BYTES = 4_800_000_000
REFS = '_gbr_payload_refs'


def sql_value(value):
    if value is None:
        return 'NULL'
    if isinstance(value, bytes):
        return "X'" + value.hex() + "'"
    if isinstance(value, str):
        # Readers may normalise the SQL file's line endings. Encode multiline
        # values as UTF-8 hex so that transport cannot change the stored text.
        if any(character in value for character in '\x00\r\n'):
            return "CAST(X'" + value.encode('utf-8').hex() + "' AS TEXT)"
        return "'" + value.replace("'", "''") + "'"
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError('D1 cannot safely import a non-finite SQL number')
    return repr(value)


def payload_size(value):
    if isinstance(value, str):
        return len(value.encode('utf-8'))
    return len(value) if isinstance(value, bytes) else 0


def projected(value, ref, budget=8192):
    if isinstance(value, bytes):
        return b''
    result = {'_gbr_payload': ref}
    try:
        original = json.loads(value)
    except (ValueError, TypeError):
        original = None
    if isinstance(original, dict):
        priorities = ['song_id', 'variant_id', 'title', 'song_title', 'genre', 'cluster', 'style',
                      'language', 'languages', 'model', 'sampler', 'scheduler', 'seed', 'duration']
        for key in dict.fromkeys([*priorities, *original]):
            if key not in original or key == '_gbr_payload':
                continue
            candidate = {**result, key: original[key]}
            if len(canonical(candidate).encode('utf-8')) <= budget:
                result = candidate
    return canonical(result)


def table_order(conn):
    remaining = set(table_names(conn))
    dependencies = {t: {r[2] for r in conn.execute('PRAGMA foreign_key_list(' + quoted(t) + ')') if r[2] != t}
                    for t in remaining}
    result = []
    while remaining:
        ready = sorted(t for t in remaining if not dependencies[t] & remaining)
        if not ready:
            raise ValueError('Cross-table foreign-key cycle needs a custom D1 import: ' + ', '.join(sorted(remaining)))
        result.extend(ready); remaining.difference_update(ready)
    return result


def protected_columns(conn, table):
    result = {c['name'] for c in row_columns(conn, table) if c['pk']}
    result.update(r[3] for r in conn.execute('PRAGMA foreign_key_list(' + quoted(table) + ')'))
    for index in conn.execute('PRAGMA index_list(' + quoted(table) + ')'):
        if index[2]:
            result.update(r[2] for r in conn.execute('PRAGMA index_info(' + quoted(index[1]) + ')') if r[2] is not None)
    # A referenced parent key may be an indexed non-primary-key column.
    for child in table_names(conn):
        result.update(r[4] for r in conn.execute('PRAGMA foreign_key_list(' + quoted(child) + ')')
                      if r[2] == table and r[4] is not None)
    return result


def insert_sql(table, columns, values):
    return 'INSERT INTO ' + quoted(table) + '(' + ','.join(map(quoted, columns)) + ') VALUES(' + ','.join(map(sql_value, values)) + ');'


def transform(conn, store, progress=lambda message: None):
    names = table_names(conn)
    if REFS in names:
        raise ValueError('The source is already a D1 projection; use the operational GBR database')
    for table in names:
        info = row_columns(conn, table)
        if len(info) > 100:
            raise ValueError('D1 table column limit exceeded: ' + table)
        definition = conn.execute('SELECT sql FROM sqlite_schema WHERE name=?', (table,)).fetchone()[0]
        if 'VIRTUAL TABLE' in definition.upper() or 'WITHOUT ROWID' in definition.upper():
            raise ValueError('A custom D1 export is required for virtual/WITHOUT ROWID table: ' + table)
        if any(c['name'].lower() in {'rowid', '_rowid_', 'oid', '__gbr_rowid__'} for c in info):
            raise ValueError('Shadowed SQLite row identity requires a custom export: ' + table)
    conn.execute('''CREATE TABLE "_gbr_payload_refs"(
        table_name TEXT NOT NULL,row_id INTEGER NOT NULL,column_name TEXT NOT NULL,
        reference_json TEXT NOT NULL,PRIMARY KEY(table_name,row_id,column_name))''')
    archived, unsafe_integers = 0, {}
    for table in names:
        columns = [c['name'] for c in row_columns(conn, table) if c['hidden'] == 0]
        protected = protected_columns(conn, table)
        cursor = conn.execute('SELECT rowid,' + ','.join(map(quoted, columns)) + ' FROM ' + quoted(table) + ' ORDER BY rowid')
        # Read one row at a time; avoid retaining historical payloads for the whole DB.
        for record in cursor:
            row_id, original = record[0], list(record[1:])
            values, refs = list(original), {}
            for column, value in zip(columns, original):
                if isinstance(value, int) and abs(value) > 2**53 - 1:
                    key = table + '.' + column
                    unsafe_integers[key] = unsafe_integers.get(key, 0) + 1
            def offload(index, lean=False):
                nonlocal archived
                if columns[index] in protected:
                    raise ValueError('Oversized identity/indexed relationship field cannot be replaced: ' + table + '.' + columns[index])
                ref = refs.get(index) or store.put(original[index])
                if index not in refs:
                    archived += 1
                refs[index] = ref
                values[index] = projected(original[index], ref, 512 if lean else 8192)
            for index, value in enumerate(original):
                if payload_size(value) > 16 * 1024 and columns[index] not in protected:
                    offload(index)
            while len(insert_sql(table, ['rowid', *columns], [row_id, *values]).encode('utf-8')) > MAX_STATEMENT_BYTES:
                choices = [i for i, v in enumerate(original) if isinstance(v, (str, bytes))
                           and columns[i] not in protected and i not in refs]
                if choices:
                    offload(max(choices, key=lambda i: payload_size(original[i])), lean=True)
                    continue
                choices = [i for i in refs if isinstance(values[i], str) and payload_size(values[i]) > 512]
                if not choices:
                    raise ValueError('D1 SQL statement budget exceeded by protected fields: ' + table)
                offload(max(choices, key=lambda i: payload_size(values[i])), lean=True)
            if refs:
                conn.execute('UPDATE ' + quoted(table) + ' SET ' + ','.join(quoted(columns[i]) + '=?' for i in refs) + ' WHERE rowid=?',
                             [*[values[i] for i in refs], row_id])
                conn.executemany('INSERT INTO "_gbr_payload_refs" VALUES(?,?,?,?)',
                                 [(table, row_id, columns[i], canonical(ref)) for i, ref in refs.items()])
        progress('Prepared ' + table)
    return {'offloaded_fields': archived, 'int64_columns_require_text_reads': unsafe_integers}


def reconciled_fingerprints(conn, store):
    result = {}
    for table in table_names(conn):
        if table == REFS:
            continue
        digest, count = hashlib.sha256(), 0
        refs = {(r[0], r[1]): json.loads(r[2]) for r in conn.execute(
            'SELECT row_id,column_name,reference_json FROM "_gbr_payload_refs" WHERE table_name=?', (table,))}
        cursor = conn.execute('SELECT rowid,* FROM ' + quoted(table) + ' ORDER BY rowid')
        columns = [r[0] for r in cursor.description][1:]
        for row in cursor:
            hash_value(digest, row[0])
            for column, value in zip(columns, row[1:]):
                if (row[0], column) in refs:
                    value = store.read(refs[(row[0], column)])
                if table == 'review_history' and column == 'details_json':
                    value = restore_audit(value, store)
                hash_value(digest, value)
            digest.update(b';'); count += 1
        result[table] = {'rows': count, 'sha256': digest.hexdigest()}
    return result


def require_reconciliation(actual, expected, stage):
    mismatches = sorted(table for table in actual.keys() | expected.keys()
                        if actual.get(table) != expected.get(table))
    if mismatches:
        # Report schema names only; lyrics, captions and other values stay local.
        raise ValueError(stage + ' did not preserve the complete dataset; mismatched tables: ' + ', '.join(mismatches))


def export_sql(conn, destination, progress=lambda message: None):
    count, largest = 0, 0
    with Path(destination).open('w', encoding='utf-8', newline='\n') as handle:
        def emit(sql):
            nonlocal count, largest
            encoded_size = len(sql.encode('utf-8'))
            if encoded_size > MAX_STATEMENT_BYTES:
                raise ValueError('D1 SQL statement exceeds its safe import budget')
            handle.write(sql.rstrip(';') + ';\n')
            count += 1; largest = max(largest, encoded_size)
            if handle.tell() > MAX_IMPORT_BYTES:
                raise ValueError('D1 import is too large for one file; a partitioned import is required')
        emit('PRAGMA defer_foreign_keys=ON')
        names = table_order(conn)
        for table in names:
            emit(conn.execute('SELECT sql FROM sqlite_schema WHERE type=\'table\' AND name=?', (table,)).fetchone()[0])
        for table in names:
            columns = [c['name'] for c in row_columns(conn, table) if c['hidden'] == 0]
            for row in conn.execute('SELECT rowid,' + ','.join(map(quoted, columns)) + ' FROM ' + quoted(table) + ' ORDER BY rowid'):
                emit(insert_sql(table, ['rowid', *columns], row))
            progress('Exported ' + table)
        for kind in ('index', 'view', 'trigger'):
            for sql, in conn.execute('SELECT sql FROM sqlite_schema WHERE type=? AND sql IS NOT NULL ORDER BY name', (kind,)):
                emit(sql)
        if 'sqlite_sequence' in [r[0] for r in conn.execute("SELECT name FROM sqlite_schema WHERE name='sqlite_sequence'")]:
            for name, seq in conn.execute('SELECT name,seq FROM sqlite_sequence'):
                emit('DELETE FROM sqlite_sequence WHERE name=' + sql_value(name))
                emit('INSERT INTO sqlite_sequence(name,seq) VALUES(' + sql_value(name) + ',' + sql_value(seq) + ')')
    return {'statements': count, 'largest_statement_bytes': largest}


def import_check(sql_path, target):
    with closing(sqlite3.connect(target)) as conn:
        if not hasattr(conn, 'setlimit'):
            raise RuntimeError('D1 preparation requires Python 3.11 or later to verify SQLite limits')
        for name, limit in [('SQLITE_LIMIT_SQL_LENGTH',100_000), ('SQLITE_LIMIT_LENGTH',2_000_000),
                            ('SQLITE_LIMIT_COLUMN',100), ('SQLITE_LIMIT_VARIABLE_NUMBER',100),
                            ('SQLITE_LIMIT_COMPOUND_SELECT',5), ('SQLITE_LIMIT_FUNCTION_ARG',127),
                            ('SQLITE_LIMIT_LIKE_PATTERN_LENGTH',50)]:
            conn.setlimit(getattr(sqlite3, name), limit)
        conn.execute('PRAGMA foreign_keys=ON')
        conn.execute('BEGIN')
        statement = ''
        with Path(sql_path).open(encoding='utf-8', newline='') as handle:
            for line in handle:
                statement += line
                if sqlite3.complete_statement(statement):
                    conn.execute(statement); statement = ''
        if statement.strip():
            raise ValueError('Incomplete D1 import SQL')
        for name, in conn.execute("SELECT name FROM sqlite_schema WHERE type='view'"):
            conn.execute('SELECT * FROM ' + quoted(name) + ' LIMIT 0')
        check_integrity(conn)
        conn.commit()


def verify_package(folder, progress=lambda message: None):
    folder = Path(folder).resolve(strict=True)
    manifest = json.loads((folder / 'manifest.json').read_text(encoding='utf-8'))
    if manifest.get('format') != 'gbr-d1-package-v1' or manifest.get('state') != 'complete':
        raise ValueError('D1 package has not finished validation')
    store = PayloadStore(folder / 'objects')
    for item in manifest['objects']:
        path = store.verify(item['reference'])
        if file_hash(path) != item['stored_sha256']:
            raise ValueError('D1 package object changed: ' + item['key'])
    if file_hash(folder / 'import.sql') != manifest['import_sha256']:
        raise ValueError('D1 import SQL changed after validation')
    if file_hash(folder / 'source.sqlite3') != manifest['source_sha256']:
        raise ValueError('D1 source snapshot changed after validation')
    if file_hash(folder / 'database.sqlite3') != manifest['projected_database_sha256']:
        raise ValueError('D1 projected database changed after validation')
    progress('Verified all private objects and import SQL checksums')
    return manifest


def prepare_d1(database, folder, progress=lambda message: None):
    database, folder = Path(database).resolve(strict=True), Path(folder).resolve()
    if database.is_relative_to(folder):
        raise ValueError('D1 output must not contain the operational database')
    manifest_path = folder / 'manifest.json'
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        if manifest.get('format') != 'gbr-d1-package-v1' or manifest.get('source_database') != str(database):
            raise ValueError('Output is not a resumable package for this database')
        if manifest.get('state') == 'complete':
            return verify_package(folder, progress)
    else:
        if folder.exists() and any(folder.iterdir()):
            raise ValueError('D1 output folder is not empty')
        folder.mkdir(parents=True, exist_ok=True)
        manifest = {'format': 'gbr-d1-package-v1', 'state': 'snapshot', 'source_database': str(database),
                    'created_at': timestamp(), 'private': True,
                    'runtime_requirement': 'Resolve _gbr_payload_refs before returning full fields; read int64 columns as SQL TEXT. This is not a drop-in operational SQLite database.'}
        write_json(manifest_path, manifest)
    source = folder / 'source.sqlite3'
    if not source.exists():
        progress('Taking a consistent SQLite snapshot, including committed WAL data')
        sqlite_snapshot(database, source)
    if manifest.get('source_sha256') and file_hash(source) != manifest['source_sha256']:
        raise ValueError('The resumable D1 source snapshot changed; use a new output folder')
    store = PayloadStore(folder / 'objects')
    copy_payloads(PayloadStore.for_database(database), store)
    with closing(connect_readonly(source)) as conn:
        check_integrity(conn)
        expected = fingerprints(conn, store, progress)
    projected_db = folder / 'database.sqlite3'
    remove_working_database(projected_db)
    sqlite_snapshot(source, projected_db)
    manifest.update(state='projecting', source_sha256=file_hash(source))
    write_json(manifest_path, manifest)
    with closing(sqlite3.connect(projected_db)) as conn:
        conn.execute('PRAGMA foreign_keys=ON')
        conn.execute('BEGIN IMMEDIATE')
        manifest.update(transform(conn, store, progress))
        check_integrity(conn)
        require_reconciliation(reconciled_fingerprints(conn, store), expected, 'D1 projection')
        conn.commit()
        # VACUUM can renumber implicit rowids, invalidating both fingerprints and
        # payload references. The SQL replay below compacts while retaining IDs.
        manifest.update(export_sql(conn, folder / 'import.sql', progress))
    manifest['state'] = 'validating'
    write_json(manifest_path, manifest)
    verification = folder / 'verification.sqlite3'
    remove_working_database(verification)
    progress('Replaying the import with D1 SQL, row, column and parameter limits')
    import_check(folder / 'import.sql', verification)
    with closing(connect_readonly(verification)) as conn:
        require_reconciliation(reconciled_fingerprints(conn, store), expected, 'D1 SQL round trip')
    if verification.stat().st_size > MAX_DATABASE_BYTES:
        raise ValueError('Replayed database exceeds the paid D1 database limit')
    # Promote only the verified replay; a failed run remains safely resumable.
    remove_working_database(projected_db)
    verification.replace(projected_db)
    objects = []
    for ref in payload_inventory(store):
        path = store.path(ref)
        objects.append({'key': ref['key'], 'reference': ref, 'stored_sha256': file_hash(path),
                        'stored_bytes': path.stat().st_size, 'local_path': path.relative_to(folder).as_posix()})
    manifest.update(state='complete', reconciliation=expected, objects=objects,
                    source_bytes=source.stat().st_size, projected_database_bytes=projected_db.stat().st_size,
                    projected_database_sha256=file_hash(projected_db),
                    import_bytes=(folder / 'import.sql').stat().st_size, import_sha256=file_hash(folder / 'import.sql'))
    write_json(manifest_path, manifest)
    (folder / 'README.txt').write_text(
        'GBR PRIVATE D1 MIGRATION PACKAGE\n\n'
        'Keep source.sqlite3: it is the untouched operational snapshot.\n'
        'database.sqlite3 is a D1 projection, not a replacement for your local GBR database.\n'
        'Upload every objects/ file to a PRIVATE R2 bucket using the manifest object key.\n'
        'Verify stored_sha256 for every uploaded object before importing import.sql into a NEW EMPTY D1 database.\n'
        'Use: npx wrangler d1 execute YOUR_DATABASE --remote --file=import.sql\n'
        'The cloud API must resolve _gbr_payload_refs and read reported int64 columns as TEXT.\n'
        'Do not point the existing local app at this projection or publish this package on the website.\n'
        'This snapshot does not include later reviews or edits. Take a fresh snapshot at final cutover.\n'
        'Resuming a completed output verifies that snapshot; choose a new --output for a newer snapshot.\n', encoding='utf-8')
    return manifest
