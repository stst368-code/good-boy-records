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
import timeline_ui as ui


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
                page.locator('.workbench-primary [data-mode=timeline]').click();page.locator('#workbenchTab-lyrics').click();page.wait_for_selector('#workspaceLoading',state='hidden')
            open_tab()
            def draft():
                return page.evaluate("id=>JSON.parse(localStorage.getItem('gbr-song-draft:'+id)).project",gid)
            def point(seconds,y=244):
                return ui.point(page,seconds,'ruler' if y==12 else 'primary')
            def view():return ui.view(page)
            # Full-width canvas, no separate lyric rail, and two identical controls.
            timeline=page.locator('#songTimeline').bounding_box()
            assert page.locator('.song-lyric-rail,#songScroll,#songRangeStart,#songRangeEnd,#songBack,#songLoop').count()==0
            assert timeline['width']>args.width-65
            if args.width>=1080:
                assert page.evaluate('document.documentElement.scrollHeight<=innerHeight+2')
                assert page.locator('.song-render').bounding_box()['y']+page.locator('.song-render').bounding_box()['height']<=1050
            assert page.locator('#songInspector details').count()==0
            assert page.locator('#songSpeed').input_value()=='80' and page.locator('#songSpeedBottom').input_value()=='80'
            page.locator('#songSpeedBottom').press('ArrowRight')
            assert page.locator('#songSpeed').get_attribute('aria-valuetext')=='101%'
            page.locator('#songSpeed').press('Home');assert page.locator('#songSpeedBottom').get_attribute('aria-valuetext')=='20%'
            page.locator('#songSpeed').press('End');assert page.locator('#songSpeedBottom').get_attribute('aria-valuetext')=='150%'
            ui.set_speed(page,100)
            speed=page.locator('#songSpeed');speed.scroll_into_view_if_needed();box=speed.bounding_box();page.mouse.move(box['x']+box['width']/2,box['y']+box['height']/2);page.mouse.wheel(0,-120)
            assert page.locator('#songSpeedBottom').get_attribute('aria-valuetext')=='101%'
            ui.set_speed(page,100)
            page.locator('#songZoomIn').click()
            before=view();page.locator('#songTimeline').scroll_into_view_if_needed();rect=page.locator('#songTimeline').bounding_box();fraction=.7
            page.mouse.move(rect['x']+90+(rect['width']-100)*fraction,rect['y']+50)
            page.mouse.wheel(0,-300);page.wait_for_timeout(100);after=view()
            assert after[1]<before[1] and abs(before[0]+fraction*before[1]-after[0]-fraction*after[1])<.02
            p=ui.point(page,after[0]+after[1]*.55,'sounds')
            page.mouse.move(**p);page.mouse.down();page.mouse.move(p['x']+50,p['y'],steps=8);page.mouse.up()
            assert abs(view()[0]-(after[0]-50/(rect['width']-100)*after[1]))<.02
            assert page.locator('#songFollow').get_attribute('aria-pressed')=='false'
            assert page.locator('#songUndo').is_disabled()
            a=ui.point(page,view()[0]+view()[1]*.2,'ruler');b=ui.point(page,view()[0]+view()[1]*.75,'ruler')
            page.keyboard.down('Shift');page.mouse.move(**a);page.mouse.down();page.mouse.move(**b,steps=8);page.mouse.up();page.keyboard.up('Shift')
            assert ui.geometry(page)['rangeEnd']-ui.geometry(page)['rangeStart']>.4
            assert page.locator('#songUndo').is_disabled()
            page.locator('#songFit').click()
            ui.set_speed(page,25);page.mouse.click(**point(.1,12));page.locator('#songPlay').click()
            page.wait_for_function("()=>document.getElementById('songPlay').getAttribute('aria-label')==='Pause song'")
            def clock():
                value=page.locator('#songClock').inner_text().split(' / ')[0];minutes,seconds=value.split(':');return int(minutes)*60+float(seconds)
            first=clock();page.wait_for_timeout(1000);elapsed=clock()-first;page.locator('#songPlay').click()
            assert .15<elapsed<.4,elapsed
            ui.set_speed(page,100)
            # Real waveform onset/release snapping. Ctrl-click remains selection;
            # releasing Ctrl mid-drag restores continuous movement immediately.
            page.wait_for_selector('#songTimeline[data-waveform=ready]')
            page.locator('#songWaveformDetail').select_option('fine')
            assert page.locator('#songWaveformResolution').inner_text()=='2.5 ms'
            page.locator('#songWaveformDetail').select_option('auto')
            if args.width<650:
                page.locator('#songZoomIn').click();ui.start_view(page)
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
                    const y=Math.round(34*canvas.height/Number(canvas.dataset.logicalHeight));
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
            page.mouse.click(**point(.25,12));page.mouse.dblclick(**point(.75))
            field=page.locator('#songInspector [data-word-parts]')
            assert field.input_value()=='built' and draft()['words']==before_trim
            assert page.locator('#songInlineWords,#songEditText,.song-selection-preview').count()==0
            page.mouse.click(**point(6,12));page.locator('.workbench-primary [data-mode=timeline]').click();page.locator('#workbenchTab-lyrics').click();page.locator('#songAddWords').click()
            field.fill('brand');field.press('Space');field.press_sequentially('new')
            assert field.input_value()=='brand new'
            assert page.locator('#songPlay').get_attribute('aria-label')=='Play song'
            field.press('Enter')
            inserted=draft()['words']
            assert len(inserted)==10 and [w['text'] for w in inserted[-2:]]==['brand','new'],[(w['text'],w['start']) for w in inserted]
            assert abs(draft()['words'][-1]['end']-draft()['words'][-2]['start']-.5)<.001
            ui.pick_word(page,0);ui.pick_word(page,2,['Control'])
            assert page.locator('#songInspectorTitle').inner_text().startswith('2 words')
            before_nudge=draft()['words']
            page.locator('#songTimeline').focus();page.keyboard.press('ArrowRight')
            assert abs(draft()['words'][0]['start']-.55)<.001 and abs(draft()['words'][2]['start']-2.05)<.001
            assert draft()['words'][1]['start']==before_nudge[1]['start']
            after_nudge=draft()['words'];page.locator('#songUndo').click()
            assert draft()['words']==before_nudge
            page.locator('#songRedo').click();assert draft()['words']==after_nudge
            ui.pick_word(page,0);ui.pick_word(page,3,['Shift'])
            assert page.locator('#songInspectorTitle').inner_text().startswith('4 words')
            assert page.locator('#songInspector [data-key=start],#songInspector [data-key=end],#songInspector [data-word-length]').count()==0
            before_resize=draft()['words']
            # Resize one selected word: the other selected words get its length.
            if args.width<650:
                page.locator('#songFit').click();page.locator('#songZoomIn').click()
                ui.start_view(page)
            original=draft()['words'][0];start=point(original['end']-.015)
            page.mouse.move(**start);page.mouse.down();page.mouse.move(start['x']+(page.locator('#songTimeline').bounding_box()['width']-100)*.35/view()[1],start['y'],steps=8);page.mouse.up()
            lengths=[w['end']-w['start'] for w in draft()['words'][:4]]
            assert max(lengths)-min(lengths)<.001 and lengths[0]>.7,{'lengths':lengths,'view':view(),'point':start,'bounds':page.locator('#songTimeline').bounding_box(),'selection':page.locator('#songInspectorTitle').inner_text(),'words':draft()['words'][:4]}
            after_resize=draft()['words']
            page.locator('#songUndoBottom').click();assert draft()['words']==before_resize
            page.locator('#songRedo').click();assert draft()['words']==after_resize
            page.locator('#songUndo').click();assert draft()['words']==before_resize
            page.locator('#songFit').click()
            ui.pick_word(page,0);assert page.locator('.song-emphasis').is_visible()
            page.locator('[data-word-parts]').fill('b|uil|t')
            assert [p['text'] for p in draft()['words'][0]['parts']]==['b','uil','t']
            page.locator('[data-part-weight="1"]').fill('80');page.locator('[data-part-weight="1"]').press('Tab')
            assert [round(100*(p['end']-p['start'])) for p in draft()['words'][0]['parts']]==[10,80,10]
            page.locator('[data-part-emphasis="1"]').fill('180');page.locator('[data-part-emphasis="1"]').press('Tab')
            parts=draft()['words'][0]['parts']
            assert [round(100*(p['end']-p['start'])) for p in parts]==[10,80,10]
            assert [p.get('emphasis',100) for p in parts]==[100,180,100]
            # The same field can correct spelling without changing timing or properties.
            before_spelling=draft()['words'][0]
            field.fill('b|uil|T');field.press('Enter')
            edited=draft()['words'][0]
            assert edited['text']=='builT' and edited['parts'][-1]['text']=='T'
            assert {k:v for k,v in edited.items() if k not in ('text','parts')}=={k:v for k,v in before_spelling.items() if k not in ('text','parts')}
            assert [{k:v for k,v in part.items() if k!='text'} for part in edited['parts']]==[{k:v for k,v in part.items() if k!='text'} for part in parts]
            page.locator('#songUndoBottom').click();assert draft()['words'][0]==before_spelling
            # Native Ctrl+C/V and the visible commands preserve the full
            # selected objects and insert at the current timeline playhead.
            ui.pick_word(page,0);ui.pick_word(page,1,['Shift'])
            before_copy=draft()['words'];copied=before_copy[:2]
            page.locator('#songTimeline').focus();page.keyboard.press('Control+c')
            assert '2 words copied' in page.locator('#songClipboardStatus').inner_text()
            page.locator('#songFit').click();page.mouse.click(**point(6.6,12));page.keyboard.press('Control+v')
            try:page.wait_for_function("()=>document.getElementById('songClipboardStatus').textContent.includes('2 words pasted')")
            except Exception:
                page.screenshot(path='/tmp/gbr-lyric-clipboard-failure.png',full_page=True)
                print(json.dumps({'status':page.locator('#songClipboardStatus').inner_text(),'clock':clock(),
                    'focus':page.evaluate('document.activeElement?.tagName'),'toast':page.locator('#toast').all_text_contents(),
                    'copied':copied,'words':draft()['words']}),flush=True)
                raise
            pasted=draft()['words'];made=[w for w in pasted if w['id'] not in {v['id'] for v in before_copy}]
            assert len(made)==2 and made[0]['start']>6.55 and made[0]['start']<6.65,(made,view())
            for original,copy in zip(copied,made):
                for key in ['text','parts','backing','language','censor_override']:
                    assert copy.get(key)==original.get(key),key
                assert abs((copy['end']-copy['start'])-(original['end']-original['start']))<.001
            page.locator('#songUndo').click();assert draft()['words']==before_copy
            ui.pick_word(page,0);page.locator('.workbench-primary [data-mode=timeline]').click();page.locator('#workbenchTab-lyrics').click();page.locator('#songCopyWords').click()
            page.locator('#songFit').click();page.mouse.click(**point(6.8,12));page.locator('#songPasteWords').click();page.locator('.workbench-primary [data-mode=timeline]').click();page.locator('#workbenchTab-lyrics').click()
            assert len(draft()['words'])==len(before_copy)+1
            page.locator('#songUndo').click();assert draft()['words']==before_copy
            # Copy/paste in a text field keeps ordinary browser text editing.
            ui.pick_word(page,0)
            original_text=field.input_value()
            field.focus();page.keyboard.press('Control+a');page.keyboard.press('Control+c')
            field.fill('');page.keyboard.press('Control+v');assert field.input_value()==original_text
            field.fill('unfinished')
            field.press('Escape')
            assert field.input_value()==original_text
            # A narrow word remains selectable by timeline zoom.
            ui.pick_word(page,4);assert field.input_value()=='tiny'
            assert field.evaluate("e=>parseFloat(getComputedStyle(e).fontSize)")>=16
            page.locator('#songFit').click()
            # Pause near the beginning of 'today': select the previous word.
            ui.set_speed(page,25)
            page.mouse.click(**point(4.65,12));page.locator('#songPlay').click()
            page.wait_for_function("()=>document.getElementById('songPlay').getAttribute('aria-label')==='Pause song'")
            page.locator('#songTimeline').focus();page.keyboard.press('Space')
            page.wait_for_function("()=>document.getElementById('songPlay').getAttribute('aria-label')==='Play song'")
            assert field.input_value()=='words'
            page.mouse.click(**point(5.5,12));page.locator('#songPlay').click()
            page.wait_for_function("()=>document.getElementById('songPlay').getAttribute('aria-label')==='Pause song'")
            page.locator('#songTimeline').focus();page.keyboard.press('Space')
            page.wait_for_function("()=>document.getElementById('songPlay').getAttribute('aria-label')==='Play song'")
            assert field.input_value()=='today'
            # Follow is restored after zooming; it can also be switched off.
            page.mouse.click(**point(6.9,12))
            for _ in range(3):page.locator('#songZoomIn').click()
            page.locator('#songFollow').click()
            page.locator('#songPlay').click();page.wait_for_function("()=>Number(document.getElementById('songTimeline').dataset.viewStart)>6",timeout=5000)
            page.locator('#songPlay').click()
            page.locator('#songFollow').click();ui.start_view(page)
            page.locator('#songPlay').click();page.wait_for_timeout(200)
            assert view()[0]==0
            page.locator('#songPlay').click();page.locator('#songFit').click()
            # Clicking another word applies the pending text and selects that word.
            ui.pick_word(page,7);field.fill('Today')
            ui.pick_word(page,4)
            assert draft()['words'][7]['text']=='Today'
            assert field.input_value()=='tiny'
            # Clicking Save commits before the request takes its snapshot.
            page.locator('#songFit').click();ui.pick_word(page,'Today');field.fill('today')
            page.locator('#songSave').click();page.wait_for_function("()=>document.getElementById('songSaveState').textContent.startsWith('Saved')")
            saved=prep.song_projects.get(gid)['project'];assert len(saved['words'])==10 and saved['words'][0]['parts'][1]['text']=='uil'
            assert saved['words'][7]['text']=='today'
            page.locator('#songFit').click()
            page.mouse.click(**point(5.8,12));page.locator('#songAddLight').click()
            cue=ui.project(page)['lighting']['cues'][0];assert abs(cue['at']-5.8)<.03 and cue['duration']==2
            page.mouse.click(**point(6.5,12));page.wait_for_function("()=>Number(document.getElementById('songLightPreview').dataset.manualDrive)>.9")
            assert page.locator('#songManualLightMeter').evaluate('e=>e.value')>.9
            page.locator('#songFit').click();g=ui.geometry(page)
            grip=ui.point(page,cue['at']+cue['duration']-.015,'lights')
            page.mouse.move(**grip);page.mouse.down();page.mouse.move(grip['x']-(g['rect']['width']-100)*.6/g['viewSpan'],grip['y'],steps=8);page.mouse.up()
            shortened=ui.project(page)['lighting']['cues'][0];assert abs(shortened['duration']-1.4)<.03
            page.locator('#songUndoBottom').click();assert ui.project(page)['lighting']['cues'][0]==cue
            page.locator('#songRedoBottom').click();assert ui.project(page)['lighting']['cues'][0]==shortened
            page.locator('#songSave').click();page.wait_for_function("()=>document.getElementById('songSaveState').textContent.startsWith('Saved')")
            ui.select_range(page,2.5,3.8);page.locator('#songJoinFade').select_option('.05')
            page.locator('#songCutRange').click()
            cut=ui.project(page);assert len(cut['segments'])==2 and cut['segments'][1]['crossfade_in']==.05
            assert abs(ui.geometry(page)['totalDuration']-6.65)<.04
            page.locator('#songUndoBottom').click();assert len(ui.project(page)['segments'])==1
            page.locator('#songSave').click();page.wait_for_function("()=>document.getElementById('songSaveState').textContent.startsWith('Saved')")
            page.reload();open_tab();assert len(prep.song_projects.get(gid)['project']['words'])==10
            for lane,backing in [('primary',False),('secondary',True)]:
                page.locator('#songFit').click()
                page.mouse.click(**ui.point(page,7.4,lane))
                missing=page.get_by_role('textbox',name='New lyrics')
                missing.fill('inserted');missing.press('Enter')
                word=next(w for w in draft()['words'] if w['text']=='inserted')
                assert abs(word['start']-7.4)<.02 and word['backing']==backing
                page.locator('#songUndoBottom').click()
                assert not any(w['text']=='inserted' for w in draft()['words'])
                page.locator('#songRedoBottom').click()
                assert any(w['text']=='inserted' for w in draft()['words'])
                page.locator('#songUndoBottom').click()
            page.locator('#songFit').click()
            page.mouse.click(**point(4.2,12));page.locator('#songSetPoi').click()
            assert abs(draft()['poi']-4.2)<.03 and page.locator('#songPreviewPoi').is_enabled()
            contrast=page.locator('#songLyricContrast')
            contrast.evaluate("el=>{el.value=.25;el.dispatchEvent(new Event('input'));el.dispatchEvent(new Event('change'));}")
            assert draft()['lyric_contrast']==.25
            page.locator('#songFit').click()
            page.mouse.click(**ui.point(page,6.3,'lights'))
            page.locator('[data-fade=enabled]').check()
            page.locator('[data-fade=guide]').check()
            page.wait_for_function("gid=>JSON.parse(localStorage.getItem('gbr-song-draft:'+gid)).project.lighting.cues[0].fade.envelope?.length===64",arg=gid)
            fade=draft()['lighting']['cues'][0]['fade']
            assert fade['curve']=='waveform' and fade['envelope']==sorted(fade['envelope'],reverse=True)
            page.locator('#prepDownload').click()
            page.get_by_role('heading',name='Download track assets').wait_for()
            page.get_by_text('Select all available files').wait_for()
            assert page.get_by_role('link',name='Built-this-house-original.flac',exact=False).count() or page.get_by_role('link',name='original.flac',exact=False).count()
            page.get_by_role('button',name='Close',exact=True).last.click()
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+2')
            if args.screenshots:
                ui.pick_word(page,0)
                args.screenshots.mkdir(parents=True,exist_ok=True);page.screenshot(path=str(args.screenshots/f'lyric-editing-{args.width}.png'),full_page=True)
            assert not errors,errors
            print(json.dumps({'passed':True,'width':args.width,'checks':['drag to pan','Shift range selection','cursor wheel zoom','0.25 playback','timeline selection without inline editor','word editor spelling and splits','click-away commit and selection','Ctrl and Shift groups','collision push and undo','whole group undo and redo','group edge resize','emphasis parts','readable short words','Space reaction selection','playhead follow','saved versions']}))
            browser.close()
    finally:
        if server:server.should_exit=True;thread.join(timeout=10)
        fixture.doCleanups()


if __name__=='__main__':main()
