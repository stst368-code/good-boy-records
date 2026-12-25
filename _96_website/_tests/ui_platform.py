"""Exercise current-platform public research using a disposable real-schema DB."""
import argparse
from contextlib import closing
from functools import partial
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
import threading
from playwright.sync_api import sync_playwright
from test_platform import fixture, export
from test_website import ROOT, website
from ui_website import Routes


def check_timeline(page):
    page.locator('[data-view="timeline"]').click()
    assert page.locator('#responseLabel').is_hidden()
    assert page.locator('.rx-histogram').is_visible()
    assert page.locator('.rx-song-picker .rx-chip').count()>=1
    page.locator('.rx-song-picker .rx-chip').first.click()
    assert page.locator('.rx-lane').count()>=1
    page.get_by_role('button',name='All songs',exact=True).click()
    assert page.locator('.rx-histogram').is_visible()
    page.locator('.rx-bin').first.click()
    assert page.get_by_role('button',name='Zoom out',exact=True).is_enabled()
    page.get_by_role('button',name='Fit all',exact=True).click()
    assert page.get_by_role('button',name='Zoom out',exact=True).is_disabled()
    assert page.locator('input[type=date]').count()==0
    assert page.locator('.rx-release-card').count()>=1
    page.get_by_role('button',name='Depth view',exact=True).click()
    assert page.locator('.rx-depth-scene').is_visible()
    assert page.locator('.rx-depth-card').count()>=1
    page.get_by_role('button',name='Track view',exact=True).click()
    page.get_by_role('button',name='Zoom in',exact=True).click()
    assert page.get_by_role('button',name='Zoom out',exact=True).is_enabled()
    page.get_by_role('button',name='Fit all',exact=True).click()



def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--browser',type=Path,required=True)
    args=parser.parse_args()
    errors,failures,completed=[],[],[]
    with tempfile.TemporaryDirectory(prefix='gbr-public-test-') as temporary:
        base=Path(temporary)
        root=base/'website'
        shutil.copytree(ROOT,root,ignore=shutil.ignore_patterns('_site','_showcase','__pycache__','.gbr-site-*'))
        database=fixture(base/'gbr.sqlite3')
        first_hash='a'*64
        public_id='gbr-13-2-'+first_hash[:16]
        with closing(sqlite3.connect(database)) as conn, conn:
            conn.execute("UPDATE audio SET pcm_sha256=? WHERE id='audio-1'", (first_hash,))
            conn.execute("UPDATE generations SET generation_timestamp='2026-10-19T23:30:00+00:00' WHERE id='generation-1'")
            conn.execute("UPDATE generations SET generation_timestamp='2026-11-01' WHERE id='generation-2'")
            conn.execute("UPDATE generation_metadata SET parsed_json=json_set(parsed_json,'$.generation_datetime','2610221100') WHERE generation_id='generation-2'")
            conn.execute("UPDATE generation_metadata SET encoder_seed='7',sampler_seed='9' WHERE generation_id='generation-2'")
            conn.execute("UPDATE generation_attempts SET execution_mode='comfyui' WHERE id='attempt-success'")
        export(database,root/'_data/_analytics/platform.json')
        archive=dict(format='gbr-generation-analytics-v1', count=3, generations=[
            dict(audio_file='song.flac',encoder_seed='18446744073709551615',sampler_seed='42',quality_score=1,bpm=93),
            dict(audio_file='song.flac',encoder_seed='7',sampler_seed='9',quality_score=5,rms_db=-16,catalogue_id='saved-1'),
            dict(audio_file='song.flac',encoder_seed='7',sampler_seed='10',quality_score=3),
        ])
        (root/'_data/_analytics/generations.json').write_text(json.dumps(archive))
        website.build(root)
        def catalogue(values):
            return dict(format='gbr-public-releases-v1', tracks=[
                dict(id=track_id,displayTitle=title,visibility=visibility,genre=dict(parent_genre=genre),
                     release_date='2026-11-03',artwork_url='https://example.com/cover.jpg',audio=dict(sources=dict(mp3='https://example.com/audio.mp3')))
                for track_id,title,visibility,genre in values
            ], withdrawn=['withdrawn'])
        live=catalogue([(public_id,'Updated release','public','opera'),
                        ('gbr-new','Unlinked release','public','jazz'),
                        ('gbr-hidden','Hidden release','hidden','opera')])
        saved=dict(tracks=[dict(id='saved-1',title='Legacy release'),dict(id='withdrawn',title='Withdrawn release'),
                           dict(id=public_id,title='Old title')])
        with ThreadingHTTPServer(('127.0.0.1',0),partial(Routes,directory=str(root/'_site'))) as server:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            address='http://127.0.0.1:'+str(server.server_port)
            with sync_playwright() as playwright:
                browser=playwright.chromium.launch(executable_path=str(args.browser),headless=True,args=['--no-sandbox','--use-angle=swiftshader'])
                for prefix,width in [('/',1440),('/good-boy-records/',390)]:
                    page=browser.new_page(viewport={'width':width,'height':1000},is_mobile=width<700,has_touch=width<700)
                    page.route('https://pub-*.r2.dev/**',lambda route:route.fulfill(status=503,body='Use the local research fixture'))
                    page.route(address+'**/catalogue.json',lambda route:route.fulfill(json=saved))
                    page.route('https://pub-*.r2.dev/gbr/v2/catalogue.json',lambda route:route.fulfill(json=live,headers={'Access-Control-Allow-Origin':'*'}))
                    page.on('pageerror',lambda error:errors.append(error.message))
                    page.on('response',lambda response:failures.append(response.url) if response.url.startswith(address) and response.status>=400 else None)
                    page.goto(address+prefix+'analytics/',wait_until='networkidle')
                    page.wait_for_function('rows.length===2')
                    assert page.locator('#researchSource').count()==0
                    assert '2 takes matched to Porto' in page.locator('#dataStamp').inner_text()
                    assert page.locator('.rx-stat strong').first.inner_text()=='2'
                    assert page.get_by_role('heading',name='Genre roots').is_visible()
                    assert page.locator('#viewContent').get_by_text('Four review scores').is_visible()
                    assert page.locator('[data-view="alignment"]').is_hidden()
                    assert page.locator('[data-view="tags"]').count()==0
                    page.locator('[data-view="archive"]').click()
                    page.locator('[data-record="audio-1"]').click()
                    assert page.locator('#recordTitle').inner_text()=='A <song>'
                    assert '18446744073709551615' in page.locator('#drawerBody').inner_text()
                    assert 'Porto estimated tempo' in page.locator('#drawerBody').inner_text()
                    assert '2.50 / 5' in page.locator('#drawerBody').inner_text()
                    assert 'Vocal timbre' not in page.locator('#drawerBody').inner_text()
                    page.locator('#closeDrawer').click()
                    page.locator('#filters summary').click()
                    page.locator('#reviewResponse').select_option('audio_quality')
                    assert page.evaluate('reviewScore(rows.find(r=>r.id==="audio-1"))')==4
                    page.locator('#grade').select_option('4')
                    assert page.evaluate('filtered.length')==1
                    page.locator('#grade').select_option('')
                    page.locator('#filters summary').click()
                    check_timeline(page)
                    page.locator('[data-view="parameters"]').click()
                    assert page.get_by_role('heading',name='Text encoder').is_visible()
                    page.locator('[data-view="sampler"]').click()
                    assert page.locator('.rx-matrix').is_visible()
                    page.locator('[data-view="precision"]').click()
                    assert 'A40' in page.locator('#viewContent').inner_text()
                    assert '48.0 GiB' in page.locator('#viewContent').inner_text()
                    assert '0 min 30 sec' in page.locator('#viewContent').inner_text(),page.locator('#viewContent').inner_text()
                    assert 'Median time per minute of audio' in page.locator('#viewContent').inner_text()
                    assert 'Median device peak' not in page.locator('#viewContent').inner_text()
                    page.locator('[data-view="audio"]').click()
                    assert 'Integrated loudness' in page.locator('#viewContent').inner_text()
                    assert 'Porto estimated tempo' in page.locator('#viewContent').inner_text()
                    for view in ['overview','parameters','audio','precision','archive','timeline']:
                        page.locator('[data-view="'+view+'"]').click()
                        result=page.locator('#viewContent').inner_text().strip()
                        assert result and 'NaN' not in result
                        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+2')
                    completed.append({'route':prefix,'width':width,'passed':True})
                    print(json.dumps(completed[-1]),flush=True)
                    page.close()
                browser.close()
            server.shutdown()
    assert not errors,errors
    assert not failures,failures
    print(json.dumps({'workflows':completed,'javascript_errors':errors,'asset_errors':failures}))


if __name__=='__main__':
    main()
