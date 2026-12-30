"""Local, focused tests of the durable campaign cursor and its D1 SQL.

The expensive generation adapter is replaced by a deterministic stub. The
campaign module, payload codec, matrix and migration SQL are the real code.
No external services, GPUs or audio are used.
"""
import asyncio
import importlib.util
import json
import re
from pathlib import Path
import sqlite3
import sys
import time
import types

import unittest
from contextlib import contextmanager
from unittest.mock import patch

CLOUD=Path(__file__).resolve().parents[1]/'_gbr_cloud'


def run(coro):
    return asyncio.run(coro)


@contextmanager
def module():
    class Monkeypatch:
        def setitem(self, mapping, key, value):mapping[key]=value
    monkeypatch=Monkeypatch()
    name='campaign_test_package'
    package=types.ModuleType(name);package.__path__=[str(CLOUD)]
    monkeypatch.setitem(sys.modules,name,package)
    def stub(suffix,**fields):
        m=types.ModuleType(name+'.'+suffix);m.__dict__.update(fields)
        monkeypatch.setitem(sys.modules,m.__name__,m);return m
    class Conflict(ValueError):pass
    def noop(*a,**k):raise AssertionError('Not needed for cursor tests')
    stub('core',Conflict=Conflict,now=lambda:'2026-12-30T12:00:00Z')
    stub('hosted_inputs',access_input=noop,generation_user=noop,parameters=lambda v:v,read_input=noop,recipe=noop,save_input=noop,BENCH_INPUT='bench',BENCH_SONG='bench',DEFAULTS={})
    stub('review_ledger',SCORES=('audio_quality','composition','consistency','realism'),save_rating=noop)
    policy=types.ModuleType('_gbr_render_policy');policy.job_priority=int
    monkeypatch.setitem(sys.modules,policy.__name__,policy)
    stub('recording_sources',HEX256=re.compile('[a-f0-9]{64}'),MAX_SOURCE=1,paired=noop)
    stub('source_manifest',initial_bundle=noop)
    roots=types.ModuleType('_gbr_genre_roots');roots.normalize_genres=lambda v:v;monkeypatch.setitem(sys.modules,roots.__name__,roots)
    hosted=stub('hosted_generation')
    spec=importlib.util.spec_from_file_location(name+'.campaigns',CLOUD/'campaigns.py')
    m=importlib.util.module_from_spec(spec);monkeypatch.setitem(sys.modules,spec.name,m);spec.loader.exec_module(m)
    yield m,hosted,Conflict
    for suffix in ('codec','campaign_spec'):sys.modules.pop(name+'.'+suffix,None)


class DB:
    def __init__(self):
        self.c=sqlite3.connect(':memory:');self.c.row_factory=sqlite3.Row
        self.c.executescript("""
          PRAGMA foreign_keys=ON;
          CREATE TABLE gbr_cloud_devices(id TEXT PRIMARY KEY,revoked INTEGER DEFAULT 0,last_seen REAL DEFAULT 0,capabilities_json TEXT DEFAULT '{}');
          CREATE TABLE gbr_cloud_worker_policy(device_id TEXT PRIMARY KEY,enabled INTEGER,capabilities_json TEXT);
          CREATE TABLE gbr_cloud_dispatch(worker_id TEXT,lease_until REAL);
          CREATE TABLE generation_batches(id TEXT PRIMARY KEY,status TEXT);
          CREATE TABLE generation_runs(id TEXT PRIMARY KEY,batch_id TEXT,status TEXT,completed_at TEXT,template_sha256 TEXT,effective_json TEXT DEFAULT '{}',source_sha256 TEXT,title TEXT,song_id TEXT,variant_id TEXT,started_at TEXT);
          CREATE TABLE generation_attempts(id TEXT PRIMARY KEY,run_id TEXT,status TEXT,completed_at TEXT,error TEXT,stage TEXT,execution_mode TEXT,actual_models_json TEXT,started_at TEXT);
          CREATE TABLE gbr_cloud_generation_queue(run_id TEXT PRIMARY KEY,batch_id TEXT,worker_id TEXT,lease TEXT,lease_until REAL,error TEXT,attempt_id TEXT,progress_json TEXT DEFAULT '{}',priority INTEGER DEFAULT 0,target_worker TEXT,target_override INTEGER DEFAULT 0,ordinal INTEGER DEFAULT 0,generation_id TEXT);
          CREATE TABLE gbr_cloud_generation_batches(id TEXT PRIMARY KEY,username TEXT,member_revision INTEGER,song_key TEXT,target_worker TEXT,created REAL,payload_key TEXT);
          CREATE TABLE gbr_cloud_bench(id TEXT PRIMARY KEY);
          CREATE TABLE gbr_cloud_job_slots(queue TEXT,job TEXT,position INTEGER,subposition INTEGER);
          CREATE TABLE gbr_cloud_member_tracks(username TEXT,song_key TEXT);
          CREATE TABLE gbr_cloud_guards(ok INTEGER CHECK(ok=1));
          CREATE TABLE gbr_cloud_member_profiles(username TEXT,enabled INTEGER,role TEXT,revision INTEGER,permissions_json TEXT DEFAULT '[]');
          CREATE TABLE gbr_cloud_generation_workers(device_id TEXT PRIMARY KEY,workflow_sha256 TEXT,last_seen REAL DEFAULT 0,gpu TEXT DEFAULT 'GPU');
          CREATE TABLE generations(id TEXT PRIMARY KEY,audio_id TEXT);
          CREATE TABLE publishing_selection(generation_id TEXT PRIMARY KEY,status TEXT);
          CREATE TABLE gbr_cloud_pending_publish(generation_id TEXT PRIMARY KEY);
          CREATE TABLE gbr_research_changes(seq INTEGER PRIMARY KEY AUTOINCREMENT,audio_id TEXT UNIQUE);
        """)
        migration=(CLOUD/'schema.sql').read_text().split('-- Durable generation campaigns.',1)[1]
        self.c.executescript('CREATE TABLE'+migration.split('CREATE TABLE',1)[1])
        self.c.executemany('INSERT INTO gbr_cloud_devices(id) VALUES(?)',[('a',),('b',),('other',)])
        self.c.executemany('INSERT INTO gbr_cloud_generation_workers(device_id,workflow_sha256) VALUES(?,?)',[('a','workflow'),('b','workflow'),('other','workflow')])
        self.c.commit()
    async def all(self,sql,args=()):
        with self.c:return [dict(row) for row in self.c.execute(sql,args)]
    async def batch(self,statements):
        with self.c:
            for sql,args in statements:self.c.execute(sql,args)


class Bucket:
    def __init__(self):self.files={}
    async def put(self,key,raw,mime):self.files[key]=raw
    async def read(self,key,limit):return self.files[key]


class Studio:
    def __init__(self):self.db=DB();self.bucket=Bucket()
    async def one(self,sql,args=()):
        rows=await self.db.all(sql,args);return rows[0] if rows else None


async def seed(m,s,*,total=3,purpose='research'):
    frozen={'inputs':[{'current':{'id':'input','revision':1},'incoming':{}}],'captions':[None],
        'recipes':[{'top_k':10+i} for i in range(total)],'repetitions':1,'order':'song',
        'workflow':{'sha256':'workflow'},'model_catalogue':{}}
    ref=await m.put_json(s.bucket,frozen)
    await s.db.batch([("""INSERT INTO gbr_cloud_campaigns(id,purpose,name,username,member_revision,created_at,payload_key,request_sha256,workflow_sha256,total)
    VALUES('plan',?,'Top K','simon',0,'2026-12-30',?,'request','workflow',?)""",(purpose,json.dumps(ref),total)),
        ("INSERT INTO gbr_cloud_campaign_workers VALUES('plan','a'),('plan','b')",())])


def adapter(hosted,s,seen):
    async def submit(studio,profile,payload,*,campaign):
        assert studio is s
        seen.append((campaign['ordinal'],campaign['worker_id'],payload['parameters'],payload['id']))
        await studio.db.batch([
            ("INSERT INTO generation_batches VALUES(?,'queued')",(payload['id'],)),
            ("UPDATE gbr_cloud_campaign_items SET state='submitted',lease_until=NULL WHERE batch_id=? AND reservation=?",(payload['id'],campaign['reservation']))])
        return {'id':payload['id']}
    hosted.submit_batch=submit


def _test_matrix_zip_cartesian_and_one_at_a_time(module):
    m,_,_=module
    spec=sys.modules[m.__package__+'.campaign_spec']
    axes={'top_k':[50,100,250,500],'encoder_cfg':{'start':1,'stop':2,'step':0.5}}
    validate=lambda v:{k:float(n) for k,n in v.items()}
    assert len(spec.matrix({},axes,'cartesian',validate))==12
    assert len(spec.matrix({'top_k':50,'encoder_cfg':1},axes,'one_at_a_time',validate))==6
    assert spec.matrix({}, {'top_k':[50,100],'encoder_cfg':[1.7]},'zip',validate)==[{'top_k':50,'encoder_cfg':1.7},{'top_k':100,'encoder_cfg':1.7}]
    with unittest.TestCase().assertRaises(ValueError):spec.matrix({},axes,'zip',validate)
    with unittest.TestCase().assertRaises(ValueError):spec.axis_values({'start':0,'stop':1,'step':0})
    with unittest.TestCase().assertRaises(ValueError):spec.take_count([0]*101,[0]*100,[0]*10,1)


def _test_seeds_and_shuffle_are_deterministic(module):
    m,_,_=module
    spec=sys.modules[m.__package__+'.campaign_spec']
    plan={'inputs':['a','b'],'captions':['c'],'recipes':[{'top_k':50},{'top_k':100}],'repetitions':3,'order':'song'}
    first=[m.take_at(plan,i,'p','research') for i in range(12)]
    assert first[0][2]['encoder_seed']==first[3][2]['encoder_seed']
    assert first[0][2]['sampler_seed']!=first[1][2]['sampler_seed']
    assert m.take_at(plan,0,'p','studio')[2]['encoder_seed']!=m.take_at(plan,3,'p','studio')[2]['encoder_seed']
    plan['order']='shuffle';shuffled=[m.take_at(plan,i,'p','research') for i in range(12)]
    assert sorted(map(str,shuffled))==sorted(map(str,first))
    assert shuffled==[m.take_at(plan,i,'p','research') for i in range(12)]


def _test_worker_allowlist_and_exhaustion(module):
    m,hosted,_=module;s=Studio();seen=[]
    async def scenario():
        await seed(m,s);adapter(hosted,s,seen)
        assert not await m.feed(s,'other','workflow')
        assert not await m.feed(s,'a','wrong')
        assert await m.feed(s,'a','workflow')
        assert await m.feed(s,'b','workflow')
        assert await m.feed(s,'a','workflow')
        assert not await m.feed(s,'b','workflow')
        assert [r[0] for r in seen]==[0,1,2]
        assert len({r[3] for r in seen})==3
        assert (await m.summaries(s))[0]['state']=='active'
        await s.db.batch([("UPDATE generation_batches SET status='succeeded'",())])
        row=(await m.summaries(s))[0]
        assert row['state']=='done' and row['completed']==3 and row['pending']==0
    run(scenario())


def _test_expired_reservation_reclaimed_in_place(module):
    m,hosted,Conflict=module;s=Studio();seen=[]
    async def scenario():
        await seed(m,s,total=2)
        async def fail(*args,**kwargs):raise Conflict('Queue temporarily full')
        hosted.submit_batch=fail
        assert not await m.feed(s,'a','workflow')
        before=await s.one('SELECT * FROM gbr_cloud_campaign_items')
        assert before['ordinal']==0 and before['lease_until']==0
        # The original worker disappeared. B reclaims the same ordinal.
        adapter(hosted,s,seen)
        assert await m.feed(s,'b','workflow')
        assert seen[0][0:2]==(0,'b')
        assert seen[0][3]==before['batch_id']
        assert (await s.one('SELECT next_ordinal FROM gbr_cloud_campaigns'))['next_ordinal']==1
    run(scenario())


def _test_stop_fences_queued_work_and_pending_reservations(module):
    m,hosted,Conflict=module;s=Studio();seen=[]
    async def scenario():
        await seed(m,s);adapter(hosted,s,seen)
        assert await m.feed(s,'a','workflow')
        batch=seen[0][3]
        await s.db.batch([("INSERT INTO generation_runs(id,batch_id,status,completed_at) VALUES('run',?,'running',NULL)",(batch,)),
            ("INSERT INTO gbr_cloud_generation_queue(run_id,batch_id,worker_id,lease,lease_until,error) VALUES('run',?,'a','token',?,NULL)",(batch,time.time()+60)),
            ("INSERT INTO generation_attempts(run_id,status,completed_at,error) VALUES('run','running',NULL,NULL)",())])
        async def fail(*args,**kwargs):raise Conflict('Queue temporarily full')
        hosted.submit_batch=fail
        assert not await m.feed(s,'b','workflow')
        assert await s.one('SELECT 1 FROM gbr_cloud_generation_queue q WHERE '+m.CLAIM_ALLOWED,('a',))
        assert not await s.one('SELECT 1 FROM gbr_cloud_generation_queue q WHERE '+m.CLAIM_ALLOWED,('other',))
        await m.stop(s,'plan')
        assert not await s.one('SELECT 1 FROM gbr_cloud_generation_queue q WHERE '+m.ACTIVE_ALLOWED)
        assert not await m.feed(s,'b','workflow')
        assert (await s.one("SELECT status FROM generation_runs WHERE id='run'"))['status']=='cancelled'
        assert (await s.one("SELECT state FROM gbr_cloud_campaign_items WHERE ordinal=1"))['state']=='cancelled'
    run(scenario())


def _test_research_publication_guard_and_invalidation(module):
    m,_,_=module;s=Studio()
    async def scenario():
        await seed(m,s,total=1)
        await s.db.batch([("INSERT INTO generations VALUES('research','a1'),('normal','a2')",()),
            ("INSERT INTO gbr_cloud_research_results VALUES('research','plan',0)",())])
        assert await s.one("SELECT 1 FROM gbr_research_changes WHERE audio_id='a1'")
        with unittest.TestCase().assertRaises(sqlite3.IntegrityError):
            await s.db.batch([("INSERT INTO publishing_selection VALUES('research','selected')",())])
        with unittest.TestCase().assertRaises(sqlite3.IntegrityError):
            await s.db.batch([("INSERT INTO gbr_cloud_pending_publish VALUES('research')",())])
        await s.db.batch([("INSERT INTO publishing_selection VALUES('normal','selected')",()),
            ("INSERT INTO publishing_selection VALUES('research','not_selected')",())])
        with unittest.TestCase().assertRaises(sqlite3.IntegrityError):
            await s.db.batch([("UPDATE publishing_selection SET status='published' WHERE generation_id='research'",())])
    run(scenario())


def _test_actual_worker_claim_and_lease_fencing(module):
    m,_,Conflict=module;s=Studio()
    spec=importlib.util.spec_from_file_location(m.__package__+'.hosted_generation',CLOUD/'hosted_generation.py')
    hosted=importlib.util.module_from_spec(spec);sys.modules[spec.name]=hosted;spec.loader.exec_module(hosted)
    async def scenario():
        await seed(m,s,total=1);workflow='a'*64
        await s.db.batch([("UPDATE gbr_cloud_campaigns SET workflow_sha256=?,next_ordinal=1",(workflow,)),
            ("INSERT INTO gbr_cloud_campaign_items(campaign_id,ordinal,batch_id,state) VALUES('plan',0,'batch','submitted')",()),
            ("INSERT INTO generation_batches VALUES('batch','queued')",()),
            ("INSERT INTO generation_runs(id,batch_id,status,template_sha256,effective_json,source_sha256,title,song_id,variant_id) VALUES('run','batch','queued',?,'{\"top_k\":500}','source','Test','song','1')",(workflow,)),
            ("INSERT INTO gbr_cloud_generation_queue(run_id,batch_id) VALUES('run','batch')",())])
        ref=await m.put_json(s.bucket,{'workflow':{'sha256':workflow},'parameters':{'top_k':500}})
        await s.db.batch([("INSERT INTO gbr_cloud_generation_batches VALUES('batch','simon',0,'song',NULL,?,?)",(time.time(),json.dumps(ref)))])
        request={'workflow_sha256':workflow,'gpu':'Test GPU','parameter_schema':2}
        assert (await hosted.claim(s,'other',request,allow_feed=False))['job'] is None
        first=(await hosted.claim(s,'a',request,allow_feed=False))['job']
        assert first['run_id']=='run' and first['parameters']['top_k']==500
        assert (await hosted.leased(s,'run','a',first['lease']))[0]['worker_id']=='a'
        assert (await hosted.claim(s,'b',request,allow_feed=False))['job'] is None
        await s.db.batch([("UPDATE gbr_cloud_generation_queue SET lease_until=0",())])
        second=(await hosted.claim(s,'b',request,allow_feed=False))['job']
        assert second['run_id']==first['run_id'] and second['lease']!=first['lease']
        assert (await s.one("SELECT status FROM generation_attempts WHERE id=?",(first['attempt_id'],)))['status']=='interrupted'
        with unittest.TestCase().assertRaises(Conflict):await hosted.leased(s,'run','a',first['lease'])
        await m.stop(s,'plan')
        with unittest.TestCase().assertRaises(Conflict):await hosted.leased(s,'run','b',second['lease'])
    run(scenario())


class CampaignTests(unittest.TestCase):
    def test_actual_worker_claim_and_lease_fencing(self):
        with patch.dict(sys.modules), module() as fixture:
            _test_actual_worker_claim_and_lease_fencing(fixture)

    def test_matrix_zip_cartesian_and_one_at_a_time(self):
        with patch.dict(sys.modules), module() as fixture:
            _test_matrix_zip_cartesian_and_one_at_a_time(fixture)
    def test_seeds_and_shuffle_are_deterministic(self):
        with patch.dict(sys.modules), module() as fixture:
            _test_seeds_and_shuffle_are_deterministic(fixture)
    def test_worker_allowlist_and_exhaustion(self):
        with patch.dict(sys.modules), module() as fixture:
            _test_worker_allowlist_and_exhaustion(fixture)
    def test_expired_reservation_reclaimed_in_place(self):
        with patch.dict(sys.modules), module() as fixture:
            _test_expired_reservation_reclaimed_in_place(fixture)
    def test_stop_fences_queued_work_and_pending_reservations(self):
        with patch.dict(sys.modules), module() as fixture:
            _test_stop_fences_queued_work_and_pending_reservations(fixture)
    def test_research_publication_guard_and_invalidation(self):
        with patch.dict(sys.modules), module() as fixture:
            _test_research_publication_guard_and_invalidation(fixture)


if __name__=='__main__':unittest.main()
