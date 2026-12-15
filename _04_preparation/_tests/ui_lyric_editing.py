"""Exercise the lyric correction workflow using real mouse and keyboard input."""
import argparse
import json
from pathlib import Path
import socket
import sys
import threading
import time
import numpy as np
import soundfile as sf
import uvicorn
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'_02_generation/_tests'),str(ROOT/'_03_review/_generation_review/_tests'),str(ROOT/'_04_preparation')]
import test_app_generation
from conftest import complete,archive_all


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--browser',required=True);parser.add_argument('--width',type=int,default=1440);parser.add_argument('--screenshots',type=Path)
    args=parser.parse_args();fixture=test_app_generation.GenerationAppTests('runTest');fixture.setUp();server=None;errors=[]
    try:
        review=fixture.app.state.service;prep=fixture.app.state.preparation;prep.root=fixture.root;prep.tracks=fixture.root/'_tracks'
        prep.sounds.root=fixture.root/'_04_preparation/_references/_sounds';review.archiver.preparation_root=prep.tracks
        source=fixture.root/'song.flac';rate=16000;t=np.arange(rate*8)/rate
        gain=np.where((t>=.75)&(t<1.75),2,1)
        sf.write(source,.1*np.sin(2*np.pi*330*t)*gain,rate,subtype='PCM_24')
        source.with_suffix('.yaml').write_text('song_id: 13\nvariant_id: 1\ntitle: Built this house\nlanguage: en\nlyrics: built this house with tiny little words today\n')
        aid=review.indexer.index(source);gid=review.db.one('SELECT id FROM generations WHERE audio_id=?',(aid,))['id']
        review.set_flags(gid,review.default_reviewer_id,distribution=True);complete(review,gid);archive_all(review)
        loaded=prep.song_projects.get(gid)
        times=[(.5,1),(1.3,1.6),(2,2.5),(2.6,2.9),(3.2,3.23),(3.4,3.7),(4,4.3),(4.6,5.7)]
        for word,(start,end) in zip(loaded['project']['words'],times):word.update(start=start,end=end,estimated=False)
        prep.song_projects.save(gid,{'parent_revision_id':None,'source_sha256':loaded['source_sha256'],'project':loaded['project']})
        sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        server=uvicorn.Server(uvicorn.Config(fixture.app,host='127.0.0.1',port=port,log_level='error',loop='_review.server_loop:create_loop'))
        thread=threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=True);thread.start()
        deadline=time.monotonic()+15
        while not server.started and time.monotonic()<deadline:time.sleep(.05)
        assert server.started
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=args.browser,headless=True,args=['--no-sandbox','--autoplay-policy=no-user-gesture-required'])
            page=browser.new_page(viewport={'width':args.width,'height':1050});page.on('pageerror',lambda e:errors.append(str(e)))
            page.goto(f'http://127.0.0.1:{port}');page.locator('#knownReviewers button',has_text='Simon').click()
            def open_tab():
                if page.locator('#workspaceMenu').is_visible():page.locator('#workspaceMenu').click()
                page.locator('#preparationTab').click()
                page.wait_for_function("()=>document.getElementById('songSaveState')?.textContent.startsWith('Saved')&&!document.getElementById('prepWorkspace').inert")
                page.locator('#workbenchTab-lyrics').click();page.wait_for_selector('#workspaceLoading',state='hidden')
                if args.width<=760:page.locator('#songMobileTimeline').click()
            open_tab()
            def draft():
                return page.evaluate("id=>JSON.parse(localStorage.getItem('gbr-song-draft:'+id)).project",gid)
            def point(seconds,y=244):
                stage=page.locator('#songTimeline');stage.scroll_into_view_if_needed();rect=stage.bounding_box()
                start=float(page.locator('#songScroll').input_value());span=8-float(page.locator('#songScroll').get_attribute('max'))
                return {'x':rect['x']+90+(rect['width']-100)*(seconds-start)/span,'y':rect['y']+y*rect['height']/580}
            def word(text):return page.locator('#songLyricText [data-source-word]',has_text=text).filter(has_text=text)
            # View navigation is independent from source timings and edit history.
            timeline=page.locator('#songTimeline').bounding_box();rail=page.locator('.song-lyric-rail').bounding_box()
            if args.width>=1080:
                assert 180<=rail['width']<=270 and timeline['x']>=rail['x']+rail['width']-1
                assert timeline['width']>args.width-330
            else:assert timeline['width']>args.width-60
            assert page.locator('#songInspector details').count()==0
            page.locator('#songZoomIn').click()
            def view():
                return (float(page.locator('#songScroll').input_value()),8-float(page.locator('#songScroll').get_attribute('max')))
            before=view();page.locator('#songTimeline').scroll_into_view_if_needed();rect=page.locator('#songTimeline').bounding_box();fraction=.7
            page.mouse.move(rect['x']+90+(rect['width']-100)*fraction,rect['y']+50)
            page.mouse.wheel(0,-300);page.wait_for_timeout(100);after=view()
            assert after[1]<before[1] and abs(before[0]+fraction*before[1]-after[0]-fraction*after[1])<.02
            p={'x':rect['x']+rect['width']*.55,'y':rect['y']+180*rect['height']/580}
            page.mouse.move(**p);page.mouse.down();page.mouse.move(p['x']+50,p['y'],steps=8);page.mouse.up()
            assert abs(view()[0]-(after[0]-50/(rect['width']-100)*after[1]))<.02
            assert page.locator('#songFollow').get_attribute('aria-pressed')=='false'
            assert page.locator('#songUndo').is_disabled()
            page.keyboard.down('Shift');page.mouse.move(rect['x']+90+(rect['width']-100)*.2,rect['y']+278*rect['height']/580)
            page.mouse.down();page.mouse.move(rect['x']+90+(rect['width']-100)*.75,rect['y']+278*rect['height']/580,steps=8);page.mouse.up();page.keyboard.up('Shift')
            assert float(page.locator('#songRangeEnd').input_value())-float(page.locator('#songRangeStart').input_value())>.4
            assert page.locator('#songUndo').is_disabled()
            page.locator('#songFit').click()
            page.locator('#songSpeed').select_option('.25');page.mouse.click(**point(.1,12));page.locator('#songPlay').click()
            page.wait_for_function("()=>document.getElementById('songPlay').getAttribute('aria-label')==='Pause song'")
            def clock():
                value=page.locator('#songClock').inner_text().split(' / ')[0];minutes,seconds=value.split(':');return int(minutes)*60+float(seconds)
            first=clock();page.wait_for_timeout(1000);elapsed=clock()-first;page.locator('#songPlay').click()
            assert .15<elapsed<.4,elapsed
            page.locator('#songSpeed').select_option('1')
            # Real waveform onset/release snapping. Ctrl-click remains selection;
            # releasing Ctrl mid-drag restores continuous movement immediately.
            page.wait_for_selector('#songTimeline[data-waveform=ready]')
            if args.width<650:
                page.locator('#songZoomIn').click();page.locator('#songScroll').focus();page.keyboard.press('Home')
            original=prep.song_projects.get(gid)['project']['words']
            def drag_word(start_time,delta,expected_edge,expected_time):
                start=point(start_time);bounds=page.locator('#songTimeline').bounding_box();span=view()[1]
                page.keyboard.down('Control');page.mouse.move(**start);page.mouse.down()
                page.mouse.move(start['x']+(bounds['width']-100)*delta/span,start['y'],steps=8)
                assert page.locator('#songTimeline').get_attribute('data-snap-edge')==expected_edge
                assert abs(float(page.locator('#songTimeline').get_attribute('data-snap-time'))-expected_time)<.011
                page.mouse.up();page.keyboard.up('Control')
            drag_word(.75,.24,'start',.75)
            moved=draft()['words'];assert abs(moved[0]['start']-.75)<.011 and abs(moved[0]['end']-1.25)<.011
            page.locator('#songUndo').click();assert draft()['words']==original
            drag_word(.5+.005,.24,'start',.75)
            assert abs(draft()['words'][0]['start']-.75)<.011 and draft()['words'][0]['end']==1
            page.locator('#songUndo').click();assert draft()['words']==original
            drag_word(1-.005,.73,'end',1.75)
            resized=draft()['words'];assert abs(resized[0]['end']-1.75)<.011
            assert resized[0]['end']<=resized[1]['start'] and resized[1]['end']<=resized[2]['start']
            page.locator('#songUndo').click();assert draft()['words']==original
            start=point(.75);bounds=page.locator('#songTimeline').bounding_box();span=view()[1]
            page.keyboard.down('Control');page.mouse.move(**start);page.mouse.down()
            page.mouse.move(start['x']+(bounds['width']-100)*.24/span,start['y'],steps=8)
            page.keyboard.up('Control')
            page.mouse.move(start['x']+(bounds['width']-100)*.22/span,start['y'])
            assert page.locator('#songTimeline').get_attribute('data-snap-time') is None
            def guide_at(seconds):
                start,span=view()
                return page.locator('#songTimeline').evaluate('''(canvas,args)=>{
                    const scale=canvas.width/canvas.clientWidth,x=(90+(args.seconds-args.start)/args.span*(canvas.clientWidth-100))*scale;
                    const y=Math.round(35*canvas.height/Number(canvas.dataset.logicalHeight));
                    const pixels=canvas.getContext('2d').getImageData(Math.floor(x)-2,y,5,1).data;
                    for(let i=0;i<pixels.length;i+=4)if(pixels[i]-pixels[i+2]>35&&pixels[i+1]-pixels[i+2]>20)return true;
                    return false;
                }''',{'seconds':seconds,'start':start,'span':span})
            assert guide_at(.72), 'Dragging a lyric should draw its start guide across the waveform'
            page.mouse.up();assert abs(draft()['words'][0]['start']-.72)<.005
            assert not guide_at(.72), 'The alignment guide should disappear after the drag'
            page.locator('#songUndo').click();page.locator('#songFit').click()
            before_trim=prep.song_projects.get(gid)['project']['words'];start=point(.75)
            page.keyboard.down('Alt');page.mouse.move(**start);page.mouse.down()
            page.mouse.move(start['x']+(page.locator('#songTimeline').bounding_box()['width']-100)*.45/8,start['y'],steps=8)
            page.mouse.up();page.keyboard.up('Alt')
            trimmed=draft()['words'];assert abs(trimmed[1]['start']-1.45)<.001 and trimmed[1]['end']==1.6 and trimmed[2:]==before_trim[2:]
            page.locator('#songUndo').click();assert draft()['words']==before_trim
            page.mouse.dblclick(**point(.75))
            page.locator('#songInlineWords').wait_for(state='visible');assert page.locator('#songInlineWords').input_value()=='built'
            assert abs(draft()['words'][0]['end']-1.3)<.001
            page.locator('#songInlineWords').press('Escape')
            page.mouse.dblclick(**point(6,278));page.locator('#songInlineWords').fill('brand');page.locator('#songInlineWords').press('Space');page.locator('#songInlineWords').press_sequentially('new')
            assert page.locator('#songPlay').get_attribute('aria-label')=='Play song'
            page.locator('#songInlineWords').press('Enter')
            assert len(draft()['words'])==10 and [w['text'] for w in draft()['words'][-2:]]==['brand','new']
            assert abs(draft()['words'][-1]['end']-draft()['words'][-2]['start']-.5)<.001
            buttons=page.locator('#songLyricText [data-source-word]')
            buttons.nth(0).click();buttons.nth(2).click(modifiers=['Control'])
            assert page.locator('#songInspectorTitle').inner_text().startswith('2 words')
            before_nudge=draft()['words']
            page.locator('#songTimeline').focus();page.keyboard.press('ArrowRight')
            assert abs(draft()['words'][0]['start']-.55)<.001 and abs(draft()['words'][2]['start']-2.05)<.001
            assert abs(draft()['words'][1]['start']-1.35)<.001
            after_nudge=draft()['words'];page.locator('#songUndo').click()
            assert draft()['words']==before_nudge
            page.locator('#songRedo').click();assert draft()['words']==after_nudge
            buttons.nth(0).click();buttons.nth(3).click(modifiers=['Shift'])
            assert page.locator('#songInspectorTitle').inner_text().startswith('4 words')
            page.locator('#songInspector [data-word-length]').fill('.2');page.locator('[data-object=sameWordLength]').click()
            page.locator('[data-object=packWords]').click()
            assert all(abs(w['end']-w['start']-.2)<.001 for w in draft()['words'][:4])
            assert all(abs(a['end']-b['start'])<.001 for a,b in zip(draft()['words'][:3],draft()['words'][1:4]))
            # Resize one selected word: the other selected words get its length.
            if args.width<650:
                for _ in range(2):page.locator('#songZoomIn').click()
                page.locator('#songScroll').focus();page.keyboard.press('Home')
            original=draft()['words'][0];start=point(original['end']-.015)
            page.mouse.move(**start);page.mouse.down();page.mouse.move(start['x']+(page.locator('#songTimeline').bounding_box()['width']-100)*.35/view()[1],start['y'],steps=8);page.mouse.up()
            lengths=[w['end']-w['start'] for w in draft()['words'][:4]]
            assert max(lengths)-min(lengths)<.001 and lengths[0]>.4,{'lengths':lengths,'view':view(),'point':start,'bounds':page.locator('#songTimeline').bounding_box(),'selection':page.locator('#songInspectorTitle').inner_text(),'words':draft()['words'][:4]}
            page.locator('#songFit').click()
            buttons.nth(0).click();assert page.locator('.song-emphasis').is_visible()
            page.locator('[data-word-parts]').fill('b|uil|t');page.locator('[data-object=splitParts]').click()
            for field,value in zip(page.locator('[data-part-weight]').all(),['1','8','1']):field.fill(value)
            page.locator('[data-object=weightParts]').click()
            assert abs(draft()['words'][0]['parts'][1]['end']-.9)<.0001
            # Native Ctrl+C/V and the visible commands preserve the full
            # selected objects and insert at the current timeline playhead.
            buttons.nth(0).click();buttons.nth(1).click(modifiers=['Shift'])
            before_copy=draft()['words'];copied=before_copy[:2]
            page.locator('#songTimeline').focus();page.keyboard.press('Control+c')
            assert '2 words copied' in page.locator('#songClipboardStatus').inner_text()
            page.mouse.click(**point(6.6,12));page.keyboard.press('Control+v')
            try:page.wait_for_function("()=>document.getElementById('songClipboardStatus').textContent.includes('2 words pasted')")
            except Exception:
                page.screenshot(path='/tmp/gbr-lyric-clipboard-failure.png',full_page=True)
                print(json.dumps({'status':page.locator('#songClipboardStatus').inner_text(),'clock':clock(),
                    'focus':page.evaluate('document.activeElement?.tagName'),'toast':page.locator('#toast').all_text_contents(),
                    'copied':copied,'words':draft()['words']}),flush=True)
                raise
            pasted=draft()['words'];made=[w for w in pasted if w['id'] not in {v['id'] for v in before_copy}]
            assert len(made)==2 and made[0]['start']>6.55 and made[0]['start']<6.65
            for original,copy in zip(copied,made):
                for key in ['text','parts','backing','language','censor_override']:
                    assert copy.get(key)==original.get(key),key
                assert abs((copy['end']-copy['start'])-(original['end']-original['start']))<.001
            page.locator('#songUndo').click();assert draft()['words']==before_copy
            buttons.nth(0).click();page.locator('#songCopyWords').click()
            page.mouse.click(**point(6.8,12));page.locator('#songPasteWords').click()
            assert len(draft()['words'])==len(before_copy)+1
            page.locator('#songUndo').click();assert draft()['words']==before_copy
            # Copy/paste in a text field keeps ordinary browser text editing.
            buttons.nth(0).click();field=page.locator('#songInspector [data-key=text]')
            field.focus();page.keyboard.press('Control+a');page.keyboard.press('Control+c')
            field.fill('');page.keyboard.press('Control+v');assert field.input_value()==copied[0]['text']
            # A narrow word remains available in the readable phrase ribbon.
            buttons.nth(4).click();assert page.locator('#songLyricText').get_by_role('button',name='tiny',exact=True).is_visible()
            assert page.locator('#songLyricText button').first.evaluate("e=>parseFloat(getComputedStyle(e).fontSize)")>=14
            # Pause near the beginning of 'today': select the previous word.
            page.locator('#songSpeed').select_option('.25')
            page.mouse.click(**point(4.65,12));page.locator('#songPlay').click()
            page.wait_for_function("()=>document.getElementById('songPlay').getAttribute('aria-label')==='Pause song'")
            page.locator('#songTimeline').focus();page.keyboard.press('Space')
            page.wait_for_function("()=>document.getElementById('songPlay').getAttribute('aria-label')==='Play song'")
            assert page.locator('#songInspector [data-key=text]').input_value()=='words'
            page.mouse.click(**point(5.5,12));page.locator('#songPlay').click()
            page.wait_for_function("()=>document.getElementById('songPlay').getAttribute('aria-label')==='Pause song'")
            page.locator('#songTimeline').focus();page.keyboard.press('Space')
            page.wait_for_function("()=>document.getElementById('songPlay').getAttribute('aria-label')==='Play song'")
            assert page.locator('#songInspector [data-key=text]').input_value()=='today'
            # Follow is restored after zooming; it can also be switched off.
            page.mouse.click(**point(6.9,12))
            for _ in range(3):page.locator('#songZoomIn').click()
            page.locator('#songFollow').click()
            page.locator('#songPlay').click();page.wait_for_function("()=>Number(document.getElementById('songScroll').value)>6",timeout=5000)
            page.locator('#songPlay').click()
            page.locator('#songFollow').click();page.locator('#songScroll').focus();page.keyboard.press('Home')
            page.locator('#songPlay').click();page.wait_for_timeout(200)
            assert float(page.locator('#songScroll').input_value())==0
            page.locator('#songPlay').click();page.locator('#songFit').click()
            # Clicking another word commits the inline edit and selects that word.
            last=draft()['words'][7];page.mouse.dblclick(**point((last['start']+last['end'])/2))
            page.locator('#songInlineWords').fill('Today')
            buttons.nth(4).click()
            page.locator('#songInlineWords').wait_for(state='hidden')
            assert draft()['words'][7]['text']=='Today'
            assert page.locator('#songInspector [data-key=text]').input_value()=='tiny'
            # Clicking Save commits before the request takes its snapshot.
            last=draft()['words'][7];page.mouse.dblclick(**point((last['start']+last['end'])/2))
            page.locator('#songInlineWords').fill('today')
            page.locator('#songSave').click();page.wait_for_function("()=>document.getElementById('songSaveState').textContent.startsWith('Saved')")
            saved=prep.song_projects.get(gid)['project'];assert len(saved['words'])==10 and saved['words'][0]['parts'][1]['text']=='uil'
            page.reload();open_tab();assert len(prep.song_projects.get(gid)['project']['words'])==10
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+2')
            if args.screenshots:
                page.locator('#songLyricText [data-source-word]').first.click()
                args.screenshots.mkdir(parents=True,exist_ok=True);page.screenshot(path=str(args.screenshots/f'lyric-editing-{args.width}.png'),full_page=True)
            assert not errors,errors
            print(json.dumps({'passed':True,'width':args.width,'checks':['drag to pan','Shift range selection','cursor wheel zoom','0.25 playback','double click extends','direct lyric entry','click-away commit and selection','Ctrl and Shift groups','collision push and undo','pack end to end','group edge resize','emphasis parts','readable short words','Space reaction selection','playhead follow','saved versions']}))
            browser.close()
    finally:
        if server:server.should_exit=True;thread.join(timeout=10)
        fixture.doCleanups()


if __name__=='__main__':main()
