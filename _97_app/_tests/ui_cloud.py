"""Use the hosted app shell and real shared APIs on desktop/mobile, including offline saves."""
import argparse
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'_97_app'),str(Path(__file__).parent)]
from test_cloud import cloud,run,save,device,Bucket
from _gbr_cloud.api import create_app
from _gbr_cloud.auth import password_hash
from _gbr_cloud.client import Client
from cloud_commands import build


def main():
    from fastapi.responses import FileResponse,Response
    import uvicorn
    from playwright.sync_api import sync_playwright
    parser=argparse.ArgumentParser();parser.add_argument('--browser',required=True);parser.add_argument('--width',type=int,default=1440)
    args=parser.parse_args();errors=[];failed=[]
    with tempfile.TemporaryDirectory(prefix='gbr-cloud-ui-') as temporary:
        folder=Path(temporary);fixture=cloud.__wrapped__(folder);core,_=next(fixture);save(core)
        identifier,token=device(core,low=True)
        public=build(folder/'build')/'public'
        async def assets(path):
            file=(public/path).resolve()
            if not file.is_relative_to(public.resolve()) or not file.is_file():return Response(status_code=404)
            return FileResponse(file)
        app=create_app(core.db,core.bucket,secret='ui-test',password=password_hash('ui-test-password-only'),assets=assets,public=Bucket())
        sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=port,log_level='error',loop='asyncio'))
        thread=threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=True);thread.start()
        try:
            until=time.monotonic()+15
            while not server.started and time.monotonic()<until:time.sleep(.05)
            assert server.started
            transport=Client(f'http://127.0.0.1:{port}',token)
            with sync_playwright() as pw:
                browser=pw.chromium.launch(executable_path=args.browser,headless=True,args=['--no-sandbox','--disable-dev-shm-usage'])
                context=browser.new_context(viewport={'width':args.width,'height':1050})
                page=context.new_page();page.on('pageerror',lambda error:errors.append(str(error)))
                page.on('response',lambda response:failed.append((response.status,response.url)) if response.status>=400 and not response.url.endswith('/api/cloud/session') else None)
                page.goto(f'http://127.0.0.1:{port}')
                page.locator('#loginPassword').fill('ui-test-password-only');page.locator('#loginForm button').click()
                try:page.wait_for_function("()=>document.getElementById('songSaveState')?.textContent.startsWith('Saved')")
                except Exception:
                    print({'errors':errors,'requests':failed,'toast':page.locator('#toast').all_text_contents(),'login':page.locator('#loginMessage').all_text_contents()},flush=True);raise
                assert page.locator('#songTimeline').is_visible()
                assert page.locator('#songLyricPreview').is_visible()
                assert page.locator('#prepPairWorker').is_hidden()
                page.locator('#workbenchTab-lyrics').click()
                page.locator('#songLyricText button').first.click()
                page.locator('#songInspector [data-key=start]').fill('.15');page.locator('#songInspector [data-key=start]').press('Tab')
                page.locator('#songSave').click()
                page.wait_for_function("()=>document.getElementById('songSaveState')?.textContent.startsWith('Saved')")
                saved=transport.request('/api/preparation/projects/generation/song-project');assert saved['project']['words'][0]['start']==.15
                page.locator('#songMaster').click()
                page.get_by_role('button',name='Defer · manual start',exact=True).click()
                page.wait_for_function("()=>document.getElementById('toast')?.textContent.includes('queued')||document.getElementById('songSaveState')?.textContent.startsWith('Saved')")
                until=time.monotonic()+10
                while not transport.request('/api/preparation/processing')['waiting'] and time.monotonic()<until:time.sleep(.05)
                assert transport.request('/api/preparation/processing')['waiting']==1 and transport.request('/api/cloud/claim',{})['task'] is None
                page.locator('#activityButton').click();page.get_by_text('Deferred — manual start required',exact=True).wait_for()
                page.locator('#activityDialog [aria-label="Close activity"]').click()
                page.locator('#cloudSettings').click();page.locator('#cloudDictionary').click()
                page.locator('#censorshipDialog').wait_for();page.locator('#censorshipDialog [data-close]').click()
                page.locator('#cloudDeviceDialog [data-close]').click()
                # Download once, then reopen the complete editor with no network.
                page.locator('#offlineDownload').click()
                page.wait_for_function("()=>document.getElementById('toast')?.textContent.includes('downloaded for offline')")
                context.set_offline(True)
                page.reload()
                page.wait_for_function("()=>document.getElementById('songSaveState')?.textContent.startsWith('Saved')")
                assert page.locator('#songTimeline').is_visible()
                page.locator('#workbenchTab-lyrics').click()
                page.locator('#songLyricText button').first.click()
                page.locator('#songInspector [data-key=start]').fill('.2');page.locator('#songInspector [data-key=start]').press('Tab')
                page.locator('#songSave').click();page.wait_for_function("()=>document.getElementById('songSaveState').textContent.includes('Offline')")
                assert page.evaluate("Object.keys(JSON.parse(localStorage.getItem('gbr-cloud-outbox'))).length")==1
                context.set_offline(False)
                page.wait_for_function("()=>Object.keys(JSON.parse(localStorage.getItem('gbr-cloud-outbox'))).length===0")
                page.wait_for_function("()=>document.getElementById('songSaveState').textContent.startsWith('Saved')")
                assert transport.request('/api/preparation/projects/generation/song-project')['project']['words'][0]['start']==.2
                assert not errors,errors
                assert not failed,failed
                browser.close()
        finally:
            server.should_exit=True;thread.join(timeout=5);fixture.close()
    print('Hosted Studio desktop/mobile save, manual deferral, dictionary and offline reconnect passed.')


if __name__=='__main__':main()
