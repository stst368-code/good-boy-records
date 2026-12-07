"""Use the hosted app shell and real shared APIs on desktop/mobile, including offline saves."""
import argparse
import io
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
import wave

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
    parser.add_argument('--height',type=int,default=1050);parser.add_argument('--touch',action='store_true');parser.add_argument('--screenshots',type=Path)
    args=parser.parse_args();errors=[];failed=[]
    with tempfile.TemporaryDirectory(prefix='gbr-cloud-ui-') as temporary:
        audio=io.BytesIO()
        with wave.open(audio,'wb') as wav:
            wav.setnchannels(2);wav.setsampwidth(2);wav.setframerate(48000);wav.writeframes(b'\0'*(48000*10*4))
        folder=Path(temporary);fixture=cloud.__wrapped__(folder,audio_bytes=audio.getvalue());core,_=next(fixture);save(core)
        core.db.connection.execute("INSERT INTO generations(id,audio_id,song_id,metadata_key,original_filename,original_directory,created_at) SELECT 'waiting-upload',audio_id,song_id,'waiting-meta',original_filename,original_directory,created_at FROM generations WHERE id='generation'")
        core.db.connection.execute("INSERT INTO publishing_selection(generation_id,status,updated_at) VALUES('waiting-upload','selected','2026-12-07T00:00:00Z')");core.db.connection.commit()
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
                mobile=args.touch or args.width<=760
                context=browser.new_context(viewport={'width':args.width,'height':args.height},has_touch=mobile,is_mobile=mobile)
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
                if mobile:
                    page.wait_for_function("()=>document.getElementById('preparationView').classList.contains('song-mobile-focus')")
                    assert page.locator('#songTimeline').get_attribute('data-logical-height')=='320'
                    assert float(page.locator('#songTimeline').get_attribute('data-focus-span'))<10
                    assert page.locator('#songLyricText .song-display-line:visible').count()==1
                    page.locator('#songNextLine').click()
                    assert 'Line 2 / 2' in page.locator('#songMobileLine').inner_text()
                    assert page.locator('#songLyricText .song-display-line:visible button').first.inner_text()=='(backing'
                    page.locator('#songPreviousLine').click()
                    page.locator('#songMobileBrowse').click()
                    assert page.locator('#songLyricText .song-display-line:visible').count()==2
                    page.locator('#songMobileBrowse').click()
                    page.locator('#songMobileTimeline').click()
                    assert page.locator('#songTimeline').get_attribute('data-logical-height')=='580'
                    page.locator('#songMobileLyrics').click()
                    # The real Web Audio transport remains reachable after scrolling
                    # to the bottom and does not create a second player.
                    page.evaluate('window.scrollTo(0,document.body.scrollHeight)')
                    for selector in ['#songPlay','#songBack','#songSpeed','#songSave']:
                        rect=page.locator(selector).bounding_box()
                        assert rect and rect['y']>=0 and rect['y']+rect['height']<=args.height+1,(selector,rect)
                    page.locator('#songSpeed').select_option('.25')
                    page.locator('#songPlay').click()
                    page.wait_for_function("()=>document.getElementById('songPlay').textContent.includes('Pause')")
                    initial=float(page.locator('#songClock').get_attribute('data-time'));page.wait_for_timeout(300)
                    assert float(page.locator('#songClock').get_attribute('data-time'))>initial
                    page.locator('#songPlay').click()
                    page.wait_for_function("()=>document.getElementById('songPlay').textContent.includes('Play')")
                    page.locator('#songSpeed').select_option('1')
                    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
                    page.locator('#songTimeline').scroll_into_view_if_needed()
                    if args.screenshots:
                        args.screenshots.mkdir(parents=True,exist_ok=True)
                        page.screenshot(path=str(args.screenshots/f'mobile-lyrics-{args.width}x{args.height}.png'))
                    # Reflow between phone and desktop keeps exactly one live
                    # transport and returns controls to their original toolbar.
                    context_page_size={'width':args.width,'height':args.height}
                    page.set_viewport_size({'width':1400,'height':900})
                    page.wait_for_function("()=>!document.getElementById('preparationView').classList.contains('song-mobile-active')")
                    assert page.locator('.song-editor .song-transport #songPlay').count()==1
                    assert page.locator('#songPlay').count()==1
                    page.set_viewport_size(context_page_size)
                    page.wait_for_function("()=>document.getElementById('preparationView').classList.contains('song-mobile-focus')")
                    assert page.locator('.song-mobile-transport #songPlay').count()==1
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
                page.locator('#cloudSettings').click();page.locator('#cloudOfflineDownload').click()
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
                if mobile:
                    # Selecting a recording not uploaded yet must not leave the
                    # previous recording's floating play/save controls active.
                    page.locator('#prepProject').select_option('waiting-upload')
                    page.locator('#prepWorkspace').wait_for(state='hidden')
                    assert page.locator('#songPlay').is_hidden() and page.locator('#songSave').is_hidden()
                    page.locator('#prepProject').select_option('generation')
                    page.locator('#prepWorkspace').wait_for(state='visible')
                    page.wait_for_function("()=>!document.getElementById('prepWorkspace').inert")
                    assert page.locator('#songPlay').is_visible()
                assert not errors,errors
                assert not failed,failed
                browser.close()
        finally:
            server.should_exit=True;thread.join(timeout=5);fixture.close()
    print('Hosted Studio desktop/mobile save, manual deferral, dictionary and offline reconnect passed.')


if __name__=='__main__':main()
