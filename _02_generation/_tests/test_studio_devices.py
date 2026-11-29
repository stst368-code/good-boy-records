"""Listener sessions cannot gain Studio control without a host-issued code."""
import pytest
from fastapi.testclient import TestClient
import test_app_generation as fixture_module
from _review.config import password_hash
from _review.mobile import StudioDevices


@pytest.fixture
def studio():
    fixture=fixture_module.GenerationAppTests('runTest');fixture.setUp()
    try:yield fixture
    finally:fixture.doCleanups()


def sign_in(studio,address):
    client=TestClient(studio.app,base_url='http://localhost',client=(address,1234))
    client.post('/api/login',headers=studio.headers,json={'password':'studio-password'}).raise_for_status()
    return client


def test_pairing_exposes_every_stage_but_keeps_host_maintenance_local(studio):
    studio.app.state.service.config.values['password_hash']=password_hash('studio-password')
    host=sign_in(studio,'127.0.0.1');phone=sign_in(studio,'192.0.2.20')
    paths=['/api/writing/authoring','/api/generation/preferences','/api/preparation/projects','/api/releases/library']
    assert not phone.get('/api/bootstrap').json()['can_configure']
    for path in paths:assert phone.get(path).status_code==403,path
    assert phone.post('/api/studio-access/code',headers=studio.headers,json={}).status_code==403
    code=host.post('/api/studio-access/code',headers=studio.headers,json={}).json()['code']
    assert phone.post('/api/studio-access/pair',json={'code':code}).status_code==403
    paired=phone.post('/api/studio-access/pair',headers=studio.headers,json={'code':code})
    assert paired.status_code==200,paired.text
    assert 'httponly' in paired.headers['set-cookie'].lower()
    assert 'samesite=strict' in paired.headers['set-cookie'].lower()
    boot=phone.get('/api/bootstrap').json();assert boot['can_configure'] and not boot['can_manage_host']
    for path in paths:assert phone.get(path).status_code==200,(path,phone.get(path).text)
    for path in ['/api/settings','/api/mobile','/api/directories','/api/playback-cache']:
        assert phone.get(path).status_code==403,path
    assert phone.get('/api/preparation/projects/missing/video').status_code!=403
    assert phone.post('/api/yaml-editor/scan',headers=studio.headers,json={}).status_code!=403
    # A code is single use, even in a different signed-in listener session.
    other=sign_in(studio,'192.0.2.21')
    assert other.post('/api/studio-access/pair',headers=studio.headers,json={'code':code}).status_code==403
    assert not other.get('/api/bootstrap').json()['can_configure']
    token=phone.cookies['gbr_studio'];other.cookies.set('gbr_studio',token[:-1]+('a' if token[-1]!='a' else 'b'))
    assert not other.get('/api/bootstrap').json()['can_configure']
    host.post('/api/studio-access/revoke',headers=studio.headers,json={}).raise_for_status()
    assert not phone.get('/api/bootstrap').json()['can_configure']
    assert phone.get('/api/bootstrap').json()['authenticated']


def test_pairing_expiry_password_rotation_restart_and_rate_limit(studio,monkeypatch):
    cfg=studio.app.state.service.config;cfg.values['password_hash']=password_hash('studio-password')
    devices=StudioDevices(cfg,b'test-secret')
    code=devices.issue()['code'];token=devices.pair(code,'device')
    assert devices.valid(token)
    assert StudioDevices(cfg,b'test-secret').valid(token)
    with monkeypatch.context() as patch:
        patch.setattr('_review.mobile.time.time',lambda:10**12)
        assert not devices.valid(token)
    cfg.values['password_hash']=password_hash('changed-password')
    assert not devices.valid(token)
    code=devices.issue()['code']
    with monkeypatch.context() as patch:
        import time
        clock=time.monotonic()
        patch.setattr('_review.mobile.time.monotonic',lambda:clock+601)
        with pytest.raises(Exception,match='403'):devices.pair(code,'expired')
    devices.issue()
    for _ in range(10):
        with pytest.raises(Exception,match='403'):devices.pair('not-a-code','brute-force')
    with pytest.raises(Exception,match='429'):devices.pair('not-a-code','brute-force')
