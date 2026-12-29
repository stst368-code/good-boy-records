"""Real FFmpeg encoding, protected aliases, verified cloud retirement and local migration."""
import shutil
import subprocess
import time
from pathlib import Path
import pytest
from test_cloud import cloud, run
from test_cloud_migration import make_clients, laptop_take, register, manifest, PASSWORD
from _gbr_cloud.codec import sha
from _gbr_cloud.opus_worker import encode_opus
from _gbr_cloud.archive_optimization import schedule

@pytest.fixture
def media(tmp_path):
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):pytest.skip('FFmpeg required')
    source=tmp_path/'track.flac';target=tmp_path/'track.opus'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','anoisesrc=color=pink:sample_rate=48000:duration=10',
                    '-ac','2',str(source)],check=True)
    length=encode_opus(source,target,10)
    return source.read_bytes(),target.read_bytes(),length

def test_cloud_archive_preserves_metadata_and_checks_protection(tmp_path,media):
    raw,opus,length=media
    fixture=cloud.__wrapped__(tmp_path,audio_bytes=raw);core,payload=next(fixture)
    try:
        owner,host,second=make_clients(core)
        with owner,host,second:
            assert owner.post('/api/cloud/login',json={'password':PASSWORD}).status_code==200
            run(core.db.batch([("INSERT INTO gbr_cloud_review_takes VALUES('generation','1',0,'2025-01-01')",()),
                ("INSERT INTO gbr_cloud_take_reviews VALUES('generation','simon',?,1,'2025-01-01')",('{\"audio_quality\":3,\"composition\":3,\"consistency\":3,\"realism\":3}',)),
                ("UPDATE publishing_selection SET status='not_selected',updated_at='2025-01-01' WHERE generation_id='generation'",())]))
            run(schedule(core,midnight=True))
            job=host.post('/api/archive-optimisation/claim',json={}).json()['task']
            assert job['generation_id']=='generation'
            assert host.get('/api/archive-optimisation/generation/source',headers={'X-GBR-Lease':job['lease']}).content==raw
            digest=sha(opus)
            assert host.put('/api/cloud/objects/'+digest,content=opus,headers={'Content-Type':'audio/ogg'}).status_code==200
            value={'original_sha256':sha(raw),'object_sha256':digest,'duration':length,'lease':job['lease']}
            url='/api/archive-optimisation/generation/complete'
            # Another user's bookmark acquired during conversion protects original.
            run(core.db.batch([("INSERT INTO gbr_cloud_review_queue(generation_id,username,bookmarked) VALUES('generation','esther',1)",())]))
            assert host.post(url,json=value).status_code==409
            assert 'source' in core.bucket.files
            run(core.db.batch([("DELETE FROM gbr_cloud_review_queue WHERE username='esther'",())]))
            assert host.post(url,json=value).status_code==409
            assert 'source' in core.bucket.files
            from _gbr_cloud.signal_worker import analyse
            source=tmp_path/'original.flac';source.write_bytes(raw)
            value['audio_analysis']=analyse(source,sha(raw))
            res=host.post(url,json=value);assert res.status_code==200,res.text
            assert run(core.one("SELECT version FROM gbr_cloud_audio_analysis WHERE audio_id='audio'"))
            assert res.json()['encoding']=='opus'
            assert 'source' not in core.bucket.files
            assert not run(core.one('SELECT 1 FROM gbr_cloud_objects WHERE sha256=?',(sha(raw),)))
            assert run(core.one("SELECT source_sha256 FROM gbr_cloud_projects WHERE generation_id='generation'"))['source_sha256']==sha(raw)
            _,saved=run(core.manifest('generation'));assert saved['yaml']==payload['yaml']
            response=owner.get('/api/collaboration/takes/generation/audio',headers={'Range':'bytes=0-31'})
            assert response.status_code==206 and response.content==opus[:32]
            assert response.headers['content-type']=='audio/ogg'
            assert owner.get('/api/site/storage').json()['reclaimed_bytes']==len(raw)
            assert owner.post('/api/collaboration/takes/generation/stage',json={}).status_code==409
    finally:fixture.close()

def test_local_opus_archive_never_uploads_original(cloud,media):
    core,_=cloud;raw,opus,length=media
    owner,host,second=make_clients(core)
    with owner,host,second:
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).status_code==200
        take={**laptop_take('legacy-flac'),'mime':'audio/flac','original_filename':'take.flac','sha256':sha(raw),'size':len(raw)}
        register(host,take);gid=take['generation_id']
        url='/api/local-media/opus/'+gid
        assert not host.get(url).json()['eligible']
        run(core.db.batch([("INSERT INTO gbr_cloud_take_reviews VALUES(?,'simon',?,1,'2025-01-01')",(gid,'{\"audio_quality\":3,\"composition\":3,\"consistency\":3,\"realism\":3}'))]))
        assert host.get(url).json()['eligible']
        digest=sha(opus)
        assert host.put('/api/cloud/objects/'+digest,content=opus,headers={'Content-Type':'audio/ogg'}).status_code==200
        res=host.post(url,json={'original_sha256':sha(raw),'object_sha256':digest,'duration':length,'manifest':manifest(take)})
        assert res.status_code==200,res.text
        assert host.get(url).json()['archived']
        assert not run(core.one('SELECT 1 FROM gbr_cloud_objects WHERE sha256=?',(sha(raw),)))
        assert owner.get('/api/collaboration/takes/'+gid+'/audio').content==opus
        assert owner.get('/api/collaboration/takes/'+gid+'/waveform').status_code==200


def test_legacy_review_date_allows_local_conversion_without_publish_row(cloud):
    core,_=cloud
    owner,host,second=make_clients(core)
    with owner,host,second:
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).status_code==200
        take={**laptop_take('historic-reject'),'mime':'audio/flac','original_filename':'take.flac'}
        register(host,take);gid=take['generation_id']
        score=dict.fromkeys(('audio_quality','composition','consistency','realism'),2)
        assert owner.post('/api/collaboration/takes/'+gid+'/review',json=score).status_code==200
        run(core.db.batch([("UPDATE reviews SET flags_json='{\"rejected\":true}',created_at='2025-01-01' WHERE generation_id=?",(gid,)),
                           ("UPDATE gbr_cloud_take_reviews SET updated_at='2025-01-01' WHERE generation_id=?",(gid,)),
                               ("DELETE FROM publishing_selection WHERE generation_id=?",(gid,))]))
        status=host.get('/api/local-media/opus/'+gid).json()
        assert status['eligible'] and status['rejected_unprotected']


def test_unused_alignment_stems_are_retired_but_timing_and_bookmarks_survive(cloud):
    from _gbr_cloud.archive_optimization import cleanup_alignment_stems
    core,_=cloud
    owner,host,second=make_clients(core)
    with owner,host,second:
        take=laptop_take('unused-stems');register(host,take);gid=take['generation_id']
        task='completed-alignment'
        run(core.db.batch([("INSERT INTO processing_tasks(id,generation_id,kind,status,fingerprint,recipe_json,input_sha256,created_at,completed_at) VALUES(?,?,'lyric_alignment','done',?,'{}',?,'2025-01-01','2025-01-01')",(task,gid,task,take['sha256']))]))
        for kind,raw,mime in [('stem_vocals',b'voice','audio/wav'),('stem_accompaniment',b'music','audio/wav'),('lyric_alignment',b'{}','application/json')]:
            digest=sha(raw)
            run(core.bucket.put(kind,raw,mime));run(core.register_object(digest,kind,len(raw),mime))
            meta='{"processing_task_id":"'+task+'"}'
            run(core.db.batch([("INSERT INTO gbr_cloud_assets VALUES(?,?,?,?,?)",(kind,gid,kind,digest,meta)),
                               ("INSERT INTO generation_artifacts VALUES(?,NULL,?,?,?,?,NULL,?)",(kind,kind,digest,kind,len(raw),meta))]))
        run(core.db.batch([("INSERT INTO gbr_cloud_review_queue(generation_id,username,bookmarked) VALUES(?,'esther',1)",(gid,))]))
        assert run(cleanup_alignment_stems(core))==0
        run(core.db.batch([("DELETE FROM gbr_cloud_review_queue WHERE generation_id=?",(gid,))]))
        assert run(cleanup_alignment_stems(core))==2
        assert 'stem_vocals' not in core.bucket.files and 'stem_accompaniment' not in core.bucket.files
        assert 'lyric_alignment' in core.bucket.files


def test_reference_policy_requires_complete_old_review_and_preserves_flags(cloud):
    core,_=cloud;owner,host,_=make_clients(core)
    with owner,host:
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).is_success
        take={**laptop_take('reference-policy'),'mime':'audio/flac','original_filename':'track.flac'}
        register(host,take);gid=take['generation_id'];url='/api/local-media/opus/'+gid
        assert not host.get(url).json()['reference_unprotected']
        path='/api/collaboration/takes/'+gid
        assert owner.post(path+'/review',json=dict.fromkeys(('audio_quality','composition','consistency','realism'),5)).is_success
        assert not host.get(url).json()['reference_unprotected']
        rating=dict.fromkeys(('audio_quality','composition','consistency','realism'),4)
        rating['revision']=1
        assert owner.post(path+'/review',json=rating).is_success
        assert not host.get(url).json()['reference_unprotected']
        rating.update(dict.fromkeys(('audio_quality','composition','consistency','realism'),3));rating['revision']=2
        assert owner.post(path+'/review',json=rating).is_success
        assert host.get(url).json()['reference_unprotected'] and not host.get(url).json()['eligible']
        run(core.db.batch([("UPDATE reviews SET created_at='2025-01-01' WHERE generation_id=?",(gid,)),
            ("UPDATE gbr_cloud_take_reviews SET updated_at='2025-01-01' WHERE generation_id=?",(gid,))]))
        assert host.get(url).json()['eligible']
        assert owner.post(path+'/queue',json={'field':'bookmarked','enabled':True}).is_success
        assert not host.get(url).json()['eligible']
