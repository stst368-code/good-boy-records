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
    day=page.locator('#timelineDay')
    date=page.locator('#timelineDate')
    count=page.locator('#timelineCount')
    assert page.locator('#responseLabel').is_hidden()
    assert page.locator('.timeline .cap small').inner_text()=='2 takes · 3 days'
    assert date.get_attribute('datetime')=='2026-10-22'
    assert page.locator('.timeline-breakdown [data-rating="6"] dd').inner_text()=='1'
    day.press('Home')
    assert date.get_attribute('datetime')=='2026-10-20'
    assert page.locator('.timeline-breakdown [data-rating="3"] dd').inner_text()=='1'
    day.press('ArrowRight')
    assert date.get_attribute('datetime')=='2026-10-21'
    assert count.inner_text()=='0 generations'
    page.locator('#filters summary').click()
    page.locator('#grade').select_option('3')
    assert page.locator('.timeline .cap small').inner_text()=='1 take · 3 days'
    assert page.locator('.timeline-bar').count()==1
    page.locator('#reset').click()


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
        with closing(sqlite3.connect(database)) as conn, conn:
            conn.execute("UPDATE generations SET generation_timestamp='2026-10-19T23:30:00+00:00' WHERE id='generation-1'")
            conn.execute("UPDATE generations SET generation_timestamp='2026-11-01' WHERE id='generation-2'")
            conn.execute("UPDATE generation_metadata SET parsed_json=json_set(parsed_json,'$.generation_datetime','2610221100') WHERE generation_id='generation-2'")
            conn.execute("UPDATE generation_attempts SET execution_mode='comfyui' WHERE id='attempt-success'")
        export(database,root/'_data/_analytics/platform.json')
        website.build(root)
        with ThreadingHTTPServer(('127.0.0.1',0),partial(Routes,directory=str(root/'_site'))) as server:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            address='http://127.0.0.1:'+str(server.server_port)
            with sync_playwright() as playwright:
                browser=playwright.chromium.launch(executable_path=str(args.browser),headless=True,args=['--no-sandbox','--use-angle=swiftshader'])
                for prefix,width in [('/',1440),('/good-boy-records/',390)]:
                    page=browser.new_page(viewport={'width':width,'height':1000},is_mobile=width<700,has_touch=width<700)
                    page.route('https://pub-*.r2.dev/**',lambda route:route.fulfill(status=503,body='Use the local research fixture'))
                    page.on('pageerror',lambda error:errors.append(error.message))
                    page.on('response',lambda response:failures.append(response.url) if response.url.startswith(address) and response.status>=400 else None)
                    page.goto(address+prefix+'analytics/',wait_until='networkidle')
                    page.wait_for_function('rows.length===2')
                    assert page.locator('#researchSource').input_value()=='platform'
                    assert page.locator('#viewContent').get_by_text('Four review scores').is_visible()
                    assert page.locator('[data-view="alignment"]').is_hidden()
                    assert page.locator('[data-view="tags"]').count()==0
                    page.locator('[data-view="archive"]').click()
                    page.locator('[data-record="audio-1"]').click()
                    assert page.locator('#recordTitle').inner_text()=='A <song>'
                    assert '18446744073709551615' in page.locator('#drawerBody').inner_text()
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
                    assert '1 / 1 rated' in page.locator('.matrix').inner_text()
                    page.locator('#compareRows').select_option('text_encoder')
                    assert 'bf16' in page.locator('.matrix').inner_text()
                    page.locator('[data-view="precision"]').click()
                    assert 'A40' in page.locator('#viewContent').inner_text()
                    assert '1:30' in page.locator('#viewContent').inner_text()
                    page.locator('[data-view="audio"]').click()
                    assert 'Integrated loudness' in page.locator('#viewContent').inner_text()
                    page.locator('#researchSource').select_option('archive')
                    assert page.evaluate('rows.length')==1181
                    assert page.locator('[data-view="precision"]').is_hidden()
                    page.locator('[data-view="timeline"]').click()
                    assert 'no generation dates' in page.locator('#viewContent').inner_text()
                    page.locator('#researchSource').select_option('platform')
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
