"""Alignment must stay on the source clock, independently of rendered lyrics."""
from test_preparation import prepared,promote
from _gbr_preparation.service import canonical,digest


def alignment_result(prep,gid,starts,kind='lyric_alignment',projected=False,language='en'):
    source=prep.source(gid)[1]
    recipe=prep.lyric_recipe(gid,{'version':1,'language':language})
    identifier=prep._insert(gid,kind,recipe,digest(source),'done')
    words=recipe['words']
    for word,start in zip(words,starts):
        word.update(start=start,end=start+.2,confidence=.9,estimated=False)
        if projected:word['id']='section_'+word['id']
    payload={'source_sha256':digest(source),'language':language,'words':words,'approved':kind=='lyric_edit'}
    path=prep.bundle(gid)/'_derived'/(identifier+'.json');path.parent.mkdir(exist_ok=True)
    path.write_text(canonical(payload),encoding='utf-8')
    prep.db.execute('INSERT INTO generation_artifacts VALUES(?,NULL,?,?,?,?,NULL,?)',
        (identifier+'-output',kind,digest(path),str(path),path.stat().st_size,
         canonical({'processing_task_id':identifier,'source_generation_id':gid})))
    return identifier


def test_loading_source_alignment_does_not_load_a_rendered_lyric_revision(prepared):
    _,prep,_,_,gid,_=prepared;promote(prepared)
    aligned=alignment_result(prep,gid,[.2,1,2,3])
    rendered=alignment_result(prep,gid,[.4,1.2,2.2,3.2],'lyric_edit',projected=True)
    # A transparent render can share the source audio hash. Its timeline IDs
    # and offsets must never be imported as source-word alignment.
    assert prep.editorial(gid)['lyric_task_id']==rendered
    result=prep.editorial(gid,alignment_only=True)
    assert result['lyric_task_id']==aligned
    assert [word['id'] for word in result['words']]==['w00000','w00001','w00002','w00003']
    assert result['words'][0]['start']==.2
    assert not result['approved']


def test_alignment_lookup_never_returns_manual_edits_as_a_completed_alignment(prepared):
    _,prep,_,_,gid,_=prepared;promote(prepared)
    alignment_result(prep,gid,[.4,1.2,2.2,3.2],'lyric_edit')
    result=prep.editorial(gid,alignment_only=True)
    assert result['lyric_task_id'] is None
    assert result['timed_words']==0


def test_alignment_lookup_uses_the_requested_language(prepared):
    _,prep,_,_,gid,_=prepared;promote(prepared)
    english=alignment_result(prep,gid,[.2,1,2,3])
    german=alignment_result(prep,gid,[.4,1.2,2.2,3.2],language='de')
    assert prep.editorial(gid,alignment_only=True,alignment_language='en')['lyric_task_id']==english
    assert prep.editorial(gid,alignment_only=True,alignment_language='de')['lyric_task_id']==german
    assert prep.editorial(gid,alignment_only=True,alignment_language='fr')['lyric_task_id'] is None


def preview_draft(prep,gid):
    from copy import deepcopy
    identifier=alignment_result(prep,gid,[.2,.8,2,3])
    aligned=prep.editorial(gid,alignment_only=True,alignment_task=identifier)
    words=deepcopy(aligned['words'])
    words[0].update(text='First',start=1.1,end=1.4,confirmed=True,censor_override='never',parts=[{'text':'First','start':0,'end':1}])
    words[1].update(start=1.6,end=1.8,break_before=True)
    return {'source_sha256':aligned['source_sha256'],'task_id':identifier,'language':'en','words':words}


def test_preview_merges_new_checks_without_saving_or_dispatching_any_work(prepared):
    from copy import deepcopy
    _,prep,_,_,gid,_=prepared;promote(prepared);body=preview_draft(prep,gid)
    original=deepcopy(body);before=prep.db.all('SELECT * FROM processing_tasks ORDER BY rowid')
    result=prep.preview_alignment(gid,body)
    assert body==original and prep.db.all('SELECT * FROM processing_tasks ORDER BY rowid')==before
    assert result['lyric_task_id']==body['task_id'] and not result['approved']
    assert result['words'][0]['text']=='First' and result['words'][0]['start']==1.1 and result['words'][0]['parts']==body['words'][0]['parts']
    assert result['words'][0]['censor_override']=='never' and result['words'][1]['break_before']
    assert result['words'][1]['estimated'] and result['words'][1]['start']>=1.4 and result['words'][1]['end']<=2
    assert result['alignment_warnings'] and result['timed_words']==3


def test_preview_rejects_stale_audio_and_different_word_identity(prepared):
    import pytest
    from copy import deepcopy
    _,prep,_,_,gid,_=prepared;promote(prepared);body=preview_draft(prep,gid)
    with pytest.raises(ValueError,match='different audio'):prep.preview_alignment(gid,{**body,'source_sha256':'0'*64})
    changed=deepcopy(body);changed['words'][0]['id']='wrong'
    with pytest.raises(ValueError):prep.preview_alignment(gid,changed)
    with pytest.raises(ValueError,match='No completed alignment'):prep.preview_alignment(gid,{**body,'task_id':'unknown-task'})


def test_alignment_preview_http_accepts_a_full_draft_and_retains_studio_authorization(prepared):
    from fastapi.testclient import TestClient
    from _review.app import create_app
    import json
    review,prep,_,_,gid,_=prepared;source=promote(prepared)
    writing=next(source.parent.glob('*.yaml'))
    text=writing.read_text(encoding='utf-8-sig')
    longer=text.replace('  first line\n  second line\n','  '+('first line second line '*160)+'\n')
    assert longer!=text
    writing.write_text(longer,encoding='utf-8')
    body=preview_draft(prep,gid)
    assert len(json.dumps(body).encode())>100000
    app=create_app(review.config.path,start_worker=False,database_path=review.db.path)
    app.state.preparation.tracks=prep.tracks
    route=f'/api/preparation/projects/{gid}/alignment-preview'
    with TestClient(app,base_url='http://localhost') as client:
        assert client.post(route,json=body).status_code==403
        response=client.post(route,json=body,headers={'X-GBR-Request':'1'})
        assert response.status_code==200,response.text
        assert response.json()['words'][1]['estimated']
    with TestClient(app,base_url='http://localhost',client=('192.0.2.25',1234)) as remote:
        assert remote.post(route,json=body,headers={'X-GBR-Request':'1'}).status_code in (401,403)
