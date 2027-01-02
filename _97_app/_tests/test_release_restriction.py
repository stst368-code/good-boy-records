"""Private variants stay in Studio, but publication and research cannot expose them."""
import json
import pytest
from test_cloud import cloud,run,Bucket
from _gbr_cloud.core import Conflict
from _gbr_cloud.hosted_inputs import save_input,read_input
from _gbr_cloud.release_restriction import require_release_allowed
from _gbr_cloud.publication import options,restore_withdrawn
from _gbr_cloud.research import project,publish
from _gbr_cloud.research_backfill import tick

def test_variant_lock_and_public_projection(cloud):
    core,_=cloud;core.public=Bucket()
    base={'song_id':'42','variant_id':'1','title':'Private fixture','lyrics':'Local words','expected_revision':0}
    a=run(save_input(core,base,'owner'))
    b=run(save_input(core,{**base,'variant_id':'2'},'owner'))
    run(core.db.batch([
        ("UPDATE gbr_cloud_review_takes SET song_key='42' WHERE generation_id='generation'",()),
        ("INSERT INTO gbr_catalogue_recording_parents VALUES('generation','42') ON CONFLICT(generation_id) DO UPDATE SET song_key=excluded.song_key",()),
        ("INSERT INTO gbr_catalogue_recording_assignments VALUES('generation','1',NULL) ON CONFLICT(generation_id) DO UPDATE SET variant_key='1'",()),
    ]))
    assert not run(read_input(core,a['id']))[1]['metadata']['do_not_release']
    run(tick(core));run(tick(core))
    old=run(publish(core))
    run(save_input(core,{**base,'expected_revision':1,'do_not_release':True},'owner'))
    assert run(read_input(core,a['id']))[1]['metadata']['do_not_release'] is True
    pointer=json.loads(core.public.files['gbr/v2/research.json'])
    assert b'Private fixture' not in core.public.files['gbr/v2/research/'+pointer['sha256']+'.json']
    assert 'gbr/v2/research/'+old['sha256']+'.json' not in core.public.files
    assert run(read_input(core,b['id']))[1]['metadata']['do_not_release'] is False
    # The private original and preparation remain accessible.
    assert run(core.project('generation'))['project']['words']
    private=run(project(core,private=True))[0]['generations'][0]
    assert private['title']=='Private fixture' and private['do_not_release']
    with pytest.raises(Conflict,match='Do Not Release'):run(options(core,'generation',{}))
    with pytest.raises(Conflict,match='Do Not Release'):run(restore_withdrawn(core,{'room':'public','track':{'id':'old','song_id':'42','variant_id':'1'}},'generation'))
    data=run(project(core))[0]
    assert data['count']==1
    row=data['generations'][0]
    assert row['title']=='Unreleased Project' and row['song_id']=='unreleased-project'
    for field in ('audio_hash','generation_id','audio_file','run_id','sampler_seed','encoder_seed'):
        assert field not in row
    assert 'Private fixture' not in json.dumps(data)
    manifest=run(publish(core,only_changed=True))
    assert old['sha256']!=manifest['sha256']
    assert 'gbr/v2/research/'+old['sha256']+'.json' not in core.public.files
    # An edit that omits the privacy control cannot unset it.
    run(save_input(core,{**base,'expected_revision':2,'lyrics':'Updated'},'owner'))
    assert run(read_input(core,a['id']))[1]['metadata']['do_not_release'] is True
    run(save_input(core,{**base,'expected_revision':3,'do_not_release':False},'owner'))
    run(require_release_allowed(core,'generation'))

def test_flag_rejects_non_boolean(cloud):
    core,_=cloud
    with pytest.raises(ValueError,match='true or false'):
        run(save_input(core,{'title':'Fixture','lyrics':'Test','do_not_release':'false','expected_revision':0},'owner'))
