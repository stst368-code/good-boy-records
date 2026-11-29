"""Exercise the real app middleware as well as the host-only video routes."""
import sys
from pathlib import Path
import numpy as np
import pytest
import soundfile as sf
from fastapi.testclient import TestClient
from test_video import approved_lyrics,artwork

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'_02_generation/_tests'),str(ROOT/'_03_review/_generation_review/_tests')]
import test_app_generation
from conftest import complete,archive_all


@pytest.fixture
def video_app():
    fixture=test_app_generation.GenerationAppTests('runTest');fixture.setUp()
    try:
        prep=fixture.app.state.preparation;review=fixture.app.state.service
        prep.root=fixture.root;prep.tracks=fixture.root/'tracks';review.archiver.preparation_root=prep.tracks
        source=fixture.root/'song.flac';sf.write(source,np.zeros(16000*5),16000)
        source.with_suffix('.yaml').write_text('song_id: 13\nvariant_id: 1\ntitle: Video API test\nlyrics: Hello world\n')
        aid=review.indexer.index(source);gid=review.db.one('SELECT id FROM generations WHERE audio_id=?',(aid,))['id']
        review.set_flags(gid,review.default_reviewer_id,distribution=True);complete(review,gid);archive_all(review)
        approved_lyrics(prep,gid);art=artwork(prep,gid)
        yield fixture,prep,gid,art
    finally:fixture.doCleanups()


def test_video_projects_larger_than_legacy_body_limit_and_clip_upload_limits(video_app):
    fixture,prep,gid,art=video_app;client=fixture.client;url=f'/api/preparation/projects/{gid}/video'
    result=client.get(url,params={'artwork':art});assert result.status_code==200
    doc=result.json()['project']
    doc['zones']=[dict(id=f'z{i}',x=i*40,y=0,w=32,h=32,prompt='movement '*1000,seconds=5,seed=i) for i in range(15)]
    body=dict(parent_revision_id=None,input_artifact_id=None,artwork_id=art,project=doc)
    saved=client.post(url,headers=fixture.headers,json=body)
    assert saved.status_code==200,saved.text
    assert len(saved.request.content)>100000
    imported=client.post(url+'/zones/z0/import',headers=fixture.headers,content=b'x'*100001)
    assert imported.status_code==400 and 'Cannot read video' in imported.text
    too_large=client.post(url+'/zones/z0/import',headers={**fixture.headers,'Content-Length':str(128*1024**2+1)},content=b'')
    assert too_large.status_code==413
    assert client.get(url+'/status').status_code==200
    assert client.get(url+'/manifest').status_code==200


def test_video_mutations_require_same_origin_header_and_remote_access_is_denied(video_app):
    fixture,prep,gid,art=video_app;url=f'/api/preparation/projects/{gid}/video'
    assert fixture.client.post(url+'/resume',json={}).status_code==403
    assert fixture.client.post(url+'/render',headers=fixture.headers,json={'start':'NaN'}).status_code==422
    with TestClient(fixture.app,base_url='http://localhost',client=('198.51.100.10',4567)) as remote:
        assert remote.get(url,params={'artwork':art}).status_code in (401,403)
