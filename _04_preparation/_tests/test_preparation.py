from contextlib import closing
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import sys
import time
import numpy as np
import pytest
import soundfile as sf

ROOT=Path(__file__).resolve().parents[2]
for path in [ROOT,ROOT/'_04_preparation',ROOT/'_98_database',ROOT/'_03_review/_generation_review',ROOT/'_03_review/_generation_review/_tests']:sys.path.insert(0,str(path))
from _gbr_database.initialize import initialize
from _gbr_preparation.service import Preparation,digest,mix_recipe
from _review.config import Config
from _review.service import Service
from conftest import complete,archive_all

@pytest.fixture
def prepared(tmp_path):
    root=tmp_path/'repo'
    for relative in ['_gbr_alignment.py','_gbr_censorship.py','_gbr_vocals.py','_gbr_render_progress.py','_gbr_censor_words.json','_98_database/_gbr_database/processing.sql','_99_tools/_workers_processing/worker.py',
                     '_04_preparation/_gbr_preparation/mastering.py',
                     '_04_preparation/_gbr_preparation/project_audio.py',
                     '_04_preparation/_gbr_preparation/project_annotations.py',
                     '_04_preparation/_gbr_preparation/project_model.py',
                     '_04_preparation/_gbr_preparation/project_tempo.py',
                     '_04_preparation/_gbr_preparation/tempo_audio.py',
                     '_04_preparation/_gbr_preparation/editorial.py']:
        path=root/relative;path.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/relative,path)
    shutil.copytree(ROOT/'_99_tools/_censorship/_data',root/'_99_tools/_censorship/_data')
    database=tmp_path/'shared.sqlite3';initialize(database)
    inp=tmp_path/'input';inp.mkdir()
    config=tmp_path/'config.json';config.write_text(json.dumps({'database_path':str(database),'input_directories':[str(inp)]}))
    service=Service(Config(config));prep=Preparation(root,service)
    path=inp/'track.flac';t=np.arange(16000*4)/16000
    sf.write(path,.2*np.sin(2*np.pi*330*t),16000,subtype='PCM_24')
    raw=b'\xef\xbb\xbfsong_id: 13\r\nvariant_id: 2\r\ntitle: A test song\r\ncluster: Rock\r\nstyle: Punk\r\nlyrics: |\r\n  first line\r\n  second line\r\n'
    path.with_suffix('.yaml').write_bytes(raw)
    aid=service.indexer.index(path);gid=service.db.one('SELECT id FROM generations WHERE audio_id=?',(aid,))['id']
    yield service,prep,path,aid,gid,raw
    service.close()


def promote(data):
    service,prep,path,aid,gid,raw=data
    service.set_flags(gid,service.default_reviewer_id,distribution=True)
    complete(service,gid)
    archive_all(service)
    return prep.source(gid)[1]


def wait(prep,identifier):
    limit=time.monotonic()+25
    while time.monotonic()<limit:
        row=prep.db.one('SELECT * FROM processing_tasks WHERE id=?',(identifier,))
        if row['status'] in ('done','failed'):
            assert row['status']=='done',row['error']
            return row
        time.sleep(.03)
    raise AssertionError('Preparation job timed out')


def test_selected_requires_completed_review_then_moves_once_and_preserves_recipe(prepared):
    service,prep,path,aid,gid,raw=prepared
    service.set_flags(gid,service.default_reviewer_id,distribution=True)
    assert not service.db.one("SELECT 1 FROM archive_operations WHERE operation_type='prepare'")
    complete(service,gid);archive_all(service)
    source=prep.source(gid)[1]
    assert source.is_relative_to(prep.tracks)
    assert not path.exists()
    assert len(list(source.parent.glob('*.yaml')))==1
    assert next(source.parent.glob('*.yaml')).read_bytes()==raw
    prep.sync_selection();prep.sync_selection()
    assert service.db.one("SELECT COUNT(*) n FROM archive_operations WHERE operation_type='prepare'")['n']==1
    assert len(list(prep.root.rglob('*.flac')))==1
    assert prep.projects()['projects'][0]['ready']


def test_withdrawn_selection_cancels_pending_promotion(prepared):
    service,prep,path,aid,gid,raw=prepared
    service.set_flags(gid,service.default_reviewer_id,distribution=True)
    complete(service,gid)
    service.set_flags(gid,service.default_reviewer_id,distribution=False)
    archive_all(service)
    assert service.db.one("SELECT status FROM archive_operations WHERE operation_type='prepare'")['status']=='cancelled'
    assert not list(prep.tracks.rglob('*.flac'))


def test_correction_keeps_prepared_source_in_place(prepared):
    service,prep,path,aid,gid,raw=prepared
    source=promote(prepared);before=digest(source)
    previous=service.db.one('SELECT id FROM latest_reviews WHERE audio_id=?',(aid,))['id']
    complete(service,gid,(4,4,4,4),previous=previous);archive_all(service)
    assert prep.source(gid)[1]==source
    assert digest(source)==before


def test_real_preview_master_and_eviction_preserve_source(prepared):
    service,prep,path,aid,gid,raw=prepared
    source=promote(prepared);before=digest(source)
    first=prep.submit(gid,'mix_preview',{'mix':{'gain_db':-6},'start':1,'seconds':1});wait(prep,first['id'])
    row=prep.tasks(gid)[0];artifact=row['artifacts'][0]
    clip,rate=sf.read(prep.artifact(artifact['id']))
    assert abs(len(clip)/rate-1)<.01
    assert abs(np.sqrt(np.mean(clip**2))-(.2/np.sqrt(2)*10**(-6/20)))<.001
    assert prep.submit(gid,'mix_preview',{'mix':{'gain_db':-6},'start':1,'seconds':1})['id']==first['id']
    master=prep.submit(gid,'mix_master',{'mix':{'gain_db':-3}});wait(prep,master['id'])
    newer=prep.submit(gid,'mix_preview',{'mix':{'gain_db':-12},'start':0,'seconds':1});wait(prep,newer['id'])
    assert not prep.db.one('SELECT uri FROM generation_artifacts WHERE id=?',(first['id']+'-output',)) is None
    assert not artifact['id']==newer['id']+'-output'
    assert len(list((source.parent.parent/'_derived').glob('*.wav')))==1
    assert len(list((source.parent.parent/'_derived').glob('*.flac')))==1
    assert digest(source)==before
    assert not list(prep.root.rglob('.gbr-processing-*'))


def test_convolution_limiter_and_whole_track_fade_do_not_move_audio(prepared):
    service,prep,path,aid,gid,raw=prepared
    source=promote(prepared)
    result=prep.submit(gid,'mix_preview',{'mix':{'reverb':.2,'limiter_db':-1,'fade_in':.25,'fade_out':.5},'start':1,'seconds':1})
    row=wait(prep,result['id']);metrics=json.loads(row['telemetry_json'])['measurements']
    assert metrics['duration']==pytest.approx(1,abs=.01)
    assert metrics['sample_peak_dbfs']<=-1+.05
    audio,_=sf.read(prep.artifact(result['id']+'-output'))
    assert np.sqrt(np.mean(audio[:800]**2))>.03 # Fade-in was at source start, not at clip start.


def test_artwork_brief_is_repeatable_and_references_are_content_bound(prepared):
    service,prep,path,aid,gid,raw=prepared
    promote(prepared)
    folder=prep.references/'_global';folder.mkdir(parents=True)
    from PIL import Image
    Image.new('RGB',(4,4),'red').save(folder/'example.png')
    refs=prep.reference_list();assert len(refs)==1
    data={'references':[refs[0]['id']],'direction':'Woodcut in cobalt and gold'}
    first=prep.artwork(gid,data);second=prep.artwork(gid,data)
    assert first['id']==second['id']
    assert first['status']=='brief_only'
    assert 'first line\nsecond line' in first['prompt']
    assert 'Woodcut' in first['prompt']
    assert next(prep.source(gid)[1].parent.glob('*.yaml')).read_bytes()==raw
    Image.new('RGB',(4,4),'blue').save(folder/'example.png')
    with pytest.raises(ValueError,match='missing or changed'):prep.artwork(gid,data)


def test_visual_mapping_has_source_identity_and_missing_models_are_not_faked(prepared):
    service,prep,path,aid,gid,raw=prepared
    source=promote(prepared)
    result=prep.submit(gid,'visuals',{});wait(prep,result['id'])
    data=json.loads(prep.artifact(result['id']+'-output').read_text())
    assert data['source_sha256']==digest(source)
    assert len(data['frames'])==40
    assert all(0<=frame['energy']<=1 for frame in data['frames'])
    with pytest.raises(ValueError,match='not installed'):prep.submit(gid,'artwork',{})


def test_one_idempotent_shared_ledger_and_invalid_controls(prepared):
    service,prep,path,aid,gid,raw=prepared
    before=service.db.all("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
    Preparation(prep.root,service).close()
    assert service.db.all("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")==before
    assert service.db.path==service.config.database
    for value in [{'gain_db':float('nan')},{'limiter_db':True},{'unknown':1}]:
        with pytest.raises(ValueError):mix_recipe(value)


def test_r2_plan_deduplicates_and_detects_changed_artifacts_without_writes(prepared):
    from _gbr_preparation.storage_plan import plan
    service,prep,path,aid,gid,raw=prepared
    source=promote(prepared);sha=digest(source)
    for identifier in ['one','two']:
        service.db.execute('INSERT INTO generation_artifacts VALUES(?,NULL,?,?,?,?,NULL,?)',(identifier,'audio',sha,str(source),None if identifier=='one' else source.stat().st_size,'{}'))
    before=hashlib.sha256(service.db.path.read_bytes()).hexdigest()
    data=plan(service.db)
    assert data['dry_run'] and len(data['private_objects'])==2 # Audio + canonical recipe.
    audio_object=next(o for o in data['private_objects'] if o['sha256']==sha)
    assert {'one','two'}<=set(audio_object['artifact_ids'])
    assert any(ref.startswith('media:') for ref in audio_object['artifact_ids'])
    assert audio_object['key'].endswith(sha)
    assert hashlib.sha256(service.db.path.read_bytes()).hexdigest()==before
    service.db.execute("UPDATE generation_artifacts SET size_bytes=0 WHERE id='two'")
    assert plan(service.db)['conflicts'][0]['artifact_id']=='two'


def test_recovery_keeps_history_and_blocks_live_or_unknown_controller(prepared):
    import socket,os,psutil
    from _gbr_preparation.service import canonical
    service,prep,path,aid,gid,raw=prepared
    source=promote(prepared)
    recipe={'mix':mix_recipe({}),'start':0,'seconds':1}
    identifier=prep._insert(gid,'mix_preview',recipe,digest(source))
    with pytest.raises(ValueError,match='live controller'):prep.retry(identifier)
    service.db.execute("UPDATE processing_tasks SET telemetry_json='{}' WHERE id=?",(identifier,))
    with pytest.raises(ValueError,match='unknown'):prep.retry(identifier)
    service.db.execute('UPDATE processing_tasks SET telemetry_json=? WHERE id=?',(canonical({'owner':{'pid':999999999,'created_at':0,'host':socket.gethostname()}}),identifier))
    retried=prep.retry(identifier);wait(prep,retried['id'])
    assert retried['id']!=identifier
    assert service.db.one('SELECT status FROM processing_tasks WHERE id=?',(identifier,))['status']=='interrupted'
    assert len([task for task in prep.tasks(gid) if task['kind']=='mix_preview'])==2
    assert any(task['kind']=='lyric_alignment' and task['status']=='waiting' for task in prep.tasks(gid))


def test_original_writing_yaml_is_copied_but_never_removed(prepared,monkeypatch):
    import _review.archive as archive_module
    service,prep,path,aid,gid,raw=prepared
    monkeypatch.setattr(archive_module,'__file__',str(prep.root/'_03_review/_generation_review/_review/archive.py'))
    writing=prep.root/'_01_writing/_built/song.yaml';writing.parent.mkdir(parents=True);writing.write_bytes(raw)
    service.db.execute('UPDATE generation_sources SET yaml_path=? WHERE generation_id=?',(str(writing),gid))
    promote(prepared)
    assert writing.read_bytes()==raw
    assert next(prep.source(gid)[1].parent.glob('*.yaml')).read_bytes()==raw


def test_bypassed_master_reuses_canonical_pcm_without_a_duplicate_flac(prepared):
    service,prep,path,aid,gid,raw=prepared
    source=promote(prepared)
    result=prep.submit(gid,'mix_master',{'mix':{}});wait(prep,result['id'])
    assert prep.artifact(result['id']+'-output')==source
    assert len(list(prep.tracks.rglob('*.flac')))==1
    assert source.is_file()


def test_ordered_effects_render_the_same_in_preview_and_master(prepared):
    _, prep, _, _, gid, _ = prepared
    source = promote(prepared)
    original_hash = digest(source)
    effects = [
        {'preset': 'tape_warmth', 'strength': 65},
        {'preset': 'lofi_radio', 'strength': 100, 'bypassed': True},
        {'preset': 'live_room', 'strength': 55},
        {'preset': 'mix_glue', 'strength': 44},
    ]
    mix = {'effects': effects, 'limiter_db': -1}
    master = prep.submit(gid, 'mix_master', {'mix': mix})
    task = wait(prep, master['id'])
    assert [row['preset'] for row in json.loads(task['recipe_json'])['mix']['effects']] == [row['preset'] for row in effects]
    preview = prep.submit(gid, 'mix_preview', {'mix': mix, 'start': .5, 'seconds': 1})
    wait(prep, preview['id'])
    rendered, rate = sf.read(prep.artifact(master['id'] + '-output'))
    excerpt, preview_rate = sf.read(prep.artifact(preview['id'] + '-output'))
    original, _ = sf.read(source)
    assert preview_rate == rate and len(rendered) == len(original)
    np.testing.assert_allclose(excerpt, rendered[rate//2:rate//2+rate], atol=2/2**23)
    assert np.max(np.abs(rendered - original)) > .01
    reverse = prep.submit(gid, 'mix_master', {'mix': {**mix, 'effects': list(reversed(effects))}})
    wait(prep, reverse['id'])
    assert digest(prep.artifact(reverse['id'] + '-output')) != digest(prep.artifact(master['id'] + '-output'))
    assert digest(source) == original_hash
    with pytest.raises(ValueError, match='Effect strength'):
        mix_recipe({'effects': [{'preset': 'live_room', 'strength': 101}]})


def test_processing_history_download_is_complete_and_temporary_export_is_removed(prepared):
    from fastapi.testclient import TestClient
    from _review.app import create_app
    service,prep,path,aid,gid,raw=prepared
    promote(prepared)
    brief=prep.artwork(gid,{'direction':'Copper engraving'})
    before=service.db.all('SELECT * FROM processing_tasks')
    app=create_app(service.config.path,start_worker=False,database_path=service.db.path)
    with TestClient(app,base_url='http://localhost') as client:
        response=client.get('/api/export/json?kind=processing_tasks')
        assert response.status_code==200
        exported=response.json()['processing_tasks']
        assert exported==before
        saved=next(item for item in exported if item['id']==brief['id'])
        assert 'Copper engraving' in json.loads(saved['recipe_json'])['prompt']
        assert not list((app.state.service.config.data/'exports').glob('*'))
    assert service.db.all('SELECT * FROM processing_tasks')==before


def test_editorial_revision_confidence_approval_and_source_binding(prepared):
    service,prep,path,aid,gid,raw=prepared;source=promote(prepared)
    initial=prep.editorial(gid);assert all(w['start'] is not None and w['estimated'] and w['confidence'] is None and not w['confirmed'] for w in initial['words'])
    assert not service.db.one("SELECT id FROM processing_tasks WHERE kind='lyric_edit'")
    body={'source_sha256':initial['source_sha256'],'parent_task_id':None,'words':initial['words'],'approved':True}
    first=prep.save_editorial(gid,'lyric_edit',body)
    assert first['approved'] and all(not w['confirmed'] for w in first['words'])
    assert prep.editorial(gid)['lyric_task_id']==first['id']
    with pytest.raises(ValueError,match='stale'):prep.save_editorial(gid,'lyric_edit',body)
    body['parent_task_id']=first['id'];body['words'][0].update(start=.2,end=.6,confirmed=False,text='corrected',estimated=False)
    body['words'][1].update(start=None,end=None)
    body['approved']=True;second=prep.save_editorial(gid,'lyric_edit',body)
    assert second['approved'] and second['words'][0]['source_text']=='first'
    assert second['words'][1]['estimated'] and second['words'][1]['start'] is not None
    assert all(not w['confirmed'] for w in second['words'])
    old=json.loads(prep.artifact(first['id']+'-output').read_text());assert old['words'][0]['text']=='first'
    assert next(source.parent.glob('*.yaml')).read_bytes()==raw
    body['source_sha256']='0'*64;body['parent_task_id']=second['id']
    with pytest.raises(ValueError,match='Audio changed'):prep.save_editorial(gid,'lyric_edit',body)


def test_long_lyric_corrections_and_approval_pass_through_http(prepared):
    from fastapi.testclient import TestClient
    from _review.app import create_app

    service,prep,_,_,gid,raw=prepared
    source=promote(prepared)
    working_yaml=next(source.parent.glob('*.yaml'))
    raw=raw.replace(b'  first line\r\n  second line\r\n',b'  Across the midnight sky our colours carry like a song\r\n'*120)
    working_yaml.write_bytes(raw)
    app=create_app(service.config.path,start_worker=False)
    app.state.preparation.tracks=prep.tracks
    route=f'/api/preparation/projects/{gid}/editorial'
    with TestClient(app,base_url='http://localhost',headers={'X-GBR-Request':'1'}) as client:
        timeline=client.get(route).json()
        draft={'source_sha256':timeline['source_sha256'],'parent_task_id':timeline['lyric_task_id']}
        words=timeline['words']
        words[0]['text']='Through'
        response=client.post(route+'/lyric_edit',json={**draft,'words':words,'approved':True})
        assert int(response.request.headers['content-length'])>100000
        assert response.status_code==200,response.text
        saved=response.json()
        assert saved['approved'] and saved['words'][0]['text']=='Through'
        assert saved['words'][0]['source_text']=='Across'
        assert len(saved['words'])==len(words)

        approval={**draft,'parent_task_id':saved['lyric_task_id'],'lyrics_sha256':saved['lyrics_sha256'],'approved':True}
        response=client.post(route+'/lyric_edit',json=approval)
        assert response.status_code==200,response.text
        assert response.json()['words']==saved['words']

        working_yaml.write_bytes(raw.replace(b'Across',b'Under'))
        stale=client.post(route+'/lyric_edit',json={**approval,'parent_task_id':None})
        assert stale.status_code==400 and 'Lyrics changed' in stale.json()['detail']
        changed=client.get(route).json()
        assert not changed['approved']
        response=client.post(route+'/lyric_edit',json={**approval,'parent_task_id':None,'lyrics_sha256':changed['lyrics_sha256']})
        assert response.status_code==200,response.text
        assert response.json()['approved'] and response.json()['words'][0]['text']=='Under'


def test_missing_visual_cache_and_relocated_lyric_sidecar_keep_approval(prepared):
    _, prep, _, _, gid, _ = prepared
    promote(prepared)
    initial = prep.editorial(gid)
    saved = prep.save_editorial(gid, 'lyric_edit', {**initial, 'approved': True})
    art_id = saved['id'] + '-output'
    sidecar = prep.artifact(art_id)
    prep.db.execute('UPDATE generation_artifacts SET uri=? WHERE id=?', (str(sidecar.parent / 'old-path.json'), art_id))
    features = prep.submit(gid, 'visuals', {})
    wait(prep, features['id'])
    prep.artifact(features['id'] + '-output').unlink()
    restored = prep.editorial(gid)
    assert restored['approved'] and restored['words'] == saved['words'] and restored['features'] is None
    assert prep.artifact(art_id) == sidecar
    sidecar.unlink()
    assert prep.editorial(gid)['approved']
    prep.db.execute("UPDATE generation_artifacts SET metadata_json=json_remove(metadata_json, '$.lyrics_backup_zlib') WHERE id=?", (art_id,))
    fallback = prep.editorial(gid)
    assert fallback['lyric_revision_missing'] and not fallback['approved']
    assert [word['text'] for word in fallback['words']] == ['first', 'line', 'second', 'line']

def test_saved_lighting_has_real_events_and_master_specific_history(prepared):
    service,prep,path,aid,gid,raw=prepared;source=promote(prepared)
    result=prep.submit(gid,'visuals',{});wait(prep,result['id'])
    data=prep.editorial(gid);assert data['feature_artifact_id']
    saved=prep.save_editorial(gid,'visual_edit',{'source_sha256':data['source_sha256'],'parent_task_id':None,'sensitivity':2,'sections':[{'start':.5,'end':2,'boost':2,'label':'Chorus'}]})
    exported=json.loads(prep.artifact(saved['id']+'-output').read_text());assert exported['dance']['events'] and exported['dance']['cues'][0]['start']==.5
    assert exported['sections'][0]['label']=='Chorus'
    assert prep.editorial(gid)['sensitivity']==2
    master=prep.submit(gid,'mix_master',{'mix':{'gain_db':-6}});wait(prep,master['id'])
    candidate=prep.editorial(gid,master['id']+'-output')
    assert candidate['source_sha256']!=data['source_sha256'] and not candidate['features'] and candidate['lyric_task_id'] is None
    assert len(service.db.all("SELECT name FROM sqlite_master WHERE name='processing_tasks'"))==1


def test_asr_matches_keep_all_supplied_tokens_and_leave_missing_words_untimed():
    import importlib.util
    spec=importlib.util.spec_from_file_location('alignment_worker',ROOT/'_99_tools/_workers_processing/alignment.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    from _gbr_preparation.editorial import lyric_words
    original=lyric_words('[verse]\nfirst lost word\n[chorus]\nfirst again')
    words,extra=module.match_words(original,[{'word':'First','start':.2,'end':.4,'score':.9},{'word':'word','start':1,'end':1.3,'score':.5},{'word':'first','start':2,'end':2.5,'score':.95},{'word':'again','start':3,'end':3.5,'score':.9},{'word':'hallucination'}])
    assert len(words)==5 and words[1]['start'] is None and words[2]['confidence']==.5
    assert words[3]['section']=='chorus' and extra[-1]['word']=='hallucination'


def test_two_stem_mix_uses_separate_gains_and_same_audio_identity_contract(prepared):
    from _gbr_preparation.service import canonical
    service,prep,path,aid,gid,raw=prepared;source=promote(prepared)
    sha=digest(source);identifier=prep._insert(gid,'lyric_alignment',{'language':'en'},sha,'done')
    samples,rate=sf.read(source);folder=source.parent.parent/'_derived';folder.mkdir(exist_ok=True)
    for index,kind in enumerate(['vocals','accompaniment']):
        stem=folder/(kind+'.flac');sf.write(stem,samples*.5,rate,subtype='PCM_24')
        service.db.execute('INSERT INTO generation_artifacts VALUES(?,NULL,?,?,?,?,NULL,?)',(identifier+'-'+str(index),'stem_'+kind,digest(stem),str(stem),stem.stat().st_size,canonical({'processing_task_id':identifier,'source_generation_id':gid})))
    full=prep.submit(gid,'mix_preview',{'mix':{},'stem_task_id':identifier,'seconds':1});wait(prep,full['id'])
    mixed=prep.submit(gid,'mix_preview',{'mix':{'vocal_db':-6},'stem_task_id':identifier,'seconds':1});row=wait(prep,mixed['id'])
    levels=json.loads(row['telemetry_json'])['measurements'];assert levels['duration']==pytest.approx(1,abs=.01)
    output,_=sf.read(prep.artifact(mixed['id']+'-output'));expected=samples[:rate]*(.5+.5*10**(-6/20));assert np.max(np.abs(output-expected))<.00001
    with pytest.raises(ValueError,match='Enable the separated'):prep.submit(gid,'mix_master',{'mix':{'vocal_db':-6}})
    assert digest(source)==sha


def test_browser_light_event_calculation_matches_export_exactly():
    import subprocess
    from _gbr_preparation.editorial import lighting
    features={'duration':4,'source_sha256':'0'*64,'frames':[{'t':i/10,'energy':(.2,.9,.4,.8)[i%4]} for i in range(40)]}
    script="import fs from 'node:fs';const src=fs.readFileSync(process.argv[1],'utf8');const m=await import('data:text/javascript;base64,'+Buffer.from(src).toString('base64'));const d=JSON.parse(fs.readFileSync(0,'utf8'));process.stdout.write(JSON.stringify(m.lightEvents(d.features,d.sensitivity,d.sections)));"
    for sensitivity in [.25,1,3]:
        settings={'sensitivity':sensitivity,'sections':[{'start':1,'end':2.8,'boost':1.5,'label':'Chorus'}]}
        exported=lighting(settings,features)['dance']['events']
        preview=json.loads(subprocess.check_output(['node','--input-type=module','-e',script,str(ROOT/'_04_preparation/_static/timeline.js')],input=json.dumps({'features':features,**settings}).encode()))
        assert len(preview)==len(exported)
        for actual,wanted in zip(preview,exported):assert actual==pytest.approx(wanted,abs=1e-12)



def test_manual_lighting_is_independent_of_automatic_energy():
    import subprocess
    from _gbr_preparation.editorial import lighting
    features={'duration':4,'source_sha256':'0'*64,'frames':[{'t':i/10,'energy':0} for i in range(40)]}
    cue={'start':1,'end':3,'boost':1.5,'label':'Whole sky'}
    result=lighting({'sensitivity':.25,'sections':[cue]},features)
    assert result['dance']['events']==[] and result['dance']['cues']==[cue]
    script="""import fs from 'node:fs';await import(process.argv[1]);const d=JSON.parse(fs.readFileSync(0,'utf8'));console.log(JSON.stringify([.5,1,1.2,2.7,2.99,3].map(t=>GBRLighting.manualAt(GBRLighting.manualCues(d),t))));"""
    values=json.loads(subprocess.check_output(['node','--input-type=module','-e',script,str(ROOT/'_96_website/lighting.js')],input=json.dumps(result).encode()))
    assert values[0]==values[1]==values[-1]==0
    assert values[2]==values[3]==1 and 0<values[4]<.1


def test_stereo_visual_energy_does_not_cancel_opposite_phase_channels(tmp_path):
    import importlib.util
    spec=importlib.util.spec_from_file_location('visual_worker',ROOT/'_99_tools/_workers_processing/worker.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    rate=16000;t=np.arange(rate)/rate;signal=.1*np.sin(2*np.pi*330*t);source=tmp_path/'antiphase.flac'
    sf.write(source,np.stack([signal,-signal],axis=1),rate,subtype='PCM_24')
    result=module.visuals({'source':str(source),'source_sha256':digest(source),'output':str(tmp_path/'features')})
    data=json.loads(Path(result['output']).read_text());assert len(data['frames'])==10
    assert min(frame['energy'] for frame in data['frames'])>.99
