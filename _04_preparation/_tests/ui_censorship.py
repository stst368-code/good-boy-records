"""Manage a real dictionary and inspect it from the lyric timeline, on desktop and phone."""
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
    p=argparse.ArgumentParser();p.add_argument('--browser',required=True);p.add_argument('--width',type=int,default=1440);p.add_argument('--screenshots',type=Path);args=p.parse_args()
    fixture=test_app_generation.GenerationAppTests('runTest');fixture.setUp();server=None;errors=[]
    try:
        review=fixture.app.state.service;prep=fixture.app.state.preparation;prep.root=fixture.root;prep.tracks=fixture.root/'_tracks';review.archiver.preparation_root=prep.tracks
        source=fixture.root/'song.flac';rate=16000;t=np.arange(rate*8)/rate;sf.write(source,.1*np.sin(2*np.pi*330*t),rate,subtype='PCM_24')
        source.with_suffix('.yaml').write_text('song_id: 13\nvariant_id: 1\ntitle: Censor fixture\nlanguage: en\nlyrics: bladdered kick the bucket gremlinxyz MEETING\n')
        aid=review.indexer.index(source);gid=review.db.one('SELECT id FROM generations WHERE audio_id=?',(aid,))['id']
        review.set_flags(gid,review.default_reviewer_id,distribution=True);complete(review,gid);archive_all(review)
        loaded=prep.song_projects.get(gid)
        for i,w in enumerate(loaded['project']['words']):w.update(start=.3+i*.6,end=.8+i*.6,estimated=False)
        prep.song_projects.save(gid,{'parent_revision_id':None,'source_sha256':loaded['source_sha256'],'project':loaded['project']})
        sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1];server=uvicorn.Server(uvicorn.Config(fixture.app,host='127.0.0.1',port=port,log_level='error',loop='_review.server_loop:create_loop'))
        threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=True).start();deadline=time.monotonic()+15
        while not server.started and time.monotonic()<deadline:time.sleep(.05)
        assert server.started
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=args.browser,headless=True,args=['--no-sandbox','--autoplay-policy=no-user-gesture-required']);page=browser.new_page(viewport={'width':args.width,'height':1000});page.on('pageerror',lambda e:errors.append(str(e)))
            page.goto(f'http://127.0.0.1:{port}');page.locator('#knownReviewers button',has_text='Simon').click();page.locator('#settingsButton').click();page.locator('#openCensorship').click()
            manager=page.locator('#censorshipDialog');page.wait_for_function("()=>document.querySelector('.censor-statistics strong')?.textContent==='3,870'")
            assert manager.is_visible();assert manager.evaluate('(e)=>e.scrollWidth<=e.clientWidth+2')
            page.locator('[data-tab=playground]').click();page.wait_for_selector('.censor-match')
            cards=page.locator('.censor-previews article');assert 'bladdered' in cards.nth(1).inner_text();assert '#########' in cards.nth(2).inner_text()
            cards.nth(2).locator('.censor-match').click();assert page.locator('[name=term]').input_value()=='bladdered'
            page.locator('[name=enabled]').uncheck();page.locator('[data-entry-form] button[type=submit]').click();page.wait_for_function("()=>document.querySelector('.censor-status')?.textContent.startsWith('Saved')")
            assert cards.nth(2).locator('.censor-match').count()==0
            page.locator('[data-action=restore-entry]').click();page.wait_for_selector('.censor-match');page.locator('[data-action=close-editor]').click()
            page.locator('[data-tab=dictionary]').click();page.locator('[data-filter=search]').fill('bladdered');page.wait_for_function("()=>document.querySelectorAll('.censor-table tbody tr[data-id]').length===1")
            assert page.locator('tbody [data-inline=enabled]').is_checked()
            entries=[{'term':'fixture '+x,'categories':['custom'],'modes':['corporate']} for x in ['alpha','beta','gamma']]
            page.locator('[data-import]').set_input_files({'name':'dictionary.json','mimeType':'application/json','buffer':json.dumps(entries).encode()});page.wait_for_selector('[data-action=apply-import]');page.locator('[data-action=apply-import]').click();page.wait_for_selector('.censor-import-preview',state='hidden')
            page.locator('[data-filter=search]').fill('fixture ');page.wait_for_function("()=>document.querySelectorAll('.censor-table tbody tr[data-id]').length===3")
            rows=page.locator('tbody tr[data-id]');rows.nth(0).locator('td').nth(2).click();rows.nth(2).locator('td').nth(2).click(modifiers=['Shift']);assert page.locator('[data-selection]').inner_text()=='3 selected',page.locator('[data-selection]').inner_text()
            page.locator('[data-action=disable]').click();page.wait_for_function("()=>[...document.querySelectorAll('tbody [data-inline=enabled]')].every(e=>!e.checked)")
            page.locator('[data-action=clear]').click();rows.nth(0).locator('td').nth(2).click();rows.nth(2).locator('td').nth(2).click(modifiers=['Control']);assert page.locator('[data-selection]').inner_text()=='2 selected'
            page.locator('[data-bulk=modes]').select_option('profanity');page.locator('[data-bulk=categories]').select_option('workplace');page.locator('[data-bulk=severity]').select_option('2');page.locator('[data-action=classify]').click();page.wait_for_function("()=>document.querySelectorAll('tbody .censor-mode.profanity').length===2")
            page.locator('[data-action=enable]').click();page.wait_for_function("()=>[...document.querySelectorAll('tbody [data-inline=enabled]')].filter(e=>e.checked).length===2")
            with page.expect_download() as download:page.locator('[data-action=export-json]').click()
            path=download.value.path();exported=json.loads(Path(path).read_text());assert sum(e['custom'] for e in exported['entries'])==3
            page.locator('[data-action=delete]').click();page.wait_for_function("()=>document.querySelectorAll('tbody tr[data-id]').length===1");assert 'fixture beta' in rows.inner_text()
            if args.screenshots:args.screenshots.mkdir(parents=True,exist_ok=True);page.screenshot(path=str(args.screenshots/f'dictionary-{args.width}.png'))
            manager.locator('[data-close]').click();
            if page.locator('#workspaceMenu').is_visible():page.locator('#workspaceMenu').click()
            page.locator('#preparationTab').click();page.wait_for_function("()=>document.getElementById('songSaveState')?.textContent.startsWith('Saved')&&!document.getElementById('prepWorkspace').inert")
            page.locator('.workbench-primary [data-mode=timeline]').click();page.locator('#workbenchTab-lyrics').click();ui.pick_word(page,'bucket');page.wait_for_selector('.song-censor-info');assert 'kick the bucket' in page.locator('.song-censor-info').inner_text()
            assert 'Corporate' in page.locator('.song-censor-info').inner_text()
            generation=page.locator('#songInspector [data-key=censor_override]')
            generation.select_option(label='Allow for this gen only')
            assert 'This generation · allow' in page.locator('.song-censor-info').inner_text()
            page.locator('#songSave').click();page.wait_for_function("()=>document.getElementById('songSaveState').textContent.startsWith('Saved')")
            # A selected phrase is one shared lowercase entry, with exact mode
            # changes rather than one always-censor flag on each source word.
            before_project=prep.song_projects.get(gid)
            ui.pick_word(page,'gremlinxyz')
            ui.pick_word(page,'MEETING',['Shift'])
            assert page.locator('.song-censor-classify q').inner_text()=='gremlinxyz meeting'
            before_global=prep.censorship.get()['revision']
            page.get_by_role('button',name='Censor for track',exact=True).click()
            page.get_by_role('button',name='Remove track rule',exact=True).wait_for()
            assert 'across takes' in page.locator('.song-censor-info').inner_text()
            from _gbr_preparation.track_censorship import get_rules
            assert get_rules(prep.db,gid)==['gremlinxyz meeting']
            assert prep.censorship.get()['revision']==before_global
            generation.select_option(label='Allow for this gen only')
            assert 'Allowed in both modes' in page.locator('.song-censor-info').inner_text()
            generation.select_option(label='Automatic · track and global rules')
            assert 'across takes' in page.locator('.song-censor-info').inner_text()
            page.get_by_role('button',name='Remove track rule',exact=True).click()
            page.get_by_role('button',name='Censor for track',exact=True).wait_for()
            assert not get_rules(prep.db,gid)
            # Return to the saved take before the existing global-book regression.
            page.locator('.workbench-primary [data-mode=track]').click();page.locator('#workbenchTab-versions').click()
            page.locator('#songReload').click()
            page.wait_for_function("()=>document.getElementById('songSaveState').textContent.startsWith('Saved')")
            page.locator('.workbench-primary [data-mode=timeline]').click();page.locator('#workbenchTab-lyrics').click()
            ui.pick_word(page,'gremlinxyz')
            ui.pick_word(page,'MEETING',['Shift'])
            page.locator('[data-censor-classify=corporate]').click()
            page.wait_for_function("()=>document.querySelector('[data-censor-classify=corporate]')&&!document.querySelector('[data-censor-classify=corporate]').disabled")
            book=prep.censorship.get();phrase=next(e for e in book['entries'] if e['term']=='gremlinxyz meeting')
            assert phrase['custom'] and phrase['modes']==['corporate'] and phrase['sources']==[{'id':'custom','origin':'lyric-editor'}]
            other=[{'text':'GREMLINXYZ'},{'text':'meeting'}]
            assert prep.censorship.matcher().analyse(other,'profanity')['matched']==[]
            assert prep.censorship.matcher().analyse(other,'corporate')['matched']==[0,1]
            # Saving a new classification updates rather than duplicates the
            # entry, and keeps metadata previously edited in the manager.
            prep.censorship.mutate({'revision':book['revision'],'entries':[{**phrase,'notes':'Keep this note','ambiguous':True}]})
            page.locator('[data-censor-classify=profanity]').click()
            page.wait_for_function("()=>document.querySelector('[data-censor-classify=profanity]')&&!document.querySelector('[data-censor-classify=profanity]').disabled")
            entries=[e for e in prep.censorship.get()['entries'] if e['normalised']=='gremlinxyz meeting']
            assert len(entries)==1 and entries[0]['notes']=='Keep this note' and entries[0]['ambiguous']
            assert prep.censorship.matcher().analyse(other,'profanity')['matched']==[0,1]
            page.locator('[data-censor-classify=corporate]').click()
            page.wait_for_function("()=>document.querySelector('[data-censor-classify=corporate]')&&!document.querySelector('[data-censor-classify=corporate]').disabled")
            assert prep.censorship.matcher().analyse(other,'profanity')['matched']==[]
            assert prep.censorship.matcher().analyse(other,'corporate')['matched']==[0,1]
            after_project=prep.song_projects.get(gid)
            assert after_project['revision_id']==before_project['revision_id']
            clean=lambda project:{**project,'words':[{k:v for k,v in w.items() if k not in ('censor','censor_modes','censor_automatic_modes','censor_matches','censor_revision')} for w in project['words']]}
            assert clean(after_project['project'])==clean(before_project['project'])
            assert page.locator('#songSaveState').inner_text().startswith('Saved')
            ui.pick_word(page,'gremlinxyz');before=prep.song_projects.get(gid)['revision_id']
            page.locator('[data-censor-add]').click();assert page.locator('[name=term]').input_value()=='gremlinxyz';page.locator('[name=mode]').select_option('profanity');page.locator('[data-entry-form] button[type=submit]').click();page.wait_for_function("()=>document.querySelector('.censor-status').textContent.startsWith('Saved')");page.locator('[data-action=close-editor]').click();manager.locator('[data-close]').click()
            assert 'Profanity + Corporate' in page.locator('.song-censor-info').inner_text();assert page.locator('#songSaveState').inner_text().startswith('Saved');assert prep.song_projects.get(gid)['revision_id']==before
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+2')
            browser.close()
        assert not errors,errors
        print(json.dumps({'passed':True,'width':args.width,'checks':['live previews and direct editing','restore defaults','CSV/JSON workflow','Ctrl/Shift selection','bulk classification','lexical updates preserve saved timelines','lyric reasons and overrides']}))
    finally:
        if server:server.should_exit=True
        fixture.doCleanups()


if __name__=='__main__':main()
