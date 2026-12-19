"""Verify the audit distinguishes release aliases, saved identities and queue candidates."""
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from _gbr_database.showcase_audit import audit


def test_showcase_audit_reports_effective_identity_failure_and_unreviewed_audio():
    with sqlite3.connect(':memory:') as database:
        database.row_factory=sqlite3.Row
        database.executescript("""
            CREATE TABLE platform_settings(key,value_json);
            CREATE TABLE processing_tasks(id,generation_id,kind,status,recipe_json,created_at);
            CREATE TABLE audio(id,pcm_sha256,duration);
            CREATE TABLE generations(id,audio_id,song_id,metadata_key,original_filename,created_at,generation_timestamp);
            CREATE TABLE songs(id,title);
            CREATE TABLE generation_metadata(generation_id,parsed_json);
            CREATE TABLE publishing_selection(generation_id,status,published_at);
            CREATE TABLE reviews(audio_id);
            CREATE TABLE review_history(id,generation_id,action,details_json,created_at);
            CREATE TABLE sessions(id,current_generation_id,previous_generation_id,filters_json,updated_at);
            INSERT INTO songs VALUES('song','A track');
            INSERT INTO audio VALUES('released','pcm-released',10),('pending','pcm-pending',20),('rated','pcm-rated',30);
            INSERT INTO generations VALUES
                ('release','released','song','meta','release.flac','today',NULL),
                ('alias','released','song','different','alias.flac','today',NULL),
                ('to-review','pending','song','meta','take.flac','today',NULL),
                ('same-take','pending','song','other','same.flac','today',NULL),
                ('rated-take','rated','song','meta','rated.flac','today',NULL);
            INSERT INTO generation_metadata VALUES('release','{"title":"Old title"}');
            INSERT INTO publishing_selection VALUES('release','published','today');
            INSERT INTO reviews VALUES('rated');
            INSERT INTO sessions VALUES('main','alias',NULL,'{}','today');
            INSERT INTO processing_tasks VALUES
                ('import','release','library_import','done','{"public_id":"original-public-id"}','today'),
                ('metadata','release','preparation_yaml','done','{"metadata":{"title":"Approved title","song_id":7,"variant_id":1}}','today'),
                ('prepared','release','release_prepare','done','{"track":{"displayTitle":"Published title","id":"original-public-id","song_id":7}}','today'),
                ('published','release','release_publish','done','{"prepared_id":"prepared"}','today');
        """)
        state={'status':'failed','error':'An imported destination changed',
               'items':[{'status':'done','result':{'receipt':'import'},
                         'decision':{'generation_id':'release','song_id':'7','variant_id':1}},
                        {'status':'failed','title':'Unresolved','conflict':True,'error':'Choose an identity'}]}
        database.execute("INSERT INTO platform_settings VALUES('showcase_import',?)",(json.dumps(state),))
        database.execute('PRAGMA query_only=ON')
        report=audit(database)
        assert report['import_progress']['error']==state['error']
        assert report['import_progress']['outstanding'][0]['item']==2
        assert report['decisions'][0]['decision']['song_id']=='7'
        assert report['receipts'][0]['title']=='Old title'
        identity,=report['release_identities']
        assert identity['saved_yaml']['title']=='Approved title'
        assert identity['release']['displayTitle']=='Published title'
        queue=report['review_queue']
        assert queue['audio_count']==1
        assert {g['generation_id'] for g in queue['candidates'][0]['generations']}=={'to-review','same-take'}
        assert queue['sessions'][0]['current_generation_id']=='alias'
