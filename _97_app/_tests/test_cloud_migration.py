"""Multi-worker recording relay, lossless restore and hosted generation recovery."""
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
from pathlib import Path
import sys
import time
from types import SimpleNamespace
import uuid

import pytest
from fastapi.testclient import TestClient

from test_cloud import cloud, device, run
from _gbr_cloud.api import create_app
from _gbr_cloud.auth import password_hash
from _gbr_cloud.codec import sha
from _gbr_cloud.hosted_generation import music_workflow
from _gbr_cloud.source_manifest import initial_bundle

ROOT=Path(__file__).resolve().parents[2]
ORIGIN='https://studio.test'
PASSWORD='fixture-studio-password'
RAW=b'durable exact recording bytes\0'*3000


def laptop_take(gid='paired-local-take'):
    pcm=sha(gid.encode())
    return {'generation_id':gid,'audio_id':pcm,'pcm_sha256':pcm,'song_id':'song','song_key':'11',
            'title':'Paired only','style':'Rock','cluster':'Rock','metadata_key':gid,'original_filename':'take.wav',
            'mime':'audio/wav','sha256':sha(RAW),'size':len(RAW),'mtime_ns':'1700000000000000000',
            'duration':10,'sample_rate':48000,'channels':2,'created_at':'2025-06-01T12:00:00Z'}


def make_clients(core,first='Dorne',second='Office'):
    _,a=device(core,first);_,b=device(core,second)
    app=create_app(core.db,core.bucket,secret='fixture',password=password_hash(PASSWORD))
    return (TestClient(app,base_url=ORIGIN,headers={'Origin':ORIGIN}),
            TestClient(app,base_url=ORIGIN,headers={'Authorization':'Bearer '+a}),
            TestClient(app,base_url=ORIGIN,headers={'Authorization':'Bearer '+b}))


def register(client,take):
    res=client.post('/api/local-media/catalogue',json={'takes':[take]})
    assert res.status_code==200 and res.json()['indexed']==[take['generation_id']],res.text


def manifest(take):
    source={key:take[key] for key in ('sha256','size','duration','sample_rate','channels')}
    meta={'title':take['title'],'lyrics':'First line','language':'en','song_id':'11'}
    return initial_bundle({'generation_id':take['generation_id']},source,meta,'title: Paired only\n')


def test_local_review_without_a_cloud_original_and_with_either_worker(cloud):
    core,_=cloud
    owner,host,second=make_clients(core)
    with owner,host,second,ThreadPoolExecutor(max_workers=1) as pool:
        take=laptop_take();gid=take['generation_id']
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).status_code==200
        register(host,take)
        register(second,take)
        assert host.post('/api/local-media/poll',json={}).status_code==200
        prefix='/api/collaboration/takes/'+gid
        data=owner.get('/api/collaboration/takes?queue=unreviewed').json()
        assert data['takes'][0]['source_availability']=='local'
        assert not data['takes'][0]['source_ready']
        assert not run(core.one('SELECT 1 FROM gbr_cloud_objects WHERE sha256=?',(take['sha256'],)))
        assert owner.head(prefix+'/audio').headers['content-length']==str(len(RAW))
        future=pool.submit(owner.get,prefix+'/audio',headers={'Range':'bytes=100-1234'})
        deadline=time.monotonic()+5
        while time.monotonic()<deadline:
            owned=host.post('/api/local-media/poll',json={'stream':True}).json()['streams']
            if owned:break
            time.sleep(.04)
        else:pytest.fail('The paired recording worker was not given a range lease')
        row,=owned;headers={'X-GBR-Lease':row['lease']}
        assert '/workspace' not in row['media_json'] and 'archive_path' not in row['media_json']
        index=row['byte_start'];block=RAW[index:index+row['byte_count']]
        url='/api/local-media/ranges/'+row['id']
        assert second.put(url,content=block,headers=headers).status_code==410
        assert host.put(url,content=block,headers=headers).status_code==200
        response=future.result(timeout=6)
        assert response.status_code==206 and response.content==RAW[100:1235]
        assert not any(key.startswith('desktop-stream/') for key in core.bucket.files)
        score=dict.fromkeys(('audio_quality','composition','consistency','realism'),4)
        assert owner.post(prefix+'/review',json=score).json()['revision']==1
        assert run(core.one('SELECT composition FROM reviews WHERE generation_id=?',(gid,)))=={'composition':4}
        assert owner.post(prefix+'/review',json=score).status_code==409
        assert owner.post(prefix+'/queue',json={'field':'rejected','enabled':True}).status_code==400
        run(core.db.batch([('UPDATE gbr_source_workers SET last_seen=0',())]))
        assert owner.head(prefix+'/audio').status_code==503
        assert second.post('/api/local-media/poll',json={}).status_code==200
        assert owner.head(prefix+'/audio').status_code==200
        assert owner.post(prefix+'/stage',json={}).json()['state']=='queued'
        job=second.post('/api/local-media/poll',json={'stage':True}).json()['stage']
        assert job['generation_id']==gid
        upload=second.put('/api/cloud/objects/'+take['sha256'],content=RAW)
        assert upload.status_code==200,upload.text
        completed=second.post('/api/local-media/stage/'+gid+'/complete',json=manifest(take),headers={'X-GBR-Lease':job['lease']})
        assert completed.status_code==200,completed.text
        run(core.db.batch([('UPDATE gbr_source_workers SET last_seen=0',())]))
        assert owner.get(prefix+'/audio').content==RAW
        focused=owner.get('/api/preparation/projects',params={'focused':gid,'flagged_only':'false'}).json()['projects']
        assert any(row['generation_id']==gid and row['ready'] for row in focused)


def test_archived_take_supports_range_reads_and_restore_with_every_worker_offline(cloud):
    core,_=cloud
    owner,host,second=make_clients(core)
    with owner,host,second:
        take=laptop_take('archived-local');gid=take['generation_id']
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).status_code==200
        register(host,take)
        raw=gzip.compress(RAW,mtime=0);digest=sha(raw)
        assert host.put('/api/cloud/objects/'+digest,content=raw).status_code==200
        url='/api/local-media/archive/'+gid
        saved=host.post(url,json={'encoding':'gzip','object_sha256':digest,'manifest':manifest(take)})
        assert saved.status_code==200,saved.text
        assert saved.json()['stored_bytes']==len(raw)
        assert host.get(url).json()['archived']
        prefix='/api/collaboration/takes/'+gid
        assert owner.get(prefix+'/audio',headers={'Range':'bytes=-31'}).content==RAW[-31:]
        assert not run(core.one('SELECT 1 FROM gbr_cloud_objects WHERE sha256=?',(take['sha256'],)))
        assert owner.post(prefix+'/stage',json={}).json()=={'state':'ready'}
        assert owner.get(prefix+'/audio').content==RAW
        assert host.get(url).json()['stored_bytes']==len(raw)


@pytest.mark.parametrize("expired_lease",[0,None])
def test_cloud_generation_freezes_writing_and_recovers_a_lost_worker_lease(cloud,expired_lease):
    core,_=cloud
    owner,pod,standby=make_clients(core,'Pod','Spare')
    with owner,pod,standby:
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).status_code==200
        inp='/api/cloud-generation/inputs'
        saved=owner.post(inp,json={'title':'Hosted song','lyrics':'Old verse','caption':'Dry guitars',
            'style':'Rock','language':'en','expected_revision':0})
        assert saved.status_code==200,saved.text
        value=saved.json()
        request={'id':uuid.uuid4().hex,'input':value['id'],'revision':1,'repetitions':2}
        batch=owner.post('/api/cloud-generation/batches',json=request)
        assert batch.status_code==200,batch.text
        assert owner.post('/api/cloud-generation/batches',json=request).json()==batch.json()
        edit={'song_id':value['song_key'],'variant_id':'1','title':'Hosted song','lyrics':'New verse',
              'caption':'More guitars','style':'Rock','language':'en','expected_revision':1}
        assert owner.post(inp,json=edit).json()['revision']==2
        assert owner.post(inp,json=edit).status_code==409
        work={'gpu':'Test A40','workflow_sha256':music_workflow()['sha256'],'parameter_schema':2}
        first=pod.post('/api/cloud-generation/claim',json=work).json()['job']
        assert first['metadata']['lyrics']=='Old verse'
        assert first['parameters']['sampler_seed'].isdigit()
        assert not run(core.one('SELECT 1 FROM gbr_desktop_host'))
        run(core.db.batch([('UPDATE gbr_cloud_generation_queue SET lease_until=? WHERE run_id=?',(expired_lease,first['run_id']))]))
        same=standby.post('/api/cloud-generation/claim',json=work).json()['job']
        assert same['run_id']==first['run_id'] and same['attempt_id']!=first['attempt_id']
        assert same['parameters']==first['parameters']
        url='/api/cloud-generation/jobs/'+same['run_id']
        assert pod.post(url+'/progress',json={},headers={'X-GBR-Lease':first['lease']}).status_code==409
        signature=sha(RAW)
        assert standby.put('/api/cloud/objects/'+signature,content=RAW).status_code==200
        output={'source':{'sha256':signature,'size':len(RAW),'sample_rate':44100,'channels':2,'duration':6},
                'pcm_sha256':sha(b'test PCM'),'models':{'revision':'music3','dit':'minimax_fp16.safetensors','text_encoder':'minimax_bf16.safetensors','vae':'minimax_dav.safetensors'},'hardware':{'gpu_name':'Test A40'},
                'completed_yaml':'title: Hosted song\nlyrics: Old verse\n',
                'waveform':{'source_sha256':signature,'duration':6,'peaks':[]}}
        headers={'X-GBR-Lease':same['lease']}
        receipt=standby.post(url+'/complete',json=output,headers=headers)
        assert receipt.status_code==200,receipt.text
        assert standby.post(url+'/complete',json=output,headers=headers).json()==receipt.json()
        assert pod.post(url+'/complete',json=output,headers={'X-GBR-Lease':first['lease']}).status_code==409
        gid=receipt.json()['generation_id']
        identity=run(core.one('SELECT * FROM gbr_catalogue_recordings WHERE generation_id=?',(gid,)))
        assert identity['parent_exists'] and identity['variant_exists'] and identity['caption_root'],identity
        assert identity['caption_id'].startswith('recovered-')
        assert owner.get('/api/collaboration/takes/'+gid+'/audio').content==RAW
        assert owner.get('/api/cloud-generation/batches/'+request['id']).json()['completed']==1
        outcome=owner.get('/api/cloud/worker-queue').json()['history'][0]
        assert outcome['status']=='succeeded' and outcome['generation_id']==gid
        next_take=standby.post('/api/cloud-generation/claim',json=work).json()['job']
        assert next_take['run_id']!=same['run_id']
        assert next_take['parameters']['sampler_seed']!=same['parameters']['sampler_seed']
        details=owner.get('/api/collaboration/takes/'+gid+'/generation-settings')
        assert details.is_success,details.text
        settings=details.json()
        assert settings['caption']=='Dry guitars' and settings['lyrics']=='Old verse'
        assert owner.get('/api/collaboration/takes/'+gid+'/caption').json()=={'caption':'Dry guitars'}
        assert settings['parameters']['sampler_seed']==same['parameters']['sampler_seed']
        assert settings['parameters']['encoder_seed']==same['parameters']['encoder_seed']
        assert settings['hardware']['gpu_name']=='Test A40'
        assert settings['parameters']['dit']=='minimax_fp16.safetensors'
        assert settings['parameters']['vae']=='minimax_dav.safetensors'
        again=owner.post('/api/cloud-generation/batches',json={'id':uuid.uuid4().hex,'input':value['id'],
            'revision':2,'repetitions':1,'parameters':settings['parameters'],'lyrics_recording':gid,
            'caption_selection':{'recording':gid}})
        assert again.is_success,again.text
        cloned=pod.post('/api/cloud-generation/claim',json=work).json()['job']
        assert cloned['metadata']['lyrics']=='Old verse' and cloned['metadata']['caption']=='Dry guitars'
        assert cloned['parameters']['sampler_seed']==same['parameters']['sampler_seed']
        assert not run(core.one('SELECT 1 FROM gbr_cloud_bench WHERE id=?',(again.json()['id'],)))
        other=owner.post(inp,json={'title':'Another song','lyrics':'Different verse','caption':'Different caption',
            'style':'Pop','language':'en','expected_revision':0}).json()
        changed=owner.post('/api/cloud-generation/batches',json={'id':uuid.uuid4().hex,'input':other['id'],
            'revision':1,'repetitions':1,'parameters':{**settings['parameters'],'sampler_steps':42},
            'caption_selection':{'recording':gid}})
        assert changed.is_success,changed.text
        from _gbr_cloud.codec import get_json
        import json
        ref=run(core.one('SELECT payload_key FROM gbr_cloud_generation_batches WHERE id=?',(changed.json()['id'],)))
        frozen=run(get_json(core.bucket,json.loads(ref['payload_key'])))
        assert frozen['metadata']['lyrics']=='Different verse' and frozen['metadata']['caption']=='Dry guitars'
        assert frozen['parameters']['sampler_steps']==42




@pytest.mark.parametrize('discover_from_desktop',[False,True])
def test_generation_worker_claims_and_publishes_real_flac(cloud,tmp_path,monkeypatch,discover_from_desktop):
    from _gbr_cloud import generation_worker
    sys.path.insert(0,str(ROOT/'_02_generation/_tests'))
    from test_comfy_execution import server

    core,_=cloud
    owner,pod,unused=make_clients(core,'Pod','Unused')
    with owner,pod,unused,server(audio_subtype='PCM_16',channels=1) as (address,state):
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).status_code==200
        value=owner.post('/api/cloud-generation/inputs',json={'title':'Real worker fixture','caption':'A dry guitar',
            'lyrics':'First line','style':'Rock','expected_revision':0}).json()
        batch=owner.post('/api/cloud-generation/batches',json={'id':uuid.uuid4().hex,'input':value['id'],
                          'revision':1}).json()

        class WorkerTransport:
            receipt=None

            def request(self,path,value,*,headers=None):
                response=pod.post(path,json=value,headers=headers)
                assert response.status_code==200,response.text
                result=response.json()
                if path.endswith('/complete'):self.receipt=result
                return result

            def upload(self,path):
                raw=path.read_bytes()
                response=pod.put('/api/cloud/objects/'+sha(raw),content=raw,headers={'Content-Type':'audio/flac'})
                assert response.status_code==200,response.text
                return {'sha256':sha(raw),'size':len(raw)}

        transport=WorkerTransport()
        monkeypatch.setattr(generation_worker.Client,'load',lambda path:transport)
        if discover_from_desktop:
            from _gbr_generation.workers import Workers
            registry=Workers(SimpleNamespace())
            enabled={'id':'runpod|enabled','runpod':{'eligible':True,'auto_allocate':True},'enabled':True,
                     'connection':{'backend':'comfyui','address':address},
                     'status':{'online':True,'compatible':True,'busy':False}}
            disabled={**enabled,'id':'runpod|disabled','connection':{'backend':'comfyui','address':'http://127.0.0.1:1'},
                      'runpod':{'eligible':True,'auto_allocate':False},'status':{**enabled['status'],
                      'hardware':{'usable_vram_bytes':10**12}}}
            monkeypatch.setattr(registry,'list',lambda:[disabled,enabled])
            desktop=SimpleNamespace(workers=registry)
            generation_worker.run('existing-device',tmp_path,discover=lambda:generation_worker.discovered_comfy_url(desktop),once=True)
        else:
            generation_worker.run('existing-device',tmp_path,address,once=True)
        result=transport.receipt
        assert result['status']=='succeeded' and state['submissions']==1 and state['acked']
        assert not run(core.one('SELECT 1 FROM gbr_desktop_host'))
        recording=owner.get('/api/collaboration/takes/'+result['generation_id']+'/audio')
        assert recording.status_code==200 and recording.content.startswith(b'fLaC')
        assert owner.get('/api/cloud-generation/batches/'+batch['id']).json()['completed']==1
        assert run(core.one('SELECT duration_seconds FROM generation_timing_spans'))=={'duration_seconds':1.5}


def test_desktop_batch_can_retry_after_the_hosted_writing_head_changes(cloud):
    core,_=cloud
    owner,desktop,worker=make_clients(core)
    with owner,desktop,worker:
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).status_code==200
        source={'song_id':'11','title':'Desktop title','cluster':'Pop & Alternative Rock','caption':'Dry guitars','lyrics':'Original verse'}
        payload={'id':uuid.uuid4().hex,'source':source}
        path='/api/cloud-generation/device-batches'
        batch=desktop.post(path,json=payload)
        assert batch.status_code==200,batch.text
        edit=owner.post('/api/cloud-generation/inputs',json={
            **source,'lyrics':'New verse','expected_revision':1,
        })
        assert edit.status_code==200,edit.text
        assert desktop.post(path,json=payload).json()==batch.json()
        work={'gpu':'Test A40','workflow_sha256':music_workflow()['sha256'],'parameter_schema':2}
        job=worker.post('/api/cloud-generation/claim',json=work).json()['job']
        assert job['metadata']['lyrics']=='Original verse'


def test_legacy_reconciliation_reports_conflicts_and_only_inserts_missing_rows(cloud):
    core,_=cloud
    owner,host,second=make_clients(core)
    with owner,host,second:
        path='/api/cloud/ledger/reconcile'
        rows=[{'id':'song','title':'Different offline title','genre':'Rock','cluster':None},
              {'id':'missed-legacy-song','title':'Previously offline','genre':'Folk','cluster':None}]
        assert owner.post(path,json={'table':'songs','rows':rows}).status_code==401
        report=host.post(path,json={'table':'songs','rows':rows}).json()['rows']
        assert [row['status'] for row in report]==['conflict','missing']
        assert run(core.one("SELECT title FROM songs WHERE id='missed-legacy-song'")) is None
        receipt=host.post(path,json={'table':'songs','rows':rows,'apply':True}).json()['rows']
        assert [row['status'] for row in receipt]==['conflict','imported']
        assert run(core.one("SELECT title FROM songs WHERE id='song'"))=={'title':'Example'}
        assert host.post(path,json={'table':'songs','rows':rows,'apply':True}).json()['rows'][1]['status']=='same'


def test_published_local_alias_stays_out_of_unreviewed_and_linked_files_download(cloud):
    from io import BytesIO
    from zipfile import ZipFile
    core,_=cloud
    owner,worker,standby=make_clients(core)
    with owner,worker,standby,ThreadPoolExecutor(max_workers=1) as pool:
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).status_code==200
        take=laptop_take('released-local')
        raw_json=b'{"lighting":"verified"}'
        take['files']=[{'id':'fade-asset','name':'lights.json','kind':'project_lighting','size':len(raw_json),
                        'mtime_ns':'10','mime':'application/json'}]
        take['released_audio']=True
        register(worker,take)
        assert worker.post('/api/local-media/poll',json={}).status_code==200
        assert not any(t['generation_id']=='released-local' for t in owner.get('/api/collaboration/takes?queue=unreviewed').json()['takes'])
        path='/api/collaboration/takes/released-local/downloads'
        assert {a['id'] for a in owner.get(path).json()['assets'] if a['available']}=={'original','fade-asset'}
        response=pool.submit(owner.get,path+'/zip',params=[('file','fade-asset'),('file','original')])
        deadline=time.monotonic()+7
        served=set()
        while not response.done() and time.monotonic()<deadline:
            for row in worker.post('/api/local-media/poll',json={'stream':True}).json()['streams']:
                media=json.loads(row['media_json'])
                value=raw_json if media.get('asset_id')=='fade-asset' else RAW
                start=row['byte_start'];part=value[start:start+row['byte_count']]
                reply=worker.put('/api/local-media/ranges/'+row['id'],content=part,headers={'X-GBR-Lease':row['lease']})
                assert reply.status_code==200,reply.text
                served.add(media.get('asset_id'))
            time.sleep(.05)
        reply=response.result(timeout=10)
        assert served=={None,'fade-asset'}
        assert reply.status_code==200
        with ZipFile(BytesIO(reply.content)) as zipped:
            assert set(zipped.read(name) for name in zipped.namelist())=={RAW,raw_json}


def test_dismissed_audio_conflict_hides_review_aliases_and_preserves_records(cloud):
    core,_=cloud
    owner,worker,_=make_clients(core)
    review='/api/collaboration/takes'
    repair='/api/cloud/admin/sync-repair'
    take=laptop_take('conflict-a')
    alias={**take,'generation_id':'conflict-b','song_key':'12','metadata_key':'conflict-b'}
    with owner,worker:
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).is_success
        register(worker,take)
        register(worker,alias)
        assert {row['generation_id'] for row in owner.get(repair).json()['items']}=={'conflict-a','conflict-b'}
        score=dict.fromkeys(('audio_quality','composition','consistency','realism'),4)
        assert owner.post(review+'/conflict-a/review',json=score).is_success

        run(core.db.batch([('INSERT INTO gbr_cloud_review_conflict_dismissals VALUES(?,?,?)',
                           (take['audio_id'],'2026-12-19T00:00:00Z','simon'))]))
        assert not owner.get(repair).json()['items']
        for queue in ('all','reviewed','unreviewed'):
            listing=owner.get(review,params={'queue':queue}).json()
            assert not {'conflict-a','conflict-b'} & {row['generation_id'] for row in listing['takes']}
            assert not {'11','12'} & {row['id'] for row in listing['tracks']}
        assert run(core.one('SELECT composition FROM reviews WHERE generation_id=?',('conflict-a',)))=={'composition':4}
        assert run(core.one('SELECT song_key FROM gbr_cloud_review_takes WHERE generation_id=?',('conflict-b',)))=={'song_key':'12'}

        run(core.db.batch([('DELETE FROM gbr_cloud_review_conflict_dismissals WHERE audio_id=?',(take['audio_id'],))]))
        assert {row['generation_id'] for row in owner.get(repair).json()['items']}=={'conflict-a','conflict-b'}


def test_owner_downloads_previously_synced_preparation_without_a_review_listing(cloud):
    core,payload=cloud
    owner,worker,_=make_clients(core)
    with owner,worker:
        path='/api/collaboration/takes/generation/downloads'
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).status_code==200
        assert not run(core.one("SELECT 1 FROM gbr_cloud_review_takes WHERE generation_id='generation'"))
        items=owner.get(path)
        assert items.status_code==200,items.text
        assert {row['kind'] for row in items.json()['assets']}=={'original','generation-config','song-project'}
        assert owner.get(path+'/file/yaml').content==payload['yaml']['yaml'].encode()
        assert worker.get(path).status_code==403


def test_hosted_cancel_and_worker_dedication(cloud):
    core,_=cloud
    owner,pod,spare=make_clients(core,'RunPod A40','Dorne')
    with owner,pod,spare:
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).is_success
        source=owner.post('/api/cloud-generation/inputs',json={'title':'Cancel fixture','lyrics':'Verse','caption':'Guitar','style':'Rock','expected_revision':0}).json()
        batch=uuid.uuid4().hex
        assert owner.post('/api/cloud-generation/batches',json={'id':batch,'input':source['id'],'revision':1,'repetitions':3}).is_success
        work={'gpu':'A40','workflow_sha256':music_workflow()['sha256'],'parameter_schema':2}
        first=pod.post('/api/cloud-generation/claim',json=work).json()['job']
        device=run(core.one('SELECT worker_id FROM gbr_cloud_generation_queue WHERE run_id=?',(first['run_id'],)))['worker_id']
        assert owner.post('/api/cloud/devices/'+device+'/policy',json={'enabled':True,'capabilities':['lyric_alignment']}).is_success
        assert owner.post('/api/cloud-generation/takes/'+first['run_id']+'/cancel',json={}).is_success
        assert pod.post('/api/cloud-generation/jobs/'+first['run_id']+'/progress',json={},headers={'X-GBR-Lease':first['lease']}).status_code==409
        assert pod.post('/api/cloud-generation/claim',json=work).json()['job'] is None
        next_take=spare.post('/api/cloud-generation/claim',json=work).json()['job']
        assert next_take and next_take['run_id']!=first['run_id']
        assert owner.post('/api/cloud-generation/batches/'+batch+'/cancel',json={}).is_success
        details=owner.get('/api/cloud-generation/batches/'+batch).json()
        assert details['status']=='cancelled' and all(r['status']=='cancelled' for r in details['jobs'])


def test_blank_checkpoint_controls_do_not_inherit_old_lyric_models(cloud):
    core,_=cloud
    owner,pod,_=make_clients(core)
    with owner,pod:
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).is_success
        source=owner.post('/api/cloud-generation/inputs',json={'title':'Old model fixture','cluster':'Pop & Alternative Rock','lyrics':'Verse','caption':'Guitar',
            'expected_revision':0,'parameters':{'dit':'unavailable.safetensors','text_encoder':'old.safetensors','vae':'old-vae.safetensors'}}).json()
        work={'gpu':'A40','workflow_sha256':music_workflow()['sha256'],'parameter_schema':2}
        for controls,expected in [({},'auto'),({'dit':'minimax_music3_dit_fp32.safetensors'},'minimax_music3_dit_fp32.safetensors')]:
            batch=uuid.uuid4().hex
            response=owner.post('/api/cloud-generation/batches',json={'id':batch,'input':source['id'],'revision':1,'parameters':controls})
            assert response.is_success,response.text
            job=pod.post('/api/cloud-generation/claim',json=work).json()['job']
            assert job['parameters']['dit']==expected
            assert job['parameters']['text_encoder']==job['parameters']['vae']=='auto'
            assert owner.post('/api/cloud-generation/batches/'+batch+'/cancel',json={}).is_success


def test_worker_queue_preserves_job_outcomes_across_submissions(cloud):
    core,_=cloud
    owner,pod,spare=make_clients(core,'RunPod A40','Dorne')
    with owner,pod,spare:
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).is_success
        def enqueue(title,count):
            source=owner.post('/api/cloud-generation/inputs',json={
                'title':title,'lyrics':'Verse','caption':'Guitar','style':'Rock','expected_revision':0}).json()
            batch=uuid.uuid4().hex
            assert owner.post('/api/cloud-generation/batches',json={
                'id':batch,'input':source['id'],'revision':1,'repetitions':count}).is_success
            return batch
        moses=enqueue('Moses test',81)
        supply=enqueue('SheSupply test',5)
        path='/api/cloud/worker-queue'
        queue=owner.get(path).json()
        assert len(queue['jobs'])==86 and not queue['history']
        expected={job['id'] for job in queue['jobs']}
        work={'gpu':'A40','workflow_sha256':music_workflow()['sha256'],'parameter_schema':2}
        first=pod.post('/api/cloud-generation/claim',json=work).json()['job']
        assert pod.post('/api/cloud-generation/jobs/'+first['run_id']+'/fail',
            json={'error':'Missing model','retryable':False},
            headers={'X-GBR-Lease':first['lease']}).json()['status']=='failed'
        assert owner.post('/api/cloud-generation/batches/'+supply+'/cancel',json={}).is_success
        queue=owner.get(path).json()
        outcomes={job['id']:job for job in queue['history']}
        assert outcomes[first['run_id']]['error']=='Missing model'
        assert outcomes[first['run_id']]['status']=='failed'
        assert len(queue['jobs'])==80 and len(outcomes)==6
        assert {job['id'] for job in queue['jobs']}|set(outcomes)==expected
        assert all(not row['editable'] and not row['cancellable'] for row in outcomes.values())
        assert sum(row['batch_id']==moses for row in queue['jobs'])==80


def test_desktop_hosted_discovery_never_claims_remote_pod(monkeypatch):
    sys.path.insert(0,str(ROOT/"_99_tools/_workers_infdit"))
    sys.path.insert(0,str(ROOT/"_02_generation"))
    from _gbr_cloud import generation_worker
    from _gbr_cloud.generation_worker import discovered_comfy_url,local_comfy_url
    from _gbr_generation.workers import Workers
    registry=Workers(SimpleNamespace())
    local={'id':'local','enabled':True,'connection':{'backend':'comfyui','address':'http://127.0.0.1:8188'},
           'status':{'online':True,'compatible':True,'busy':False}}
    remote={**local,'id':'runpod|remote','runpod':{'eligible':True,'auto_allocate':True},
            'connection':{'backend':'comfyui','address':'https://remote.example'}}
    monkeypatch.setattr(generation_worker,'reachable_local_comfy',lambda address:address==local['connection']['address'])
    local['status']={} # fresh discovery must not depend on any cached status
    registry.list=lambda:[remote,local]
    assert discovered_comfy_url(SimpleNamespace(workers=registry),local_only=True)==local['connection']['address']
    registry.list=lambda:[remote]
    assert discovered_comfy_url(SimpleNamespace(workers=registry),local_only=True)==local['connection']['address']
    registry.list=lambda:[remote,{**local,'enabled':False}]
    assert discovered_comfy_url(SimpleNamespace(workers=registry),local_only=True) is None
    assert discovered_comfy_url(SimpleNamespace(workers=registry),local_only=True,configured='http://localhost:9000')=='http://localhost:9000'
    with pytest.raises(ValueError):local_comfy_url('https://remote.example')


def test_cloud_writing_revisions_and_independent_caption(cloud):
    core,_=cloud
    owner,pod,_=make_clients(core,'RunPod QA')
    with owner,pod:
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).is_success
        authoring=owner.get('/api/writing/authoring')
        assert authoring.is_success,authoring.text
        root='Hip-Hop & Rap'
        assert root in authoring.json()['clusters']
        palette=owner.get('/api/writing/caption-palette',params={'root':root}).json()
        assert any(row['kind']=='instrument' for row in palette)
        text='Global Metadata\nBasic Attributes: Hip-Hop & Rap / UK Drill. 130 BPM.\nGlobal Emotional Progression: Aggressive.'
        imported=owner.post('/api/writing/caption-import',json={'text':text,'root':root})
        assert imported.is_success,imported.text
        design=imported.json()['recipe']
        preview=owner.post('/api/writing/caption-recipes/preview',json=design)
        assert preview.is_success,preview.text
        caption_id=uuid.uuid4().hex
        created=owner.post('/api/writing/caption-recipes',json={'request_id':caption_id,'recipe':design,'version':'QA caption'})
        assert created.is_success,created.text
        original=owner.get('/api/writing/caption-library/'+caption_id).json()
        revised=owner.post('/api/writing/caption-recipes/'+caption_id,json={'recipe':design,'expected':original['current'],'edited_caption':original['caption']+'\nProduction note: raw.'})
        assert revised.is_success,revised.text
        assert owner.get('/api/writing/caption-library/'+caption_id,params={'revision':original['revision']}).json()['caption']==original['caption']
        listing=owner.get('/api/writing/caption-library').json()['captions']
        assert next(r for r in listing if r['id']==caption_id)['version_count']==2
        exported=[];offset=0
        while True:
            response=owner.get('/api/writing/caption-export',params={'fields':'caption_id,revision,is_current,caption','history':True,'offset':offset})
            assert response.is_success,response.text
            page=response.json()
            exported.extend(r for r in page['rows'] if r['caption_id']==caption_id)
            if len(exported)==2 or page['next_offset'] is None:break
            offset=page['next_offset']
        assert len(exported)==2
        assert next(r for r in exported if not r['is_current'])['caption']==original['caption']
        assert next(r for r in exported if r['is_current'])['caption'].endswith('Production note: raw.')
        inp='/api/cloud-generation/inputs'
        saved=owner.post(inp,json={'title':'Cloud lyrics','lyrics':'First lyrics','caption':'Original song caption','version_name':'First','expected_revision':0}).json()
        assert owner.post(inp,json={'song_id':saved['song_key'],'title':'Cloud lyrics','lyrics':'New lyrics','caption':'Original song caption','version_name':'Second','expected_revision':1}).is_success
        assert owner.get(inp+'/'+saved['id']+'/versions/1').json()['metadata']['lyrics']=='First lyrics'
        assert len(owner.get(inp+'/'+saved['id']+'/versions').json()['versions'])==2
        batch=owner.post('/api/cloud-generation/batches',json={'id':uuid.uuid4().hex,'input':saved['id'],'revision':2,'caption_selection':{'id':caption_id,'revision':original['revision']}})
        assert batch.is_success,batch.text
        job=pod.post('/api/cloud-generation/claim',json={'gpu':'QA GPU','workflow_sha256':music_workflow()['sha256'],'parameter_schema':2}).json()['job']
        assert job['metadata']['caption']==original['caption']
        assert job['metadata']['lyrics']=='New lyrics'
        assert job['metadata']['caption_template_id']==caption_id
        assert 'caption_template_id: '+json.dumps(caption_id) in job['yaml']
        assert run(core.one('SELECT caption_id FROM gbr_catalogue_run_captions WHERE run_id=?',(job['run_id'],)))=={'caption_id':caption_id}


def test_dedicated_runpod_credentials_are_scoped(cloud):
    core,_=cloud
    owner,_,_=make_clients(core)
    with owner:
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).is_success
        token=owner.post('/api/cloud/admin/runpod-token',json={}).json()['token']
        with TestClient(create_app(core.db,core.bucket,secret='test-secret',password=password_hash(PASSWORD)),base_url=ORIGIN) as pod:
            enrolled=pod.post('/api/cloud/runpod/enrol',json={'pod_id':'test-pod','token':token})
            assert enrolled.is_success,enrolled.text
            credential=enrolled.json()
            pod.headers['Authorization']='Bearer '+credential['token']
            assert pod.get('/api/cloud/devices').status_code==403
            assert pod.post('/api/cloud-generation/claim',json={'gpu':'QA A40','workflow_sha256':music_workflow()['sha256'],'parameter_schema':2}).is_success
            assert pod.post('/api/cloud/admin/runpod-token',json={}).status_code==403
            assert owner.post('/api/cloud/admin/runpod-token',json={'revoke':True}).is_success
        with TestClient(create_app(core.db,core.bucket,secret='test-secret',password=password_hash(PASSWORD)),base_url=ORIGIN) as pod:
            assert pod.post('/api/cloud/runpod/enrol',json={'pod_id':'other','token':token}).status_code==403


def test_history_import_does_not_replace_cloud_head(cloud):
    core,_=cloud
    owner,host,other=make_clients(core)
    with owner,host,other:
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).is_success
        device_id=run(core.one("SELECT id FROM gbr_cloud_devices WHERE name='Dorne'"))['id']
        run(core.db.batch([("INSERT INTO gbr_desktop_host VALUES(1,?,?,'{}')",(device_id,time.time()))]))
        path='/api/writing/desktop-seed'
        text='Global Metadata\nBasic Attributes: Hip-Hop & Rap / UK Drill. 130 BPM.'
        payload={'id':'desktop-qa','root':'Hip-Hop & Rap','style':'UK Drill','version':'Desktop QA','revision':sha(text.encode()),'caption':text,'saved_at':time.time()-100,'head':True,'note':'First'}
        assert other.post(path,json=payload).status_code==403
        assert host.post(path,json=payload).is_success
        changed={**payload,'caption':text+'\nNew detail','head':True}
        changed['revision']=sha(changed['caption'].encode())
        response=host.post(path,json=changed)
        assert response.is_success,response.text
        assert response.json()['current']==payload['revision']
        assert response.json()['versions']==2
        assert host.post(path,json=changed).json()['versions']==2
        assert owner.get('/api/writing/caption-library/desktop-qa').json()['caption']==text
        inp='/api/cloud-generation/inputs'
        saved=owner.post(inp,json={'title':'Historical lyrics','lyrics':'Cloud current','caption':'Guitar','expected_revision':0,'album_name':'QA album','album_position':2,'inspiration_author':'Test artist'}).json()
        source={'song_id':saved['song_key'],'variant_id':'1','title':'Historical lyrics','lyrics':'Desktop version','caption':'Guitar','desktop_saved_at':time.time()-100}
        result=host.post('/api/cloud-generation/seed',json={'inputs':[source]})
        assert result.is_success,result.text
        assert result.json()['inputs'][0]['seed_state']=='historical'
        assert owner.get(inp+'/'+saved['id']).json()['metadata']['lyrics']=='Cloud current'
        assert owner.get(inp+'/'+saved['id']+'/versions/2').json()['metadata']['lyrics']=='Desktop version'
        assert host.post('/api/cloud-generation/seed',json={'inputs':[source]}).json()['inputs'][0]['imported_revision']==2
        saved2=owner.post(inp,json={'song_id':saved['song_key'],'title':'Historical lyrics','lyrics':'New cloud edit','caption':'Guitar','expected_revision':1})
        assert saved2.is_success,saved2.text
        assert saved2.json()['revision']==3


def test_worker_inventory_reports_missing_models(cloud):
    from _gbr_cloud.generation_worker import describe_inventory
    core,_=cloud
    owner,host,_=make_clients(core)
    with owner,host:
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).is_success
        info=describe_inventory({'system':{},'devices':[{'name':'Test GPU','vram_total':100}]},{},music_workflow(),lambda _:True)
        assert info['status']=='incompatible' and info['missing_nodes']
        assert host.post('/api/cloud-generation/inventory',json=info).is_success
        row=next(r for r in owner.get('/api/cloud/devices').json()['devices'] if r['name']=='Dorne')
        assert row['inventory']['status']=='incompatible' and row['online']
        assert 'music_generation' not in row['capabilities']


def test_test_bench_uses_same_queue_without_polluting_review(cloud):
    core,_=cloud
    owner,pod,spare=make_clients(core)
    with owner,pod,spare:
        owner.post('/api/cloud/login',json={'password':PASSWORD})
        base={'title':'Bench fixture','lyrics':'Original words','caption':'Dry guitar','cluster':'Rock','style':'Rock'}
        saved=owner.post('/api/cloud-generation/inputs',json={**base,'expected_revision':0}).json()
        trial=uuid.uuid4().hex
        edited={**base,'lyrics':'Changed words'}
        response=owner.post('/api/cloud-generation/bench',json={'id':trial,'input':saved['id'],'revision':1,'baseline':base,'edited':edited,
            'parameters':{'duration':45,'encoder_seed':'1234','sampler_seed':'1234'}})
        assert response.is_success,response.text
        assert owner.get('/api/cloud-generation/batches').json()['batches']==[]
        job=pod.post('/api/cloud-generation/claim',json={'gpu':'Test A40','workflow_sha256':music_workflow()['sha256'],'parameter_schema':2}).json()['job']
        assert job['metadata']['lyrics']=='Changed words' and job['parameters']['duration']==45
        digest=sha(RAW);assert pod.put('/api/cloud/objects/'+digest,content=RAW).is_success
        output={'source':{'sha256':digest,'size':len(RAW),'sample_rate':44100,'channels':2,'duration':45},
                'pcm_sha256':sha(b'bench PCM'),'models':{},'hardware':{}}
        result=pod.post('/api/cloud-generation/jobs/'+job['run_id']+'/complete',json=output,headers={'X-GBR-Lease':job['lease']})
        assert result.is_success,result.text
        assert result.json()['generation_id'] is None
        assert owner.get('/api/cloud-generation/bench/'+trial+'/audio',headers={'Range':'bytes=0-9'}).content==RAW[:10]
        assert owner.get('/api/cloud-generation/bench/'+trial).json()['baseline']==base
        assert owner.get('/api/cloud-generation/inputs/'+saved['id']).json()['metadata']['lyrics']=='Original words'
        assert owner.get('/api/collaboration/takes?queue=all').json()['takes']==[]


def test_studio_and_lab_priority_are_independent(cloud):
    core,_=cloud
    owner,pod,spare=make_clients(core)
    with owner,pod,spare:
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).is_success
        url='/api/cloud/worker-parameters'
        data=owner.get(url).json()
        # Existing installations without a Lab priority get the higher default.
        data['jobs']['music_generation'].pop('lab_priority',None)
        assert owner.post('/api/cloud/admin/worker-parameters',json={'revision':data['revision'],'jobs':data['jobs']}).is_success
        data=owner.get(url).json()
        assert data['jobs']['music_generation']['lab_priority']==1
        data['jobs']['music_generation'].update(priority=-1,lab_priority=2)
        assert owner.post('/api/cloud/admin/worker-parameters',json={'revision':data['revision'],'jobs':data['jobs']}).is_success
        base={'title':'Priority fixture','lyrics':'Original words','caption':'Dry guitar','cluster':'Rock','style':'Rock'}
        saved=owner.post('/api/cloud-generation/inputs',json={**base,'expected_revision':0}).json()
        batch=owner.post('/api/cloud-generation/batches',json={'id':uuid.uuid4().hex,'input':saved['id'],'revision':1})
        assert batch.is_success,batch.text
        trial=uuid.uuid4().hex
        response=owner.post('/api/cloud-generation/bench',json={'id':trial,'input':saved['id'],'revision':1,'baseline':base,'edited':{**base,'lyrics':'Lab priority'},'parameters':{'duration':45}})
        assert response.is_success,response.text
        rows=run(core.db.all('SELECT priority FROM gbr_cloud_generation_queue ORDER BY priority DESC'))
        assert [r['priority'] for r in rows]==[2,-1]
        job=pod.post('/api/cloud-generation/claim',json={'gpu':'Test A40','workflow_sha256':music_workflow()['sha256'],'parameter_schema':2}).json()['job']
        assert job['metadata']['lyrics']=='Lab priority'
        assert run(core.one('SELECT priority FROM gbr_cloud_generation_queue WHERE run_id=?',(job['run_id'],)))['priority']==2


def test_library_status_and_undo(cloud):
    core,_=cloud
    owner,pod,spare=make_clients(core)
    with owner,pod,spare:
        owner.post('/api/cloud/login',json={'password':PASSWORD})
        run(core.db.batch([("INSERT INTO gbr_cloud_review_takes(generation_id,song_key,created_at) VALUES('generation','1','2026-12-20')",())]))
        row=owner.get('/api/collaboration/takes?queue=all&library=true').json()['takes'][0]
        expected={k:row[k] for k in ('publication_status','publication_revision','rejected')}
        url='/api/collaboration/takes/generation/library-status'
        rejected=owner.post(url,json={'status':'unflagged','expected':expected})
        assert rejected.is_success,rejected.text
        assert rejected.json()['rejected']==0
        assert run(core.projects())['projects']==[]
        assert owner.post(url,json={'status':'approved','expected':expected}).status_code==409
        restored=owner.post('/api/collaboration/library/undo/'+rejected.json()['action'],json={})
        assert restored.is_success,restored.text
        assert restored.json()['publication_status']=='selected' and restored.json()['rejected']==0
        assert len(run(core.projects())['projects'])==1
        expected={k:restored.json()[k] for k in ('publication_status','publication_revision','rejected')}
        rejected=owner.post(url,json={'status':'unflagged','expected':expected}).json()
        expected={k:rejected[k] for k in ('publication_status','publication_revision','rejected')}
        for choice in ('approved','published'):
            assert owner.post(url,json={'status':choice,'expected':expected}).status_code==400
        assert owner.post('/api/collaboration/takes/generation/review',json={'audio_quality':0,'composition':2,'consistency':3}).status_code==400
        assert owner.post('/api/collaboration/takes/generation/review',json={'audio_quality':0,'composition':2,'consistency':3,'realism':4}).is_success
        assert owner.post(url,json={'status':'approved','expected':expected}).is_success
        assert owner.get('/api/collaboration/takes?queue=all&library=true').json()['takes'][0]['fully_rated']
        assets=owner.get('/api/collaboration/takes/generation/downloads').json()['assets']
        original=next(a for a in assets if a['kind']=='original')
        assert original['available'] and original['mime']=='audio/flac'
        assert owner.get('/api/collaboration/takes/generation/downloads/file/'+original['id']).content==b'example audio bytes'


def test_catalogue_identity_repairs_and_bookmarks(cloud):
    core,_=cloud
    owner,pod,spare=make_clients(core)
    with owner,pod,spare:
        owner.post('/api/cloud/login',json={'password':PASSWORD})
        url='/api/cloud-generation/inputs'
        base=owner.post(url,json={'song_id':'123','variant_id':'1','title':'Old title','lyrics':'Verse','expected_revision':0}).json()
        alt=owner.post(url,json={'song_id':'123','variant_id':'2','title':'Old title','lyrics':'Other verse','expected_revision':0}).json()
        run(core.db.batch([("INSERT INTO gbr_cloud_review_takes(generation_id,song_key,created_at) VALUES('generation','123','2026-12-20')",())]))
        row=owner.get('/api/collaboration/takes?queue=all&library=true').json()['takes'][0]
        assert row['title']=='Old title' and row['parent_exists'] and not row['variant_exists']
        audit=owner.get('/api/collaboration/library/exceptions')
        assert audit.is_success,audit.text
        assert any('Missing variant' in r['issues'] for r in audit.json()['issues'])
        official=next(r for r in audit.json()['captions'] if r['source']=='official')
        assert official['version'] and '-' not in official['version']
        repaired=owner.post('/api/collaboration/library/exceptions',json={'ids':['generation'],'song_key':'123','variant_key':'2','caption_id':official['id']})
        assert repaired.is_success,repaired.text
        saved=owner.post(url,json={'song_id':'123','variant_id':'2','title':'New title','version_name':'Alternate','lyrics':'Other verse','expected_revision':1})
        assert saved.is_success,saved.text
        assert owner.get(url+'/'+base['id']).json()['metadata']['title']=='New title'
        assert owner.get(url+'/'+alt['id']+'/versions/1').json()['metadata']['title']=='Old title'
        original=owner.get('/api/writing/caption-library/'+official['id']).json()
        new_root=next(r['cluster'] for r in audit.json()['captions'] if r['cluster']!=official['cluster'])
        moved=owner.post('/api/writing/caption-library/'+official['id']+'/identity',json={'root':new_root,'style':'New caption name','version':'Named variation'})
        assert moved.is_success,moved.text
        after=owner.get('/api/writing/caption-library/'+official['id']).json()
        assert after['caption']==original['caption'] and after['current']==original['current']
        assert after['metadata']['style']=='New caption name' and after['metadata']['cluster']==new_root
        run(core.db.batch([("INSERT INTO gbr_cloud_review_queue(generation_id,username,bookmarked) VALUES('generation','esther',1)",())]))
        row=owner.get('/api/collaboration/takes?queue=all&library=true').json()['takes'][0]
        assert row['title']=='New title' and row['variant_name']=='Alternate' and row['style']=='New caption name' and row['cluster']==new_root
        assert row['bookmark_reviewers']==['esther'] and not row['bookmarked']
        assert owner.get('/api/preparation/projects?bookmark_filter=all').json()['projects'][0]['bookmark_reviewers']==['esther']
        assert owner.get('/api/preparation/projects?bookmark_filter=mine').json()['projects']==[]


def test_library_index_skips_existing_and_tolerates_legacy_json(cloud):
    core,_=cloud
    owner,host,second=make_clients(core)
    with owner,host,second:
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).status_code==200
        run(core.db.batch([("UPDATE gbr_cloud_projects SET source_json='not-json' WHERE generation_id='generation'",()),
                           ("INSERT INTO generation_metadata(generation_id,parsed_json,embedded_json,metadata_status) VALUES('generation','not-json','{}','legacy')",())]))
        first=owner.post('/api/collaboration/library/index',json={})
        assert first.status_code==200,first.text
        assert first.json()['count']==1
        assert run(core.one("SELECT song_key FROM gbr_cloud_review_takes WHERE generation_id='generation'"))['song_key']=='local-song'
        assert owner.post('/api/collaboration/library/index',json={}).json()['count']==0
        assert owner.get('/api/collaboration/takes?library=true').status_code==200


def test_pod_alignment_claim_and_asset_scope(cloud):
    from test_cloud import save
    core,_=cloud
    owner,_,_=make_clients(core)
    revision=save(core)['revision_id']
    queued=run(core.enqueue('generation','lyric_alignment',{'song_project_id':revision}))
    preview=run(core.enqueue('generation','mix_preview',{'song_project_id':revision}))
    with owner:
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).is_success
        token=owner.post('/api/cloud/admin/runpod-token',json={}).json()['token']
        with TestClient(create_app(core.db,core.bucket,secret='test-secret',password=password_hash(PASSWORD)),base_url=ORIGIN) as pod:
            credential=pod.post('/api/cloud/runpod/enrol',json={'pod_id':'alignment-pod','token':token}).json()
            pod.headers['Authorization']='Bearer '+credential['token']
            asset=run(core.one("SELECT source_asset FROM gbr_cloud_projects WHERE generation_id='generation'"))['source_asset']
            assert pod.get('/api/preparation/artifacts/'+asset).status_code==403
            beat={'capabilities':['lyric_alignment','audio_render','release_tempo'],'tempo_render_version':2,'memory_available_bytes':32*2**30,'scratch_available_bytes':32*2**30,
                  'gpu':{'name':'A40','vram_bytes':48*2**30},'tools':{'GPU alignment':True}}
            assert pod.post('/api/cloud/heartbeat',json=beat).is_success
            task=pod.post('/api/cloud/claim',json={}).json()['task']
            assert task['id']==queued['id']
            assert pod.get('/api/preparation/artifacts/'+asset).is_success
            assert pod.post('/api/cloud/tasks/'+task['id']+'/fail',json={'lease':task['lease'],'error':'test'}).is_success
            assert pod.get('/api/preparation/artifacts/'+asset).status_code==403
            run(core.db.batch([("UPDATE gbr_cloud_devices SET last_seen=0 WHERE name IN ('Dorne','Office')",())]))
            assert pod.post('/api/cloud/claim',json={}).json()['task']['id']==preview['id']
            assert run(core.task(preview['id']))['status']=='running'
            assert pod.get('/api/cloud/devices').status_code==403

def test_worker_defaults_and_legacy_schema_fence(cloud):
    core,_=cloud
    owner,pod,_=make_clients(core)
    with owner,pod:
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).is_success
        url='/api/cloud/worker-parameters'
        data=owner.get(url).json()
        data['jobs']['music_generation']['priority']=2
        update={'revision':data['revision'],'jobs':data['jobs']}
        assert owner.post('/api/cloud/admin/worker-parameters',json=update).is_success
        assert owner.post('/api/cloud/admin/worker-parameters',json=update).status_code==409
        assert owner.get(url).json()['jobs']['music_generation']['priority']==2
        source=owner.post('/api/cloud-generation/inputs',json={'title':'Defaults test','cluster':'Pop & Alternative Rock','caption':'Guitar','lyrics':'Verse','expected_revision':0,'parameters':{'sampler':'heun','scheduler':'karras'}}).json()
        assert owner.post('/api/cloud-generation/batches',json={'id':uuid.uuid4().hex,'input':source['id'],'revision':1}).is_success
        worker={'gpu':'A40','workflow_sha256':music_workflow()['sha256']}
        assert pod.post('/api/cloud-generation/claim',json=worker).json()['job'] is None
        job=pod.post('/api/cloud-generation/claim',json={**worker,'parameter_schema':2}).json()['job']
        assert job['parameters']['sampler']=='euler' and job['parameters']['scheduler']=='ddim_uniform'
        assert job['parameters']['vae']=='auto' and job['model_catalogue']
        assert run(core.one('SELECT priority FROM gbr_cloud_generation_queue WHERE run_id=?',(job['run_id'],)))['priority']==2


def test_review_track_picker_only_includes_pending_tracks(cloud):
    core,_=cloud
    owner,host,second=make_clients(core)
    with owner,host,second:
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).status_code==200
        for gid,key in [('pending','11'),('completed','12'),('rejected','13')]:
            register(host,{**laptop_take(gid),'song_key':key})
        review='/api/collaboration/takes'
        score=dict.fromkeys(('audio_quality','composition','consistency','realism'),4)
        assert owner.post(review+'/completed/review',json=score).status_code==200
        assert owner.post(review+'/rejected/queue',json={'field':'skipped','enabled':True}).status_code==200
        reply=owner.get(review,params={'queue':'unreviewed'}).json()
        assert {t['id'] for t in reply['tracks']}=={'11'}
        assert {t['generation_id'] for t in reply['takes']}=={'pending'}
        assert owner.post(review+'/pending/review',json=score).status_code==200
        assert owner.get(review,params={'queue':'unreviewed'}).json()['tracks']==[]
        assert {'11','12','13'}<={t['id'] for t in owner.get(review).json()['tracks']}


def test_untested_pair_plan_is_persistent_and_fenced(cloud):
    core,_=cloud
    owner,pod,spare=make_clients(core)
    with owner,pod,spare:
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).is_success
        saved=owner.post('/api/cloud-generation/inputs',json={'title':'Pair test','lyrics':'Verse','expected_revision':0}).json()
        captions=owner.get('/api/writing/caption-library').json()['captions']
        docs=[owner.get('/api/writing/caption-library/'+c['id']).json() for c in captions[:2]]
        choices=[{'id':doc['id'],'revision':doc['revision']} for doc in docs]
        existing=owner.post('/api/cloud-generation/batches',json={'id':uuid.uuid4().hex,'input':saved['id'],'revision':saved['revision'],'caption_selection':choices[0]})
        assert existing.is_success,existing.text
        work={'gpu':'A40','workflow_sha256':music_workflow()['sha256'],'parameter_schema':2}
        ordinary=pod.post('/api/cloud-generation/claim',json=work).json()['job']
        assert ordinary
        pid=uuid.uuid4().hex
        start=owner.post('/api/cloud-generation/pair-plans',json={'id':pid,'inputs':[{'id':saved['id'],'revision':saved['revision']}],'captions':choices,'parameters':{}})
        assert start.is_success,start.text
        next_job=spare.post('/api/cloud-generation/claim',json=work)
        assert next_job.is_success,next_job.text
        assert next_job.json()['job'] is not None,repr(run(core.db.all('SELECT state,error,worker_id,caption_id FROM gbr_cloud_pair_items')))
        assert next_job.json()['job']['caption_selection']==choices[1]
        assert pod.post('/api/cloud-generation/claim',json=work).json()['job'] is None
        plan=owner.get('/api/cloud-generation/pair-plans').json()['plans'][0]
        assert plan['skipped']==1 and plan['active']==1
        assert owner.post('/api/cloud-generation/pair-plans/'+pid+'/cancel',json={}).is_success
        assert owner.get('/api/cloud-generation/pair-plans').json()['plans'][0]['state']=='cancelled'

def test_repair_recent_caption_link_uses_exact_catalogue_text(cloud,monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT/'_01_writing'))
    from _gbr_cloud.catalogue_management import caption_index,repair_caption_links
    from _gbr_cloud.hosted_writing import stored,document
    core,_=cloud
    state,_=run(stored(core))
    catalogue,index=caption_index(state)
    identifier=next(iter(next(v for v in index.values() if len(v)==1)))
    caption=document(state,identifier)['caption']
    # The original file metadata was saved without a caption ID.
    run(core.db.batch([("INSERT INTO generation_metadata(generation_id,parsed_json,embedded_json,metadata_status) VALUES(?,?,'{}','valid')",('generation',json.dumps({'caption':caption}))) ]))
    report=run(repair_caption_links(core))
    assert report['checked']==1 and report['linked']==1
    assert run(core.one("SELECT caption_id FROM gbr_catalogue_recordings WHERE generation_id='generation'"))=={'caption_id':identifier}
    assert run(core.one("SELECT parsed_json FROM generation_metadata WHERE generation_id='generation'"))=={'parsed_json':json.dumps({'caption':caption})}


def test_repair_caption_library_evidence_groups_and_scores(cloud,monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT/'_01_writing'))
    from _gbr_cloud.catalogue_management import caption_index,repair_caption_links
    from _gbr_cloud.hosted_writing import stored,document,excluded_family,caption_statistics,commit,_family
    import re
    core,_=cloud
    state,tag=run(stored(core))
    catalogue,index=caption_index(state)
    families={}
    for cid,row in catalogue.items():
        if row['source']=='official':families.setdefault(re.sub(r'_[0-9]+$','',cid),[]).append(cid)
    siblings=next(f for f in families.values() if len(f)>1)
    assert set(siblings)<=excluded_family(state,siblings[0])
    legacy={'test-name':{'cluster':'Rock','template_source':'custom'},'test-name-2':{'cluster':'Rock','template_source':'custom'},'another-name':{'cluster':'Rock','template_source':'custom'}}
    assert _family({'captions':{}},legacy,'test-name')==_family({'captions':{}},legacy,'test-name-2')
    assert _family({'captions':{}},legacy,'another-name')!=_family({'captions':{}},legacy,'test-name')
    unique=next(iter(next(v for v in index.values() if len(v)==1)))
    state.setdefault('groups',{})[unique]='Brass'
    assert run(commit(core,state,tag)) is None
    state,_=run(stored(core))
    assert document(state,unique)['metadata']['subgroup']=='Brass'
    assert document(state,unique)['metadata']['style']==catalogue[unique]['style']
    caption=document(state,unique)['caption']
    run(core.db.batch([("INSERT INTO generation_metadata(generation_id,parsed_json,embedded_json,metadata_status) VALUES(?,?,'{}','valid')",('generation',json.dumps({'caption':caption})))]))
    assert run(repair_caption_links(core,create=True))['linked']==1
    assert run(caption_statistics(core))[unique]['generation_count']==1
    assert not run(repair_caption_links(core,create=True))['more']
    assert run(repair_caption_links(core,create=True))['already']==1


def test_unsaved_fast_bench_and_audio_download(cloud):
    core,_=cloud
    owner,pod,spare=make_clients(core)
    with owner,pod,spare:
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).is_success
        base={'title':'','lyrics':'','caption':'Dry guitar','cluster':'Rock','style':'Rock'}
        before=owner.get('/api/cloud-generation/inputs').json()
        trial=uuid.uuid4().hex
        response=owner.post('/api/cloud-generation/bench',json={'id':trial,'baseline':base,'edited':base,'mode':'fast','parameters':{'duration':30}})
        assert response.is_success,response.text
        assert owner.get('/api/cloud-generation/inputs').json()==before
        assert owner.get('/api/cloud-generation/bench').json()['trials'][0]['input_id'] is None
        assert owner.get('/api/cloud-generation/bench').json()['trials'][0]['mode']=='fast'
        job=pod.post('/api/cloud-generation/claim',json={'gpu':'Test A40','workflow_sha256':music_workflow()['sha256'],'parameter_schema':2}).json()['job']
        assert job['metadata']['lyrics']=='' and job['metadata']['caption']=='Dry guitar'
        assert all(job['parameters'][role]=='auto-smallest' for role in ('dit','text_encoder','vae'))
        digest=sha(RAW);assert pod.put('/api/cloud/objects/'+digest,content=RAW).is_success
        output={'source':{'sha256':digest,'size':len(RAW),'sample_rate':44100,'channels':2,'duration':30},
                'pcm_sha256':sha(b'fast PCM'),'models':{},'hardware':{}}
        result=pod.post('/api/cloud-generation/jobs/'+job['run_id']+'/complete',json=output,headers={'X-GBR-Lease':job['lease']})
        assert result.is_success,result.text
        audio=owner.get('/api/cloud-generation/bench/'+trial+'/audio?download=true')
        assert audio.content==RAW and audio.headers['content-disposition'].startswith('attachment;')
        assert owner.get('/api/collaboration/takes?queue=all').json()['takes']==[]


def test_release_genre_uses_caption_subgroup():
    from _gbr_preparation.release_catalogue import release_genre
    genre=release_genre({'cluster':'Cinematic Orchestral & Epic','style':'Epic Anthem','subgroup':'Brass'})
    assert genre['cluster']==genre['parent_genre']=='Cinematic Orchestral & Epic'
    assert genre['child_genre']=='Brass'


def test_group_changes_reconcile_public_galaxy_without_republishing(cloud):
    from test_cloud import Bucket
    from _gbr_cloud.hosted_writing import stored,document,commit
    from _gbr_cloud.catalogue_management import caption_index,refresh_public
    from _gbr_preparation.release_catalogue import destination
    core,_=cloud;core.public=Bucket()
    state,tag=run(stored(core))
    catalogue,_=caption_index(state)
    cid=next(iter(catalogue));meta=document(state,cid)['metadata']
    state.setdefault('groups',{})[cid]='Brass'
    run(commit(core,state,tag))
    track={'id':'release-fixture','title':'Unchanged','visibility':'public','genre':{'cluster':'Old root','child_genre':'Old group'},'audio':{'flac':'same.flac'}}
    run(core.db.batch([
        ("INSERT INTO gbr_catalogue_caption_identity VALUES(?,?,?,?)",(cid,meta['cluster'],meta['style'],meta['version'])),
        ("INSERT INTO gbr_catalogue_recording_assignments VALUES('generation',NULL,?)",(cid,)),
        ("UPDATE publishing_selection SET status='published' WHERE generation_id='generation'",()),
        ("INSERT INTO processing_tasks(id,generation_id,kind,status,fingerprint,recipe_json,input_sha256,created_at) VALUES('release','generation','release_prepare','done','fixture',?,'a','2026-12-20')",(json.dumps({'track':track}),))
    ]))
    pointer,fmt=destination('public')
    run(core.public.put(pointer,json.dumps({'format':fmt,'tracks':[track]}).encode(),'application/json'))
    result=run(refresh_public(core,all_linked=True,genre_only=True))
    assert result['published_updated']==1 and not result['publication_warning']
    changed=json.loads(core.public.files[pointer])['tracks'][0]
    assert changed['genre']['cluster']==meta['cluster'] and changed['genre']['child_genre']=='Brass'
    assert changed['title']==track['title'] and changed['audio']==track['audio']
    assert run(refresh_public(core,all_linked=True,genre_only=True))['published_updated']==0


def test_disabled_caption_is_excluded_from_nearest_neighbor(cloud):
    core,_=cloud
    owner,_,_=make_clients(core)
    with owner:
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).is_success
        root='Hip-Hop & Rap'
        draft={'root':root,'source_text':'Original draft with a unique phrase.'}
        url='/api/writing/caption-recipes/preview'
        initial=owner.post(url,json=draft)
        assert initial.is_success,initial.text
        candidate=initial.json()['context']['nearest']['id']
        assert owner.post('/api/cloud-generation/availability',json={'kind':'caption','id':candidate,'enabled':False}).is_success
        after=owner.post(url,json=draft)
        assert after.is_success,after.text
        nearest=after.json()['context']['nearest']
        assert nearest is None or nearest['id']!=candidate


def test_music_worker_can_be_reserved_for_lab_and_submission_overrides_defaults(cloud):
    core,_=cloud
    owner,pod,spare=make_clients(core)
    with owner,pod,spare:
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).is_success
        run(core.worker_policy('dorne',{'enabled':True,'capabilities':['test_bench']}))
        run(core.worker_policy('office',{'enabled':True,'capabilities':['music_generation']}))
        base={'title':'Reserved worker','lyrics':'Original words','caption':'Dry guitar','cluster':'Rock','style':'Rock'}
        saved=owner.post('/api/cloud-generation/inputs',json={**base,'expected_revision':0}).json()
        batch=owner.post('/api/cloud-generation/batches',json={'id':uuid.uuid4().hex,'input':saved['id'],'revision':1,'priority':2})
        assert batch.is_success,batch.text
        work={'gpu':'A40','workflow_sha256':music_workflow()['sha256'],'parameter_schema':2}
        assert pod.post('/api/cloud-generation/claim',json=work).json()['job'] is None
        trial=owner.post('/api/cloud-generation/bench',json={'id':uuid.uuid4().hex,'input':saved['id'],'revision':1,'baseline':base,'edited':{**base,'lyrics':'Bench words'},'parameters':{'duration':45},'priority':-1})
        assert trial.is_success,trial.text
        assert pod.post('/api/cloud-generation/claim',json=work).json()['job']['metadata']['lyrics']=='Bench words'
        assert spare.post('/api/cloud-generation/claim',json=work).json()['job']['metadata']['lyrics']=='Original words'
        rows=run(core.db.all('SELECT priority FROM gbr_cloud_generation_queue ORDER BY priority DESC'))
        assert [r['priority'] for r in rows]==[2,-1]


def test_paged_library_api_filters_and_legacy_compatibility(cloud):
    core,_=cloud
    from fastapi.testclient import TestClient
    from _gbr_cloud.api import create_app
    from _gbr_cloud.auth import password_hash
    with TestClient(create_app(core.db,core.bucket,secret='test',password=password_hash('test-password-only')),base_url='https://studio.test') as owner:
        assert owner.post('/api/cloud/login',json={'password':'test-password-only'},headers={'Origin':'https://studio.test'}).is_success
        assert owner.post('/api/collaboration/library/index',json={},headers={'Origin':'https://studio.test'}).is_success
        legacy=owner.get('/api/collaboration/takes?queue=all&library=true').json()['takes']
        result=owner.get('/api/collaboration/takes?queue=all&library=true&paged=true&facets=true&limit=1')
        assert result.is_success,result.text
        assert len(result.json()['takes'])==min(1,len(legacy))
        assert 'facets' in result.json()
        assert owner.get('/api/collaboration/takes?queue=all&library=true&paged=true&search=nonexistent-unique').json()['takes']==[]
        assert owner.get('/api/collaboration/takes?queue=all&library=true&paged=true&order=garbage').status_code==400


def test_review_queue_can_fetch_every_pending_take_without_thirty_row_limit(cloud):
    core,_=cloud
    owner,host,second=make_clients(core)
    with owner,host,second:
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).is_success
        recordings=[{**laptop_take(f'queue-{i:03}'),'song_key':str(11+i%3)} for i in range(36)]
        for take in recordings:register(host,take)
        page=owner.get('/api/collaboration/takes',params={'queue':'unreviewed','batch_size':150}).json()
        assert {r['generation_id'] for r in page['takes']}=={t['generation_id'] for t in recordings}
        assert page['next_before'] is None
        assert sum(r['pending_count'] for r in page['tracks'])==36
        assert all('diffusion_priority' in t for t in page['takes'])
