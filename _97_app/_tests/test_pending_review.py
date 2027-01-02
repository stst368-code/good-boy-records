"""Materialized queue agreement, lifecycle, permissions and warm-query cost."""
import json
import sqlite3
import time
from test_cloud import ROOT,cloud,run
from test_cloud_migration import make_clients,register,laptop_take,PASSWORD
from _gbr_cloud.pending_review import READ,STATUS,tick

def snapshot(owner):
    r=owner.get('/api/collaboration/review-queue')
    assert r.is_success,r.text
    return r.json()

def ids(data):
    return {r['generation_id'] for r in data['takes']}

def test_pending_review_agrees_with_legacy_and_is_maintained(cloud):
    core,_=cloud
    owner,host,second=make_clients(core)
    with owner,host,second:
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).is_success
        for n,key in [('a','11'),('b','12'),('c','11')]:
            register(host,{**laptop_take('pending-'+n),'song_key':key})
        data=snapshot(owner)
        assert not data['indexing']
        old=owner.get('/api/collaboration/takes?queue=unreviewed').json()
        assert ids(data)==ids(old)=={'pending-a','pending-b','pending-c'}
        for r in data['takes']:
            orig=next(x for x in old['takes'] if x['generation_id']==r['generation_id'])
            for key in ['song_key','title','style','cluster','variant_key','created_at','duration','diffusion_priority','source_availability','do_not_release','publication_status']:
                assert r[key]==orig[key],(key,r,orig)
        assert owner.post('/api/collaboration/takes/pending-a/review',json=dict.fromkeys(('audio_quality','composition','consistency','realism'),4)).is_success
        assert ids(snapshot(owner))=={'pending-b','pending-c'}
        assert run(core.one("SELECT count(*) n FROM gbr_pending_review WHERE username='alex' AND generation_id='pending-a'"))['n']==1
        assert owner.post('/api/collaboration/takes/pending-b/queue',json={'field':'skipped','enabled':True}).is_success
        assert ids(snapshot(owner))=={'pending-c'}
        assert owner.post('/api/collaboration/takes/pending-b/queue',json={'field':'skipped','enabled':False}).is_success
        assert ids(snapshot(owner))=={'pending-b','pending-c'}
        register(host,{**laptop_take('pending-new'),'song_key':'11'})
        assert ids(snapshot(owner))=={'pending-b','pending-c','pending-new'}
        run(core.db.batch([("INSERT INTO catalogue_songs VALUES('11','Renamed','{}') ON CONFLICT(song_id) DO UPDATE SET title=excluded.title",())]))
        assert {r['title'] for r in snapshot(owner)['takes'] if r['song_key']=='11'}=={'Renamed'}
        # Warm read invokes one SQL query and no historical projection.
        queries=[]
        original=core.db.all
        async def tracked(sql,args=()):
            queries.append(sql)
            return await original(sql,args)
        core.db.all=tracked
        from _gbr_cloud.pending_review import snapshot as read
        result=run(read(core,{'username':'simon'},True))
        assert len(queries)==1 and queries[0]==READ
        assert len(result['takes'])==3
        assert 'generation_metadata' not in READ and 'JOIN reviews' not in READ

def test_backfill_is_bounded_and_resumable(cloud):
    core,_=cloud
    owner,host,second=make_clients(core)
    with owner,host,second:
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).is_success
        # Use the normal registered fixtures, then create many historical aliases
        # directly to exercise the bounded initial migration.
        register(host,{**laptop_take('seed'),'song_key':'11'})
        db=core.db.connection
        for n in range(260):
            g=f'legacy-{n:04}'
            db.execute("""INSERT INTO generations(id,audio_id,song_id,metadata_key,original_filename,original_directory,created_at)
              SELECT ?,audio_id,song_id,?,original_filename,original_directory,created_at FROM generations WHERE id='seed'""",(g,g))
            db.execute("""INSERT INTO gbr_cloud_projects SELECT ?,source_sha256,source_asset,source_json,head_id,manifest_key,updated_at FROM gbr_cloud_projects WHERE generation_id='seed'""",(g,))
            db.execute("INSERT INTO gbr_cloud_review_takes(generation_id,song_key,created_at) VALUES(?,'11','2026-01-01')",(g,))
            db.execute("""INSERT INTO gbr_recording_sources SELECT ?,device_id,sha256,size_bytes,mime,mtime_ns FROM gbr_recording_sources WHERE generation_id='seed'""",(g,))
        db.commit()
        # Simulate a populated database at the point the additive schema was installed.
        db.execute('DELETE FROM gbr_pending_review_dirty')
        db.execute('DELETE FROM gbr_pending_review')
        db.execute("UPDATE gbr_pending_review_state SET cursor='',complete=0")
        db.commit()
        state=run(tick(core))
        assert not state['complete']
        rows=db.execute("SELECT count(*) FROM gbr_pending_review WHERE username='simon'").fetchone()[0]
        assert rows==128
        while not state['complete'] or state['dirty']:
            state=run(tick(core))
        assert db.execute("SELECT count(*) FROM gbr_pending_review WHERE username='simon'").fetchone()[0]==261
        data=snapshot(owner)
        assert not data['indexing'] and len(data['takes'])==1  # same PCM + song deduplicated

def test_scoped_access_and_publication_changes(cloud):
    core,_=cloud
    owner,host,second=make_clients(core)
    with owner,host,second:
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).is_success
        register(host,{**laptop_take('private-review'),'song_key':'11'})
        db=core.db.connection
        db.execute("INSERT INTO gbr_cloud_member_profiles VALUES('guest','Guest','scoped',1,?,0)",(json.dumps(['review']),))
        db.execute("INSERT INTO gbr_cloud_member_tracks VALUES('guest','11')")
        db.commit()
        from _gbr_cloud.pending_review import snapshot as read
        guest={'username':'guest'}
        assert not run(read(core,guest,False))['takes']
        assert owner.post('/api/collaboration/takes/private-review/share',json={'shared':True}).is_success
        assert ids(run(read(core,guest,False)))=={'private-review'}
        db.setlimit(sqlite3.SQLITE_LIMIT_COMPOUND_SELECT,5)
        db.execute("UPDATE gbr_cloud_member_profiles SET enabled=0 WHERE username='guest'")
        db.commit()
        assert not run(read(core,guest,False))['takes']
        db.execute("UPDATE gbr_cloud_member_profiles SET enabled=1 WHERE username='guest'")
        db.commit()
        assert ids(run(read(core,guest,False)))=={'private-review'}
        assert owner.post('/api/collaboration/takes/private-review/share',json={'shared':False}).is_success
        assert not run(read(core,guest,False))['takes']
        db.execute("INSERT INTO publishing_selection(generation_id,status,updated_at) VALUES('private-review','published','2027-01-02')")
        db.commit()
        assert not snapshot(owner)['takes']

def test_large_warm_index_reads_only_pending_rows(cloud):
    core,_=cloud
    db=core.db.connection
    db.execute("UPDATE gbr_pending_review_state SET complete=1")
    payload=lambda n:json.dumps({'generation_id':f'g{n}','song_key':str(n%25),'title':f'Track {n%25}','style':'Style','duration':180,'variant_key':'1','variant_name':'Original','caption_id':'caption','cluster':'Rock','created_at':'2026-12-10T12:30:00Z','diffusion_priority':0,'do_not_release':0,'source_availability':'cloud','publication_status':'not_selected','bookmarked':0,'review':None,'review_revision':None,'fully_rated':0,'publish_pending':0,'label_flagged':0,'label_reviewers':[]})
    db.executemany("INSERT INTO gbr_pending_review VALUES('simon',?,?,?,?,?,?,?,?)",
                   [(f'g{n}',str(n%25),0,f'pcm-{n}',n,0,None,payload(n)) for n in range(10000)])
    db.commit()
    plan=[row[3] for row in db.execute('EXPLAIN QUERY PLAN '+READ,('simon',1,'simon'))]
    assert any('SEARCH w USING INDEX' in line and 'username=?' in line for line in plan),plan
    projection=[row[3] for row in db.execute("EXPLAIN QUERY PLAN SELECT * FROM gbr_pending_review_projection WHERE generation_id=?",('generation',))]
    assert any('SEARCH t USING INDEX' in line and 'generation_id=?' in line for line in projection),projection
    from _gbr_cloud.pending_review import snapshot as read
    start=time.perf_counter()
    data=run(read(core,{'username':'simon'},True))
    elapsed=time.perf_counter()-start
    assert len(data['takes'])==10000 and not data['indexing']
    print(f'Warm SQLite queue: 10,000 items in {elapsed*1000:.1f} ms (not Cloudflare latency)')


def apply_d1_review_schema(db, script):
    # D1 applies the file as individual statements, not as one oversized query.
    statement=''
    for line in script.splitlines(True):
        statement+=line
        if sqlite3.complete_statement(statement):
            db.executescript(statement)
            statement=''
    assert not statement.strip()


def test_review_schema_installs_and_reinstalls_with_d1_limits(tmp_path):
    from _gbr_database.initialize import initialize
    path=tmp_path/'d1.sqlite3'
    initialize(path)
    with sqlite3.connect(path) as db:
        db.executescript((ROOT/'_98_database/_gbr_database/processing.sql').read_text())
        db.executescript('CREATE TABLE _gbr_payload_refs(table_name TEXT,row_id INTEGER,column_name TEXT,reference_json TEXT,PRIMARY KEY(table_name,row_id,column_name));')
        # Match documented D1 per-statement limits, especially compound SELECT.
        for limit,value in [('COMPOUND_SELECT',5),('FUNCTION_ARG',127),('VARIABLE_NUMBER',100),
                            ('COLUMN',100),('SQL_LENGTH',100000),('LIKE_PATTERN_LENGTH',50)]:
            db.setlimit(getattr(sqlite3,'SQLITE_LIMIT_'+limit),value)
        schema=(ROOT/'_97_app/_gbr_cloud/schema.sql').read_text()
        apply_d1_review_schema(db,schema)
        db.execute("UPDATE gbr_pending_review_state SET tick=tick+1 WHERE id=1")
        assert db.execute("SELECT complete FROM gbr_pending_review_state WHERE id=1").fetchone()==(1,)
        # A partially deployed/stale trigger must be replaced, not silently
        # retained by CREATE TRIGGER IF NOT EXISTS.
        db.execute("DROP TRIGGER gbr_pending_dirty_member_profiles_update")
        db.execute("CREATE TRIGGER gbr_pending_dirty_member_profiles_update AFTER UPDATE ON gbr_cloud_member_profiles BEGIN SELECT 1; END")
        apply_d1_review_schema(db,schema)
        trigger=db.execute("SELECT sql FROM sqlite_master WHERE name='gbr_pending_dirty_member_profiles_update'").fetchone()[0]
        assert "OLD.role='studio'" in trigger and "NEW.role='studio'" in trigger
        assert db.execute("SELECT complete FROM gbr_pending_review_state WHERE id=1").fetchone()==(1,)
