"""Real-browser crop, review, timeline, caption and local-render regression."""
import argparse
import io
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time
import numpy as np
from PIL import Image
import soundfile as sf
import uvicorn
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'_02_generation/_tests'),str(ROOT/'_03_review/_generation_review/_tests'),str(Path(__file__).parent)]
import test_app_generation
from conftest import complete,archive_all
from test_video import approved_lyrics


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--browser',default='/usr/bin/chromium');parser.add_argument('--assets');parser.add_argument('--screenshot');parser.add_argument('--width',type=int,default=1500);args=parser.parse_args()
    fixture=test_app_generation.GenerationAppTests('runTest');fixture.setUp();server=None;errors=[]
    try:
        review=fixture.app.state.service;prep=fixture.app.state.preparation
        prep.root=fixture.root;prep.tracks=fixture.root/'_tracks';prep.sounds.root=fixture.root/'sounds';review.archiver.preparation_root=prep.tracks
        path=fixture.root/'video-song.flac';sf.write(path,np.zeros(16000*20),16000)
        path.with_suffix('.yaml').write_text('song_id: 13\nvariant_id: 1\ntitle: Video studio test\nlanguage: en\nlyrics: |\n  Johnny three fridges\n  Keep the beer cold\n')
        aid=review.indexer.index(path);gid=review.db.one('SELECT id FROM generations WHERE audio_id=?',(aid,))['id']
        review.set_flags(gid,review.default_reviewer_id,distribution=True);complete(review,gid);archive_all(review);approved_lyrics(prep,gid)
        if args.assets:
            assets=Path(args.assets);cover=assets/'3077b8c5a9331b6d795a353994054d4ead95c0862b3bb69d1d16b9b8f34fae0f (1).png';clip=assets/'Wan2.2_i2v_00073_.webm'
        else:
            cover=fixture.root/'cover.png';Image.new('RGB',(1000,1000),'#29415a').save(cover)
            clip=fixture.root/'clip.webm';subprocess.run(['ffmpeg','-y','-v','error','-f','lavfi','-i','testsrc2=size=64x64:rate=16:duration=5','-c:v','libvpx-vp9','-cpu-used','8',str(clip)],check=True)
        prep.import_artwork(gid,cover.read_bytes())
        sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        server=uvicorn.Server(uvicorn.Config(fixture.app,host='127.0.0.1',port=port,log_level='error',loop='_review.server_loop:create_loop'))
        threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=True).start()
        deadline=time.monotonic()+15
        while not server.started and time.monotonic()<deadline:time.sleep(.05)
        assert server.started
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=args.browser,headless=True,args=['--no-sandbox','--no-zygote','--single-process','--disable-dev-shm-usage'])
            page=browser.new_page(viewport={'width':args.width,'height':1080});page.on('pageerror',lambda error:errors.append(str(error)))
            page.on('response',lambda response:print('HTTP failure',response.status,response.url,response.text(),flush=True) if response.status>=400 and '/video' in response.url else None)
            page.goto(f'http://127.0.0.1:{port}');page.locator('#knownReviewers button',has_text='Simon').click();print('Opened GBR',flush=True)
            def preparation():
                if page.locator('#workspaceMenu').is_visible():page.locator('#workspaceMenu').click()
                page.locator('#preparationTab').click()
                page.wait_for_function("()=>document.getElementById('songTitle')?.textContent==='Video studio test'")
            preparation();page.locator('.workbench-primary [data-mode=timeline]').click();page.locator('#workbenchTab-video').click();page.locator('#videoWorkspace').wait_for(state='visible');print('Opened Video',flush=True)
            crop=page.locator('#videoCropCanvas');crop.wait_for(state='visible');crop.scroll_into_view_if_needed();box=crop.bounding_box()
            def point(x,y):return (box['x']+x*box['width'],box['y']+y*box['height'])
            page.mouse.move(*point(.05,.45));page.mouse.down();page.mouse.move(*point(.30,.70),steps=8);page.mouse.up()
            assert page.locator('#videoZoneList .video-zone').count()==1
            print('Drew crop',flush=True)
            page.locator('#videoZoneName').fill('Left fridge');page.locator('#videoZoneName').press('Tab')
            page.locator('#videoPrompt').fill('The fridge opens slowly. Locked camera.');page.locator('#videoSave').click()
            page.wait_for_function("()=>document.getElementById('videoSaveState').textContent==='Video project saved'")
            assert prep.video.revision(gid)['recipe']['project']['zones'][0]['prompt'].startswith('The fridge')
            page.wait_for_function("()=>!document.getElementById('videoImport').disabled")
            page.locator('#videoImport').set_input_files(str(clip));page.locator('#videoReviewActions').wait_for(state='visible',timeout=30000);print('Imported clip',flush=True)
            assert page.locator('#videoRender').is_disabled()
            page.locator('#videoReject').click();page.wait_for_function("()=>document.getElementById('videoReviewState').textContent.includes('Rejected')")
            page.locator('#videoApprove').click();page.wait_for_function("()=>document.getElementById('videoReviewState').textContent==='Approved'")
            page.locator('[data-edit=trim_start]').fill('.2');page.locator('[data-edit=trim_start]').press('Tab')
            page.locator('[data-edit=trim_end]').fill('1');page.locator('[data-edit=trim_end]').press('Tab')
            page.locator('[data-edit=left]').fill('10');page.locator('[data-edit=left]').press('Tab')
            page.locator('[data-edit=freeze_start]').fill('.1');page.locator('[data-edit=freeze_start]').press('Tab')
            page.locator('#videoRepeatSong').click();page.locator('#videoSave').click()
            page.wait_for_function("()=>document.getElementById('videoSaveState').textContent==='Video project saved'")
            saved=prep.video.revision(gid)['recipe'];assert saved['project']['timeline'][0]['repeats']>1
            assert saved['project']['zones'][0]['edit']['left']==10
            canvas=page.locator('#videoCanvas');canvas.scroll_into_view_if_needed();box=canvas.bounding_box();page.mouse.click(box['x']+box['width']*.5,box['y']+box['height']*.8)
            assert abs(float(page.locator('[data-caption=y]').input_value())-80)<.3
            page.locator('#videoSeek').evaluate("e=>{e.value=1;e.dispatchEvent(new Event('input'));}")
            page.locator('#videoSave').click();page.wait_for_function("()=>document.getElementById('videoSaveState').textContent==='Video project saved'")
            # No canvas/media objects may leak into the serializable project.
            assert 'HTMLCanvas' not in str(errors)
            page.locator('#videoRenderPreview').click()
            page.wait_for_function("()=>[...document.querySelectorAll('#videoJobs .video-job')].some(e=>e.textContent.includes('preview')&&/done|failed/.test(e.textContent))",timeout=60000)
            assert not any(j['status']=='failed' for j in prep.video.jobs(gid)),prep.video.jobs(gid)
            page.locator('[data-watch-video]').first.click();page.locator('#videoRenderedPlayer').wait_for(state='visible')
            # Native input changes and draft saves survive a reload.
            page.reload();preparation();page.locator('.workbench-primary [data-mode=timeline]').click();page.locator('#workbenchTab-video').click();page.locator('#videoWorkspace').wait_for(state='visible')
            assert page.locator('[data-edit=left]').input_value()=='10'
            assert page.locator('#videoZoneList .video-zone').count()==1
            page.locator('#videoComposite').click();page.locator('#videoSeek').evaluate("e=>{e.value=1;e.dispatchEvent(new Event('input'));}")
            page.wait_for_timeout(400)
            if args.screenshot:page.screenshot(path=args.screenshot,full_page=True)
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'), 'Horizontal overflow'
            assert not errors,errors
            print('Video browser regression passed',{'width':args.width,'renders':len(prep.video.jobs(gid))})
            browser.close()
    finally:
        if server:server.should_exit=True
        fixture.doCleanups()


if __name__=='__main__':main()
