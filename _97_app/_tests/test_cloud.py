"""Cloud edits, atomic pickup, disconnected processors and private media access."""
import asyncio
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import time
import threading

import pytest

ROOT=Path(__file__).resolve().parents[2]
for directory in [ROOT,ROOT/'_97_app',ROOT/'_01_writing',ROOT/'_04_preparation',ROOT/'_98_database',ROOT/'_03_review/_generation_review']:
    sys.path.insert(0,str(directory))
from _gbr_cloud.api import create_app
from _gbr_cloud.auth import password_hash
from _gbr_cloud.core import CloudStudio,Conflict
from _gbr_cloud.codec import canonical,pack,unpack
from _gbr_render_policy import requirements,assess
from _gbr_preparation.editorial import lyric_words,position_lyrics
from _gbr_preparation.mastering import DEFAULT_MIX


class Database:
    def __init__(self,path):
        self.connection=sqlite3.connect(path,check_same_thread=False)
        self.lock=threading.RLock()
        self.connection.row_factory=sqlite3.Row
        self.connection.execute('PRAGMA foreign_keys=ON')
    async def all(self,sql,args=()):
        with self.lock, self.connection:return [dict(r) for r in self.connection.execute(sql,args)]
    async def batch(self,statements):
        with self.lock, self.connection:
            for sql,args in statements:self.connection.execute(sql,args)


class Bucket:
    def __init__(self):self.files={}
    async def put(self,key,raw,mime):self.files[key]=bytes(raw)
    async def delete(self,key):self.files.pop(key,None)
    async def object_size(self,key):return len(self.files[key]) if key in self.files else None
    async def read(self,key,limit):
        raw=self.files[key]
        if len(raw)>limit:raise ValueError('Object too large')
        return raw
    async def chunks(self,key,start,length):yield self.files[key][start:start+length]
    async def write_stream(self,key,stream,size,digest,mime):
        raw=b''.join([block async for block in stream])
        if len(raw)!=size or digest is not None and hashlib.sha256(raw).hexdigest()!=digest:raise ValueError('Upload checksum or size mismatch')
        self.files[key]=raw
        return hashlib.sha256(raw).hexdigest()
    async def copy_from(self,source,source_key,key,mime,digest):self.files[key]=source.files[source_key]
    async def read_version(self,key,limit):
        raw=self.files.get(key)
        return (raw,hashlib.sha256(raw).hexdigest()) if raw else (None,None)
    async def compare_put(self,key,raw,etag):
        _,previous=await self.read_version(key,10000000)
        if previous!=etag:return False
        self.files[key]=raw;return True


def run(awaitable):return asyncio.run(awaitable)


@pytest.fixture
def cloud(tmp_path,*,audio_bytes=b'example audio bytes'):
    from _gbr_database.initialize import initialize
    path=tmp_path/'cache.sqlite3';initialize(path)
    db=Database(path)
    db.connection.executescript((ROOT/'_04_preparation/../_98_database/_gbr_database/processing.sql').read_text())
    db.connection.executescript('CREATE TABLE _gbr_payload_refs(table_name TEXT,row_id INTEGER,column_name TEXT,reference_json TEXT,PRIMARY KEY(table_name,row_id,column_name));')
    db.connection.executescript((ROOT/'_97_app/_gbr_cloud/schema.sql').read_text())
    bucket=Bucket();core=CloudStudio(db,bucket)
    now='2026-12-06T19:00:00Z'
    db.connection.execute("INSERT INTO songs VALUES('song','Example','Rock',NULL)")
    db.connection.execute("INSERT INTO audio(id,pcm_sha256,duration,sample_rate,channels,created_at) VALUES('audio',?,10,48000,2,?)",('b'*64,now))
    db.connection.execute("INSERT INTO generations(id,audio_id,song_id,metadata_key,original_filename,original_directory,created_at) VALUES('generation','audio','song','meta','source.flac','original',?)",(now,))
    db.connection.execute("INSERT INTO publishing_selection(generation_id,status,updated_at) VALUES('generation','selected',?)",(now,));db.connection.commit()
    words=position_lyrics(lyric_words('hello world\n(backing vocal)'),10)
    document={'version':1,'segments':[{'id':'a'*32,'kind':'audio','start':0,'end':10,'mode':'normal','gain_db':0,'effects':[],'label':'Original'}],
              'sounds':[],'words':words,'approved':True,'language':'en','artwork_id':None,'stem_task_id':None,
              'mix':{**DEFAULT_MIX,'limiter_db':-1},'lighting':{'sensitivity':1,'cues':[]}}
    raw=audio_bytes;digest=hashlib.sha256(raw).hexdigest()
    run(bucket.put('source',raw,'audio/flac'));run(core.register_object(digest,'source',len(raw),'audio/flac'))
    payload={'recording':{'generation_id':'generation','audio_id':'audio','title':'Example'},
             'source':{'sha256':digest,'size':len(raw),'duration':10,'sample_rate':48000,'channels':2},
             'song':{'project':document,'input_artifact_id':None,'lyrics_sha256':'c'*64},
             'assets':[],'records':[],'waveform':{'format':'gbr-waveform-v2','source_sha256':digest,'duration':10,'sample_rate':48000,'channels':2,'peak_step':1,'peaks':[[[-.1,.1],[-.1,.1]]]*10,'snap_points':[]},
             'editorial':{'words':words,'approved':True,'language':'en','duration':10,'sensitivity':1,'sections':[],'features':None,'lyric_task_id':None},
             'yaml':{'metadata':{'title':'Example','language':'en','lyrics':'hello world\n(backing vocal)'},'yaml':'title: Example\nlanguage: en\n','sha256':'c'*64}}
    run(core.ingest(payload))
    yield core,payload
    db.connection.close()


def save(core):
    value=run(core.project('generation'))
    return run(core.save_project('generation',{'parent_revision_id':value['revision_id'],'source_sha256':value['source_sha256'],'input_artifact_id':None,'project':value['project']}))


def test_bookmark_sync_keeps_recording_editable_and_private(cloud):
    from _gbr_cloud.publication import options

    core,payload=cloud
    run(core.db.batch([("""INSERT INTO generations(id,audio_id,song_id,metadata_key,original_filename,original_directory,created_at)
        SELECT 'bookmark',audio_id,song_id,'bookmark-meta','bookmark.flac',original_directory,created_at
        FROM generations WHERE id='generation'""",())]))
    payload=deepcopy(payload)
    payload['recording']['generation_id']='bookmark'
    run(core.ingest(payload,bookmark=True))
    assert run(core.one("SELECT status FROM publishing_selection WHERE generation_id='bookmark'")) is None
    assert all(row['generation_id']!='bookmark' for row in run(core.projects())['projects'])
    draft=next(row for row in run(core.projects('bookmark',flagged_only=False))['projects'] if row['generation_id']=='bookmark')
    assert draft['ready'] and draft['bookmarked'] and draft['status']=='not_selected'
    assert run(core.projects(published=True,flagged_only=False))['projects']==[]
    current=run(core.project('bookmark'))
    current['project']['words'][0]['censor_override']='never'
    saved=run(core.save_project('bookmark',{'parent_revision_id':None,'source_sha256':current['source_sha256'],
        'input_artifact_id':None,'project':current['project']}))
    assert saved['revision_id'] and saved['project']['words'][0]['censor_override']=='never'
    with pytest.raises(ValueError,match='Flag this recording'):
        run(options(core,'bookmark',{}))
    with pytest.raises(Conflict):
        run(core.ingest(payload,bookmark=True))


def device(core,name='Laptop',low=False):
    token=name+'-secret';identifier=name.lower()
    capabilities={'capabilities':['audio_render'],'memory_available_bytes':1024**3 if low else 8*1024**3,
                  'scratch_available_bytes':10*1024**3,'audio_realtime_factor':.5 if low else 4}
    run(core.db.batch([('INSERT INTO gbr_cloud_devices(id,name,token_sha256,capabilities_json,last_seen) VALUES(?,?,?,?,?)',
                        (identifier,name,hashlib.sha256(token.encode()).hexdigest(),canonical(capabilities),time.time()))]))
    return identifier,token


def test_releases_bounded_browser_focus_and_filters(cloud):
    core,payload=cloud
    # Equal dates/titles exercise the cursor tie-breaker; also include an
    # unuploaded flagged recording and a private bookmark.
    for gid in ('a-release','b-release','private-bookmark','published-release'):
        run(core.db.batch([("""INSERT INTO generations(id,audio_id,song_id,metadata_key,original_filename,original_directory,created_at)
            SELECT ?,audio_id,song_id,?,original_filename,original_directory,created_at FROM generations WHERE id='generation'""",(gid,gid+'-meta'))]))
        if gid!='private-bookmark':
            run(core.db.batch([("INSERT INTO publishing_selection(generation_id,status,updated_at) VALUES(?,?,?)",
                (gid,'published' if gid=='published-release' else 'selected','2026-12-06'))]))
        else:
            bookmarked=deepcopy(payload);bookmarked['recording']['generation_id']=gid
            run(core.ingest(bookmarked,bookmark=True))
    for order in ('az','za','new','old'):
        cursor='';ids=[]
        for _ in range(4):
            page=run(core.projects(paged=True,order=order,limit=1,page_cursor=cursor))
            assert len(page['projects'])==1
            ids.append(page['projects'][0]['generation_id'])
            cursor=page['next_cursor']
            if not cursor:break
        assert len(ids)==len(set(ids))==3 and set(ids)=={'a-release','b-release','generation'}
        assert cursor is None
    page=run(core.projects(paged=True,search='a release'))
    assert [r['generation_id'] for r in page['projects']]==['a-release']
    assert not page['projects'][0]['ready']
    assert not run(core.projects(paged=True,search='no such title'))['projects']
    assert [r['generation_id'] for r in run(core.projects(published=True,paged=True))['projects']]==['published-release']
    bookmark=run(core.projects(paged=True,flagged_only=False,bookmark_filter='all'))['projects']
    assert [r['generation_id'] for r in bookmark]==['private-bookmark']
    assert not run(core.projects('private-bookmark',focused_only=True))['projects']
    focused=run(core.projects('private-bookmark',flagged_only=False,focused_only=True))['projects']
    assert len(focused)==1 and focused[0]['ready']
    # An unassigned/scoped collaborator must not acquire private access.
    assert not run(core.projects(paged=True,flagged_only=False,member='unassigned'))['projects']
    assert not run(core.projects('generation',focused_only=True,member='unassigned'))['projects']
    run(core.db.batch([("UPDATE generations SET generation_timestamp='2000-01-01T00:00:00Z'",()),
        ("UPDATE generations SET generation_timestamp=datetime('now','-2 hours') WHERE id='b-release'",())]))
    assert [r['generation_id'] for r in run(core.projects(paged=True,age=1))['projects']]==['b-release']
    assert run(core.projects(paged=True,order='new',limit=1))['projects'][0]['generation_id']=='b-release'
    assert run(core.projects(paged=True,order='old',limit=1))['projects'][0]['generation_id']!='b-release'
    with pytest.raises(ValueError,match='cursor'):
        run(core.projects(paged=True,page_cursor='invalid'))
    with pytest.raises(ValueError,match='filters'):
        run(core.projects(paged=True,limit=61))


def test_shared_project_conflict_preserves_word_attributes_and_original(cloud):
    core,payload=cloud;original=deepcopy(payload['song']['project']);value=save(core)
    before=deepcopy(value['project']);changed=deepcopy(before)
    changed['words'][0]['parts']=[{'text':'hel','start':0,'end':.7},{'text':'lo','start':.7,'end':1}]
    changed['words'][0]['censor_override']='never';changed['words'][0]['start']+=.01
    result=run(core.save_project('generation',{'parent_revision_id':value['revision_id'],'source_sha256':value['source_sha256'],'input_artifact_id':None,'project':changed}))
    assert result['project']['words'][0]['parts']==changed['words'][0]['parts']
    assert result['project']['words'][0]['censor_override']=='never'
    assert all(w['backing'] for w in result['project']['words'][2:])
    with pytest.raises(Conflict):run(core.save_project('generation',{'parent_revision_id':value['revision_id'],'source_sha256':value['source_sha256'],'input_artifact_id':None,'project':before}))
    assert run(core.project('generation',value['revision_id']))['project']==before
    assert 'parts' not in payload['song']['project']['words'][0]
    assert payload['song']['project']==original


def test_deferred_manual_work_never_starts_until_explicit_start(cloud):
    core,_=cloud;value=save(core);identifier,_=device(core)
    queued=run(core.enqueue('generation','mix_master',{'song_project_id':value['revision_id'],'pickup':'manual'}))
    assert run(core.claim(identifier))['task'] is None
    assert run(core.task(queued['id']))['status']=='waiting'
    run(core.dispatch_action(queued['id'],'start',{}))
    assert run(core.claim(identifier))['task']['id']==queued['id']


def test_low_power_machine_is_advised_not_silently_used(cloud):
    core,_=cloud;value=save(core);identifier,_=device(core,low=True)
    queued=run(core.enqueue('generation','mix_master',{'song_project_id':value['revision_id']}))
    assert run(core.claim(identifier))['task'] is None
    run(core.dispatch_action(queued['id'],'start',{'allow_low_power':True}))
    assert run(core.claim(identifier))['task']['id']==queued['id']


def test_worker_queue_pins_jobs_and_prioritises_valid_requests(cloud):
    core,_=cloud; revision=save(core)['revision_id']
    first,_=device(core,'Dorne'); second,_=device(core,'Spare',low=True)
    preview=run(core.enqueue('generation','mix_preview',{'song_project_id':revision}))
    master=run(core.enqueue('generation','mix_master',{'song_project_id':revision,'pickup':'manual'}))
    with pytest.raises(ValueError,match='Allow low-power'):
        run(core.schedule(master['id'],{'worker_id':second,'priority':2}))
    run(core.schedule(master['id'],{'worker_id':second,'priority':2,'allow_low_power':True}))
    jobs=run(core.worker_queue())['jobs']
    assert jobs[0]['id']==master['id'] and jobs[0]['target_worker_id']==second
    assert jobs[0]['pickup']=='automatic' and jobs[0]['priority']==2
    assert run(core.claim(first))['task']['id']==preview['id']
    assert run(core.claim(second))['task']['id']==master['id']
    with pytest.raises(Conflict,match='Only waiting jobs'):
        run(core.schedule(master['id'],{'worker_id':first}))


def test_cloud_priority_changes_the_next_claim_on_one_worker(cloud):
    core,_=cloud; revision=save(core)['revision_id']; worker,_=device(core)
    older=run(core.enqueue('generation','mix_master',{'song_project_id':revision}))
    urgent=run(core.enqueue('generation','mix_preview',{'song_project_id':revision}))
    run(core.schedule(urgent['id'],{'priority':2}))
    assert run(core.claim(worker))['task']['id']==urgent['id']
    assert run(core.task(older['id']))['status']=='waiting'

def test_heavy_work_reserves_fast_worker_and_reports_completed_attempts(cloud):
    core,_=cloud;version=save(core)['revision_id']
    spare,_=device(core,'Always on');fast,_=device(core,'Dorne')
    for identifier,cores,speed,fallback in ((spare,4,2,True),(fast,16,12,False)):
        run(core.heartbeat(identifier,{'capabilities':['audio_render','lyric_alignment'],'cpu_name':'Test CPU','cpu_cores':cores,
            'ram_total_bytes':32*2**30,'memory_available_bytes':20*2**30,'scratch_available_bytes':20*2**30,
            'audio_realtime_factor':speed,'fallback_only':fallback}))
    preview=run(core.enqueue('generation','mix_preview',{'song_project_id':version}))
    heavy=run(core.enqueue('generation','lyric_alignment',{'song_project_id':version}))
    light_task=run(core.claim(spare))['task'];assert light_task['id']==preview['id']
    heavy_task=run(core.claim(fast))['task'];assert heavy_task['id']==heavy['id']
    run(core.fail(light_task['id'],spare,light_task['lease'],'test interruption'))
    timing=run(core.worker_timings())[0]
    assert timing['name']=='Always on' and timing['kind']=='mix_preview' and timing['runs']==1 and timing['completed']==0
    assert timing['hardware_id']!='unknown' and timing['mean_queue_seconds']>=0


def test_diffusion_requires_reported_gpu_even_with_low_power_permission():
    from _gbr_render_policy import assess,requirements
    required=requirements('video_clip',{'segments':[]},{'duration':12})
    worker={'capabilities':['video_generate'],'memory_available_bytes':32*2**30,'scratch_available_bytes':32*2**30}
    assert required['gpu_required'] and not assess(worker,required)['eligible']
    assert assess({**worker,'gpu':{'name':'A40','vram_bytes':48*2**30}},required)['eligible']


@pytest.mark.parametrize("expired_lease",[0,None])
def test_claim_is_exclusive_and_expired_worker_cannot_complete(cloud,expired_lease):
    core,_=cloud;value=save(core);first,_=device(core);second,_=device(core,'Desktop')
    queued=run(core.enqueue('generation','mix_master',{'song_project_id':value['revision_id']}))
    task=run(core.claim(first))['task'];assert run(core.claim(second))['task'] is None
    run(core.db.batch([('UPDATE gbr_cloud_dispatch SET lease_until=? WHERE task_id=?',(expired_lease,task['id']))]))
    retry=run(core.claim(second))['task'];assert retry['id']==task['id'] and retry['lease']!=task['lease']
    with pytest.raises(Conflict):run(core.complete(task['id'],first,task['lease'],{'assets':[]}))
    assert run(core.task(queued['id']))['status']=='running'


def test_simultaneous_claims_from_same_device_are_atomic(cloud):
    from concurrent.futures import ThreadPoolExecutor
    core,_=cloud;value=save(core);identifier,_=device(core)
    queued=run(core.enqueue('generation','mix_master',{'song_project_id':value['revision_id']}))
    original_batch=core.db.batch
    claim_barrier=threading.Barrier(2,timeout=10)

    async def competing_batch(statements):
        # Force both dispatch requests to reach the guarded write with the
        # same waiting snapshot, rather than just scheduling them sequentially.
        if any(sql.startswith('INSERT INTO gbr_cloud_worker_runs') for sql,_ in statements):
            claim_barrier.wait()
        return await original_batch(statements)

    core.db.batch=competing_batch
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda _:run(core.claim(identifier)),range(2)))
    finally:core.db.batch=original_batch
    tasks=[result['task'] for result in results if result['task']]
    assert len(tasks)==1 and tasks[0]['id']==queued['id']
    assert len(run(core.db.all('SELECT * FROM gbr_cloud_worker_runs WHERE task_id=?',(queued['id'],))))==1


def test_expired_render_of_superseded_timeline_is_never_reassigned(cloud):
    core,_=cloud;value=save(core);first,_=device(core);second,_=device(core,'Spare')
    job=run(core.enqueue('generation','mix_master',{'song_project_id':value['revision_id']}))
    task=run(core.claim(first))['task']
    changed=deepcopy(value['project']);changed['mix']['gain_db']=-3
    newer=run(core.save_project('generation',{'parent_revision_id':value['revision_id'],'source_sha256':value['source_sha256'],'input_artifact_id':None,'project':changed}))
    run(core.db.batch([('UPDATE gbr_cloud_dispatch SET lease_until=0 WHERE task_id=?',(task['id'],)),('UPDATE gbr_cloud_devices SET last_seen=0 WHERE id=?',(first,))]))
    updated=run(core.enqueue('generation','mix_master',{'song_project_id':newer['revision_id']}))
    picked=run(core.claim(second))['task']
    assert picked['id']==updated['id'] and run(core.task(job['id']))['status']=='cancelled'
    assert run(core.one("SELECT status FROM gbr_cloud_worker_runs WHERE task_id=?",(job['id'],)))['status']=='interrupted'
    with pytest.raises(Conflict):run(core.complete(job['id'],first,task['lease'],{'assets':[]}))


def test_new_edit_blocks_old_render_from_becoming_current_master(cloud):
    core,_=cloud;value=save(core);identifier,_=device(core)
    queued=run(core.enqueue('generation','mix_master',{'song_project_id':value['revision_id']}))
    task=run(core.claim(identifier))['task']
    changed=deepcopy(value['project']);changed['mix']['gain_db']=-3
    run(core.save_project('generation',{'parent_revision_id':value['revision_id'],'source_sha256':value['source_sha256'],'input_artifact_id':None,'project':changed}))
    with pytest.raises(Conflict):run(core.complete(task['id'],identifier,task['lease'],{'assets':[]}))
    assert run(core.task(task['id']))['status']=='cancelled'


def test_payload_corruption_and_size_bombs_are_rejected():
    ref,data=pack(b'lyrics'*1000)
    assert unpack(data,ref)=='lyrics'*1000
    with pytest.raises(ValueError):unpack(data,{**ref,'sha256':'0'*64})
    with pytest.raises(ValueError):unpack(data,{**ref,'size_bytes':10})


def test_media_auth_ranges_and_revoked_device(cloud):
    from fastapi.testclient import TestClient
    core,payload=cloud;identifier,token=device(core)
    app=create_app(core.db,core.bucket,secret='test-secret',password=password_hash('test-password-only'))
    with TestClient(app,base_url='https://studio.test') as client:
        assert client.get('/api/preparation/audio/generation').status_code==401
        headers={'Authorization':'Bearer '+token,'Range':'bytes=0-6'}
        response=client.get('/api/preparation/audio/generation',headers=headers)
        assert response.status_code==206 and response.content==b'example'
        assert response.headers['content-range'].startswith('bytes 0-6/')
        run(core.db.batch([('UPDATE gbr_cloud_devices SET revoked=1 WHERE id=?',(identifier,))]))
        assert client.get('/api/preparation/audio/generation',headers=headers).status_code==401


def test_pair_code_is_single_use_and_worker_cannot_pair_others(cloud):
    from fastapi.testclient import TestClient
    core,_=cloud;app=create_app(core.db,core.bucket,secret='test',password=password_hash('test-password-only'))
    with TestClient(app,base_url='https://studio.test') as client:
        assert client.post('/api/cloud/login',json={'password':'test-password-only'}).status_code==403
        assert client.post('/api/cloud/login',json={'password':'test-password-only'},headers={'Origin':'https://studio.test'}).status_code==200
        code=client.post('/api/cloud/admin/pair',json={},headers={'Origin':'https://studio.test'}).json()['code']
        client.cookies.clear()
        enrolled=client.post('/api/cloud/enrol',json={'code':code,'name':'Laptop'})
        assert enrolled.status_code==200
        assert client.post('/api/cloud/enrol',json={'code':code}).status_code==403
        assert client.post('/api/cloud/admin/pair',json={},headers={'Authorization':'Bearer '+enrolled.json()['token']}).status_code==403


def test_collaborator_only_sees_shared_takes_for_assigned_tracks(cloud):
    from fastapi.testclient import TestClient
    from _gbr_cloud.auth import account_password_hash

    core,payload=cloud
    _,token=device(core)
    origin='https://studio.test'
    owner_headers={'Origin':origin}
    device_headers={'Authorization':'Bearer '+token}
    app=create_app(core.db,core.bucket,secret='test',password=password_hash('test-password-only'))
    score={'audio_quality':4,'composition':5,'consistency':3,'realism':4}
    with TestClient(app,base_url=origin,headers=owner_headers) as owner, TestClient(app,base_url=origin,headers=owner_headers) as member:
        assert owner.post('/api/cloud/login',json={'password':'test-password-only'}).json()['role']=='owner'
        # Alex's existing credentials start in the roster without a reset.
        run(core.db.batch([('INSERT INTO gbr_cloud_accounts VALUES(?,?)',('alex',run(account_password_hash('legacy-alex-password'))))]))
        with TestClient(app,base_url=origin,headers=owner_headers) as alex:
            assert alex.post('/api/cloud/login',json={'username':'Alex','password':'legacy-alex-password'}).json()['role']=='studio'
            assert alex.get('/api/cloud/admin/users').status_code==403
        settings={'username':'Esther','display_name':'Esther','tracks':['11'],'permissions':['review','flag','prepare','generate']}
        assert owner.post('/api/cloud/admin/users',json=settings).status_code==200
        invitation=owner.post('/api/cloud/admin/users/esther/invite',json={}).json()
        setup={'username':invitation['login'],'code':invitation['code'],'password':'fixture-esther-password'}
        assert member.post('/api/cloud/setup-account',json=setup).json()['configured']
        assert member.post('/api/cloud/setup-account',json=setup).status_code==403
        assert member.post('/api/cloud/login',json=setup).json()['role']=='scoped'
        assert member.get('/api/cloud/admin/users').status_code==403
        assert member.get('/api/controller/status').status_code==403
        assert member.get('/api/cloud/worker-queue').status_code==403
        assert member.get('/api/preparation/audio/generation').status_code==404

        shared,hidden,other='1'*64,'2'*64,'3'*64
        for gid,key in [(shared,'11'),(hidden,'11'),(other,'12')]:
            take=deepcopy(payload)
            take['recording'].update(generation_id=gid,song_key=key,title='Track '+key)
            take['yaml']['metadata']['song_id']=key
            take['yaml']['metadata']['caption']='Original caption for '+gid
            take['records']=[{'table':'generations','values':{'id':gid,'audio_id':'audio','song_id':'song',
                'metadata_key':gid,'original_filename':'source.flac','original_directory':'Cloud Review',
                'created_at':'2026-12-17T00:00:00Z'}}]
            assert member.post('/api/collaboration/ingest',json=take).status_code==403
            receipt=owner.post('/api/collaboration/ingest',headers=device_headers,json=take)
            assert receipt.json()['source_sha256']==payload['source']['sha256'],receipt.text
        prefix='/api/collaboration/takes/'
        assert member.get('/api/collaboration/takes').json()['takes']==[]
        for gid in (shared,other):assert owner.post(prefix+gid+'/share',json={'shared':True}).status_code==200
        takes=member.get('/api/collaboration/takes')
        assert [r['generation_id'] for r in takes.json()['takes']]==[shared]
        assert takes.headers['cache-control']=='private, no-store' and 'x-gbr-offline' not in takes.headers
        stream=member.get(prefix+shared+'/audio',headers={'Range':'bytes=0-6'})
        assert stream.status_code==206 and stream.content==b'example'
        assert member.head(prefix+shared+'/audio').headers['content-length']==str(payload['source']['size'])
        assert member.get(prefix+hidden+'/audio').status_code==member.get(prefix+other+'/audio').status_code==404
        assert member.get(prefix+shared+'/waveform').json()['peaks']==payload['waveform']['peaks']
        assert member.get(prefix+other+'/waveform').status_code==404
        assert member.get(prefix+shared+'/caption').json()=={'caption':'Original caption for '+shared}
        assert member.get(prefix+other+'/caption').status_code==404
        assert member.get(prefix+hidden+'/caption').status_code==404
        assert owner.post(prefix+shared+'/flag',json={}).status_code==400
        state={'field':'bookmarked','enabled':True}
        assert member.post(prefix+other+'/queue',json=state).status_code==404
        assert member.post(prefix+shared+'/queue',json=state).json()=={'bookmarked':True}
        assert member.get('/api/collaboration/takes?queue=bookmarked').json()['takes'][0]['generation_id']==shared
        assert owner.get('/api/collaboration/takes?queue=bookmarked').json()['takes']==[]
        marker={'id':'a'*32,'seconds':1.5,'category':'glitch'}
        defects={'revision':0,'completed':True,'markers':[marker]}
        assert member.post(prefix+other+'/defects',json=defects).status_code==404
        assert member.post(prefix+shared+'/defects',json=defects).json()['revision']==1
        assert member.post(prefix+shared+'/defects',json=defects).status_code==409
        assert member.get(prefix+shared+'/defects').json()=={**defects,'revision':1}
        assert owner.get(prefix+shared+'/defects').json()['markers']==[]
        assert member.get('/api/preparation/audio/'+shared,params={'artifact':'cloud-source-'+other}).status_code==404
        assert member.get('/api/preparation/artifacts/cloud-source-'+other).status_code==404
        assert member.get('/api/preparation/projects?flagged_only=false').json()['projects']==[]
        assert member.get('/api/preparation/projects/'+shared+'/identity').status_code==403
        assert member.post(prefix+shared+'/share',json={'shared':False}).status_code==403
        assert owner.post(prefix+shared+'/review',json={**score,'note':'Curator notes'}).status_code==200
        assert member.get('/api/preparation/projects?flagged_only=false').json()['projects'][0]['generation_id']==shared
        assert member.get('/api/collaboration/takes').json()['takes'][0]['review'] is None
        review=member.post(prefix+shared+'/review',json={**score,'note':'Keep this one'})
        assert review.json()['revision']==1
        assert member.post(prefix+shared+'/review',json=score).status_code==409
        assert member.get(prefix+shared+'/feedback').status_code==403
        assert {r['note'] for r in owner.get(prefix+shared+'/feedback').json()['reviews']}=={'Curator notes','Keep this one'}
        label={'enabled':True}
        assert member.post(prefix+shared+'/flag',json={}).status_code==403
        assert member.post(prefix+other+'/label-flag',json=label).status_code==404
        assert member.post(prefix+hidden+'/label-flag',json=label).status_code==404
        assert member.get('/api/collaboration/takes?queue=label').status_code==403
        assert member.post(prefix+shared+'/label-flag',json=label).json()=={'label_flagged':True}
        assert member.post(prefix+shared+'/label-flag',json=label).json()=={'label_flagged':True}
        assert member.get('/api/collaboration/takes').json()['takes'][0]['label_flagged']
        assert member.get('/api/collaboration/takes').json()['takes'][0]['label_reviewers']==[]
        recommendations=owner.get('/api/collaboration/takes?queue=label').json()
        assert recommendations['label_queue_count']==1
        row,=recommendations['takes']
        assert row['generation_id']==shared and row['publication_status']=='not_selected'
        assert row['label_reviewers']==['Esther']
        assert member.post(prefix+shared+'/label-handled',json={}).status_code==403
        assert member.post(prefix+shared+'/label-flag',json={'enabled':False}).json()=={'label_flagged':False}
        assert owner.get('/api/collaboration/takes?queue=label').json()['takes']==[]
        assert member.post(prefix+shared+'/label-flag',json=label).is_success
        assert owner.post(prefix+shared+'/label-handled',json={}).is_success
        assert owner.get('/api/collaboration/takes?queue=label').json()['takes']==[]
        assert member.post(prefix+shared+'/label-flag',json=label).is_success
        assert owner.post(prefix+shared+'/flag',json={}).json()['updated']
        assert member.post(prefix+shared+'/label-flag',json=label).json()=={'label_flagged':True}
        row,=owner.get('/api/collaboration/takes?queue=label').json()['takes']
        assert row['publication_status']=='selected' and row['label_reviewers']==['Esther']
        assert owner.post(prefix+shared+'/label-handled',json={}).is_success
        assert owner.get('/api/collaboration/takes?queue=label').json()['takes']==[]
        assert member.post('/api/releases/projects/'+shared+'/finish',json={}).status_code==403
        prepare='/api/preparation/projects/'+shared+'/song-project'
        source=member.get(prepare).json()
        saved=member.post(prepare,json={'project':source['project'],'parent_revision_id':None,'source_sha256':source['source_sha256'],'input_artifact_id':None})
        assert saved.json()['revision_id'],saved.text
        assert owner.post(prefix+shared+'/share',json={'shared':False}).status_code==200
        assert member.get(prepare).status_code==404
        assert owner.post(prefix+shared+'/share',json={'shared':True}).status_code==200

        poll='/api/controller/poll'
        snapshot={'inputs':[{'song_key':str(key),'file':f'{key}.yaml','title':'Track '+str(key),'version':'Main'} for key in (11,12)]}
        assert owner.post(poll,headers=device_headers,json={'snapshot':snapshot}).status_code==200
        newer=[*snapshot['inputs'],{'song_key':'113','variant_id':'1','file':'shesupply.yaml','title':'SheSupply','version':'Main'}]
        assert member.post('/api/controller/catalogue',json={'inputs':newer}).status_code==403
        assert owner.post('/api/controller/catalogue',headers=device_headers,json={'inputs':newer}).json()['count']==3
        assert owner.post(poll,headers=device_headers,json={'snapshot':{'inputs':[]}}).status_code==200
        assert {'id':'113','title':'SheSupply'} in owner.get('/api/cloud/admin/users').json()['tracks']
        choices=member.get('/api/collaboration/generation').json()['inputs']
        assert [row['title'] for row in choices]==['Track 11']
        for identifier in ('4'*32,'5'*32):
            queued=member.post('/api/collaboration/generation',json={'id':identifier,'input':choices[0]['id']})
            assert queued.json()['state']=='waiting',queued.text
        picked=owner.post(poll,headers=device_headers,json={'command_ready':True})
        command=picked.json()['commands'][0]
        assert command['action']=='generate_review' and json.loads(command['payload_json'])['cloud_review']
        assert owner.post('/api/cloud/admin/users',json={**settings,'tracks':[],'revision':1}).json()['saved']
        assert member.get(prefix+shared+'/audio').status_code==401
        assert owner.post(poll,headers=device_headers,json={'command_ready':True}).json()['commands']==[]
        assert run(core.one("SELECT state FROM gbr_desktop_commands WHERE id=?",('5'*32,)))['state']=='failed'


def test_cloud_review_upload_retains_audio_until_verified_receipt(cloud,tmp_path):
    from threading import Event
    from fastapi.testclient import TestClient
    from _gbr_cloud.generation_upload import upload_pending
    import numpy as np
    import soundfile as sf

    core,_=cloud
    _,token=device(core)
    app=create_app(core.db,core.bucket,secret='test',password=password_hash('test-password-only'))
    root=tmp_path/'cloud-review';root.mkdir()
    local=root/'take.flac'
    sf.write(local,np.zeros((8000,2)),8000,subtype='PCM_24')
    local.with_suffix('.yaml').write_text('gbr_run_id: review-run\nsong_id: 11\nvariant_id: 1\ntitle: Mentorship\nsampler_seed: 329506625028878748\nlyrics: Start here\n',encoding='utf-8')
    raw=local.read_bytes();digest=hashlib.sha256(raw).hexdigest()
    stamp='2026-12-17T00:00:00Z'
    class LocalDatabase:
        all=lambda self,sql,args=():run(core.db.all(sql,args))
        def execute(self,sql,args=()):
            with core.db.connection:return core.db.connection.execute(sql,args).rowcount
    db=LocalDatabase()
    origin='https://studio.test'
    run(core.db.batch([
        ('INSERT INTO source_documents VALUES(?,?,?,?)',('src',b'source','test.yaml',stamp)),
        ('INSERT INTO generation_batches VALUES(?,?,?,?,?)',('batch',stamp,'checked','{}',canonical({'cloud_review_origin':origin}))),
        ('''INSERT INTO generation_runs(id,batch_id,source_sha256,song_id,variant_id,title,status,requested_json,effective_json,created_at,completed_at)
            VALUES('review-run','batch','src','11','1','Mentorship','succeeded','{}','{}',?,?)''',(stamp,stamp)),
        ("INSERT INTO generation_attempts VALUES('attempt','review-run',NULL,'full_generation','succeeded','comfyui','{}',?,?,NULL)",(stamp,stamp)),
        ("INSERT INTO generation_artifacts VALUES('audio-upload','review-run','audio',?,?,?,NULL,?)",
         (digest,str(local),len(raw),canonical({'attempt_id':'attempt'}))),
    ]))
    with TestClient(app,base_url=origin,headers={'Authorization':'Bearer '+token}) as device_client:
        class Upload:
            url=origin
            fails=True
            def upload(self,path):
                assert path==local
                response=device_client.put('/api/cloud/objects/'+digest,content=raw,headers={'Content-Type':'audio/flac'})
                assert response.status_code==200,response.text
                return {key:response.json()[key] for key in ('sha256','size')}
            def request(self,path,payload):
                if self.fails:raise RuntimeError('Temporary connection loss')
                return device_client.post(path,json=payload).json()
        connection=Upload()
        assert upload_pending(db,connection,root,Event())
        assert local.read_bytes()==raw
        assert db.all("SELECT uri FROM generation_artifacts WHERE id='audio-upload'")[0]['uri']==str(local)
        db.execute("UPDATE generation_artifacts SET metadata_json=json_remove(metadata_json,'$.cloud_retry_at') WHERE id='audio-upload'")
        connection.fails=False
        assert not upload_pending(db,connection,root,Event())
        assert not local.exists() and local.with_suffix('.yaml').is_file()
        saved=db.all("SELECT uri,metadata_json FROM generation_artifacts WHERE id='audio-upload'")[0]
        assert saved['uri'].startswith('r2://') and 'cloud_staging' not in saved['metadata_json']
        gid=json.loads(saved['metadata_json'])['cloud_generation_id']
        assert device_client.get('/api/preparation/audio/'+gid).content==raw
        metadata=device_client.get('/api/preparation/projects/'+gid+'/yaml').json()['metadata']
        assert metadata['sampler_seed']==329506625028878748
        assert not upload_pending(db,connection,root,Event())


def test_gpu_is_not_a_requirement_and_scratch_estimate_scales():
    project={'segments':[{'kind':'audio','start':0,'end':360}],'mix':{},'sounds':[]}
    needed=requirements('mix_master',project,{'duration':360,'sample_rate':48000,'channels':2})
    assert not needed['gpu_required'] and needed['memory_bytes']<1024**3
    good=assess({'capabilities':['audio_render'],'memory_available_bytes':4*1024**3,'scratch_available_bytes':10*1024**3},needed)
    assert good['eligible']
    assert not assess({'capabilities':['audio_render'],'memory_available_bytes':10,'scratch_available_bytes':10},needed)['eligible']


def test_ingest_keeps_existing_payloads_and_source_identity(cloud):
    core,payload=cloud
    raw='original data '*2000;ref,zipped=pack(raw.encode())
    row=run(core.one("SELECT rowid FROM generations WHERE id='generation'"))
    run(core.bucket.put(ref['key'],zipped,'application/gzip'))
    run(core.db.batch([("INSERT INTO _gbr_payload_refs VALUES('generations',?,'original_filename',?)",(row['rowid'],canonical(ref)))]))
    update=deepcopy(payload);update['records']=[{'table':'generations','values':{'id':'generation','original_filename':'stale local filename'}}]
    run(core.ingest(update))
    stored=run(core.hydrate('generations',run(core.one("SELECT rowid __rid,* FROM generations WHERE id='generation'"))))
    assert stored['original_filename']==raw
    update['source']['sha256']='0'*64
    with pytest.raises(Conflict):run(core.ingest(update))


def test_ended_tasks_cannot_be_changed_or_restarted(cloud):
    core,_=cloud;value=save(core)
    with pytest.raises(KeyError):run(core.dispatch_action(value['revision_id'],'retry',{}))
    identifier,_=device(core)
    first=run(core.enqueue('generation','mix_master',{'song_project_id':value['revision_id']}))
    second=run(core.enqueue('generation','mix_master',{'song_project_id':value['revision_id'],'pickup':'manual'}))
    assert first['id']==second['id']
    assert run(core.claim(identifier))['task']['id']==first['id']


def test_real_cpu_render_shared_lyrics_reuse_and_explicit_publish(cloud,tmp_path):
    import io
    import numpy as np
    import soundfile as sf
    from fastapi.testclient import TestClient
    from _gbr_cloud.worker import execute
    from _gbr_cloud.client import Client
    core,payload=cloud
    raw=io.BytesIO();sf.write(raw,.1*np.sin(2*np.pi*330*np.arange(480000)/48000),48000,format='FLAC',subtype='PCM_24')
    data=raw.getvalue();digest=hashlib.sha256(data).hexdigest()
    run(core.db.batch([('DELETE FROM gbr_cloud_projects',()),('DELETE FROM gbr_cloud_assets',()),('DELETE FROM publishing_selection',())]))
    run(core.bucket.put('real-source',data,'audio/flac'));run(core.register_object(digest,'real-source',len(data),'audio/flac'))
    payload=deepcopy(payload);payload['source'].update(sha256=digest,size=len(data),channels=1)
    payload['yaml']['metadata'].update(song_id=98,variant_id=1,cluster='Rock')
    run(core.ingest(payload,bookmark=True));value=save(core)
    identifier,token=device(core);public=Bucket();core.public=public
    app=create_app(core.db,core.bucket,public=public,secret='test',password=password_hash('test-password-only'))
    with TestClient(app,base_url='https://studio.test') as web:
        class Transport(Client):
            def request(self,path,body=None,*,method=None,headers=None,raw=False):
                supplied={'Authorization':'Bearer '+token,**(headers or {})}
                data=body.read() if hasattr(body,'read') else body
                response=web.request(method or ('POST' if data is not None else 'GET'),path,
                    headers=supplied,**({'json':data} if isinstance(data,(dict,list)) else {'content':data}))
                if not response.is_success:raise RuntimeError(response.text)
                return response.content if raw else response.json()
            def download(self,asset,directory):
                path=Path(directory)/(asset['sha256']+('.flac' if asset['mime']=='audio/flac' else '.json'))
                content=self.request('/api/preparation/artifacts/'+asset['id'],raw=True)
                assert len(content)==asset['size'] and hashlib.sha256(content).hexdigest()==asset['sha256']
                path.write_bytes(content);return path
        client=Transport('https://studio.test',token)
        job=client.request('/api/preparation/projects/generation/jobs',{'kind':'mix_master','song_project_id':value['revision_id'],'pickup':'manual'})
        assert run(core.claim(identifier))['task'] is None and not public.files
        client.request('/api/cloud/tasks/'+job['id']+'/start',{})
        task=run(core.claim(identifier))['task'];execute(client,task,tmp_path)
        result=run(core.task(task['id']));assert result['status']=='done'
        master=next(a for a in result['artifacts'] if a['kind']=='master_candidate')
        lyrics=run(core.sidecar(task['id'],'project_lyrics'))
        assert lyrics['approved'] and [w['text'] for w in lyrics['words']]==[w['text'] for w in value['project']['words']]
        assert all(w['backing'] for w in lyrics['words'][2:])
        finished=run(core.processing())['items'][0]
        assert finished['progress']['phase']=='complete' and finished['master_id']==master['id']
        assert not public.files
        assert run(core.projects())['projects']==[]
        origin={'Origin':'https://studio.test'}
        assert web.post('/api/cloud/login',headers=origin,json={'username':'Simon','password':'test-password-only'}).is_success
        assert web.post('/api/cloud/selection/generation',headers=origin,json={'status':'selected','expected_status':'not_selected'}).status_code==400
        run(core.db.batch([("INSERT OR IGNORE INTO gbr_cloud_review_takes(generation_id,song_key,created_at) VALUES('generation','98','2026-12-20')",())]))
        score={'audio_quality':0,'composition':2,'consistency':3,'realism':4}
        assert web.post('/api/collaboration/takes/generation/review',headers=origin,json=score).is_success
        assert web.post('/api/cloud/selection/generation',headers=origin,json={'status':'selected','expected_status':'not_selected'}).is_success
        assert run(core.projects())['projects'][0]['status']=='selected' and not public.files
        stale=web.post('/api/cloud/selection/generation',headers={'Authorization':'Bearer '+token},
            json={'status':'not_selected','expected_updated_at':None})
        assert stale.status_code==409
        changed=deepcopy(value['project']);changed['words'][0]['start']+=.02
        for word in changed['words']:word['estimated']=False
        saved=run(core.save_project('generation',{'parent_revision_id':value['revision_id'],'source_sha256':value['source_sha256'],'input_artifact_id':None,'project':changed}))
        assert saved['reused_master_id']
        assert not next(row for row in run(core.processing())['items'] if row['id']==job['id'])['master_id']
        reused=run(core.one('SELECT sha256 FROM gbr_cloud_assets WHERE id=?',(saved['reused_master_id'],)))
        assert reused['sha256']==master['sha256']
        # No DSP task was queued for the lyric-only save; output audio stays byte-identical.
        assert run(core.claim(identifier))['task'] is None
        # The video tab uses the same master/lyrics and a user-owned CPU compositor.
        from PIL import Image
        image=io.BytesIO();Image.new('RGB',(64,64),'navy').save(image,format='PNG')
        import base64
        art=client.request('/api/preparation/projects/generation/artwork/import',{'content':base64.b64encode(image.getvalue()).decode()})
        video=client.request('/api/preparation/projects/generation/video')
        assert not video['eligible']
        video=client.request('/api/preparation/projects/generation/video',{'parent_revision_id':None,'input_artifact_id':saved['reused_master_id'],'artwork_id':art['id'],'project':video['project']})
        assert video['eligible']
        queued_video=client.request('/api/preparation/projects/generation/video/render',{'preview':True,'start':0,'seconds':1})
        run(core.heartbeat(identifier,{'capabilities':['audio_render','video_render'],'memory_available_bytes':16*1024**3,'scratch_available_bytes':20*1024**3}))
        task=run(core.claim(identifier))['task'];assert task['id']==queued_video['id']
        execute(client,task,tmp_path)
        assert run(core.task(task['id']))['status']=='done'
        assert any(a['kind']=='video_preview' for a in run(core.task(task['id']))['artifacts'])
        scopes='/api/preparation/projects/generation/track-censorship'
        assert client.request(scopes,{'action':'add','phrase':'HELLO world'})=={'phrases':['hello world']}
        assert client.request(scopes)=={'phrases':['hello world']}
        assert all(word.get('censor_override','auto')=='auto' for word in run(core.project('generation'))['project']['words'])
        layers={}
        for role,alpha in [('background',255),('middle',170),('foreground',100)]:
            layer=io.BytesIO();Image.new('RGBA',(64,64),(20,40,90,alpha)).save(layer,format='PNG')
            layers[role]=client.request('/api/preparation/projects/generation/artwork/import',{'layer':role,'content':base64.b64encode(layer.getvalue()).decode()})['id']
        saved=run(core.save_project('generation',{'parent_revision_id':saved['revision_id'],'source_sha256':value['source_sha256'],
            'input_artifact_id':None,'project':{**changed,'artwork_layers':layers,'poi':.12}}))
        name_path='/api/releases/projects/generation/display-name'
        name=web.get(name_path).json()
        renamed=web.post(name_path,headers=origin,json={'parent_id':name['id'],'display_name':'Example release edit'})
        assert renamed.is_success,renamed.text
        assert web.post(name_path,headers=origin,json={'parent_id':name['id'],'display_name':'Stale title'}).status_code==409
        listing=web.get('/api/preparation/projects/generation/release-metadata').json()
        assert listing['title']=='Example release edit' and listing['group_title']=='Example'
        assert listing['song_id']==98 and not public.files
        release=client.request('/api/releases/projects/generation/finish',{'master_id':saved['reused_master_id'],'include_flac':True,'timed_lyrics':True,'visibility':'public'})
        assert not public.files
        task=run(core.claim(identifier))['task'];assert task['id']==release['id']
        execute(client,task,tmp_path)
        catalogue=json.loads(public.files['gbr/v2/catalogue.json'])
        assert len(catalogue['tracks'])==1
        track=catalogue['tracks'][0]
        for key,value in listing.items():
            assert track.get(key)==value,(key,track.get(key),value)
        assert track['song_id']==98 and track['audio']['sources']['mp3'].startswith('https://pub-')
        assert track['generation_lineage']['scope']=='synced' and track['generation_lineage']['overall']==1
        from urllib.parse import urlsplit
        assert track['artwork_url'] and set(track['artwork_layers'])==set(layers)
        foreground=public.files[urlsplit(track['artwork_layers']['foreground']).path.lstrip('/')]
        with Image.open(io.BytesIO(foreground)) as layer:assert layer.mode=='RGBA' and layer.getpixel((0,0))[-1]==100
        timed=json.loads(public.files[urlsplit(track['lyrics_url']).path.lstrip('/')])
        masked={w['text'] for line in timed['lines'] for w in line['words'] if w.get('censor_override')=='always'}
        assert masked=={'hello','world'}
        assert track['release_date']==catalogue['generated_at'][:10]
        assert run(core.one("SELECT status FROM publishing_selection WHERE generation_id='generation'"))['status']=='published'
        published=run(core.projects(published=True))['projects'][0]
        assert published['generation_id']=='generation' and published['published_visibility']=='public'
        assert any(t['completed'] and t['mean_compute_seconds'] is not None for t in run(core.worker_timings()))
        run(core.db.batch([("INSERT OR IGNORE INTO gbr_cloud_review_takes(generation_id,song_key,created_at) VALUES('generation','98','2026-12-20')",())]))
        row=web.get('/api/collaboration/takes?queue=all&library=true').json()['takes'][0]
        # A Library downgrade removes the public entry, but retains its exact receipt for undo.
        changed=web.post('/api/collaboration/takes/generation/library-status',headers=origin,json={'status':'approved',
            'expected':{k:row[k] for k in ('publication_status','publication_revision','rejected')}})
        assert changed.is_success,changed.text
        assert not json.loads(public.files['gbr/v2/catalogue.json'])['tracks']
        assert run(core.one("SELECT status FROM publishing_selection WHERE generation_id='generation'"))['status']=='selected'
        undone=web.post('/api/collaboration/library/undo/'+changed.json()['action'],headers=origin,json={})
        assert undone.is_success,undone.text
        assert json.loads(public.files['gbr/v2/catalogue.json'])['tracks']==[track]
        downloads=web.get('/api/collaboration/takes/generation/downloads').json()['assets']
        assert {a['id'] for a in downloads}>={'release-mp3','release-flac'}
        retired=web.post('/api/releases/library/recordings/generation/withdraw',headers=origin,json={})
        assert retired.is_success,retired.text
        assert retired.json()['media_retained']
        updated=json.loads(public.files['gbr/v2/catalogue.json'])
        assert not updated['tracks'] and track['id'] in updated['withdrawn']
        assert run(core.one("SELECT status FROM publishing_selection WHERE generation_id='generation'"))['status']=='withdrawn'
        assert run(core.project('generation'))['project']



def test_wrong_or_out_of_order_alignment_cannot_corrupt_source_words(cloud):
    core,_=cloud;value=save(core);identifier,_=device(core)
    run(core.heartbeat(identifier,{'capabilities':['lyric_alignment'],'memory_available_bytes':16*1024**3,'scratch_available_bytes':20*1024**3}))
    queued=run(core.enqueue('generation','lyric_alignment',{'language':'en','song_project_id':value['revision_id']}))
    task=run(core.claim(identifier))['task'];data={'format':'gbr-lyrics-v1','source_sha256':task['input_sha256'],'language':'en','words':deepcopy(value['project']['words'])}
    data['words'][0]['text']='different'
    raw=canonical(data).encode();digest=hashlib.sha256(raw).hexdigest()
    run(core.bucket.put('bad-alignment',raw,'application/json'));run(core.register_object(digest,'bad-alignment',len(raw),'application/json'))
    with pytest.raises(ValueError,match='differ'):
        run(core.complete(task['id'],identifier,task['lease'],{'assets':[{'kind':'lyric_alignment','sha256':digest,'size':len(raw)}]}))
    assert run(core.project('generation'))['project']==value['project']



def test_separation_receipt_keeps_lyrics_and_requires_both_stems(cloud):
    core,_=cloud;value=save(core);identifier,_=device(core)
    run(core.heartbeat(identifier,{'capabilities':['lyric_alignment'],'memory_available_bytes':16*1024**3,'scratch_available_bytes':20*1024**3}))
    queued=run(core.enqueue('generation','lyric_alignment',{'stems_only':True,'refine':True,'vocals_only':True,'song_project_id':value['revision_id']}))
    task=run(core.claim(identifier))['task']
    assert task['recipe']['stems_only'] is True and not task['recipe']['refine'] and not task['recipe']['vocals_only']
    encoded,ref=run(core.encoded_recipe({**task['recipe'],'large_field':'x'*17000}))
    assert ref and json.loads(encoded)['stems_only'] is True

    def asset(kind,raw,mime):
        digest=hashlib.sha256(raw).hexdigest();key='test/'+kind
        run(core.bucket.put(key,raw,mime));run(core.register_object(digest,key,len(raw),mime))
        return {'kind':kind,'sha256':digest,'size':len(raw)}

    receipt={'format':'gbr-lyrics-v1','source_sha256':task['input_sha256'],'language':'en','words':value['project']['words'],'stems_only':True}
    lyric=asset('lyric_alignment',canonical(receipt).encode(),'application/json')
    voice=asset('stem_vocals',b'fixture voice','audio/wav')
    backing=asset('stem_accompaniment',b'fixture music','audio/wav')
    with pytest.raises(ValueError,match='Missing required'):
        run(core.complete(queued['id'],identifier,task['lease'],{'assets':[lyric,voice]}))
    run(core.complete(queued['id'],identifier,task['lease'],{'assets':[lyric,voice,backing]}))
    assert run(core.project('generation'))['project']==value['project']
    with pytest.raises(ValueError,match='No completed alignment'):
        run(core.alignment('generation',identifier=task['id']))


def test_build_uses_only_source_modules_and_cold_login_assets_are_public(cloud,tmp_path):
    import re
    from urllib.parse import urljoin,urlsplit
    from fastapi.testclient import TestClient
    from fastapi.responses import FileResponse,Response
    from cloud_commands import build
    core,_=cloud;built=build(tmp_path/'build');public=built/'public'
    async def assets(path):
        file=(public/path).resolve()
        if not file.is_relative_to(public.resolve()) or not file.is_file():return Response(status_code=404)
        return FileResponse(file)
    app=create_app(core.db,core.bucket,secret='test',password=password_hash('test-password-only'),assets=assets)
    with TestClient(app,base_url='https://studio.test') as client:
        assert client.get('/api/preparation/projects').status_code==401
        queue=['/cloud-bootstrap.js','/static/censorship.js'];seen=set()
        while queue:
            path=queue.pop()
            if path in seen:continue
            seen.add(path);response=client.get(path)
            assert response.status_code==200,path
            if path.endswith('.js'):
                for reference in re.findall(r'(?:from\s*|import\s*\(?)[\'\"]([^\'\"]+)[\'\"]',response.text):
                    if not reference.startswith(('.','/')):continue
                    queue.append(urlsplit(urljoin('https://studio.test'+path,reference)).path)
        assert '/api/preparation/lyric-assets/lyric-presentation.js' in seen
        assert '/tools/preparation/song-light-preview.js' in seen
        assert '/api/preparation/lyric-assets/lighting.js' in seen
    shell=json.loads((public/'shell-assets.json').read_text())
    assert '/tools/preparation/mobile-lyrics.js' not in shell and '/tools/preparation/mobile-lyrics.css' in shell
    assert '/api/preparation/lyric-assets/lighting.js' in shell
    worker=(public/'sw.js').read_text()
    assert re.search(r"SHELL='gbr-cloud-shell-[a-f0-9]{16}'",worker) and "DATA='gbr-cloud-offline-v1'" in worker
    assert (build(built)/'public/sw.js').read_text()==worker
    config=json.loads((built/'wrangler.jsonc').read_text())
    assert not any(key in config for key in ['containers','queues','durable_objects'])
    assert config['d1_databases'][0]['database_name']=='gbr-studio'
    assert [r['bucket_name'] for r in config['r2_buckets']]==['gbr-studio-data','good-boy-records']
    assert config['main']=='_src/entry.py' and config['base_dir']=='_src'
    assert 'rules' not in config
    assert (built/'_src/_gbr_cloud/api.py').is_file()
    assert not (built/'_src/_gbr_cloud/worker.py').exists() and not (built/'_src/_gbr_cloud/native_video.py').exists()


def test_native_media_refresh_retains_cloud_identity_and_artwork_notes(cloud):
    from fastapi.testclient import TestClient
    core,payload=cloud;current=save(core);_,token=device(core)
    head,manifest=run(core.manifest('generation'))
    manifest['identity']={'songs':[{'id':'98','title':'Example'}],'variants':[],'song_id':None,'variant_id':None,'sha256':manifest['yaml']['sha256']}
    run(core.update_manifest('generation',head,manifest))
    app=create_app(core.db,core.bucket,secret='test',password=password_hash('test-password-only'))
    with TestClient(app,base_url='https://studio.test',headers={'Authorization':'Bearer '+token}) as client:
        updated=client.post('/api/preparation/projects/generation/identity',json={'song_id':98,'variant_id':1,'expected_sha256':manifest['yaml']['sha256']})
        assert updated.status_code==200,updated.text
        brief=client.post('/api/preparation/projects/generation/artwork',json={'family':'comfyui','direction':'Keep this hand-written visual direction','references':[],'seed':0})
        assert brief.status_code==200,brief.text
    refreshed=deepcopy(payload);refreshed.update(expected_head_id=current['revision_id'],initial_revision_id=current['revision_id'])
    run(core.ingest(refreshed))
    _,retained=run(core.manifest('generation'))
    assert retained['yaml']['metadata']['song_id']==98
    assert retained['identity']['song_id']=='98'
    assert any(t['recipe'].get('direction')=='Keep this hand-written visual direction' for t in retained['task_summaries'])


@pytest.mark.parametrize('change',['local','remote','both'])
def test_sync_distinguishes_one_sided_changes_from_a_real_conflict(cloud,tmp_path,monkeypatch,change):
    from types import SimpleNamespace
    from _gbr_cloud import bridge as module,sync
    core,_=cloud;original=save(core);old=original['revision_id'];local=deepcopy(original);remote=deepcopy(original)
    if change in {'local','both'}:local['revision_id']='local-new-version'
    if change in {'remote','both'}:remote['revision_id']='remote-new-version'
    rows=[{'generation_id':'generation','status':'selected','bookmarked_at':None,'head':local['revision_id'],'last_task':3,'tasks':3}]
    inserted=[];uploaded=[];reports=[]
    def one(sql,args):return None if 'SELECT 1' in sql else {'n':4,'total':4}
    prep=SimpleNamespace(db=SimpleNamespace(all=lambda *args:deepcopy(rows),one=one,execute=lambda *args:inserted.append(args)),song_projects=SimpleNamespace(get=lambda gid,**kwargs:deepcopy(local)))
    class Transport:
        url='https://studio.test'
        def request(self,path,body=None):
            if path=='/api/cloud/sync-state':return {'projects':[{'generation_id':'generation','head_id':remote['revision_id'],'status':'selected'}]}
            if path.endswith('/song-project'):return deepcopy(remote)
            if path=='/api/local-media/sync-issues':
                reports.append(body)
                return {}
            raise AssertionError(path)
    monkeypatch.setattr(module.Client,'load',lambda path:Transport())
    def upload(prep,client,gid,*,expected_head,bookmark=False,packed=False):
        uploaded.append(expected_head);return {'revision_id':local['revision_id']}
    monkeypatch.setattr(sync,'sync_recording',upload)
    bridge=module.Bridge(tmp_path,prep);bridge.config.parent.mkdir(parents=True);bridge.config.write_text('{}')
    bridge.state={'generation':{'head':old,'marker':[old,1,1]}}
    bridge.sync_once()
    if change=='local':assert uploaded==[old] and not inserted and not bridge.error
    elif change=='remote':assert not uploaded and len(inserted)==1 and not bridge.error
    else:assert not uploaded and not inserted and 'Both machines' in bridge.error
    assert len(reports)==1 and reports[0]['phase']=='preparation'
    assert [issue['generation_id'] for issue in reports[0]['issues']]==(['generation'] if change=='both' else [])


def test_history_publication_requires_staff_and_a_current_saved_draft(cloud):
    from fastapi.testclient import TestClient
    import _gbr_history as history

    core, _ = cloud
    _, worker_key = device(core)
    public = Bucket()
    app = create_app(core.db, core.bucket, public=public, secret='test', password=password_hash('test-password-only'))
    endpoint = '/api/releases/history'
    with TestClient(app, base_url='https://studio.test', headers={'Origin': 'https://studio.test'}) as client:
        assert client.get(endpoint).status_code == 401
        assert client.get(endpoint, headers={'Authorization': 'Bearer ' + worker_key}).status_code == 403
        assert client.post('/api/cloud/login', json={'password': 'test-password-only'}).is_success
        seed = client.get(endpoint).json()
        assert len(seed['board']['groups']) >= 3
        clip = b'ID3test audio clip'
        uploaded = client.post(endpoint + '/assets', content=clip).json()['url']
        draft = seed['board']
        draft['items'].append({'id': 'clip', 'kind': 'audio', 'group': '', 'title': 'Example',
                               'x': 10, 'y': 10, 'width': 400, 'height': 250,
                               'media': [{'label': 'Clip', 'url': uploaded}]})
        body = {'board': draft, 'revision': seed['revision'], 'base_revision': seed['base_revision']}
        saved = client.post(endpoint, json=body).json()
        assert saved['revision'] and not public.files
        assert client.get(endpoint + '/assets/' + uploaded[6:]).content == clip
        assert client.post(endpoint, json=body).status_code == 409
        assert client.post(endpoint + '/publish', json={'revision': 'stale'}).status_code == 409
        result = client.post(endpoint + '/publish', json={'revision': saved['revision']})
        assert result.is_success, result.text
        assert public.files[history.PUBLIC_ASSETS + uploaded[6:]] == clip
        assert json.loads(public.files[history.POINTER])['items'][-1]['id'] == 'clip'

        changed = {**draft, 'title': 'Separate Studio update'}
        public.files[history.POINTER] = history.encoded(history.validate(changed))
        assert client.post(endpoint + '/publish', json={'revision': saved['revision']}).status_code == 409
        latest = client.get(endpoint + '?published=true').json()
        assert latest['board']['title'] == changed['title']
        assert client.post(endpoint, json={**latest, 'restore_published': True}).is_success


def test_cloud_roster_edits_are_private_and_preserve_existing_public_credits(cloud):
    import base64

    from fastapi.testclient import TestClient
    from _gbr_roster import FORMAT, IMAGES, POINTER

    core, _ = cloud
    public = Bucket()
    public.files[POINTER] = canonical({'format': FORMAT,
        'labels': [{'id': 'example label', 'name': 'Example Label', 'artists': []}],
        'tracks': {'existing-release': {'label': 'example label', 'artists': []}}}).encode()
    old = public.files[POINTER]
    app = create_app(core.db, core.bucket, secret='test', password=password_hash('test-password-only'), public=public)
    headers = {'Origin': 'https://studio.test'}
    endpoint = '/api/releases/roster'
    image = base64.b64encode(b'\x89PNG\r\n\x1a\n'+b'\0'*8+b'\0\0\0\x10'*2).decode()
    with TestClient(app, base_url='https://studio.test', headers=headers) as client:
        assert client.get(endpoint).status_code == 401
        assert client.post('/api/cloud/login', json={'password': 'test-password-only'}).is_success
        result = client.post(endpoint, json={'label': 'example label', 'artist': 'new artist', 'create': True,
                                            'caption': 'New profile', 'image': image})
        assert result.is_success, result.text
        parent = next(row for row in result.json()['labels'] if row['id'] == 'example label')
        uploaded = parent['artists'][0]['image']
        assert client.get(endpoint + '/images/' + uploaded).is_success
        assert public.files[POINTER] == old and IMAGES + uploaded not in public.files
        response = client.post(endpoint + '/publish', json={})
        assert response.is_success, response.text
        assert json.loads(public.files[POINTER])['tracks']['existing-release']['label'] == 'example label'
        assert IMAGES + uploaded in public.files
        target = {'label': 'example label', 'artist': 'new artist'}
        assert client.post(endpoint, json={**target, 'caption': 'Updated', 'remove_image': True}).is_success
        assert client.post(endpoint + '/archive', json={**target, 'archived': True}).is_success
        result = client.post(endpoint + '/publish', json={}).json()['profiles']
        saved = next(row for row in result if row['id'] == 'example label')['artists'][0]
        assert saved['caption'] == 'Updated' and saved['image'] is None and saved['archived']


def test_worker_policy_applies_to_processing_claims(cloud):
    core,_=cloud;revision=save(core)['revision_id'];identifier,_=device(core)
    request=run(core.enqueue('generation','mix_master',{'song_project_id':revision}))
    run(core.worker_policy(identifier,{'enabled':False,'capabilities':None}))
    assert run(core.claim(identifier))['task'] is None
    run(core.worker_policy(identifier,{'enabled':True,'capabilities':['music_generation']}))
    assert run(core.claim(identifier))['task'] is None
    run(core.worker_policy(identifier,{'enabled':True,'capabilities':['audio_render']}))
    assert run(core.claim(identifier))['task']['id']==request['id']


def test_website_inventory_includes_legacy_live_and_unlinked_releases(cloud,monkeypatch):
    from _gbr_cloud import release_catalogue
    from _gbr_preparation.release_catalogue import destination
    core,_=cloud
    core.public=Bucket()
    monkeypatch.setattr(release_catalogue,'website_seed',lambda:{
        'public':[{'id':'legacy','title':'Old website song'}, {'id':'withdrawn','title':'Retired'}, {'id':'moved','title':'Moved'}],
        'easter':[{'id':'egg','title':'Easter song'}]})
    run(core.db.batch([
        ("UPDATE publishing_selection SET status='published' WHERE generation_id='generation'",()),
        ("""INSERT INTO processing_tasks(id,generation_id,kind,status,fingerprint,recipe_json,input_sha256,created_at,completed_at)
            VALUES('receipt','generation','release_prepare','done','receipt',?,'hash','2026-12-01','2026-12-01')""",
         (canonical({'track':{'id':'legacy','visibility':'public'}}),))]))
    path,fmt=destination('public')
    run(core.public.put(path,canonical({'format':fmt,'tracks':[
        {'id':'legacy','displayTitle':'Updated website song','release_id':'receipt'},
        {'id':'gbr-unlinked','displayTitle':'No Studio record'},
        {'id':'moved','displayTitle':'Moved','visibility':'hidden'}],
        'withdrawn':['withdrawn']}).encode(),'application/json'))
    hidden,hidden_fmt=destination('hidden')
    run(core.public.put(hidden,canonical({'format':hidden_fmt,'tracks':[{'id':'moved','displayTitle':'Moved','visibility':'hidden'}]}).encode(),'application/json'))
    result=run(release_catalogue.website_catalogue(core,[]))
    assert not result['warnings']
    tracks={r['website_id']:r for r in result['tracks']}
    assert set(tracks)=={'legacy','gbr-unlinked','egg','moved'}
    assert tracks['legacy']['generation_id']=='generation'
    assert tracks['legacy']['title']=='Updated website song'
    assert tracks['gbr-unlinked']['generation_id'] is None
    assert tracks['moved']['visibility']=='hidden'
    assert tracks['egg']['generation_id'] is None
    # Live publication inventory is read-only; it does not invent generations.
    assert run(core.one("SELECT count(*) n FROM generations"))['n']==1


def test_releases_modified_order_uses_review_and_generation_dates(cloud):
    core,_=cloud
    run(core.db.batch([
        ("UPDATE generations SET generation_timestamp='2601011000' WHERE id='generation'",()),
        # Freeze the fixture's upload date too, otherwise the current clock
        # eventually overtakes this deliberately historical review date.
        ("UPDATE gbr_cloud_projects SET updated_at='2026-12-06T19:00:00Z' WHERE generation_id='generation'",()),
        ("UPDATE publishing_selection SET updated_at='2026-12-06T19:00:00Z' WHERE generation_id='generation'",()),
        ("""INSERT INTO generations(id,audio_id,song_id,metadata_key,original_filename,original_directory,generation_timestamp,created_at)
            SELECT 'newer',audio_id,song_id,'newer-meta',original_filename,original_directory,'2026-12-30T10:00:00Z','2026-12-30T10:00:00Z' FROM generations WHERE id='generation'""",()),
        ("INSERT INTO publishing_selection(generation_id,status,updated_at) VALUES('newer','selected','2026-12-30T10:00:00Z')",()),
        ("INSERT OR IGNORE INTO gbr_cloud_review_takes(generation_id,song_key,created_at) VALUES('generation','song','2026-01-01')",()),
        ("INSERT INTO gbr_cloud_take_reviews(generation_id,username,review_json,revision,updated_at) VALUES('generation','simon','{}',1,'2027-01-01T10:00:00Z')",())]))
    assert run(core.projects(paged=True,order='new'))['projects'][0]['generation_id']=='newer'
    modified=run(core.projects(paged=True,order='modified',limit=1))
    assert modified['projects'][0]['generation_id']=='generation'
    assert modified['projects'][0]['modified_at'].startswith('2027-01-01')
    assert run(core.projects(paged=True,order='modified',page_cursor=modified['next_cursor']))['projects'][0]['generation_id']=='newer'
