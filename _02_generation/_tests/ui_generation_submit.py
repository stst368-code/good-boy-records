"""One-click submission, early dispatch and error-only feedback on desktop/phone."""
import argparse
import json
from pathlib import Path
import socket
import sys
import threading
import time

import uvicorn
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'_02_generation/_tests'))
import test_app_generation
from _gbr_generation.planner import verify_plan


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--browser',required=True);parser.add_argument('--screenshots',type=Path);args=parser.parse_args()
    f=test_app_generation.GenerationAppTests('runTest');f.setUp()
    gate=threading.Event();blocked=threading.Event();server=None;errors=[];requests=[]
    original=f.generation._preview_case;calls=[]
    def held(*values,**options):
        calls.append(1)
        if len(calls)==3:blocked.set();assert gate.wait(30)
        return original(*values,**options)
    try:
        broken=f.source.with_name('broken.yaml');broken.write_bytes(f.original.replace(b'900000001',b'900000002').replace(b'duration: 30',b'duration: invalid'))
        with (f.built/'track_list.csv').open('a') as stream:stream.write('900000002,broken.yaml,Broken,,\n')
        f.generation.workers.inspect=lambda worker:{'busy':False,'models':f.generation.native_choices()}
        f.generation.workers.save({'connection':{'backend':'local'}})
        f.generation._preview_case=held
        sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        server=uvicorn.Server(uvicorn.Config(f.app,host='127.0.0.1',port=port,log_level='error',loop='_review.server_loop:create_loop'))
        thread=threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=True);thread.start()
        deadline=time.monotonic()+15
        while not server.started and time.monotonic()<deadline:time.sleep(.05)
        assert server.started
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=args.browser,headless=True,args=['--no-sandbox'])
            page=browser.new_page(viewport={'width':1440,'height':1000});page.on('pageerror',lambda error:errors.append(str(error)))
            page.on('request',lambda request:requests.append(request.url) if request.method=='POST' else None)
            page.goto(f'http://127.0.0.1:{port}')
            page.locator('#knownReviewers button',has_text='Simon').click();page.locator('#generationTab').click()
            page.wait_for_selector('#genFiles .catalogue-parent')
            assert {'alphabetical','newest','oldest','caption','shuffle'}<=set(page.locator('#genOrder option').evaluate_all('options=>options.map(o=>o.value)'))
            assert page.locator('#genOrder').is_visible()
            page.locator('#genOrder').select_option('selection')
            page.locator('[name=captionStrategy][value=yaml]').check()
            page.locator('#genSelectVisible').click();page.locator('#genRepetitions').fill('3')
            with page.expect_response('**/api/generation/submit') as accepted:page.locator('#genPreview').click()
            assert accepted.value.status==202 and blocked.wait(5)
            page.wait_for_selector('.generation-check-progress')
            assert len(f.launched)==1
            path=Path(f.launched[0]['manifest']);raw=path.read_bytes()
            assert len(verify_plan(path)['runs'])==1
            assert page.locator('#genStart').count()==page.locator('#genDropErrors').count()==0
            assert page.locator('#genPlanRows .generation-input-error').count()==0
            assert not any(url.endswith(('/preview','/start')) for url in requests)
            gate.set();page.wait_for_selector('#genPlan[data-checking="false"]')
            assert '3 generations added' in page.locator('#genPlanSummary').inner_text()
            assert '3 need attention' in page.locator('#genPlanSummary').inner_text()
            assert page.locator('.generation-input-error').count()==1
            assert page.locator('.generation-input-error').get_attribute('data-instances')=='3'
            assert all('broken.yaml' in text for text in page.locator('.generation-input-error').all_text_contents())
            assert len(verify_plan(path)['runs'])==3 and path.read_bytes()==raw
            assert len(f.launched)==1 and f.source.read_bytes()==f.original
            for width in (1440,390):
                page.set_viewport_size({'width':width,'height':1000})
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+2')
                if args.screenshots:
                    args.screenshots.mkdir(parents=True,exist_ok=True);page.locator('#genOrder').scroll_into_view_if_needed();page.screenshot(path=str(args.screenshots/f'generation-submit-{width}.png'),full_page=True)
            page.reload();page.locator('#generationTab').click();page.wait_for_selector('.generation-input-error')
            assert page.locator('.generation-input-error').count()==1
            assert page.locator('#genOrder').input_value()=='selection'
            assert len(f.launched)==1 and not errors,errors
            browser.close()
            print(json.dumps({'passed':True,'checks':['visible order control','single generate action','early worker dispatch','background validation','one batch','only invalid inputs shown','persisted progress','desktop and mobile']}))
    finally:
        gate.set()
        if server:server.should_exit=True;thread.join(timeout=10)
        f.doCleanups()


if __name__=='__main__':main()
