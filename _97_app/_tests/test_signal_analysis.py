"""Original-only durable analysis, identity checks and leased recovery."""
import base64
import math
import pytest
from test_cloud import cloud, run
from test_cloud_migration import make_clients, PASSWORD
from _gbr_cloud import signal_analysis as signal
from _gbr_cloud.signal_worker import analyse
from _gbr_cloud.codec import sha


@pytest.fixture
def original(tmp_path):
    np=pytest.importorskip('numpy')
    sf=pytest.importorskip('soundfile')
    pytest.importorskip('scipy')
    pytest.importorskip('pyloudnorm')
    t=np.arange(480000)/48000
    wave=.2*np.sin(2*np.pi*np.where(t<5,220,440)*t)
    path=tmp_path/'original.flac'
    sf.write(path,np.stack([wave,wave],axis=1),48000)
    return path

def test_original_analysis_import_and_alias(cloud,original):
    core,payload=cloud
    analysis=analyse(original,payload['source']['sha256'])
    assert set(analysis['metrics'])==set(signal.FIELDS)
    assert math.isfinite(analysis['metrics']['integrated_lufs'])
    assert len(base64.b64decode(analysis['signature']['data']))==250
    unchanged=original.read_bytes()
    item={'generation_id':'generation','source_sha256':payload['source']['sha256'],'pcm_sha256':'b'*64}
    owner,host,_=make_clients(core)
    with owner,host:
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).is_success
        url='/api/audio-analysis/'
        assert host.post(url+'status',json={'items':[item]}).json()['items'][0]['status']=='needed'
        invalid={**item,'pcm_sha256':'a'*64}
        assert host.post(url+'import',json={'items':[{**invalid,'analysis':analysis}]}).json()['items'][0]['status']=='conflict'
        alias={**item,'generation_id':'local-alias'}
        res=host.post(url+'import',json={'items':[{**alias,'analysis':analysis}]})
        assert res.is_success,res.text
        assert res.json()['items'][0]['status']=='complete'
        assert host.post(url+'status',json={'items':[item]}).json()['items'][0]['status']=='complete'
        assert host.post(url+'import',json={'items':[{**item,'analysis':{}}]}).is_success
    from _gbr_cloud.research import playground_analysis
    output=run(playground_analysis(core,'generation'))
    assert output['metrics']=={k:v for k,v in analysis['metrics'].items() if v is not None}
    assert output['signature']==analysis['signature']
    assert output['provenance']['codec']=='flac'
    assert original.read_bytes()==unchanged
    assert run(core.one('SELECT count(*) n FROM gbr_cloud_audio_analysis'))['n']==1

def test_scheduled_cloud_recovery(cloud,original):
    core,payload=cloud
    analysis=analyse(original,payload['source']['sha256'])
    owner,host,second=make_clients(core)
    with host,second:
        run(signal.schedule(core))
        claim=host.post('/api/audio-analysis/claim',json={})
        assert claim.is_success,claim.text
        job=claim.json()['task']
        assert job['generation_id']=='generation'
        assert second.post('/api/audio-analysis/claim',json={}).json()['task'] is None
        path='/api/audio-analysis/jobs/generation'
        assert second.post(path+'/complete',json={'lease':job['lease'],'analysis':analysis}).status_code==409
        res=host.post(path+'/complete',json={'lease':job['lease'],'analysis':analysis})
        assert res.is_success,res.text
        run(signal.schedule(core))
        assert host.post('/api/audio-analysis/claim',json={}).json()['task'] is None

def test_read_only_dorne_backfill_resumes(tmp_path,original):
    import sqlite3
    from _gbr_cloud.signal_worker import backfill
    fixture=cloud.__wrapped__(tmp_path,audio_bytes=original.read_bytes())
    core,payload=next(fixture)
    try:
        local=tmp_path/'local.sqlite3'
        with sqlite3.connect(local) as db:
            core.db.connection.backup(db)
            db.execute("UPDATE audio SET archive_path=? WHERE id='audio'",(str(original),))
        data=local.read_bytes()
        audio=original.read_bytes()
        _,host,_=make_clients(core)
        class Client:
            def request(self,url,value):
                response=host.post(url,json=value)
                assert response.is_success,response.text
                return response.json()
        with host:
            assert backfill(local,Client())['uploaded']==1
            r=backfill(local,Client())
            assert r['already_complete']==1 and r['uploaded']==0
        assert local.read_bytes()==data
        assert original.read_bytes()==audio
    finally:fixture.close()
