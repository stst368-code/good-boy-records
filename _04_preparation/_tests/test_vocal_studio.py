"""Two vocal lanes, reversible censoring metadata and annotation-only upgrades."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import time
import pytest
from test_preparation import prepared,promote,ROOT
from test_publishing import publication,prepare,wait,POINTER
from test_lyric_editing import javascript
from _gbr_preparation.editorial import lyric_words,validate_lyrics
from _gbr_preparation.vocal_backfill import run
from _gbr_vocals import annotate,public_lines


def test_parentheses_default_to_secondary_without_changing_source_word_order():
    words=lyric_words('[verse]\nlead (soft backing) returns\n(last backing)\n[chorus]\nlead again')
    assert [w['text'] for w in words]==['lead','(soft','backing)','returns','(last','backing)','lead','again']
    assert [w['vocal_lane'] for w in words]==['primary','secondary','secondary','primary','secondary','secondary','primary','primary']
    assert words[-1]['section']=='chorus'


def test_vocal_and_context_overrides_survive_validation_and_annotation():
    words=lyric_words('fuck (reply)')
    for i,w in enumerate(words):w.update(start=i,end=i+.5)
    changed=deepcopy(words);changed[0]['censor_override']='never'
    changed[1].update(backing=False,vocal_override=True)
    saved=validate_lyrics({'words':changed},words,3)
    assert not saved[0]['censor'] and not saved[1]['backing']
    assert annotate(saved)==saved
    changed[0]['censor_override']='invalid'
    with pytest.raises(ValueError):validate_lyrics({'words':changed},words,3)


@pytest.mark.parametrize(('index','backing'),[(0,True),(1,False)])
@pytest.mark.parametrize('explicit_auto',[False,True])
def test_backing_flag_edits_override_stale_lane_hints_without_retiming(index,backing,explicit_auto):
    from _gbr_preparation.project_model import projected_words
    original=lyric_words('lead (echo) returns')
    for i,word in enumerate(original):word.update(start=i,end=i+.5)
    changed=deepcopy(original);changed[index]['backing']=backing
    if explicit_auto:changed[index]['vocal_override']=False
    expected_lane='secondary' if backing else 'primary'
    assert changed[index]['vocal_lane']!=expected_lane
    saved=validate_lyrics({'words':changed},original,3)
    assert saved[index]['backing'] is backing and saved[index]['vocal_override'] is True
    assert saved[index]['vocal_lane']==expected_lane and annotate(saved)==saved
    for before,after in zip(original,saved):
        assert all(after[key]==before[key] for key in ('id','text','source_text','line','start','end'))
    project={'segments':[{'id':'music','kind':'audio','start':0,'end':3,'mode':'normal'}],'words':saved}
    projected=projected_words(project)
    assert projected[index]['backing'] is backing
    public={word['id']:line['vocal_lane'] for line in public_lines(projected) for word in line['words']}
    assert public[projected[index]['id']]==expected_lane


def test_dictionary_uses_whole_words_and_retains_context_decisions():
    words=[{'text':s,'id':str(i),'start':i,'end':i+.5} for i,s in enumerate(['FUCK!','Scunthorpe','class','(shit)','motherfucking'])]
    assert [w['censor'] for w in annotate(words)]==[True,False,False,True,True]
    words[1]['censor_override']='always';words[0]['censor_override']='never'
    assert [w['censor'] for w in annotate(words)][:2]==[False,True]


def test_lead_and_backing_can_overlap_but_collisions_stay_in_their_lane():
    result=javascript("const p={words:input};m.nudgeWords(p,new Set(['a']),1.25,8);console.log(JSON.stringify(p.words));",
        [{'id':'a','start':1,'end':2,'backing':False},{'id':'b','start':1.5,'end':2.5,'backing':True},{'id':'c','start':3,'end':4,'backing':False}])
    assert result[0]['start']==2.25 and result[2]['start']==3.25
    assert result[1]=={'id':'b','start':1.5,'end':2.5,'backing':True}


def test_public_lines_split_vocals_without_retiming_them():
    words=lyric_words('one (backing phrase) two')
    for i,w in enumerate(words):w.update(start=i/10,end=i/10+.5)
    before=[(w['id'],w['start'],w['end']) for w in words]
    lines=public_lines(words)
    assert {l['vocal_lane'] for l in lines}=={'primary','secondary'}
    after=[(w['id'],w['start'],w['end']) for l in lines for w in l['words']]
    assert sorted(before)==sorted(after)


def test_overlapping_projected_words_keep_their_saved_lane_when_time_sorted():
    original=lyric_words('lead (backing phrase) returns')
    for word,(start,end) in zip(original,[(1,2),(.5,1.5),(2,3),(2.5,3.5)]):word.update(start=start,end=end)
    projected=sorted(original,key=lambda w:w['start'])
    lines=public_lines(projected)
    lanes={w['text']:line['vocal_lane'] for line in lines for w in line['words']}
    assert lanes=={'lead':'primary','(backing':'secondary','phrase)':'secondary','returns':'primary'}


def test_batch_migration_preserves_approved_positions_and_original_json(prepared,monkeypatch):
    _,prep,_,aid,gid,_=prepared;promote(prepared)
    words=[{'id':'w00000','text':'(soft','source_text':'(soft','start':.25,'end':1,'line':0,'backing':False},
           {'id':'w00001','text':'backing)','source_text':'backing)','start':.8,'end':1.5,'line':0,'backing':False}]
    payload={'words':words,'approved':True,'source_sha256':aid}
    task=prep._insert(gid,'song_project',{'project':{'words':words,'approved':True}},aid,'done')
    path=prep.bundle(gid)/'_derived/old-timing.json';path.parent.mkdir(parents=True,exist_ok=True);raw=json.dumps(payload).encode();path.write_bytes(raw)
    prep.db.execute('INSERT INTO generation_artifacts VALUES(?,NULL,?,?,?,?,NULL,?)',(task+'-lyrics','lyric_edit',hashlib.sha256(raw).hexdigest(),str(path),len(raw),json.dumps({'processing_task_id':task,'source_generation_id':gid})))
    monkeypatch.setattr(subprocess,'run',lambda *a,**k:pytest.fail('Migration must not run an audio subprocess'))
    report=run(prep.db.path,prep.root,repeat=True)
    assert report['files']==1 and report['tasks']>=1 and not report['errors']
    artifact=prep.db.one('SELECT * FROM generation_artifacts WHERE id=?',(task+'-lyrics',))
    converted=json.loads(Path(artifact['uri']).read_text())
    assert converted['approved'] is True and all(w['backing'] for w in converted['words'])
    assert [(w['id'],w['text'],w['start'],w['end']) for w in converted['words']]==[(w['id'],w['text'],w['start'],w['end']) for w in words]
    assert path.read_bytes()==raw and Path(report['journal']).is_file()
    assert hashlib.sha256(Path(artifact['uri']).read_bytes()).hexdigest()==artifact['sha256']
    assert run(prep.db.path,prep.root)['already_applied']


def test_published_recording_name_only_updates_metadata_and_keeps_its_family(publication):
    review,prep,publisher,store,gid,source,_=publication
    pid,recipe=prepare(publication)
    assert wait(review.db,publisher.start_publish(pid)['id'])['status']=='done'
    source=prep.source(gid)[1]
    before=json.loads(store.objects[POINTER])['tracks'][0];uploads=list(store.uploads)
    original=source.read_bytes();name=publisher.studio.name(gid)
    update=publisher.studio.save_name(gid,{'parent_id':name['id'],'display_name':'A completely different performance name'})
    assert wait(review.db,update['publication_id'])['status']=='done'
    after=json.loads(store.objects[POINTER])['tracks'][0]
    assert after['displayTitle']=='A completely different performance name'
    for key in ['id','song_id','composition','variant_id','shareToken','audio','lyrics_url','release_id','group_title']:
        assert after.get(key)==before.get(key),key
    assert store.uploads==uploads and source.read_bytes()==original
    assert publisher.library.record(gid)['track']['displayTitle']==after['displayTitle']
    with pytest.raises(ValueError):publisher.studio.save_name(gid,{'parent_id':None,'display_name':'Stale overwrite'})


def test_finish_preparation_automatically_publishes_and_activity_reports_failures(publication):
    review,prep,publisher,store,gid,_,_=publication
    identifier=publisher.finish_preparation(gid,{'include_flac':False})['id']
    assert wait(review.db,identifier)['status']=='done'
    deadline=time.monotonic()+20
    while time.monotonic()<deadline:
        publication=review.db.one("SELECT id FROM processing_tasks WHERE kind='release_publish' AND json_extract(recipe_json,'$.prepared_id')=?",(identifier,))
        if publication:break
        time.sleep(.01)
    assert publication and wait(review.db,publication['id'])['status']=='done'
    assert review.db.one("SELECT status FROM publishing_selection WHERE generation_id=?",(gid,))['status']=='published'
    assert json.loads(store.objects[POINTER])['tracks'][0]['song_id']==13
    task=prep._insert(gid,'lyric_alignment',{'fake_failure':True},'test','failed')
    review.db.execute('UPDATE processing_tasks SET error=? WHERE id=?',('Unavailable worker',task))
    activity=publisher.studio.activity()
    assert activity['issues']>=1 and next(t for t in activity['tasks'] if t['id']==task)['error']=='Unavailable worker'
