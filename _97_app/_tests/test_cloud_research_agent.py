"""Native D1 research publication and paired standalone settings."""
import json
from fastapi.testclient import TestClient
import pytest
from test_cloud import cloud,device,run,Bucket
from _gbr_cloud.api import create_app
from _gbr_cloud.auth import password_hash
from _gbr_cloud.codec import canonical,sha
from _gbr_cloud.agent_settings import DEFAULTS,validate

PASSWORD='fixture-studio-password'
ORIGIN='https://studio.test'


def test_research_reads_d1_and_hides_private_aliases(cloud):
    core,_=cloud;public=Bucket()
    app=create_app(core.db,core.bucket,secret='fixture',password=password_hash(PASSWORD),public=public)
    with TestClient(app,base_url=ORIGIN,headers={'Origin':ORIGIN}) as owner:
        assert owner.get('/api/research').status_code==401
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).is_success
        response=owner.get('/api/research');assert response.is_success,response.text
        first=response.json()
        assert first['count']==1
        # Opening Research only reads status; the scheduled job owns the sweep.
        assert owner.get('/api/research/backfill').json()=={'state':'pending'}
        assert owner.post('/api/research/publish',json={}).status_code==409
        from _gbr_cloud.research_backfill import tick
        run(tick(core));run(tick(core))
        result=owner.post('/api/research/publish',json={});assert result.is_success,result.text
        manifest=result.json()
        assert manifest['recordings']==1
        raw=public.files['gbr/v2/research/'+manifest['sha256']+'.json']
        data=json.loads(raw)
        assert sha(raw)==manifest['sha256'] and data['count']==1
        from _gbr_cloud.research import publish
        assert run(publish(type(core)(core.db,core.bucket,public),only_changed=True))['sha256']==manifest['sha256']
        assert b'hello world' not in raw and b'components' not in raw
        from _gbr_cloud.research import project
        run(core.db.batch([("""INSERT INTO generations(id,audio_id,song_id,metadata_key,original_filename,original_directory,created_at)
           SELECT 'hidden-alias',audio_id,song_id,'alias','secret.flac','PRIVATE_PATH',created_at FROM generations WHERE id='generation'""",()),
            ("""INSERT INTO processing_tasks(id,generation_id,kind,status,fingerprint,recipe_json,input_sha256,created_at)
            VALUES('hidden-release','hidden-alias','release_prepare','done','hidden',?,'a','2026-12-10')""",(canonical({'release_options':{'visibility':'hidden'}}),))]))
        private=owner.get('/api/research').json()
        assert private['count']==1 and private['hidden_count']==1
        projected,_,_,_=run(project(type(core)(core.db,core.bucket,public)))
        assert projected['count']==0
        assert owner.post('/api/research/publish',json={}).status_code==400
        assert json.loads(public.files['gbr/v2/research.json'])['sha256']==manifest['sha256']


def test_worker_configuration_is_machine_scoped(cloud):
    core,_=cloud
    identifier,token=device(core,'Dorne')
    other_id,other_token=device(core,'Office')
    app=create_app(core.db,core.bucket,secret='fixture',password=password_hash(PASSWORD))
    with TestClient(app,base_url=ORIGIN,headers={'Origin':ORIGIN}) as owner,TestClient(app,base_url=ORIGIN,headers={'Authorization':'Bearer '+token}) as agent,TestClient(app,base_url=ORIGIN,headers={'Authorization':'Bearer '+other_token}) as other:
        assert agent.get('/api/cloud/agent-settings').json()['revision']==0
        assert agent.post('/api/cloud/devices/'+identifier+'/agent-settings',json=DEFAULTS).status_code==403
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).is_success
        params={**DEFAULTS,'music':False,'comfy_url':'http://localhost:8000'}
        assert owner.post('/api/cloud/devices/'+identifier+'/agent-settings',json=params).is_success
        assert agent.get('/api/cloud/agent-settings').json()=={'settings':params,'revision':1}
        assert other.get('/api/cloud/agent-settings').json()['revision']==0
        assert owner.post('/api/cloud/devices/'+identifier+'/agent-settings',json={**params,'comfy_url':'https://outside.example'}).status_code==400
        assert agent.get('/api/research').status_code==403
        assert agent.post('/api/cloud/heartbeat',json={'capabilities':[],'agent_mode':'standalone'}).is_success
        row=next(r for r in owner.get('/api/cloud/devices').json()['devices'] if r['id']==identifier)
        assert row['agent_mode']=='standalone' and row['agent_settings']==params


def test_research_pricing_inclusive_parents_and_incomplete_cost():
    from _gbr_cloud.research import pricing
    def span(id,parent,cost,stage,includes):
        return {'id':id,'parent_id':parent,'estimated_cost':cost,'currency':'USD','stage':stage,'includes_children':includes,'cost_basis':'test'}
    total=span('total',None,0.10,'total',True);child=span('child','total',0.08,'diffusion',False)
    assert pricing([total,child])['estimated_cost_usd']==.10
    assert pricing([child])['estimated_cost_usd'] is None
    assert pricing([child])['known_cost_usd']==.08

def test_pod_cost_rates():
    from _gbr_cloud.research import pod_cost,pod_hourly
    assert pod_hourly('cuda:0 NVIDIA A40 : cudaMallocAsync') == .59
    assert pod_hourly('NVIDIA RTX 6000 Ada Generation') == 1.09
    assert pod_hourly('NVIDIA RTX PRO 6000 Blackwell MIG 2g.48gb') == 1.39
    assert pod_hourly('NVIDIA A100-SXM4-80GB') == 2.19
    assert pod_hourly('NVIDIA GeForce RTX 4070 Ti') is None
    assert pod_cost('A40',3600)['estimated_cost_usd']==.59
    assert pod_cost('A40',None,1800)['known_cost_usd']==.295
    assert not pod_cost('A40',None,1800)['pricing_complete']

def test_availability_preserves_saved_lyrics(cloud):
    core,_=cloud
    app=create_app(core.db,core.bucket,secret='fixture',password=password_hash(PASSWORD))
    with TestClient(app,base_url=ORIGIN,headers={'Origin':ORIGIN}) as owner:
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).is_success
        saved=owner.post('/api/cloud-generation/inputs',json={'title':'Availability test','lyrics':'A verse','caption':'A caption','expected_revision':0}).json()
        identifier=saved['id']
        route='/api/cloud-generation/availability'
        assert owner.post(route,json={'kind':'lyrics','id':identifier,'enabled':False}).is_success
        row=next(r for r in owner.get('/api/cloud-generation/inputs').json()['inputs'] if r['id']==identifier)
        assert row['enabled']==0 and row['revision']==1
        import uuid
        assert owner.post('/api/cloud-generation/batches',json={'id':uuid.uuid4().hex,'input':identifier,'revision':1,'repetitions':1}).status_code==400
        assert owner.post(route,json={'kind':'lyrics','id':identifier,'enabled':True}).is_success
        assert owner.get('/api/cloud-generation/inputs/'+identifier).json()['metadata']['lyrics']=='A verse'


def test_playground_scope_and_seed_precision(cloud):
    core,_=cloud
    db=core.db
    run(db.batch([
        ("INSERT INTO catalogue_songs VALUES('play-song','Play song','{}')",()),
        ("INSERT INTO catalogue_variants VALUES('play-song','1','one.yaml','{}')",()),
        ("INSERT INTO catalogue_variants VALUES('play-song','2','two.yaml','{}')",()),
        ("INSERT OR REPLACE INTO gbr_cloud_review_takes(generation_id,song_key,shared,created_at) VALUES('generation','play-song',0,'2026-12-06')",()),
        ("INSERT INTO gbr_catalogue_recording_assignments(generation_id,variant_key) VALUES('generation','1')",()),
        ("INSERT INTO generation_metadata(generation_id,parsed_json,embedded_json,metadata_status,sampler_seed,sampler_steps) VALUES('generation','{}','{}','ok','18446744073709551615',35)",()),
    ]))
    app=create_app(core.db,core.bucket,secret='fixture',password=password_hash(PASSWORD))
    with TestClient(app,base_url=ORIGIN,headers={'Origin':ORIGIN}) as owner:
        path='/api/research/playground/recordings'
        assert owner.get(path,params={'song':'play-song','variant':'1'}).status_code==401
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).is_success
        catalogue=owner.get('/api/research/playground/catalogue')
        assert catalogue.is_success,catalogue.text
        assert {v['variant_id'] for v in catalogue.json()['variants'] if v['song_id']=='play-song'}=={'1'}
        response=owner.get(path,params={'song':'play-song','variant':'1'})
        assert response.is_success,response.text
        rows=response.json()['recordings']
        assert len(rows)==1 and rows[0]['id']=='generation'
        assert rows[0]['parameters']['sampler_seed']=='18446744073709551615'
        assert rows[0]['parameters']['sampler_steps']==35
        assert owner.get('/api/research?cursor=').is_success
        assert rows[0]['parameters']['encoder_seed'] is None
        assert rows[0]['rating'] is None
        assert owner.get(path,params={'song':'play-song','variant':'2'}).json()['recordings']==[]
        assert owner.get(path,params={'song':'play-song','variant':'3'}).status_code==404
        assert owner.get('/api/research/playground/analysis/generation').json()=={'metrics':{},'events':[]}


def test_playground_reads_unindexed_legacy_records_and_reports_missing_media(cloud):
    core,_=cloud
    run(core.db.batch([
        ("INSERT INTO catalogue_songs VALUES('legacy-song','Legacy song','{}')",()),
        ("INSERT INTO catalogue_variants VALUES('legacy-song','2','two.yaml','{}')",()),
        ("INSERT INTO generation_metadata(generation_id,parsed_json,embedded_json,metadata_status,generation_duration,hardware) VALUES('generation',?,'{}','ok',187.5,?)",
         (canonical({'song_id':'legacy-song','variant_id':'2'}),'cuda:0 NVIDIA GeForce RTX 4070 Ti : cudaMallocAsync')),
        ("""INSERT INTO generations(id,audio_id,song_id,metadata_key,original_filename,original_directory,created_at)
        SELECT 'ledger-only',audio_id,song_id,'other','other.flac','Dorne',created_at FROM generations WHERE id='generation'""",()),
        ("INSERT INTO generation_metadata(generation_id,parsed_json,embedded_json,metadata_status) VALUES('ledger-only',?,'{}','ok')",
         (canonical({'song_id':'legacy-song','variant_id':'2'}),)),
    ]))
    app=create_app(core.db,core.bucket,secret='fixture',password=password_hash(PASSWORD))
    with TestClient(app,base_url=ORIGIN,headers={'Origin':ORIGIN}) as owner:
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).is_success
        groups=owner.get('/api/research/playground/catalogue').json()['variants']
        assert next(r for r in groups if r['song_id']=='legacy-song')['recording_count']==1
        rows=owner.get('/api/research/playground/recordings',params={'song':'legacy-song','variant':'2'}).json()['recordings']
        by_id={r['id']:r for r in rows}
        assert by_id['generation']['generation_seconds']==187.5
        assert by_id['generation']['media_state']=='cloud'
        assert 'ledger-only' not in by_id
        assert owner.get('/api/collaboration/takes/generation/audio').is_success
        assert owner.get('/api/collaboration/takes/generation/waveform').json()['peaks']
        assert not run(core.one("SELECT 1 FROM gbr_cloud_review_takes WHERE generation_id='generation'"))


def test_pending_publish_flag_promoted_only_after_complete_review(cloud):
    core,_=cloud
    run(core.db.batch([
        ("UPDATE publishing_selection SET status='not_selected' WHERE generation_id='generation'",()),
        ("INSERT OR IGNORE INTO gbr_cloud_review_takes(generation_id,song_key,created_at) VALUES('generation','song','2026-12-06')",()),
    ]))
    app=create_app(core.db,core.bucket,secret='fixture',password=password_hash(PASSWORD))
    route='/api/collaboration/takes/generation'
    with TestClient(app,base_url=ORIGIN,headers={'Origin':ORIGIN}) as owner:
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).is_success
        flag=owner.post(route+'/flag',json={'enabled':True})
        assert flag.is_success,flag.text
        assert flag.json()=={'publication_status':'not_selected','publish_pending':True}
        assert owner.post(route+'/review',json={'audio_quality':3}).status_code==400
        assert owner.post(route+'/flag',json={'enabled':False}).json()['publish_pending'] is False
        assert owner.post(route+'/flag',json={'enabled':True}).json()['publish_pending'] is True
        reviewed=owner.post(route+'/review',json={'audio_quality':3,'composition':4,'consistency':5,'realism':4})
        assert reviewed.is_success,reviewed.text
        assert reviewed.json()['publication_status']=='selected'
        assert run(core.one("SELECT 1 FROM gbr_cloud_pending_publish WHERE generation_id='generation'")) is None


def test_research_changes_only_projects_changed_pcm(cloud):
    core,_=cloud
    app=create_app(core.db,core.bucket,secret='fixture',password=password_hash(PASSWORD))
    with TestClient(app,base_url=ORIGIN,headers={'Origin':ORIGIN}) as owner:
        assert owner.get('/api/research/changes').status_code==401
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).is_success
        initial=owner.get('/api/research').json()
        checkpoint=initial['change_version']
        assert owner.get('/api/research/changes',params={'after':checkpoint}).json()['ids']==[]
        run(core.db.batch([("UPDATE publishing_selection SET status='published' WHERE generation_id='generation'",())]))
        change=owner.get('/api/research/changes',params={'after':checkpoint}).json()
        assert change['ids']==['audio'] and change['version']>checkpoint
        assert change['generations'][0]['published']
        assert owner.get('/api/research/changes',params={'after':change['version']}).json()['ids']==[]
        assert len(run(core.db.all('SELECT * FROM gbr_research_changes WHERE audio_id=?',('audio',))))==1


def test_private_projection_reuses_rows_and_refreshes_only_changed_identity(cloud,monkeypatch):
    from _gbr_cloud import research
    core,_=cloud
    calls=[]
    original=research.project
    async def counted(*args,**kwargs):
        calls.append(kwargs.get('audio_ids'))
        return await original(*args,**kwargs)
    monkeypatch.setattr(research,'project',counted)
    first=run(research.cached_private_projection(core))
    assert first['count']==1 and calls==[['audio']]
    second=run(research.cached_private_projection(core))
    assert second['generations']==first['generations'] and calls==[['audio']]
    run(core.db.batch([("UPDATE audio SET duration=12 WHERE id='audio'",())]))
    assert run(research.refresh_private_projection(core))==1
    assert calls==[['audio'],['audio']]
    third=run(research.cached_private_projection(core))
    assert third['generations'][0]['duration']==12 and len(calls)==2
    assert run(research.refresh_private_projection(core))==0
    # Broad identity changes invalidate even previously cached rows.
    run(core.db.batch([("INSERT INTO gbr_research_changes(audio_id) VALUES('*') ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq",())]))
    run(research.cached_private_projection(core))
    assert len(calls)==3


def test_lyric_arrivals_uses_source_time_and_excludes_guesses():
    from _gbr_cloud.research import lyric_arrivals
    words=[{'id':'w00000','text':'one','start':10,'estimated':False},
           {'id':'w00001','text':'two','start':20,'estimated':True},
           {'id':'w00002','text':'three','start':25,'estimated':True,'confirmed':True},
           {'id':'w00003','text':'four','start':30,'omitted':True},
           {'id':'manual_123','text':'extra','start':15}]
    arrivals=lyric_arrivals(words,100,'same-source')
    assert arrivals['lyrics_sha256']=='same-source'
    assert [w['start'] for w in arrivals['words']]==[10,None,25,None]
    assert [w['relative'] for w in arrivals['words']]==[10,None,25,None]


def test_caption_source_unknown_always_custom(cloud):
    from _gbr_cloud.research import caption_source,project,cached_private_projection
    core,_=cloud
    for value in (None,'','Unknown','unclassified','LLM','custom'):
        assert caption_source(value)=='custom'
    for value in ('official','MiniMax','sample'):
        assert caption_source(value)=='sample'
    data,_,_,_=run(project(core,private=True))
    assert data['generations'][0]['caption_source']=='custom'
    run(cached_private_projection(core))
    # Simulate an old persisted projection from before the rule change.
    run(core.db.batch([("UPDATE gbr_research_projection SET payload_json=json_set(payload_json,'$.caption_source',null)",())]))
    assert run(cached_private_projection(core))['generations'][0]['caption_source']=='custom'


def test_historical_backfill_resume_and_validation(cloud,monkeypatch):
    from _gbr_cloud import research_backfill as backfill
    from _gbr_cloud.research import publish
    core,_=cloud
    public=Bucket()
    core=type(core)(core.db,core.bucket,public)
    run(core.db.batch([
        ("INSERT INTO audio(id,pcm_sha256,duration,sample_rate,channels,created_at) SELECT 'historical',?,duration,sample_rate,channels,created_at FROM audio WHERE id='audio'",('f'*64,)),
        ("INSERT INTO generations(id,audio_id,song_id,metadata_key,original_filename,original_directory,created_at) SELECT 'historical','historical',song_id,'historical','historical.flac',original_directory,created_at FROM generations WHERE id='generation'",()),
    ]))
    assert run(backfill.status(core)) is None
    state=run(backfill.tick(core,1))
    assert state['processed']==1 and state['cursor']=='audio'
    assert run(backfill.control(core,'pause'))['state']=='paused'
    assert run(backfill.tick(core,1))['processed']==1
    with pytest.raises(ValueError,match='backfill'):run(publish(core))
    run(backfill.control(core,'resume'))
    original=backfill.cached_private_projection
    async def failed(*args,**kwargs):raise RuntimeError('transient')
    monkeypatch.setattr(backfill,'cached_private_projection',failed)
    failed_state=run(backfill.tick(core,1))
    assert failed_state['cursor']=='audio' and failed_state['attempts']==1 and failed_state['retry_at']>failed_state['updated_at']
    monkeypatch.setattr(backfill,'cached_private_projection',original)
    run(backfill.control(core,'resume'))
    assert run(backfill.tick(core,1))['cursor']=='historical'
    complete=run(backfill.tick(core,1))
    assert complete['state']=='complete'
    assert complete['validation']['eligible']==2 and complete['validation']['missing']==0
    assert run(publish(core))['recordings']==2
    from _gbr_cloud.research import playground_catalogue_rows
    assert sum(r['recording_count'] for r in run(playground_catalogue_rows(core)))==1


def test_backfill_repairs_insertions_behind_cursor_without_full_rescan(cloud,monkeypatch):
    from _gbr_cloud import research_backfill as backfill
    core,_=cloud
    assert run(backfill.tick(core,1))['cursor']=='audio'
    run(core.db.batch([("INSERT INTO audio(id,pcm_sha256,duration,sample_rate,channels,created_at) SELECT 'aaa',?,duration,sample_rate,channels,created_at FROM audio WHERE id='audio'",('a'*64,))]))
    calls=[]
    original=backfill.cached_private_projection
    async def capture(*args,**kwargs):
        calls.append(kwargs.get('audio_ids'))
        return await original(*args,**kwargs)
    monkeypatch.setattr(backfill,'cached_private_projection',capture)
    assert run(backfill.tick(core,1))['state']=='running'
    result=run(backfill.tick(core,1))
    assert calls==[['aaa']]
    assert result['state']=='complete' and result['validation']['cached']==2


def test_catalogue_rename_only_invalidates_matching_audio(cloud,monkeypatch):
    from _gbr_cloud import research
    core,_=cloud
    run(core.db.batch([
        ("INSERT INTO audio(id,pcm_sha256,duration,sample_rate,channels,created_at) SELECT 'other',?,duration,sample_rate,channels,created_at FROM audio WHERE id='audio'",('e'*64,)),
        ("INSERT INTO songs VALUES('unrelated-song','Unrelated song','Rock',NULL)",()),
        ("INSERT INTO generations(id,audio_id,song_id,metadata_key,original_filename,original_directory,created_at) SELECT 'other','other','unrelated-song','other','other.flac',original_directory,created_at FROM generations WHERE id='generation'",()),
        ("INSERT INTO audio(id,pcm_sha256,duration,sample_rate,channels,created_at) SELECT 'sibling',?,duration,sample_rate,channels,created_at FROM audio WHERE id='audio'",('f'*64,)),
        ("INSERT INTO generations(id,audio_id,song_id,metadata_key,original_filename,original_directory,created_at) SELECT 'sibling','sibling',song_id,'sibling','sibling.flac',original_directory,created_at FROM generations WHERE id='generation'",()),
        ("INSERT INTO catalogue_songs VALUES('local-song','First title','{}')",()),
        ("INSERT INTO gbr_catalogue_caption_identity VALUES('caption1','Rock','Original','1')",()),
        ("INSERT INTO gbr_catalogue_recording_assignments VALUES('generation',NULL,'caption1')",()),
    ]))
    first=run(research.cached_private_projection(core))
    assert next(r for r in first['generations'] if r['id']=='audio')['title']=='First title'
    calls=[]
    original=research.project
    async def counted(*args,**kwargs):
        calls.append(kwargs.get('audio_ids'))
        return await original(*args,**kwargs)
    monkeypatch.setattr(research,'project',counted)
    run(core.db.batch([("UPDATE catalogue_songs SET title='New title' WHERE song_id='local-song'",())]))
    data=run(research.cached_private_projection(core))
    assert calls==[['audio','sibling']]
    assert next(r for r in data['generations'] if r['id']=='audio')['title']=='New title'
    assert next(r for r in data['generations'] if r['id']=='sibling')['title']=='New title'
    assert next(r for r in data['generations'] if r['id']=='other')['title']!='New title'
    run(core.db.batch([("UPDATE gbr_catalogue_caption_identity SET style='New style' WHERE caption_id='caption1'",())]))
    data=run(research.cached_private_projection(core))
    assert calls==[['audio','sibling'],['audio']]
    assert next(r for r in data['generations'] if r['id']=='audio')['version']=='New style'
    assert not run(core.one("SELECT seq FROM gbr_research_changes WHERE audio_id='*'"))


def test_idle_publication_uses_change_index_instead_of_rescanning_ledger(cloud,monkeypatch):
    from _gbr_cloud import research,research_backfill
    core,_=cloud
    core.public=Bucket()
    run(research_backfill.tick(core));run(research_backfill.tick(core))
    snapshot=run(research.publish(core,only_changed=True))
    queries=[]
    original=core.db.all
    async def tracked(sql,args=()):
        queries.append(sql)
        return await original(sql,args)
    monkeypatch.setattr(core.db,'all',tracked)
    assert run(research.publish(core,only_changed=True))==snapshot
    assert len(queries)==2
    assert any('max(seq)' in q for q in queries)
    assert not any('PRAGMA' in q or 'sqlite_master' in q for q in queries)
    run(core.db.batch([("UPDATE audio SET duration=22 WHERE id='audio'",())]))
    changed=run(research.publish(core,only_changed=True))
    assert changed['ledger_change_version']>snapshot['ledger_change_version']
    assert changed['sha256']!=snapshot['sha256']


def test_research_release_dates_are_actual_publication_dates():
    from _gbr_cloud.research import research_releases
    rows=research_releases({'tracks':[
        {'id':'gbr-song-0123456789abcdef','displayTitle':'Released','release_date':'2026-12-22','artwork_url':'https://example.com/cover.jpg'},
        {'id':'gbr-hidden','visibility':'hidden','release_date':'2026-12-21'},
        {'id':'gbr-undated','generation_datetime':'2026-12-20'},
        {'id':'gbr-withdrawn','release_date':'2026-12-19'},
    ],'withdrawn':['gbr-withdrawn']})
    assert rows==[{'title':'Released','hash':'0123456789abcdef','release_date':'2026-12-22','artwork_url':'https://example.com/cover.jpg'}]


def test_writing_export_fields_history_and_disabled(cloud):
    core,_=cloud
    app=create_app(core.db,core.bucket,secret='fixture',password=password_hash(PASSWORD))
    with TestClient(app,base_url=ORIGIN,headers={'Origin':ORIGIN}) as owner:
        path='/api/cloud-generation/writing-export'
        assert owner.get(path,params={'fields':'title'}).status_code==401
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).is_success
        base={'title':'Export fixture','lyrics':'First lyric\n[chorus]\nLine','version_name':'Original','version_note':'First note','expected_revision':0}
        saved=owner.post('/api/cloud-generation/inputs',json=base).json()
        assert owner.post('/api/cloud-generation/inputs',json={**base,'song_id':saved['song_key'],'variant_id':saved['variant_key'],'lyrics':'New lyrics\nSecond line','version_name':'Current','expected_revision':1}).is_success
        assert owner.post('/api/cloud-generation/availability',json={'kind':'lyrics','id':saved['id'],'enabled':False}).is_success
        fields='input_id,title,song_id,variant_id,revision,is_current,enabled,version_name,version_note,lyrics'
        current=owner.get(path,params={'fields':fields})
        assert current.is_success,current.text
        row=next(r for r in current.json()['rows'] if r['input_id']==saved['id'])
        assert row['lyrics']=='New lyrics\nSecond line' and not row['enabled'] and row['is_current']
        history=owner.get(path,params={'fields':fields,'history':True}).json()['rows']
        revisions=[r for r in history if r['input_id']==saved['id']]
        assert len(revisions)==2
        assert revisions[0]['lyrics']==base['lyrics'] and revisions[0]['version_name']=='Original' and not revisions[0]['is_current']
        assert revisions[1]['version_name']=='Current'
        assert owner.get(path,params={'fields':'title'}).json()['rows'][0].keys()=={'title'}
        assert owner.get(path,params={'fields':'payload_key'}).status_code==400
        captions='/api/writing/caption-export'
        fields='caption_id,revision,source,enabled,caption'
        result=owner.get(captions,params={'fields':fields})
        assert result.is_success,result.text
        rows=result.json()['rows'];assert len(rows)==40
        sample=rows[0]
        original=owner.get('/api/writing/caption-library/'+sample['caption_id']).json()
        assert sample['caption']==original['caption']
        assert owner.post('/api/cloud-generation/availability',json={'kind':'caption','id':sample['caption_id'],'enabled':False}).is_success
        rows=owner.get(captions,params={'fields':fields}).json()['rows']
        assert not rows[0]['enabled']
        next_page=owner.get(captions,params={'fields':'caption_id','offset':40}).json()
        assert next_page['rows'] and next_page['rows'][0]['caption_id'] not in {r['caption_id'] for r in rows}
