"""Real Studio gestures: open controls, shared website preview and word dividers."""
import argparse,json,socket,sys,threading,time
from pathlib import Path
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
    parser=argparse.ArgumentParser();parser.add_argument('--browser',required=True);parser.add_argument('--width',type=int,default=1440);parser.add_argument('--screenshots',type=Path);args=parser.parse_args()
    fixture=test_app_generation.GenerationAppTests('runTest');fixture.setUp();server=None;errors=[]
    try:
        review=fixture.app.state.service;prep=fixture.app.state.preparation;prep.root=fixture.root;prep.tracks=fixture.root/'_tracks';review.archiver.preparation_root=prep.tracks
        source=fixture.root/'song.flac';rate=16000;t=np.arange(rate*8)/rate
        sf.write(source,.1*np.sin(2*np.pi*330*t)*np.where((t>=1.4)&(t<2.4),2,1),rate,subtype='PCM_24')
        source.with_suffix('.yaml').write_text('song_id: 13\nvariant_id: 1\ntitle: Built this house\ncluster: Rock\nstyle: Punk\nlanguage: en\nlyrics: |\n  built this house!\n  (back again)\n  hello,\n  world.\n')
        aid=review.indexer.index(source);gid=review.db.one('SELECT id FROM generations WHERE audio_id=?',(aid,))['id']
        review.set_flags(gid,review.default_reviewer_id,distribution=True);complete(review,gid);archive_all(review)
        value=prep.song_projects.get(gid);project=value['project']
        for word,(start,end) in zip(project['words'],[(1,2),(2.1,2.3),(2.4,2.8),(1.4,2.4),(2.5,3.2),(3.5,4),(5,5.5)]):word.update(start=start,end=end,confirmed=True,estimated=False)
        project['words'][0]['parts']=[{'text':'b','start':0,'end':.1},{'text':'uil','start':.1,'end':.9},{'text':'t','start':.9,'end':1}]
        project['approved']=True
        prep.song_projects.save(gid,{'parent_revision_id':None,'source_sha256':value['source_sha256'],'project':project})
        sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        server=uvicorn.Server(uvicorn.Config(fixture.app,host='127.0.0.1',port=port,log_level='error',loop='_review.server_loop:create_loop'))
        thread=threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=True);thread.start();deadline=time.monotonic()+15
        while not server.started and time.monotonic()<deadline:time.sleep(.05)
        assert server.started
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=args.browser,headless=True,args=['--no-sandbox','--autoplay-policy=no-user-gesture-required'])
            page=browser.new_page(viewport={'width':args.width,'height':1080});page.on('pageerror',lambda error:errors.append(str(error)))
            page.goto(f'http://127.0.0.1:{port}');page.locator('#knownReviewers button',has_text='Simon').click();page.locator('#preparationTab').click()
            page.wait_for_function("()=>document.getElementById('songSaveState')?.textContent.startsWith('Saved')&&!document.getElementById('prepWorkspace').inert")
            page.wait_for_selector('#songTimeline[data-waveform=ready]');page.locator('.workbench-primary [data-mode=timeline]').click();page.locator('#workbenchTab-lyrics').click()
            ui.pick_word(page,0)
            def point(at,y=278):
                g=ui.geometry(page)
                divider=g['leadTop']+16+g['wordHeight']-min(16,g['wordHeight']*.46)+3
                return ui.point(page,at,'ruler' if y==12 else 'primary',offset=12 if y==12 else divider)
            def draft():return ui.project(page)
            assert page.locator('#songInspector details').count()==0
            assert page.locator('#songInspector fieldset').count()==3
            for selector in ['[data-word-parts]','[data-key=language]','[data-key=censor_override]']:
                assert page.locator('#songInspector '+selector).is_visible()
                assert page.locator('#songInspector '+selector).evaluate('e=>parseFloat(getComputedStyle(e).fontSize)')>=12
            assert page.locator('#songInspector [data-key=start],#songInspector [data-key=end]').count()==0
            assert page.locator('.song-lyric-rail').count()==0
            if args.width>=1080:
                assert page.locator('#songTimeline').bounding_box()['width']>args.width-65
                assert page.evaluate('document.documentElement.scrollHeight<=innerHeight+2')
            # Preview toggles are read-only and leave the current time and approval intact.
            page.mouse.click(**point(1.5,12));before=prep.song_projects.get(gid)
            assert page.locator('#songLyricPreview [data-vocal-lane=primary] .word.current').inner_text()=='built'
            assert page.locator('.song-preview-row > section').count()==2
            assert page.locator('#songLyricPreview .primary').evaluate('e=>parseFloat(getComputedStyle(e).fontSize)')>=(27 if args.width>=1080 else 21)
            assert page.locator('#songLightPreview').evaluate('''canvas=>{
                const pixels=canvas.getContext('2d').getImageData(0,0,canvas.width,canvas.height).data;
                let stars=0;
                for(let i=0;i<pixels.length;i+=4)if(pixels[i+1]>=105&&pixels[i+2]>=110)stars++;
                return stars>=40;
            }''')
            assert page.locator('#songLyricPreview [data-vocal-lane=secondary]').evaluate('e=>Number(e.style.opacity)')==1
            page.locator('#songPreviewBacking').uncheck()
            assert page.locator('#songLyricPreview [data-vocal-lane=secondary]').is_hidden()
            page.locator('#songPreviewLead').uncheck()
            assert page.locator('#songLyricPreview [data-vocal-lane=primary]').is_hidden()
            page.locator('#songPreviewLead').check();page.locator('#songPreviewBacking').check()
            assert prep.song_projects.get(gid)==before and page.locator('#songSaveState').inner_text().startswith('Saved')
            # The shared renderer produces the same markup and part progression in both surfaces.
            parity=page.evaluate("""()=>{
                const root=document.createElement('div'),preview=document.getElementById('songLyricPreview');
                root.className='lyrics';root.dataset.lyricFont=preview.dataset.lyricFont;root.dataset.playerLayout=preview.dataset.playerLayout;root.style.cssText=preview.style.cssText;document.body.append(root);
                const data=GBRLyrics.lanes([{words:[{text:'built',start:1,end:2,parts:[{text:'b',start:0,end:.1},{text:'uil',start:.1,end:.9},{text:'t',start:.9,end:1}]},{text:'this',start:2.1,end:2.3},{text:'house!',start:2.4,end:2.8}]},{words:[{text:'(back',start:1.4,end:2.4,backing:true},{text:'again)',start:2.5,end:3.2,backing:true}]},{words:[{text:'hello,',start:3.5,end:4}]},{words:[{text:'world.',start:5,end:5.5}]}]);
                GBRLyrics.createRenderer(root).render(data,Number(document.getElementById('songClock').dataset.time),8);
                const markup=element=>{const copy=element.cloneNode(true);copy.querySelectorAll('.karaoke-current').forEach(line=>line.removeAttribute('style'));return copy.innerHTML;};
                const same=markup(root)===markup(preview)&&getComputedStyle(preview.querySelector('.primary')).backgroundColor==='rgba(0, 0, 0, 0)';root.remove();return same;
            }""")
            assert parity
            if args.width<650:
                page.locator('#songZoomIn').click();ui.start_view(page)
            original=before['project']['words'][0]
            def drag_part(delta,ctrl=False):
                before_time=page.locator('#songClock').get_attribute('data-time')
                start=point(1.1);bounds=page.locator('#songTimeline').bounding_box();span=ui.view(page)[1]
                if ctrl:page.keyboard.down('Control')
                page.mouse.move(**start);page.mouse.down();page.mouse.move(start['x']+(bounds['width']-100)*delta/span,start['y'],steps=10)
                if ctrl:assert page.locator('#songTimeline').get_attribute('data-snap-edge')=='part'
                page.mouse.up()
                if ctrl:page.keyboard.up('Control')
                assert page.locator('#songClock').get_attribute('data-time')==before_time
            drag_part(.2)
            changed=draft()['words'][0]
            assert abs(changed['parts'][0]['end']-.3)<.002 and changed['parts'][1]['start']==changed['parts'][0]['end']
            assert all(changed[key]==original[key] for key in ['text','start','end','confirmed'])
            assert not draft()['approved']
            page.locator('#songUndo').click();assert draft()['words'][0]==original
            drag_part(.29,True);assert abs(draft()['words'][0]['parts'][0]['end']-.4)<.011
            page.locator('#songUndo').click();assert draft()['words'][0]==original
            drag_part(1.5);parts=draft()['words'][0]['parts']
            assert parts[0]['end']<parts[1]['end'] and all(p['end']>p['start'] for p in parts)
            page.locator('#songUndo').click();drag_part(.2)
            page.locator('#songSave').click();page.wait_for_function("()=>document.getElementById('songSaveState').textContent.startsWith('Saved')")
            assert abs(prep.song_projects.get(gid)['project']['words'][0]['parts'][0]['end']-.3)<.002
            page.reload();page.locator('#preparationTab').click();page.wait_for_function("()=>document.getElementById('songSaveState')?.textContent.startsWith('Saved')&&!document.getElementById('prepWorkspace').inert")
            ui.pick_word(page,0);assert abs(float(page.locator('[data-part-weight="0"]').input_value())-30)<.2
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+2')
            if args.screenshots:
                args.screenshots.mkdir(parents=True,exist_ok=True);page.locator('#songTimeline').scroll_into_view_if_needed();page.screenshot(path=str(args.screenshots/f'lyric-workspace-{args.width}.png'),full_page=True)
            published={**prep.projects()['projects'][0],'title':'Synced after D1','status':'published','published_visibility':'hidden'}
            def cloud_published(route):
                if 'published=true' in route.request.url:route.fulfill(json={'enabled':True,'cloud':True,'projects':[published]})
                else:route.continue_()
            def cloud_bootstrap(route):
                response=route.fetch();data=response.json();data['cloud']={'configured':True}
                route.fulfill(response=response,json=data)
            page.route('**/api/preparation/projects?*',cloud_published)
            page.route('**/api/bootstrap?*',cloud_bootstrap)
            page.evaluate('history.replaceState(null,"","#listen/library")');page.reload()
            page.locator('#libraryRecordings').get_by_role('button',name='▸ Synced after D1').click()
            page.locator('#libraryRecordings').get_by_role('button',name='Manage').click()
            page.locator('#libraryEditorContainer:not([hidden]) #prepWorkspace:not([inert])').wait_for()
            assert page.locator('#prepComplete').text_content()=='Update published recording'
            assert page.locator('#prepReleaseVisibility').input_value()=='hidden'
            assert not errors,errors
            print(json.dumps({'passed':True,'width':args.width,'checks':['full-width timeline','compact readable controls','shared website renderer parity','read-only vocal previews','draggable highlight divider','waveform snapping','divider constraints','undo and saved reload','D1 publication opens in its original room']}))
            browser.close()
    finally:
        if server:server.should_exit=True;thread.join(timeout=10)
        fixture.doCleanups()


if __name__=='__main__':main()
