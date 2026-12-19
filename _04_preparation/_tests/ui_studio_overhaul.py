"""Real browser checks for the grouped studio and two vocal timeline lanes."""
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
sys.path[:0]=[str(ROOT/'_01_writing/_tests'),str(ROOT/'_02_generation/_tests'),str(ROOT/'_03_review/_generation_review/_tests')]
import test_writing
import test_authoring
from conftest import complete,archive_all


import timeline_ui as ui

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--browser',required=True);parser.add_argument('--screenshots',type=Path)
    args=parser.parse_args();fixture=test_writing.app.__wrapped__();f,_=next(fixture)
    test_authoring.setup(f);review=f.app.state.service;prep=f.app.state.preparation
    with (f.root/'_01_writing/_references/styles.csv').open('a') as stream:
        stream.write('choral,Cinematic Orchestral & Epic,Choral,_minimax_templates/base.txt,minimax\n')
    prep.root=f.root;prep.tracks=f.root/'_tracks';prep.sounds.root=f.root/'_sounds';review.archiver.preparation_root=prep.tracks
    f.generation.workers.inspect=lambda entry:{'busy':False,'models':f.generation.native_choices()}
    f.generation.workers.save({'connection':{'backend':'local'}})
    path=f.root/'vocal-test.flac';sf.write(path,.1*np.sin(2*np.pi*330*np.arange(16000*8)/16000),16000)
    path.with_suffix('.yaml').write_text('song_id: 13\nvariant_id: 1\ntitle: Vocal test\nlanguage: en\nlyrics: hello (fuck) again\n')
    aid=review.indexer.index(path);gid=review.db.one('SELECT id FROM generations WHERE audio_id=?',(aid,))['id']
    review.set_flags(gid,review.default_reviewer_id,distribution=True);complete(review,gid);archive_all(review)
    loaded=prep.song_projects.get(gid)
    for word,(start,end) in zip(loaded['project']['words'],[(.3,1),(.5,1.2),(2,2.5)]):word.update(start=start,end=end,estimated=False)
    loaded['project']['approved']=True
    prep.song_projects.save(gid,{'parent_revision_id':None,'source_sha256':loaded['source_sha256'],'project':loaded['project']})
    original_timings=[(w['start'],w['end']) for w in loaded['project']['words']]
    errors=[];failures=[]
    sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    server=uvicorn.Server(uvicorn.Config(f.app,host='127.0.0.1',port=port,log_level='error',loop='_review.server_loop:create_loop'))
    thread=threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=True);thread.start()
    try:
        deadline=time.monotonic()+15
        while not server.started and time.monotonic()<deadline:time.sleep(.05)
        assert server.started
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=args.browser,headless=True,args=['--no-sandbox','--autoplay-policy=no-user-gesture-required'])
            page=browser.new_page(viewport={'width':1440,'height':1100})
            page.on('pageerror',lambda e:errors.append(str(e)));page.on('response',lambda r:failures.append((r.status,r.url)) if r.status>=500 else None)
            page.goto(f'http://127.0.0.1:{port}');page.locator('#knownReviewers button',has_text='Simon').click()
            def stage(name):
                if page.locator('#workspaceMenu').is_visible():page.locator('#workspaceMenu').click()
                page.locator('#'+name+'Tab').click();page.wait_for_selector('#workspaceLoading',state='hidden')
            def screenshot(name):
                if args.screenshots:
                    page.evaluate('scrollTo(0,0)')
                    args.screenshots.mkdir(parents=True,exist_ok=True);page.screenshot(path=str(args.screenshots/(name+'.png')),full_page=True)
            stage('writing');page.wait_for_selector('#baseLyrics')
            assert page.locator('#baseSource').is_hidden()
            page.get_by_role('button',name='Browse songs & variants',exact=True).click()
            dialog=page.get_by_role('dialog',name='Choose a source song or variant')
            dialog.locator('.catalogue-parent button').first.click();dialog.locator('.catalogue-leaf button').first.click()
            page.wait_for_function("()=>document.getElementById('baseSave').textContent==='Save as new variant'")
            original=f.source.read_bytes()
            page.locator('#baseTitle').fill('Overhaul draft')
            lyrics=page.locator('#baseLyrics');lyrics.fill('One shout\n(soft echo)\n[verse]\nTwo')
            lyrics.evaluate('e=>{e.focus();e.setSelectionRange(4,9)}')
            page.locator('#writingBase').get_by_role('button',name='UPPER',exact=True).click()
            assert 'SHOUT' in lyrics.input_value()
            page.locator('#writingBase').get_by_role('button',name='Find & replace',exact=True).click()
            page.locator('#writingBase [data-find]').fill('One');page.locator('#writingBase [data-replace]').fill('First')
            page.locator('#writingBase [data-replace-all]').click()
            assert lyrics.input_value().startswith('First SHOUT') and lyrics.evaluate('e=>e.spellcheck')
            page.locator('#baseSave').click()
            page.wait_for_function("()=>document.getElementById('baseStatus').textContent.includes('variant 2')")
            assert lyrics.input_value().startswith('First SHOUT') and f.source.read_bytes()==original
            screenshot('writing-overhaul')
            stage('generation');page.wait_for_selector('#genFiles .catalogue-parent')
            assert page.locator('#genFiles .catalogue-parent').count()==1
            page.locator('#genFiles .catalogue-parent input[type=checkbox]').check()
            page.locator('#genFiles .catalogue-parent button').first.click()
            assert page.locator('#genFiles .catalogue-leaf').count()==2
            page.locator('[name=captionStrategy][value=yaml]').check()
            page.locator('#genStepsExpression').fill('30-50,5');page.locator('#genCfgExpression').fill('1.6,1.7')
            page.locator('#genPreview').click();page.wait_for_selector('#genPlan[data-checking="false"]:not([hidden])')
            assert '20 generations' in page.locator('#genPlanSummary').inner_text(),{'summary':page.locator('#genPlanSummary').inner_text(),'selected':page.locator('#genSelected').inner_text(),'steps':page.locator('#genStepsExpression').input_value(),'cfg':page.locator('#genCfgExpression').input_value(),'rows':page.locator('#genPlanRows').text_content()}
            page.locator('[name=captionStrategy][value=random]').check()
            page.locator('#genCaptionClusters').get_by_role('button',name='Clear selection',exact=True).click()
            page.locator('#genCaptionClusters .catalogue-parent input[type=checkbox]').first.check()
            assert '1 caption sets included' in page.locator('#genCaptionClusters').inner_text()
            page.locator('#genCaptionClusters .catalogue-parent button').first.click()
            page.locator('#genCaptionClusters .catalogue-leaf button').first.click()
            page.wait_for_function("()=>document.querySelector('#genCaptionClusters pre').textContent!=='Loading caption…'")
            assert len(page.locator('#genCaptionClusters pre').inner_text())>40
            assert page.locator('#genCfgMode').is_hidden() and page.locator('#genCaptionMode').is_hidden()
            screenshot('generation-overhaul')
            stage('preparation');page.wait_for_function("()=>document.getElementById('songSaveState')?.textContent.startsWith('Saved')&&!document.getElementById('prepWorkspace').inert")
            assert page.locator('#workbenchTab-lyrics').get_attribute('aria-selected')=='true'
            assert page.locator('#songEditingTools').is_hidden()
            page.locator('.workbench-primary [data-mode=timeline]').click();page.locator('#workbenchTab-sounds').click()
            assert page.locator('#songEditingTools').is_visible()
            assert page.locator('#workbenchPane-sounds #songEditingTools').count()==1
            page.locator('.workbench-primary [data-mode=timeline]').click();page.locator('#workbenchTab-lyrics').click()
            assert page.locator('#songEditingTools').is_hidden()
            ui.pick_word(page,'(fuck)')
            assert 'Primary' in page.locator('[data-object=switchLane]').inner_text()
            page.locator('#songInspector [data-key=censor_override]').select_option('never')
            page.locator('#songSave').click();page.wait_for_function("()=>document.getElementById('songSaveState').textContent.startsWith('Saved')")
            saved=prep.song_projects.get(gid)['project']
            assert saved['approved'] and saved['words'][1]['censor_override']=='never'
            assert [(w['start'],w['end']) for w in saved['words']]==original_timings
            page.locator('.workbench-primary [data-mode=track]').click();page.locator('#workbenchTab-details').click();name=page.get_by_label('Recording display name',exact=True);name.fill('A distinct recording name')
            page.locator('.recording-display-form').get_by_role('button',name='Save name',exact=True).click()
            page.wait_for_function("()=>document.querySelector('.recording-display-form output').textContent==='Name saved'")
            assert prep.publisher.studio.name(gid)['display_name']=='A distinct recording name'
            assert page.locator('#publishingTab').is_hidden()
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+2')
            screenshot('preparation-vocal-lanes')
            page.locator('#activityButton').click();page.locator('#activityDialog').wait_for(state='visible')
            page.get_by_role('button',name='Close activity',exact=True).click()
            page.set_viewport_size({'width':390,'height':900})
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+2')
            screenshot('preparation-vocal-lanes-mobile')
            page.locator('.workbench-primary [data-mode=timeline]').click();page.locator('#workbenchTab-effects').click()
            speed=page.get_by_label('Whole song (%)')
            speed.fill('120');speed.press('Tab')
            assert '6.67' in page.locator('.prep-release-tempo output').inner_text()
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+2')
            page.locator('#songSave').click()
            page.wait_for_function("()=>document.getElementById('songSaveState').textContent.startsWith('Saved')")
            assert prep.song_projects.get(gid)['project']['tempo']['percent']==120
            page.locator('#songUndo').click()
            assert speed.input_value()=='100'
            stage('writing');page.locator('#writingMode0').click()
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+2')
            screenshot('writing-overhaul-mobile')
            assert not errors,errors
            assert not failures,failures
            browser.close();print(json.dumps({'passed':True,'checks':['grouped source picker','case and spelling','find replace','saved capitalisation','grouped variants','plain expression preview','caption table and preview','independent vocal lanes','censor override without retiming','recording name','activity','mobile layout']}))
    finally:
        server.should_exit=True;thread.join(timeout=10)
        try:next(fixture)
        except StopIteration:pass


if __name__=='__main__':main()
