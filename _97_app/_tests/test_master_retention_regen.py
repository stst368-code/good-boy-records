"""Local fixture-only regression for retaining rated masters and regen lineage."""
import json
import uuid
from test_cloud import cloud, run
from test_cloud_migration import make_clients, PASSWORD, RAW, music_workflow, laptop_take, register
from _gbr_cloud.codec import sha
from _gbr_cloud.archive_optimization import eligible
from _gbr_cloud.hosted_inputs import DEFAULTS
from _gbr_cloud.regen_master import exact_controls, DAV
from _gbr_cloud.core import Conflict

def test_rating_protection_boundaries(cloud):
    core,_=cloud
    owner,worker,spare=make_clients(core)
    with owner,worker,spare:
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).is_success
        run(core.db.batch([("INSERT INTO gbr_cloud_review_takes(generation_id,song_key,created_at) VALUES('generation','1','2025-01-01')",()),
                           ("UPDATE publishing_selection SET status='not_selected' WHERE generation_id='generation'",()),
                           ("UPDATE gbr_cloud_projects SET source_json=json_remove(source_json,'$.recording.bookmarked') WHERE generation_id='generation'",()),
                           ("DELETE FROM bookmarks WHERE generation_id='generation'",())]))
        assert not run(eligible(core,'generation'))
        for scores,expected in [([3,4,4,4],True),([4,4,4,4],False),([5,4,4,4],False),([3,3,3,3],True)]:
            review=dict(zip(('audio_quality','composition','consistency','realism'),scores))
            run(core.db.batch([("""INSERT INTO gbr_cloud_take_reviews VALUES('generation','simon',?,1,'2025-01-01')
                    ON CONFLICT(generation_id,username) DO UPDATE SET review_json=excluded.review_json""",(json.dumps(review),))]))
            assert bool(run(eligible(core,'generation')))==expected,(scores,expected)
        source=run(core.one("SELECT source_sha256 FROM gbr_cloud_projects WHERE generation_id='generation'"))
        alias=laptop_take('master-protection-alias');alias['sha256']=source['source_sha256']
        register(worker,alias)
        run(core.db.batch([("INSERT INTO gbr_cloud_take_reviews VALUES(?,'esther',?,1,'2025-01-01')",
            (alias['generation_id'],json.dumps(dict.fromkeys(('audio_quality','composition','consistency','realism'),4))))]))
        assert not run(eligible(core,'generation'))
        run(core.db.batch([("DELETE FROM gbr_cloud_take_reviews WHERE generation_id=?",(alias['generation_id'],))]))
        assert run(eligible(core,'generation'))
        run(core.db.batch([("INSERT INTO gbr_cloud_review_queue(generation_id,username,bookmarked) VALUES('generation','esther',1)",())]))
        assert not run(eligible(core,'generation'))

def test_exact_regen_preserves_lineage_and_new_review(cloud):
    core,_=cloud
    owner,pod,standby=make_clients(core,'Pod','Standby')
    with owner,pod,standby:
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).is_success
        base='/api/cloud-generation'
        inp=owner.post(base+'/inputs',json={'title':'Test song','lyrics':'Old verse','caption':'Dry guitars','style':'Rock','language':'en','expected_revision':0}).json()
        controls={**DEFAULTS,'dit':'minimax_fp16.safetensors','text_encoder':'minimax_bf16.safetensors','vae':DAV,'sampler_seed':'12345678901234567','encoder_seed':'12345'}
        request={'id':uuid.uuid4().hex,'input':inp['id'],'revision':1,'repetitions':1,'parameters':controls}
        queued=owner.post(base+'/batches',json=request);assert queued.is_success,queued.text
        work={'gpu':'Test A40','workflow_sha256':music_workflow()['sha256'],'parameter_schema':2}
        job=pod.post(base+'/claim',json=work).json()['job']
        signature=sha(RAW);assert pod.put('/api/cloud/objects/'+signature,content=RAW).is_success
        output={'source':{'sha256':signature,'size':len(RAW),'sample_rate':44100,'channels':2,'duration':6},
                'pcm_sha256':sha(b'test PCM'),'models':{'revision':'music3','dit':controls['dit'],'text_encoder':controls['text_encoder'],'vae':DAV},'hardware':{'gpu_name':'Test A40'},
                'completed_yaml':'title: Test song\nlyrics: Old verse\n','waveform':{'source_sha256':signature,'duration':6,'peaks':[]}}
        def complete(job):
            receipt=pod.post(base+'/jobs/'+job['run_id']+'/complete',json=output,headers={'X-GBR-Lease':job['lease']})
            assert receipt.is_success,receipt.text
            return receipt.json()['generation_id']
        original=complete(job)
        url='/api/collaboration/takes/'+original+'/regen-master'
        assert owner.post(url,json={'id':uuid.uuid4().hex}).status_code==409
        opus=sha(b'opus test registration')
        run(core.db.batch([("INSERT INTO gbr_cloud_objects VALUES(?,?,?,?,?)",(opus,'test-only-opus',123,'audio/ogg','2025-01-01')),
            ("""INSERT INTO gbr_recording_opus SELECT generation_id,source_sha256,?, ?,manifest_key,6,'2025-01-01' FROM gbr_cloud_projects WHERE generation_id=?""",(len(RAW),opus,original)),
            ("UPDATE gbr_cloud_projects SET source_asset='' WHERE generation_id=?",(original,))]))
        assert owner.post('/api/collaboration/takes/'+original+'/review',json=dict.fromkeys(('audio_quality','composition','consistency','realism'),3)).is_success
        regen_id=uuid.uuid4().hex
        result=owner.post(url,json={'id':regen_id});assert result.is_success,result.text
        retry=owner.post(url,json={'id':regen_id});assert retry.is_success,retry.text
        assert result.json()['id']==retry.json()['id']
        replay=pod.post(base+'/claim',json=work).json()['job']
        assert replay['lineage']=={'kind':'regen','source_generation_id':original}
        assert replay['parameters']==job['parameters']
        assert replay['metadata']['lyrics']==job['metadata']['lyrics'] and replay['metadata']['caption']==job['metadata']['caption']
        regenerated=complete(replay);assert regenerated!=original
        rows=owner.get('/api/collaboration/takes?queue=unreviewed').json()['takes']
        row=next(r for r in rows if r['generation_id']==regenerated)
        assert row['generation_origin']=='regen' and row['origin_generation_id']==original
        assert row['review'] is None and not row['fully_rated']
        assert run(core.one('SELECT 1 FROM gbr_recording_opus WHERE generation_id=?',(original,)))
        assert owner.get('/api/collaboration/takes?queue=all&library=true').is_success
        assert not run(eligible(core,regenerated))

def test_exact_controls_fail_closed():
    controls={**DEFAULTS,'dit':'d','text_encoder':'e','encoder_seed':'2','sampler_seed':'3'}
    controls.pop('vae')
    record={'lyrics':'text','caption':'caption','caption_enabled':True,'parameters':controls}
    assert exact_controls(record)['vae']==DAV
    controls.pop('sampler_seed')
    try:exact_controls(record)
    except Conflict:pass
    else:raise AssertionError('missing seed permitted')
