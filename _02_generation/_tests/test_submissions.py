"""Start workers before full validation; preserve one ordered, immutable batch."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
import threading
import time
from unittest.mock import patch

import pytest
import test_app_generation
from test_comfy_execution import server
import test_execution
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"_97_app"))
from _gbr_generation.executor import execute
from _gbr_generation.jobs import Jobs
from _gbr_generation.planner import verify_plan


@pytest.fixture
def app(monkeypatch):
    from types import SimpleNamespace
    fixture=test_app_generation.GenerationAppTests('runTest');fixture.setUp()
    from _gbr_cloud.client import Client
    config=fixture.generation.cloud_device
    config.parent.mkdir(parents=True,exist_ok=True);config.write_text('{}',encoding='utf-8')
    monkeypatch.setattr(Client,'load',lambda path:SimpleNamespace(url='https://cloud-review.test',request=lambda endpoint:{'cloud_review':True,'paired':True}))
    try:yield fixture
    finally:fixture.doCleanups()


def submit(f,**changes):
    body={'input_root':str(f.built),'all_inputs':True,'connection':{'backend':'local'},'caption_mode':'yaml'}|changes
    response=f.client.post('/api/generation/submit',headers=f.headers,json=body)
    assert response.status_code==202,response.text
    return response.json()


def complete(f,identifier):
    deadline=time.monotonic()+15
    while time.monotonic()<deadline:
        state=f.generation.submissions.get(identifier)
        if state['status'] in {'complete','failed'}:return state
        time.sleep(.02)
    raise AssertionError(state)


def add_song(f,identifier,title,*,invalid=False):
    path=f.source.with_name(title.lower()+'.yaml')
    raw=f.original.replace(b'900000001',str(identifier).encode()).replace(b'title: gbr-local-smoke',('title: '+title).encode())
    if invalid:raw=raw.replace(b'duration: 30',b'duration: invalid')
    path.write_bytes(raw)
    with (f.built/'track_list.csv').open('a') as stream:stream.write(f'{identifier},{path.name},{title},GBR hardware test,2\n')
    return path


def test_first_available_workers_generate_while_remaining_cases_are_still_unchecked(app):
    f=app;gate=threading.Event();blocked=threading.Event();calls=[]
    original=f.generation._preview_case
    def slow(*args,**kwargs):
        calls.append(args)
        if len(calls)==5:
            blocked.set();assert gate.wait(15)
        return original(*args,**kwargs)
    with server() as (a,sa),server() as (b,sb):
        workers=[f.generation.workers.save({'connection':{'backend':'comfyui','address':address}}) for address in (a,b)]
        try:
            with patch.object(f.generation,'_preview_case',side_effect=slow):
                result=submit(f,connection=None,worker_id='auto',parameters={'sampler_seed':'auto','encoder_seed':'auto'},parameter_sources={key:'worker' for key in ('dit','text_encoder','sampler','scheduler')}|{key:'control' for key in ('sampler_seed','encoder_seed')},experiments={'repetitions':20,'seed_policy':'shared'})
                assert blocked.wait(10)
                early=f.generation.submissions.get(result['id'])
                assert early['checked']==early['queued']==2 and early['status']=='checking'
                assert len(f.launched)==2
                path=Path(f.launched[0]['manifest']);raw=path.read_bytes()
                assert len(verify_plan(path)['runs'])==2
                with ThreadPoolExecutor(max_workers=2) as pool:
                    generated=list(pool.map(lambda w:execute(path,worker_id=w['id']),workers))
                assert all(len(r['attempts'])==1 and r['attempts'][0]['status']=='succeeded' for r in generated),generated
                assert sa['submissions']+sb['submissions']==2
                gate.set();finished=complete(f,result['id'])
            assert finished['status']=='complete' and finished['queued']==20 and not finished['invalid'],finished
            assert len(f.launched)==2 and path.read_bytes()==raw
            manifest=verify_plan(path)
            assert len(manifest['runs'])==20 and len({r['id'] for r in manifest['runs']})==20
            assert len({r['effective']['sampler_seed'] for r in manifest['runs']})==1
            assert len(f.app.state.service.db.all('SELECT id FROM generation_batches'))==1
            Jobs(f.generation).reorder('shuffle',[])
            generated=execute(path,worker_id=workers[0]['id'],limit=30)
            assert len(generated['attempts'])==18 and generated['status']=='succeeded',generated
            assert sa['submissions']+sb['submissions']==20
        finally:gate.set()


def test_invalid_input_does_not_block_valid_inputs_and_only_errors_are_returned(app):
    f=app;bad=add_song(f,900000002,'Broken',invalid=True)
    state=complete(f,submit(f)['id'])
    assert state['status']=='complete' and state['queued']==1 and state['invalid']==1,state
    assert len(state['issues'])==1 and state['issues'][0]['path']==str(bad)
    assert 'effective' not in state['issues'][0] and 'caption' not in state['issues'][0]['configuration']
    assert len(verify_plan(f.launched[0]['manifest'])['runs'])==1
    assert f.source.read_bytes()==f.original


def test_production_requires_cloud_and_uses_its_own_staging(app,monkeypatch):
    from types import SimpleNamespace
    from _gbr_cloud.client import Client
    from _review.metadata_identity import worker_intermediate

    app.generation.cloud_device.unlink()
    rejected=app.client.post('/api/generation/submit',headers=app.headers,json={'input_root':str(app.built),'all_inputs':True,'connection':{'backend':'local'},'caption_mode':'yaml'})
    assert rejected.status_code==400 and 'Pair this desktop' in rejected.text
    local=complete(app,submit(app,purpose='experiment')['id'])
    assert local['status']=='complete',local
    ordinary=verify_plan(app.generation.runtime/'batches'/local['batch_id']/'manifest.json')
    assert 'cloud_review_origin' not in ordinary['specification']
    assert Path(ordinary['output_root']).parent==app.generation.experimental

    config=app.generation.cloud_device
    config.parent.mkdir(parents=True,exist_ok=True)
    config.write_text('{}',encoding='utf-8')
    origin='https://cloud-review.test'
    monkeypatch.setattr(Client,'load',lambda path:SimpleNamespace(url=origin,request=lambda endpoint:{'cloud_review':True,'paired':True}))
    synced=complete(app,submit(app)['id'])
    assert synced['status']=='complete' and synced['queued']==1,synced['issues'] or synced['error']
    manifest=verify_plan(app.generation.runtime/'batches'/synced['batch_id']/'manifest.json')
    assert manifest['specification']['cloud_review_origin']==origin
    output=Path(manifest['output_root'])
    assert output==app.generation.runtime/'cloud-review'
    assert worker_intermediate(output/'test'/'take.flac')


def test_desktop_submission_freezes_writing_without_local_generation_workers(app,monkeypatch):
    from types import SimpleNamespace
    from _gbr_cloud.client import Client

    groups=[]

    def request(path,body=None):
        if path=='/api/cloud/health':
            return {'paired':True,'hosted_generation':True}
        assert path=='/api/cloud-generation/device-batches'
        groups.append(body)
        return {'id':body['id'],'takes':body['repetitions']}

    app.generation.cloud_device.parent.mkdir(parents=True,exist_ok=True)
    app.generation.cloud_device.write_text('{}',encoding='utf-8')
    monkeypatch.setattr(Client,'load',lambda path:SimpleNamespace(url='https://studio.test',request=request))
    payload={'input_root':str(app.built),'all_inputs':True,'caption_mode':'yaml',
             'submission_key':'c'*32,'experiments':{'repetitions':2}}
    for _ in range(2):
        response=app.client.post('/api/generation/hosted-submit',headers=app.headers,json=payload)
        assert response.status_code==202,response.text
        assert response.json()['queued']==2
    assert groups[0]==groups[1]
    assert groups[0]['parameters']['duration']==30
    assert groups[0]['source']['yaml'].encode()==app.original
    assert not app.launched


@pytest.mark.parametrize('order,expected',[
    ('alphabetical',['Alpha','gbr-local-smoke','Zebra']),
    ('newest',['Alpha','Zebra','gbr-local-smoke']),
    ('oldest',['gbr-local-smoke','Zebra','Alpha']),
])
def test_song_orders_are_used_before_checking_or_dispatching(app,order,expected):
    f=app;add_song(f,900000002,'Zebra');add_song(f,900000003,'Alpha')
    state=complete(f,submit(f,order=order)['id'])
    assert state['status']=='complete' and not state['invalid'],state
    path=f.launched[0]['manifest'];manifest=verify_plan(path)
    assert [r['title'] for r in manifest['runs']]==expected
    queue=Jobs(f.generation).queue('queued',0,order='dispatch')
    assert [r['title'] for r in queue['runs']]==expected


def test_caption_order_visits_every_song_before_next_caption_and_shuffle_visits_each_once(app):
    f=app;add_song(f,900000002,'Zebra')
    refs=f.root/'_01_writing/_references'
    (refs/'styles.csv').write_text('ID,cluster,style_primary,template\na,Cinematic Orchestral & Epic,Choral,a.txt\nb,Cinematic Orchestral & Epic,Choral,b.txt\n')
    (refs/'a.txt').write_text('A warm mixed choir and piano.');(refs/'b.txt').write_text('A bright brass choir and percussion.')
    state=complete(f,submit(f,order='caption',caption_mode='random',caption_count=2,caption_templates=['a','b'])['id'])
    assert not state['invalid'],state
    runs=verify_plan(f.launched[0]['manifest'])['runs']
    assert [(r['template']['id'],r['title']) for r in runs]==[('a','gbr-local-smoke'),('a','Zebra'),('b','gbr-local-smoke'),('b','Zebra')]
    # Both API paths use the same ordering, including the legacy preview API.
    checked=f.preview(order='caption',caption_mode='random',caption_count=2,caption_templates=['a','b'])
    f.generation.start(checked['token'])
    assert [(r['template']['id'],r['title']) for r in verify_plan(f.launched[-1]['manifest'])['runs']]==[(r['template']['id'],r['title']) for r in runs]
    state=complete(f,submit(f,order='shuffle',experiments={'repetitions':6})['id'])
    assert state['queued']==12 and not state['invalid']
    shuffled=verify_plan(f.launched[-1]['manifest'])['runs']
    assert len(shuffled)==len({r['id'] for r in shuffled})==12
    assert {r['title'] for r in shuffled}=={'gbr-local-smoke','Zebra'}
    assert [r['queue_index'] for r in shuffled]==list(range(12))


def test_submission_is_idempotent_and_a_second_submission_appends_to_the_shared_queue(app):
    f=app;key='a'*32
    first=submit(f,submission_key=key,experiments={'repetitions':3})
    assert complete(f,first['id'])['queued']==3
    repeated=submit(f,submission_key=key,experiments={'repetitions':3})
    assert repeated['id']==first['id'] and len(f.launched)==1
    second=complete(f,submit(f,experiments={'repetitions':2})['id'])
    assert second['queued']==2 and second['batch_id']!=first.get('batch_id')
    assert Jobs(f.generation).queue('queued',0)['counts']['queued']==5
    changed=f.client.post('/api/generation/submit',headers=f.headers,json={'input_root':str(f.built),'submission_key':key,'all_inputs':True})
    assert changed.status_code==400


def test_registered_segments_are_hash_checked_before_any_worker_launch(app):
    f=app;state=complete(f,submit(f,experiments={'repetitions':4})['id'])
    path=Path(f.launched[0]['manifest']);manifest=verify_plan(path)
    assert len(manifest['runs'])==4
    segment=next(path.parent.glob('segments/*/manifest.json'));segment.write_text(segment.read_text()+'\n')
    with pytest.raises(ValueError,match='segment changed'):verify_plan(path)


def test_interrupted_checking_resumes_only_uncommitted_recipes(app):
    f=app;gate=threading.Event();blocked=threading.Event();original=f.generation._preview_case;calls=[]
    def slow(*args,**kwargs):
        calls.append(1)
        if len(calls)==3:blocked.set();assert gate.wait(10)
        return original(*args,**kwargs)
    try:
        with patch.object(f.generation,'_preview_case',side_effect=slow):
            identifier=submit(f,order='shuffle',experiments={'repetitions':4})['id']
            assert blocked.wait(5)
            path=Path(f.launched[0]['manifest']);raw=path.read_bytes();first=verify_plan(path)['runs'][0]['id']
            f.generation.submissions.stop.set();gate.set();f.generation.submissions.thread.join(timeout=5)
            assert f.generation.submissions.get(identifier)['status']=='interrupted'
            f.generation.submissions.start();finished=complete(f,identifier)
        assert finished['queued']==4 and finished['status']=='complete',finished
        assert path.read_bytes()==raw
        runs=verify_plan(path)['runs']
        assert len({r['id'] for r in runs})==4 and runs[0]['id']==first
        assert [r['queue_index'] for r in runs]==list(range(4))
    finally:gate.set()


def test_controller_launch_failure_never_appends_a_committed_recipe_twice(app):
    f=app
    with patch.object(f.generation,'launch',side_effect=RuntimeError('worker launch blocked')):
        state=complete(f,submit(f,experiments={'repetitions':4})['id'])
    assert state['status']=='failed' and state['queued']==1 and state['batch_id'],state
    path=f.generation.runtime/'batches'/state['batch_id']/'manifest.json'
    assert len(verify_plan(path)['runs'])==1
    assert state['batch_id'] in f.generation.dispatcher.recover_pending
    response=f.client.post('/api/generation/submissions/'+state['id']+'/resume',headers=f.headers,json={})
    assert response.status_code==202,response.text
    resumed=complete(f,state['id'])
    assert resumed['status']=='complete' and resumed['queued']==4 and resumed['batch_id']==state['batch_id'],resumed
    assert len({run['id'] for run in verify_plan(path)['runs']})==4


def test_late_worker_can_adopt_new_segments_without_changing_its_existing_recipes(app):
    f=app;gate=threading.Event();blocked=threading.Event();original=f.generation._preview_case;calls=[]
    def held(*values,**options):
        calls.append(1)
        if len(calls)==3:blocked.set();assert gate.wait(15)
        return original(*values,**options)
    with server() as (a,sa),server() as (b,sb):
        wa,wb=[f.generation.workers.save({'connection':{'backend':'comfyui','address':address}}) for address in (a,b)]
        try:
            with patch.object(f.generation,'_preview_case',side_effect=held):
                identifier=submit(f,connection=None,worker_id=wa['id'],parameter_sources={key:'worker' for key in ('dit','text_encoder','sampler','scheduler')},experiments={'repetitions':4})['id']
                assert blocked.wait(8)
                path=Path(f.launched[0]['manifest']);batch_id=path.parent.name;raw=path.read_bytes()
                f.generation.dispatcher.add(batch_id,wb['id'])
                assert execute(path,worker_id=wb['id'])['attempts'][0]['status']=='succeeded'
                gate.set();assert complete(f,identifier)['queued']==4
            joined=f.generation.dispatcher.add(batch_id,wb['id'])
            assert joined['eligible']==3
            generated=execute(path,worker_id=wb['id'],limit=10)
            assert len(generated['attempts'])==3 and generated['status']=='succeeded',generated
            assert sa['submissions']==0 and sb['submissions']==4 and path.read_bytes()==raw
        finally:gate.set()


def test_shuffle_restarts_a_dead_assigned_controller_and_respects_pause(app):
    f=app
    with patch.object(f.generation.workers,'inspect',return_value={'busy':False,'models':f.generation.native_choices()}):
        worker=f.generation.workers.save({'connection':{'backend':'local'}})
        plan=f.preview(connection=None,worker_id='auto',caption_mode='yaml',experiments={'repetitions':4})
        f.generation.start(plan['token']);task=f.launched[0]
        folder=f.generation.runtime/'app_jobs'/('d'*32);folder.mkdir(parents=True)
        (folder/'task.json').write_text(json.dumps(task));(folder/'state.json').write_text('{"status":"failed","error":"old controller stopped"}')
        jobs=Jobs(f.generation)
        with patch('_gbr_generation.jobs.shuffle',side_effect=lambda rows:rows.reverse()):jobs.reorder('shuffle',[])
        f.generation.dispatcher.tick()
        assert len(f.launched)==2 and f.launched[-1]['worker_id']==worker['id']
        boundary=test_execution.ExecutionTests();boundary.calls=[]
        result=execute(task['manifest'],worker_python=sys.executable,launcher=boundary.worker,limit=4,worker_id=worker['id'])
        assert len(result['attempts'])==4 and result['status']=='succeeded',result
        assert len({r['run_id'] for r in boundary.calls})==4
        plan=f.preview(connection=None,worker_id='auto',caption_mode='yaml');f.generation.start(plan['token'])
        paused=f.launched[-1];(folder/'task.json').write_text(json.dumps(paused));(folder/'state.json').write_text('{"status":"paused"}');(folder/'pause').touch()
        count=len(f.launched);jobs.reorder('shuffle',[]);f.generation.dispatcher.tick()
        assert len(f.launched)==count
