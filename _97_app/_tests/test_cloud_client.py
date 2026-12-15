"""Desktop transports identify GBR without changing pairing or access checks."""
import hashlib
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from pathlib import Path
import sys
import threading

import pytest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'_97_app'))
from _gbr_cloud.client import Client,CloudError,USER_AGENT,enrol

MEDIA=b'audio fixture for verified download'


@pytest.fixture
def endpoint():
    requests=[]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def send(self,status,value,mime='application/json',headers=None):
            raw=json.dumps(value).encode() if mime=='application/json' else value
            self.send_response(status)
            self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(raw)))
            for key,value in (headers or {}).items():self.send_header(key,value)
            self.end_headers();self.wfile.write(raw)
        def handle_request(self):
            body=self.rfile.read(int(self.headers.get('Content-Length',0)))
            requests.append((self.command,self.path,dict(self.headers),body))
            if self.headers.get('User-Agent')!=USER_AGENT or self.path=='/api/blocked':
                return self.send(403,b'error code: 1010\n','text/plain')
            if self.path=='/api/cloud/enrol':
                if json.loads(body)['code']!='123456':return self.send(403,{'detail':'Invalid or expired pairing code'})
                return self.send(200,{'id':'test-machine','token':'synthetic-device-token','name':'Desktop'})
            if self.path=='/api/cloud/health':return self.send(200,{'service':'gbr-cloud-studio'})
            if self.path=='/api/redirect':return self.send(302,b'',mime='text/plain',headers={'Location':'http://127.0.0.1:1/credentials-must-not-follow'})
            if self.path.startswith('/api/preparation/artifacts/'):
                if self.headers.get('Authorization')!='Bearer synthetic-device-token':return self.send(401,{'detail':'Sign in required'})
                return self.send(200,MEDIA,'audio/flac')
            self.send(404,{'detail':'Unknown endpoint'})
        do_GET=handle_request
        do_POST=handle_request
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    try:yield 'http://127.0.0.1:'+str(server.server_port),requests
    finally:server.shutdown();server.server_close();thread.join(timeout=2)


def test_pairing_identifies_gbr_and_persists_only_a_valid_key(endpoint,tmp_path):
    url,requests=endpoint;path=tmp_path/'paired.json'
    with pytest.raises(CloudError,match='Invalid or expired pairing code') as error:
        enrol(url,'000000',path,'Desktop')
    assert error.value.status==403 and not path.exists()
    assert enrol(url,'123456',path,'Desktop')['paired']
    assert json.loads(path.read_text())['token']=='synthetic-device-token'
    assert all(r[2]['User-Agent']==USER_AGENT and r[2]['X-Gbr-Request']=='1' for r in requests)


def test_cloudflare_edge_denial_is_not_reported_as_a_pairing_error(endpoint):
    url,_=endpoint
    with pytest.raises(CloudError,match='Cloudflare.*1010') as error:Client(url).request('/api/blocked')
    assert error.value.status==403


def test_audio_download_uses_the_same_identity_and_keeps_authentication(endpoint,tmp_path):
    url,requests=endpoint;asset={'id':'sound','sha256':hashlib.sha256(MEDIA).hexdigest(),'size':len(MEDIA),'mime':'audio/flac'}
    path=Client(url,'synthetic-device-token').download(asset,tmp_path)
    assert path.read_bytes()==MEDIA
    assert requests[-1][2]['User-Agent']==USER_AGENT
    assert requests[-1][2]['Authorization']=='Bearer synthetic-device-token'
    with pytest.raises(CloudError) as error:Client(url,'wrong-token').download(asset,tmp_path/'other')
    assert error.value.status==401 and not list((tmp_path/'other').iterdir())


def test_authenticated_redirects_are_still_refused(endpoint):
    url,requests=endpoint
    with pytest.raises(CloudError) as error:Client(url,'synthetic-device-token').request('/api/redirect')
    assert error.value.status==302 and len(requests)==1


def test_desktop_streaming_proxy_uses_gbr_identity(endpoint,tmp_path):
    from fastapi import FastAPI,Request
    from fastapi.testclient import TestClient
    from _gbr_cloud.bridge import Bridge
    url,requests=endpoint;bridge=Bridge(tmp_path,None)
    bridge.config.parent.mkdir(parents=True)
    bridge.config.write_text(json.dumps({'url':url,'token':'synthetic-device-token'}))
    # The current desktop modules must never import files from an older
    # hosted bundle even with Cloud Studio configured.
    for asset in ('lyric-presentation.js','lyric-view.css','lighting.js'):
        assert not bridge.handles('/api/preparation/lyric-assets/'+asset)
    assert not bridge.handles('/api/censorship/matcher.js')
    assert bridge.handles('/api/censorship/runtime')
    assert bridge.handles('/api/preparation/artifacts/sound')
    app=FastAPI()
    @app.get('/api/preparation/artifacts/{identifier}')
    async def proxy(identifier:str,request:Request):return await bridge.proxy(request)
    with TestClient(app) as client:
        response=client.get('/api/preparation/artifacts/sound',headers={'Range':'bytes=0-3'})
    assert response.status_code==200 and response.content==MEDIA
    assert requests[-1][2]['User-Agent']==USER_AGENT
    assert requests[-1][2]['Authorization']=='Bearer synthetic-device-token'
    assert requests[-1][2]['Range']=='bytes=0-3'
