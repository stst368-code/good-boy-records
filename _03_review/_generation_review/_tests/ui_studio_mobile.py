"""Signed-in phone pairing and the actual shared Studio stages in touch Chromium."""
import argparse
import io
from pathlib import Path
import socket
import sys
import threading
import time

import numpy as np
from PIL import Image
import soundfile as sf
import uvicorn
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT/'_02_generation/_tests'),str(Path(__file__).parent),str(ROOT/'_04_preparation/_tests')]
import test_app_generation
from conftest import complete,archive_all
from test_video import approved_lyrics
from _review.config import password_hash


class PhoneClient:
    """Emulate a LAN client without trusting a production forwarding header."""
    def __init__(self,app):self.app=app
    async def __call__(self,scope,receive,send):
        if scope['type']=='http' and (b'x-fixture-phone',b'1') in scope['headers']:
            scope={**scope,'client':('192.0.2.20',1234)}
        await self.app(scope,receive,send)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--browser',required=True);parser.add_argument('--width',type=int,default=390);parser.add_argument('--height',type=int,default=844);parser.add_argument('--screenshots',type=Path);args=parser.parse_args()
    fixture=test_app_generation.GenerationAppTests('runTest');fixture.setUp();server=None;errors=[]
    try:
        review=fixture.app.state.service;prep=fixture.app.state.preparation
        fixture.app.state.writing.root=fixture.root
        generation=fixture.generation
        generation.workers.inspect=lambda entry:{'busy':False,'models':generation.native_choices()}
        generation.workers.save({'connection':{'backend':'local'}})
        refs=fixture.root/'_01_writing/_references';rows=['ID,cluster,style_primary,template']
        for group in range(5):
            for index in range(3):
                key=f'g{group}s{index}';rows.append(f'{key},Group {group},Punk,{key}.txt');(refs/(key+'.txt')).write_text('A unique caption '+key)
        (refs/'styles.csv').write_text('\n'.join(rows)+'\n')
        prep.root=fixture.root;prep.tracks=fixture.root/'_tracks';prep.sounds.root=fixture.root/'sounds';review.archiver.preparation_root=prep.tracks
        path=fixture.root/'phone-song.flac';sf.write(path,np.zeros(16000*20),16000)
        path.with_suffix('.yaml').write_text('song_id: 13\nvariant_id: 1\ntitle: Phone studio test\nlanguage: en\nlyrics: |\n  gangster of fluff\n  (gangster of fluff)\n')
        aid=review.indexer.index(path);gid=review.db.one('SELECT id FROM generations WHERE audio_id=?',(aid,))['id']
        review.set_flags(gid,review.default_reviewer_id,distribution=True);complete(review,gid);archive_all(review);approved_lyrics(prep,gid)
        image=io.BytesIO();Image.new('RGB',(1000,1000),'#29415a').save(image,format='PNG');prep.import_artwork(gid,image.getvalue())
        review.config.values['password_hash']=password_hash('phone-fixture-password')
        fixture.client.post('/api/login',headers=fixture.headers,json={'password':'phone-fixture-password'}).raise_for_status()
        code=fixture.client.post('/api/studio-access/code',headers=fixture.headers,json={}).json()['code']
        sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        server=uvicorn.Server(uvicorn.Config(PhoneClient(fixture.app),host='127.0.0.1',port=port,log_level='error',loop='_review.server_loop:create_loop'))
        threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=True).start()
        deadline=time.monotonic()+15
        while not server.started and time.monotonic()<deadline:time.sleep(.05)
        assert server.started
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=args.browser,headless=True,args=['--no-sandbox','--no-zygote','--single-process','--disable-dev-shm-usage'])
            mobile=args.width<1080
            page=browser.new_page(viewport={'width':args.width,'height':args.height},is_mobile=mobile,has_touch=mobile,extra_http_headers={'X-Fixture-Phone':'1'})
            page.on('pageerror',lambda e:errors.append(str(e)))
            page.on('response',lambda r:print('API',r.status,r.url,r.text(),flush=True) if '/api/generation/' in r.url and r.status>=400 else None)
            page.goto(f'http://127.0.0.1:{port}');page.locator('#password').fill('phone-fixture-password');page.locator('#loginForm button').click()
            page.locator('#knownReviewers button',has_text='Simon').click();assert not page.locator('#writingTab').is_visible()
            page.locator('#settingsButton').click();page.locator('#studioCode').fill(code);page.locator('#studioPairForm button').click()
            page.locator('#writingTab').wait_for(state='visible')
            boot=page.evaluate("fetch('/api/bootstrap').then(r=>r.json())");assert boot['can_configure'] and not boot['can_manage_host']
            def stage(name):
                page.locator('#'+name+'Tab').click();page.wait_for_function("name=>!document.getElementById(name+'View').inert",arg=name)
            def check(name):
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),name+' page overflow'
                assert page.locator('#settingsButton').bounding_box()['y']<65,name+' settings wrapped below navigation'
                if args.screenshots:
                    args.screenshots.mkdir(parents=True,exist_ok=True);page.screenshot(path=str(args.screenshots/(name+'.png')),full_page=True)
            # No Studio tab is removed at phone widths. All use the desktop modules.
            stage('writing');page.locator('#writingBase .writing-shortcuts').evaluate('e=>e.open=true');page.locator('#baseLyrics').fill('gangster of fluff');page.locator('#baseLyrics').evaluate('e=>e.setSelectionRange(0,0)')
            page.locator('#writingBase button',has_text='intro').click();assert page.locator('#baseLyrics').input_value().startswith('[intro]\n')
            page.locator('#writingBase button',has_text='Romanian').click();assert '{ro}' in page.locator('#baseLyrics').input_value() and 'ro' in page.locator('#baseLanguage').input_value()
            check('writing');page.locator('#writingMode1').click();page.locator('#captionSave').wait_for();check('captions')
            page.locator('#yamlTab').click();page.locator('#yamlView').wait_for(state='visible');check('yaml')
            stage('generation');page.locator('#genFiles input').first.wait_for();page.locator('#genCaptionGroups').fill('5');page.locator('#genCaptionCount').fill('2')
            assert page.locator('#genCaptionRating').is_visible() and page.locator('#genCaptionGroupRating').is_visible()
            page.locator('#genCaptionRating').select_option('unused');page.locator('#genSelectVisible').click();check('generation')
            page.locator('#genPreview').click();page.wait_for_function("()=>document.getElementById('genPlanSummary').textContent.includes('10 generations')")
            page.locator('#genStart').click();page.wait_for_function("()=>document.getElementById('genQueuePanel').hidden===false")
            assert review.db.one('SELECT COUNT(*) n FROM generation_runs')['n']==10

            for tab in ['genQueueTab','genCompletedTab','genFailedTab','genLabTab']:
                page.locator('#'+tab).click();check(tab)
            stage('preparation');page.wait_for_function("()=>document.getElementById('songTitle')?.textContent==='Phone studio test'")
            page.locator('#workbenchTab-video').click();page.locator('#videoWorkspace').wait_for(state='visible')
            crop=page.locator('#videoCropCanvas');crop.scroll_into_view_if_needed();box=crop.bounding_box()
            def touch_drag(x1,y1,x2,y2):
                session=page.context.new_cdp_session(page)
                session.send('Input.dispatchTouchEvent',{'type':'touchStart','touchPoints':[{'x':x1,'y':y1}]})
                for i in range(1,9):session.send('Input.dispatchTouchEvent',{'type':'touchMove','touchPoints':[{'x':x1+(x2-x1)*i/8,'y':y1+(y2-y1)*i/8}]})
                session.send('Input.dispatchTouchEvent',{'type':'touchEnd','touchPoints':[]});session.detach()
            a=(box['x']+box['width']*.05,box['y']+box['height']*.1);b=(box['x']+box['width']*.4,box['y']+box['height']*.45)
            if mobile:touch_drag(*a,*b)
            else:page.mouse.move(*a);page.mouse.down();page.mouse.move(*b,steps=8);page.mouse.up()
            assert page.locator('#videoZoneList .video-zone').count()==1
            page.locator('#videoPrompt').fill('The fridge opens slowly. Locked camera.');page.locator('#videoSave').click();page.wait_for_function("()=>document.getElementById('videoSaveState').textContent==='Video project saved'")
            assert prep.video.revision(gid)['recipe']['project']['zones'][0]['prompt'].startswith('The fridge')
            check('video')
            page.locator('#workbenchTab-lyrics').click();page.locator('#songLyricText [data-source-word]').first.click()
            if mobile:
                page.locator('#songTouchRight').click()
                page.locator('#songTouchMode').select_option('select')
            else:page.keyboard.down('Control')
            page.locator('#songLyricText [data-source-word]').nth(1).click()
            if not mobile:page.keyboard.up('Control')
            assert page.locator('#songLyricText button.selected').count()==2,page.locator('#songLyricText').evaluate('e=>({html:e.innerHTML,mode:document.getElementById("songTouchMode").value,coarse:matchMedia("(pointer:coarse)").matches})')
            page.locator('[data-object=lineIsolate]').click();assert page.locator('#songLyricText .song-display-line').count()==3
            page.locator('[data-key=backing]').check();assert page.locator('#songLyricText button.selected').first.evaluate('e=>getComputedStyle(e).fontStyle')=='italic'
            page.locator('#songSave').click();page.wait_for_function("()=>document.getElementById('songSaveState').textContent.startsWith('Saved')")
            saved=prep.song_projects.get(gid)['project'];assert saved['words'][0]['backing'] and saved['words'][2]['break_before']
            if mobile:
                page.locator('#songTouchMode').select_option('pan')
                canvas=page.locator('#songTimeline');canvas.scroll_into_view_if_needed();box=canvas.bounding_box()
                # Two real touch contacts zoom the timeline about their midpoint.
                session=page.context.new_cdp_session(page);cx=box['x']+box['width']*.65;cy=box['y']+box['height']*.3
                maximum=float(page.locator('#songScroll').get_attribute('max'))
                for kind,distance in [('touchStart',25),('touchMove',50),('touchMove',70)]:
                    session.send('Input.dispatchTouchEvent',{'type':kind,'touchPoints':[{'id':0,'x':cx-distance,'y':cy},{'id':1,'x':cx+distance,'y':cy}]})
                session.send('Input.dispatchTouchEvent',{'type':'touchEnd','touchPoints':[]});session.detach()
                assert float(page.locator('#songScroll').get_attribute('max'))>maximum
                before_pan=float(page.locator('#songScroll').input_value())
                touch_drag(box['x']+box['width']*.7,box['y']+box['height']*.3,box['x']+box['width']*.4,box['y']+box['height']*.3)
                assert float(page.locator('#songScroll').input_value())>before_pan
                page.locator('#songToolsToggle').click();assert page.locator('#songSplit').is_visible()
            check('lyrics')
            stage('publishing');page.locator('#publishingView').wait_for(state='visible');check('publishing')
            page.locator('#settingsButton').click();assert page.locator('#studioPaired').is_visible() and not page.locator('#hostSettings').is_visible();check('settings')
            page.locator('[data-close=settingsDialog]').click();page.reload();page.locator('#writingTab').wait_for(state='visible')
            stage('preparation');page.locator('#workbenchTab-lyrics').click();page.locator('#songLyricText button').first.click()
            assert page.locator('[data-key=backing]').is_checked()
            assert not errors,errors
            browser.close()
            print({'width':args.width,'height':args.height,'pairing':'passed','all_stages':'passed','touch_crop_and_pan':'passed','line_and_vocal_markers':'passed','reload':'passed','javascript_errors':errors})
    finally:
        if server:server.should_exit=True
        fixture.doCleanups()


if __name__=='__main__':main()
