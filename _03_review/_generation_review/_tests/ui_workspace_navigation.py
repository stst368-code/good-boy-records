"""Full-width top navigation, real section tabs and history through the app."""
import argparse
import json
from pathlib import Path
import socket
import sys
import threading
import time

import uvicorn
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'_01_writing/_tests'))
import test_writing


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--browser',required=True);parser.add_argument('--screenshots',type=Path)
    args=parser.parse_args();fixture=test_writing.app.__wrapped__();f,_=next(fixture)
    errors=[];failures=[];requests=[]
    f.generation.workers.inspect=lambda entry:{'busy':False,'models':f.generation.native_choices()}
    f.app.state.yaml_editor.repo=f.root
    sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    server=uvicorn.Server(uvicorn.Config(f.app,host='127.0.0.1',port=port,log_level='error',loop='_review.server_loop:create_loop'))
    thread=threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=True);thread.start()
    try:
        deadline=time.monotonic()+15
        while not server.started and time.monotonic()<deadline:time.sleep(.05)
        assert server.started
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=args.browser,headless=True,args=['--no-sandbox'])
            page=browser.new_page(viewport={'width':1440,'height':1000})
            page.on('pageerror',lambda e:errors.append(str(e)))
            page.on('response',lambda r:failures.append((r.status,r.url)) if r.status>=500 else None)
            page.on('request',lambda r:requests.append(r.url))
            page.goto(f'http://127.0.0.1:{port}');page.locator('#knownReviewers button',has_text='Simon').click()
            page.wait_for_selector('#reviewerBar')
            def stage(name):
                if page.locator('#workspaceMenu').is_visible():page.locator('#workspaceMenu').click()
                page.locator('#'+name+'Tab').click()
                page.wait_for_selector('#workspaceLoading',state='hidden')
            def selected(identifier,hash_value):
                page.wait_for_function("([id,hash])=>document.getElementById(id).getAttribute('aria-selected')==='true'&&location.hash===hash",arg=[identifier,hash_value])
            for width in (1440,3840,390):
                page.set_viewport_size({'width':width,'height':1000})
                assert page.locator('#workspaceNav>.tab:visible').all_text_contents()==['Writing','Generation','Library','Preparation']
                stage('writing')
                page.wait_for_selector('#baseTitle')
                assert page.locator('[data-workspace-group=writing] [role=tab]').all_text_contents()==['Lyrics','Captions','YAML editor']
                page.locator('#writingMode1').click();selected('writingMode1','#writing/captions')
                assert page.locator('#writingCaptions').is_visible() and not page.locator('#writingBase').is_visible()
                page.locator('#writingMode1').press('Home');selected('writingMode0','#writing/lyrics')
                assert page.locator('#writingBase').is_visible()
                page.locator('#yamlTab').click();selected('yamlTab','#yaml')
                assert page.locator('#writingTab').get_attribute('aria-current')=='page'
                stage('generation');page.locator('#genSetupTab').click();page.wait_for_selector('#genFiles')
                assert page.locator('#genWorkspaceTabs [role=tab]').all_text_contents()==['Setup','Running','Completed','Failed','Quick lab']
                for identifier,section,status in [('genQueueTab','queue','queued'),('genCompletedTab','completed','completed'),('genFailedTab','failed','failed')]:
                    page.locator('#'+identifier).click();selected(identifier,'#generation/'+section)
                    page.wait_for_function("status=>!document.getElementById('genRunPanel-'+status).hidden",arg=status)
                    assert page.locator('#genQueuePanel').is_visible()
                    assert page.locator('#genRunTab-'+status).is_hidden()
                    page.wait_for_function("()=>!document.querySelector('.generation-run-queue .queue-notice')?.textContent.includes('Loading runs')")
                    assert any('/generation/queue?status='+status in url for url in requests)
                page.locator('#genLabTab').click();selected('genLabTab','#generation/lab')
                assert page.locator('#genLabPanel').is_visible()
                page.go_back();selected('genFailedTab','#generation/failed')
                page.go_forward();selected('genLabTab','#generation/lab')
                page.locator('#genSetupTab').click();selected('genSetupTab','#generation/setup')
                stage('listen')
                assert page.locator('[data-workspace-group=listen] [role=tab]').all_text_contents()==['Review','Reviewed','Published']
                page.locator('#selectionTab').click();selected('selectionTab','#listen/selection')
                page.locator('#reviewTab').click();selected('reviewTab','#listen/review')
                page.locator('#libraryTab').click();selected('libraryTab','#listen/library')
                stage('preparation');assert page.locator('#workspaceSubnav').is_hidden()
                page.locator('#activityButton').click();page.locator('#activityDialog').wait_for(state='visible')
                page.get_by_role('button',name='Close activity',exact=True).click()
                page.locator('#settingsButton').click();assert page.locator('#settingsDialog').is_visible()
                page.locator('[data-close=settingsDialog]').click()
                stage('generation');page.locator('#genCompletedTab').click();selected('genCompletedTab','#generation/completed')
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+2'),width
                main=page.locator('#workspaceMain').bounding_box()
                assert main['width']>width-4
                if width>=1080:
                    assert page.locator('#workspaceNav').bounding_box()['width']<width
                    assert page.locator('#workspaceHeader').bounding_box()['height']<115
                if args.screenshots:
                    args.screenshots.mkdir(parents=True,exist_ok=True);page.screenshot(path=str(args.screenshots/f'workspace-{width}.png'),full_page=True)
            # A deep-linked status survives a reload without opening Setup.
            page.reload();selected('genCompletedTab','#generation/completed')
            page.wait_for_selector('#genQueuePanel',state='visible')
            assert not errors,errors
            assert not failures,failures
            browser.close()
            print(json.dumps({'passed':True,'widths':[1440,3840,390],'checks':['top navigation order','section tabs','status filters','keyboard navigation','history','deep links','full width','settings']}))
    finally:
        server.should_exit=True;thread.join(timeout=10)
        try:next(fixture)
        except StopIteration:pass


if __name__=='__main__':main()
