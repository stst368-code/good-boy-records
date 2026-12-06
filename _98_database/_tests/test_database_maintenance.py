"""Lossless repair, immutable payloads and constrained D1 import round trips."""
from contextlib import closing
import gzip
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[2]
for directory in (ROOT, ROOT / '_98_database', ROOT / '_03_review/_generation_review'):
    sys.path.insert(0, str(directory))

from _gbr_payloads import (PayloadStore, bounded_audit, canonical, cleanup_audit,
                          reference, references, restore_audit)
from _gbr_database.initialize import initialize
from _gbr_database.maintenance import fingerprints, inspect_database, repair_database
from _gbr_database.d1_export import import_check, prepare_d1, verify_package, reconciled_fingerprints
from _review.__main__ import ProcessLock
from _review.db import Database


@pytest.fixture
def populated(tmp_path):
    path = tmp_path / 'gbr.sqlite3'
    initialize(path)
    history = json.dumps({'cleanup_id': 'cleanup-1', 'plan_path': 'E:\\GBR\\plan.json',
                          'updates': [{'guard': {'original': 'é\\r\\n' * 20000}}]}, ensure_ascii=False, indent=2)
    raw = ('lyrics: héllo\n' + '# original\n' * 8000).encode()
    parsed = json.dumps({'title': 'Keep This Title', 'genre': 'Rock', 'lyrics': 'hello ' * 9000})
    with closing(sqlite3.connect(path)) as c:
        c.execute("INSERT INTO songs VALUES('song','Keep This Title','Rock','Rock')")
        c.execute("INSERT INTO audio(id,pcm_sha256,duration,sample_rate,channels,created_at) VALUES('audio','pcm',120,48000,2,'now')")
        c.execute("INSERT INTO generations(id,audio_id,song_id,metadata_key,original_filename,original_directory,workflow,created_at) VALUES('generation','audio','song','metadata-key','track.flac','E:\\GBR',?,'now')", ('workflow\x00' + '曲' * 30000,))
        c.execute("INSERT INTO generation_metadata(generation_id,raw_yaml,raw_yaml_bytes,parsed_json,embedded_json,metadata_status) VALUES('generation',?,?,?,'{}','valid')",
                  (raw.decode(), raw, parsed))
        c.execute("INSERT INTO media_files(audio_id,sha256,path,original_path,size,mtime_ns,storage_state,indexed_at) VALUES('audio','sha','a.flac','a.flac',3,1796543546999123456,'input','now')")
        c.execute("INSERT INTO review_history(action,details_json,created_at) VALUES('generation_cleanup',?,'now')", (history,))
        c.execute("INSERT INTO review_history(action,details_json,created_at) VALUES('review','{\"scores\":{\"realism\":5}}','now')")
        c.commit()
    return path, history, raw


def test_payload_exact_unicode_bytes_dedup_and_corruption(tmp_path):
    store = PayloadStore(tmp_path / 'objects')
    text = '\ufeffhéllo\r\n\x00曲'
    a, b = store.put(text), store.put(text.encode())
    assert a['sha256'] == b['sha256'] and a['type'] != b['type']
    assert len(list(store.root.glob('*/*.gz'))) == 1
    assert store.read(a) == text and store.read(b) == text.encode()
    assert not reference({**a, 'key': '../../outside'})
    store.path(a).write_bytes(b'corrupt')
    with pytest.raises(ValueError, match='missing or damaged'):
        store.read(a)
    with pytest.raises(ValueError):
        store.put(text)  # Never overwrite a corrupt existing immutable object.


def test_new_cleanup_audit_keeps_diffs_not_full_guards(tmp_path):
    store = PayloadStore(tmp_path / 'objects')
    before, after = 'old\n' * 6000, 'new\n' * 6000
    update = {'table': 'generation_metadata', 'id': 'generation',
              'guard': {'unchanged_workflow': 'HUGE-UNCHANGED' * 20000, 'raw_yaml': before},
              'before': {'raw_yaml': before, 'raw_yaml_bytes': {'bytes': __import__('base64').b64encode(before.encode()).decode()}},
              'after': {'raw_yaml': after, 'raw_yaml_bytes': {'bytes': __import__('base64').b64encode(after.encode()).decode()}}}
    encoded = cleanup_audit({'updates': [update], 'notes': [], 'files': []}, 'cleanup', 'plan.json', store)
    details = json.loads(encoded)
    assert len(encoded.encode()) < 16 * 1024
    assert 'HUGE-UNCHANGED' not in encoded and 'guard' not in details['changes'][0]
    change = details['changes'][0]
    assert change['guard_sha256'] == hashlib.sha256(canonical(update['guard']).encode()).hexdigest()
    assert store.read(change['before']['raw_yaml']) == before
    assert store.read(change['before']['raw_yaml_bytes']) == before.encode()
    assert len(list(store.root.glob('*/*.gz'))) == 2


def test_large_prune_summary_is_bounded_without_losing_its_inventory(tmp_path):
    store = PayloadStore(tmp_path / 'objects')
    original = {'cleanup_id': 'prune', 'files': 5000, 'removed_files': [{'path': str(i)} for i in range(5000)]}
    encoded = bounded_audit(original, store)
    assert len(encoded.encode()) < 16 * 1024
    assert json.loads(restore_audit(encoded, store)) == original


def test_repair_preserves_complete_dataset_and_is_idempotent(populated):
    path, original_history, raw = populated
    store = PayloadStore.for_database(path)
    with closing(sqlite3.connect(path)) as c:
        before = fingerprints(c, store)
    report = repair_database(path)
    assert report['state'] == 'complete' and len(report['archived']) == 1
    with closing(sqlite3.connect(path)) as c:
        assert fingerprints(c, store) == before
        summary = c.execute("SELECT details_json FROM review_history WHERE action='generation_cleanup'").fetchone()[0]
        assert len(summary.encode()) < 1024
        assert restore_audit(summary, store) == original_history
        assert c.execute('SELECT raw_yaml_bytes FROM generation_metadata').fetchone()[0] == raw
        assert list(c.execute('PRAGMA foreign_key_check')) == []
    with closing(sqlite3.connect(report['backup'])) as c:
        assert c.execute("SELECT details_json FROM review_history WHERE action='generation_cleanup'").fetchone()[0] == original_history
    again = repair_database(path)
    assert again['state'] == 'already_compact'
    assert report['after_bytes'] < report['before_bytes']


def test_archive_write_failure_never_commits_history_changes(populated, monkeypatch):
    path, original_history, _ = populated
    def fail(*args):
        raise OSError('simulated disk full')
    monkeypatch.setattr(PayloadStore, 'put_stream', fail)
    with pytest.raises(OSError, match='disk full'):
        repair_database(path)
    with closing(sqlite3.connect(path)) as c:
        assert c.execute("SELECT details_json FROM review_history WHERE action='generation_cleanup'").fetchone()[0] == original_history
    assert list((path.parent / 'backups').glob('*/gbr.sqlite3'))


def test_d1_exact_round_trip_and_package_validation(populated, tmp_path):
    path, _, raw = populated
    repair_database(path)
    with closing(sqlite3.connect(path)) as c:
        expected = fingerprints(c, PayloadStore.for_database(path))
    report = prepare_d1(path, tmp_path / 'd1')
    assert report['state'] == 'complete'
    assert report['largest_statement_bytes'] <= 90_000
    assert report['offloaded_fields'] >= 4
    assert report['int64_columns_require_text_reads']['media_files.mtime_ns'] == 1
    assert report['objects']
    store = PayloadStore(tmp_path / 'd1/objects')
    with closing(sqlite3.connect(tmp_path / 'd1/database.sqlite3')) as c:
        assert reconciled_fingerprints(c, store) == expected
        refs = dict(c.execute("SELECT column_name,reference_json FROM _gbr_payload_refs WHERE table_name='generation_metadata'"))
        assert store.read(json.loads(refs['raw_yaml_bytes'])) == raw
        assert json.loads(refs['raw_yaml'])['sha256'] == json.loads(refs['raw_yaml_bytes'])['sha256']
        assert c.execute('SELECT mtime_ns FROM media_files').fetchone()[0] == 1796543546999123456
        assert c.execute('SELECT id FROM generations').fetchone()[0] == 'generation'
    assert verify_package(tmp_path / 'd1')['reconciliation'] == expected
    with closing(sqlite3.connect(path)) as c:
        assert fingerprints(c, PayloadStore.for_database(path)) == expected
    sql = tmp_path / 'd1/import.sql'
    sql.write_text(sql.read_text() + '\nSELECT 1;\n')
    with pytest.raises(ValueError, match='SQL changed'):
        verify_package(tmp_path / 'd1')


@pytest.mark.parametrize('text', [
    'Windows lyrics\r\nNext line\r\n',
    'Carriage return\rNext line\r',
    'Mixed\r\nline\nendings\rand an apostrophe: isn\'t it?',
    'Unix lyrics\nNext line\n',
    'héllo 曲\x00\r\nPreserve every byte',
])
def test_d1_preserves_inline_text_through_newline_normalising_readers(tmp_path, text):
    path = tmp_path / 'source.sqlite3'
    with closing(sqlite3.connect(path)) as c:
        c.execute('CREATE TABLE lyrics(id TEXT PRIMARY KEY,body TEXT)')
        c.execute('INSERT INTO lyrics VALUES(?,?)', ('verse\r\n1', text)); c.commit()
    output = tmp_path / 'd1'
    prepare_d1(path, output)
    # Import tools may read SQL in universal-newline mode. Data must survive even
    # when that transport replaces every literal CRLF/CR with LF.
    transported = tmp_path / 'transport.sql'
    transported.write_text((output / 'import.sql').read_text(encoding='utf-8'), encoding='utf-8', newline='\n')
    replay = tmp_path / 'transport.sqlite3'
    import_check(transported, replay)
    for database in (path, output / 'database.sqlite3', replay):
        with closing(sqlite3.connect(database)) as c:
            assert c.execute('SELECT id,body FROM lyrics').fetchone() == ('verse\r\n1', text)


def test_import_check_preserves_literal_line_endings_in_existing_sql(tmp_path):
    sql = tmp_path / 'old-import.sql'
    sql.write_bytes(b"CREATE TABLE lyrics(body TEXT);\nINSERT INTO lyrics VALUES('first\r\nsecond\rthird\nfourth');\n")
    database = tmp_path / 'replay.sqlite3'
    import_check(sql, database)
    with closing(sqlite3.connect(database)) as c:
        assert c.execute('SELECT body FROM lyrics').fetchone()[0] == 'first\r\nsecond\rthird\nfourth'


def test_d1_keeps_sparse_implicit_rowids_and_their_payload_references(tmp_path):
    path = tmp_path / 'source.sqlite3'
    with closing(sqlite3.connect(path)) as c:
        c.execute('CREATE TABLE notes(body TEXT)')
        c.executemany('INSERT INTO notes(rowid,body) VALUES(?,?)', [(17, 'small'), (91, 'large\r\n' * 10000)])
        c.commit()
    output = tmp_path / 'd1'
    report = prepare_d1(path, output)
    with closing(sqlite3.connect(output / 'database.sqlite3')) as c:
        assert [r[0] for r in c.execute('SELECT rowid FROM notes ORDER BY rowid')] == [17, 91]
        assert c.execute("SELECT row_id FROM _gbr_payload_refs WHERE table_name='notes'").fetchone()[0] == 91
        assert reconciled_fingerprints(c, PayloadStore(output / 'objects')) == report['reconciliation']


def test_replay_mismatch_names_tables_and_can_resume_without_touching_source(tmp_path, monkeypatch):
    import _gbr_database.d1_export as exporter
    path = tmp_path / 'source.sqlite3'
    with closing(sqlite3.connect(path)) as c:
        c.execute('CREATE TABLE lyrics(id TEXT PRIMARY KEY,body TEXT)')
        c.execute("INSERT INTO lyrics VALUES('verse','keep private original')"); c.commit()
    original_import = exporter.import_check
    def corrupt_replay(sql, database):
        original_import(sql, database)
        with closing(sqlite3.connect(database)) as c:
            c.execute("UPDATE lyrics SET body='different private text'"); c.commit()
    monkeypatch.setattr(exporter, 'import_check', corrupt_replay)
    output = tmp_path / 'd1'
    with pytest.raises(ValueError, match='lyrics') as failure:
        prepare_d1(path, output)
    assert 'private' not in str(failure.value)
    assert json.loads((output / 'manifest.json').read_text(encoding='utf-8'))['state'] == 'validating'
    with closing(sqlite3.connect(path)) as c:
        assert c.execute('SELECT body FROM lyrics').fetchone()[0] == 'keep private original'
        c.execute("UPDATE lyrics SET body='later desktop edit'"); c.commit()
    monkeypatch.setattr(exporter, 'import_check', original_import)
    assert prepare_d1(path, output)['state'] == 'complete'
    with closing(sqlite3.connect(output / 'database.sqlite3')) as c:
        assert c.execute('SELECT body FROM lyrics').fetchone()[0] == 'keep private original'
    with closing(sqlite3.connect(path)) as c:
        assert c.execute('SELECT body FROM lyrics').fetchone()[0] == 'later desktop edit'


def test_interrupted_package_resumes_the_same_snapshot(populated, tmp_path):
    path, _, _ = populated
    output = tmp_path / 'd1'
    def interrupt(message):
        if message == 'Prepared generations':
            raise RuntimeError('interruption')
    with pytest.raises(RuntimeError, match='interruption'):
        prepare_d1(path, output, interrupt)
    with closing(sqlite3.connect(path)) as c:
        c.execute("UPDATE songs SET title='A later edit'"); c.commit()
    report = prepare_d1(path, output)
    assert report['state'] == 'complete'
    with closing(sqlite3.connect(output / 'database.sqlite3')) as c:
        assert c.execute('SELECT title FROM songs').fetchone()[0] == 'Keep This Title'
    with closing(sqlite3.connect(path)) as c:
        assert c.execute('SELECT title FROM songs').fetchone()[0] == 'A later edit'


def test_missing_archive_blocks_package_without_changing_source(populated, tmp_path):
    path, _, _ = populated
    repair_database(path)
    next(PayloadStore.for_database(path).root.glob('*/*.gz')).unlink()
    with pytest.raises((ValueError, FileNotFoundError)):
        prepare_d1(path, tmp_path / 'd1')
    assert path.exists()


def test_portable_backup_includes_the_private_payload_archive(populated, tmp_path):
    path, history, _ = populated
    repair_database(path)
    db = Database(path)
    backup = db.backup_bundle(tmp_path / 'download.sqlite')
    assert backup.suffix == '.zip'
    restored = tmp_path / 'restored'
    with zipfile.ZipFile(backup) as archive:
        archive.extractall(restored)
    with closing(sqlite3.connect(restored / 'gbr.sqlite3')) as c:
        summary = c.execute("SELECT details_json FROM review_history WHERE action='generation_cleanup'").fetchone()[0]
    assert restore_audit(summary, PayloadStore.for_database(restored / 'gbr.sqlite3')) == history


def test_normal_launcher_refuses_repair_while_gbr_is_running(populated):
    path, _, _ = populated
    lock = ProcessLock(path.with_name(path.name + '.lock'))
    try:
        result = subprocess.run([sys.executable, str(ROOT / '_97_app/run_gbr.py'), 'repair-database', '--database', str(path)],
                                capture_output=True, text=True)
    finally:
        lock.close()
    assert result.returncode != 0 and 'already using this database' in result.stderr


def test_inspection_reports_actions_without_exposing_payloads(populated):
    path, history, _ = populated
    report = inspect_database(path)
    entry = next(r for r in report['history'] if r['action'] == 'generation_cleanup')
    assert entry['max_payload_bytes'] == len(history.encode())
    assert 'updates' not in json.dumps(report)
    assert report['review_inventory']['unreviewed_audio'] == 1


def test_repair_handles_a_history_record_above_the_old_editor_limit(tmp_path):
    path = tmp_path / 'large.sqlite3'
    original = '{"cleanup_id":"large","original":"' + 'x' * (66 * 1024 * 1024) + '"}'
    with closing(sqlite3.connect(path)) as c:
        c.execute('CREATE TABLE review_history(id INTEGER PRIMARY KEY,action TEXT,details_json TEXT)')
        c.execute("INSERT INTO review_history(action,details_json) VALUES('generation_cleanup',?)", (original,)); c.commit()
    digest = hashlib.sha256(original.encode()).hexdigest()
    del original
    report = repair_database(path)
    assert report['state'] == 'complete'
    assert report['archived'][0]['reference']['sha256'] == digest
    assert report['after_bytes'] < 1024 * 1024


def test_all_large_history_actions_are_preserved_even_with_oversized_identity(tmp_path):
    path = tmp_path / 'unusual.sqlite3'
    original = json.dumps({'cleanup_id': 'x' * 100000, 'reason': 'preserve me'})
    with closing(sqlite3.connect(path)) as c:
        c.execute('CREATE TABLE review_history(id INTEGER PRIMARY KEY,action TEXT,details_json TEXT)')
        c.execute("INSERT INTO review_history(action,details_json) VALUES('legacy_other_action',?)", (original,)); c.commit()
    repair_database(path)
    with closing(sqlite3.connect(path)) as c:
        summary = c.execute('SELECT details_json FROM review_history').fetchone()[0]
    assert len(summary.encode()) < 1024
    assert restore_audit(summary, PayloadStore.for_database(path)) == original


def test_d1_preserves_forward_self_references_triggers_and_autoincrement(tmp_path):
    path = tmp_path / 'references.sqlite3'
    with closing(sqlite3.connect(path)) as c:
        c.executescript('''CREATE TABLE tree(id TEXT PRIMARY KEY,parent TEXT REFERENCES tree(id));
            CREATE TABLE audit(message TEXT);
            CREATE TRIGGER log_tree AFTER INSERT ON tree BEGIN INSERT INTO audit VALUES(new.id); END;
            CREATE TABLE counter(id INTEGER PRIMARY KEY AUTOINCREMENT,value TEXT);
            INSERT INTO tree VALUES('child','parent'); INSERT INTO tree VALUES('parent',NULL);
            INSERT INTO counter(id,value) VALUES(7,'seven'); UPDATE sqlite_sequence SET seq=10000 WHERE name='counter';''')
    output = tmp_path / 'd1'
    prepare_d1(path, output)
    with closing(sqlite3.connect(output / 'database.sqlite3')) as c:
        assert c.execute('SELECT COUNT(*) FROM audit').fetchone()[0] == 2
        c.execute("INSERT INTO counter(value) VALUES('next')")
        assert c.execute("SELECT id FROM counter WHERE value='next'").fetchone()[0] == 10001
        c.execute("INSERT INTO tree VALUES('third','parent')")
        assert c.execute('SELECT COUNT(*) FROM audit').fetchone()[0] == 3


def test_d1_rejects_oversized_protected_keys_without_mutating_source(tmp_path):
    path = tmp_path / 'keys.sqlite3'
    key = 'k' * 100000
    with closing(sqlite3.connect(path)) as c:
        c.execute('CREATE TABLE entity(id TEXT PRIMARY KEY,value TEXT)')
        c.execute('INSERT INTO entity VALUES(?,?)', (key, 'value')); c.commit()
    with pytest.raises(ValueError, match='protected fields'):
        prepare_d1(path, tmp_path / 'd1')
    with closing(sqlite3.connect(path)) as c:
        assert c.execute('SELECT id FROM entity').fetchone()[0] == key


def test_d1_shrinks_an_insert_that_is_large_only_in_aggregate(tmp_path):
    path = tmp_path / 'wide.sqlite3'
    with closing(sqlite3.connect(path)) as c:
        c.execute('CREATE TABLE wide(id TEXT PRIMARY KEY,' + ','.join('c'+str(i)+' TEXT' for i in range(30)) + ')')
        c.execute('INSERT INTO wide VALUES(' + ','.join('?' for _ in range(31)) + ')', ['identity', *['x' * 15000 for _ in range(30)]])
        c.commit()
    report = prepare_d1(path, tmp_path / 'd1')
    assert report['largest_statement_bytes'] <= 90000 and report['offloaded_fields'] > 0


def test_d1_corrupt_or_modified_package_files_are_detected(populated, tmp_path):
    path, _, _ = populated
    output = tmp_path / 'd1'
    prepare_d1(path, output)
    with closing(sqlite3.connect(output / 'database.sqlite3')) as c:
        c.execute("UPDATE songs SET title='tampered'"); c.commit()
    with pytest.raises(ValueError, match='projected database changed'):
        verify_package(output)


def test_portable_backup_refuses_a_missing_nested_payload(populated, tmp_path):
    path, _, _ = populated
    store = PayloadStore.for_database(path)
    child = store.put('child' * 5000)
    encoded = bounded_audit({'cleanup_id': 'nested', 'files': [], 'notes': 'n' * 20000, 'child': child}, store)
    with closing(sqlite3.connect(path)) as c:
        c.execute('UPDATE review_history SET details_json=? WHERE id=1', (encoded,)); c.commit()
    store.path(child).unlink()
    with pytest.raises(ValueError, match='missing or damaged'):
        Database(path).backup_bundle(tmp_path / 'broken.sqlite')


def test_repair_reads_committed_live_wal_and_reclaims_it(tmp_path):
    path = tmp_path / 'wal.sqlite3'
    writer = sqlite3.connect(path)
    writer.execute('PRAGMA journal_mode=WAL')
    writer.execute('PRAGMA wal_autocheckpoint=0')
    writer.execute('CREATE TABLE review_history(id INTEGER PRIMARY KEY,action TEXT,details_json TEXT)')
    original = json.dumps({'cleanup_id': 'wal-only', 'padding': 'p' * 100000})
    writer.execute("INSERT INTO review_history(action,details_json) VALUES('generation_cleanup',?)", (original,)); writer.commit()
    try:
        report = repair_database(path)
        with closing(sqlite3.connect(report['backup'])) as c:
            assert c.execute('SELECT details_json FROM review_history').fetchone()[0] == original
        assert report['after_bytes'] < report['before_bytes']
    finally:
        writer.close()


def test_d1_does_not_advertise_a_package_with_an_unusable_view(tmp_path):
    path = tmp_path / 'view.sqlite3'
    with closing(sqlite3.connect(path)) as c:
        c.executescript('CREATE TABLE item(id INTEGER PRIMARY KEY); CREATE VIEW invalid_view AS SELECT no_such_function(id) FROM item;')
    output = tmp_path / 'd1'
    with pytest.raises(sqlite3.OperationalError, match='no such function'):
        prepare_d1(path, output)
    assert json.loads((output / 'manifest.json').read_text())['state'] != 'complete'


@pytest.mark.parametrize('command', ['inspect-database','repair-database','prepare-d1','verify-d1'])
def test_database_commands_never_run_layout_migrations(command, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / '_97_app'))
    import run_gbr
    import platform_commands
    import _gbr_layout
    def forbidden(*args):
        raise AssertionError('Database care must not move files through a layout migration')
    monkeypatch.setattr(_gbr_layout, 'migrate', forbidden)
    monkeypatch.setattr(platform_commands, 'dispatch', lambda arguments: 0)
    assert run_gbr.main([command]) == 0
