"""Dictionary endpoints share Studio authorisation and permit realistic imports."""
import json
import unittest
from fastapi.testclient import TestClient
import test_app_generation


class CensorshipAPITests(unittest.TestCase):
    def setUp(self):
        self.fixture=test_app_generation.GenerationAppTests('runTest');self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.client=self.fixture.client;self.headers=self.fixture.headers

    def test_snapshot_edit_preview_and_complete_import_round_trip(self):
        data=self.client.get('/api/censorship').json();self.assertGreater(data['statistics']['total'],3500)
        item={'term':'fictional gremlin phrase','categories':['custom'],'modes':['corporate'],'notes':'a custom writing aid'}
        changed=self.client.post('/api/censorship',headers=self.headers,json={'revision':data['revision'],'entries':[item]})
        self.assertEqual(changed.status_code,200,changed.text[:200]);snapshot=changed.json()
        self.assertEqual(snapshot['statistics']['custom'],1)
        stale=self.client.post('/api/censorship',headers=self.headers,json={'revision':data['revision'],'entries':[item]})
        self.assertEqual(stale.status_code,400)
        preview=self.client.post('/api/censorship/preview',headers=self.headers,json={'text':item['term']}).json()
        self.assertEqual(preview['modes']['corporate']['removed'],'')
        exported=self.client.get('/api/censorship/export/json');self.assertEqual(exported.status_code,200)
        # Much larger than the generic 100k body limit; this must remain usable.
        self.assertGreater(len(exported.content),100000)
        imported=self.client.post('/api/censorship/import-preview',headers=self.headers,json={'text':exported.text,'format':'json'})
        self.assertEqual(imported.status_code,200,imported.text[:200]);candidate=imported.json()
        applied=self.client.post('/api/censorship',headers=self.headers,json={'revision':snapshot['revision'],'entries':candidate['entries']})
        self.assertEqual(applied.status_code,200,applied.text[:200]);self.assertEqual(applied.json()['revision'],snapshot['revision'])
        csv=self.client.get('/api/censorship/export/csv');self.assertIn('attachment',csv.headers['Content-Disposition'])
        runtime=self.client.get('/api/censorship/runtime').json();self.assertNotIn('notes',runtime['entries'][0])
        self.assertEqual(self.client.get('/api/censorship/matcher.js').status_code,200)

    def test_mutations_require_request_header_and_remote_devices_require_studio_pairing(self):
        self.assertEqual(self.client.post('/api/censorship/preview',json={'text':'test'}).status_code,403)
        app=self.fixture.app
        with TestClient(app,base_url='http://localhost',client=('192.0.2.45',1234)) as remote:
            self.assertIn(remote.get('/api/censorship').status_code,(401,403))
            self.assertIn(remote.post('/api/censorship',headers=self.headers,json={'entries':[]}).status_code,(401,403))

    def test_shared_preview_assets_are_read_only_and_allow_listed(self):
        for name,mime in [('lyric-presentation.js','text/javascript'),('lyric-view.css','text/css')]:
            response=self.client.get('/api/preparation/lyric-assets/'+name)
            self.assertEqual(response.status_code,200,response.text[:100])
            self.assertIn(mime,response.headers['content-type'])
            self.assertIn(response.headers['cache-control'],('no-cache','no-store'))
        self.assertEqual(self.client.get('/api/preparation/lyric-assets/config.json').status_code,422)
        with TestClient(self.fixture.app,base_url='http://localhost',client=('192.0.2.45',1234)) as remote:
            self.assertIn(remote.get('/api/preparation/lyric-assets/lyric-presentation.js').status_code,(401,403))


if __name__=='__main__':unittest.main()
