"""Base registration, section mixing and responsive Writing tabs in a real browser."""
import argparse
import json
from pathlib import Path
import sys
import threading
import time
import uvicorn
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'_01_writing/_tests'))
import test_authoring
import test_writing
from _gbr_writing.authoring import compose


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--browser',required=True);args=parser.parse_args()
    fixture=test_writing.app.__wrapped__();f,w=next(fixture);test_authoring.setup(f)
    (f.root/'_01_writing/_references/_minimax_templates/base.txt').write_text(compose({'vocal_style':'A gentle reference delivery','primary':'Acoustic guitar and piano.','basic':'BPM is 115. Driving guitars'}))
    server=uvicorn.Server(uvicorn.Config(f.app,host='127.0.0.1',port=18773,log_level='error',loop='_review.server_loop:create_loop'))
    thread=threading.Thread(target=server.run,daemon=True);thread.start()
    try:
        deadline=time.monotonic()+10
        while not server.started and time.monotonic()<deadline:time.sleep(.05)
        assert server.started
        with sync_playwright() as playwright:
            browser=playwright.chromium.launch(executable_path=args.browser,headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--disable-gpu'])
            page=browser.new_page(viewport={'width':1920,'height':1080});errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
            page.goto('http://127.0.0.1:18773');page.locator('#knownReviewers button',has_text='Simon').click();page.locator('#writingTab').click()
            page.wait_for_selector('#baseTitle');assert page.locator('#writingBase').is_visible() and not page.locator('#writingAssistant').is_visible()
            page.locator('#baseTitle').fill('MY ÉCHO Song');page.locator('#baseLyrics').fill('[VERSE]\n\nÉCHO SING\n')
            page.locator('#baseLabel').select_option('gbr')
            page.locator('#baseAlbum').fill('First ALBUM');page.locator('#basePosition').fill('3');page.locator('#baseSave').click()
            page.wait_for_function("()=>document.getElementById('baseStatus').textContent.startsWith('Saved #')")
            assert page.locator('#baseTitle').input_value()=='my-écho-song'
            assert page.locator('#baseLyrics').input_value()=='[verse]\nÉCHO SING'
            page.locator('#baseSave').click();page.wait_for_function("()=>!document.getElementById('baseSave').disabled")
            assert len(w.review.db.all('SELECT * FROM catalogue_songs'))==1
            page.get_by_role('button',name='Browse songs & variants',exact=True).click()
            source=page.get_by_role('dialog',name='Choose a source song or variant')
            source.locator('input[type=search]').fill('my-écho-song')
            source.locator('.catalogue-leaf button').first.click()
            page.wait_for_function("()=>document.getElementById('baseSave').textContent==='Save as new variant'")
            assert page.locator('#baseLanguage').input_value()=='en'
            page.locator('#baseLanguage').fill('en, ro')
            page.locator('#baseLyrics').fill('[VERSE]\n{en} A NEW VERSION\n{ro} BUNĂ ZIUA');page.locator('#baseSave').click()
            page.wait_for_function("()=>document.getElementById('baseStatus').textContent.includes('variant 2')")
            assert (f.built/'_yaml/my-écho-song__v2.yaml').is_file()
            written=test_authoring.YamlDocument((f.built/'_yaml/my-écho-song__v2.yaml').read_bytes()).values
            assert written['language']=='en, ro' and '{ro} BUNĂ ZIUA' in written['lyrics']
            page.locator('#writingMode1').click();page.locator('#captionCluster').select_option('Rock');page.locator('#captionVersion').fill('Punk')
            assert page.locator('#captionCluster').is_disabled() and page.locator('#captionSong').count()==0
            full=page.locator('#captionLibraryText')
            page.locator('#cdRangeTempo').check()
            page.get_by_label('Minimum BPM',exact=True).fill('105')
            page.get_by_label('Maximum BPM',exact=True).fill('125')
            page.wait_for_function("()=>document.getElementById('cdNeighborText').value.includes('Driving guitars')")
            assert '115' in page.locator('.cd-tempo-markers').text_content()
            page.get_by_label('Minimum BPM slider',exact=True).press('ArrowRight')
            assert page.get_by_label('Minimum BPM',exact=True).input_value()=='106'
            page.get_by_label('Minimum BPM slider',exact=True).press('ArrowLeft')
            page.get_by_label('Key',exact=True).select_option('D')
            page.get_by_label('Scale',exact=True).select_option('minor')
            page.get_by_label('Add primary instrument',exact=True).select_option(index=1)
            page.get_by_label('Add secondary instrument',exact=True).select_option(index=2)
            page.get_by_role('button',name='Move Instrument 2 up').click()
            page.locator('.cd-notes').filter(has_text='Arrangement · phrases & directions').locator('summary').click()
            page.get_by_label('Add Primary phrase',exact=True).select_option(index=1)
            page.wait_for_function("()=>document.querySelector('option[data-component][style*=color]')")
            page.get_by_role('button',name='+ Add voice').click()
            page.get_by_label('Vocal direction',exact=True).fill('A gentle reference delivery')
            page.wait_for_function("()=>document.getElementById('captionLibraryText').value.includes('A gentle reference delivery')")
            assert '105–125 BPM' in full.input_value() and 'D minor' in full.input_value(),full.input_value()
            full.fill(full.input_value().replace('A gentle reference delivery','A gentle reference delivery, edited'))
            page.locator('#captionSave').click()
            page.wait_for_function("()=>document.getElementById('captionStatus').textContent.includes('rock-punk-2')")
            custom=f.root/'_01_writing/_references/_custom_templates/rock-punk-2.txt'
            original_caption=custom.read_text()
            assert 'delivery, edited' in original_caption
            page.locator('#captionClear').click()
            page.locator('#captionOrigin').select_option('custom')
            page.locator('#cdBrowse').click()
            page.locator('#captionLibrarySearch').fill('rock-punk-2')
            page.locator('#captionLibraryTree [data-selection-key="rock-punk-2"] button').last.click()
            page.wait_for_function("()=>document.getElementById('captionLibraryText').value.includes('delivery, edited')")
            assert page.get_by_label('Minimum BPM',exact=True).input_value()=='105'
            assert page.get_by_label('Layer',exact=True).first.input_value()=='secondary'
            page.get_by_label('Maximum BPM',exact=True).fill('127')
            page.wait_for_function("()=>document.getElementById('captionLibraryText').value.includes('105–127 BPM')")
            assert 'delivery, edited' in full.input_value()
            page.locator('#captionSaveRevision').click()
            page.wait_for_function("()=>document.getElementById('captionStatus').textContent==='Saved revision.'")
            page.locator('#captionLibraryRevision').select_option(index=1)
            page.wait_for_function("()=>document.getElementById('captionLibraryText').value.includes('105–125 BPM')")
            assert full.input_value()==original_caption
            for width,height in [(1440,900),(3840,2160),(390,844)]:
                page.set_viewport_size({'width':width,'height':height})
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),width
            page.get_by_role('button',name='Preview & save').click()
            assert full.is_visible()
            page.set_viewport_size({'width':1440,'height':900})
            page.locator('#captionClear').click()
            page.locator('#captionOrigin').select_option('official')
            page.locator('#cdBrowse').click()
            page.locator('#captionLibrarySearch').fill('base')
            page.locator('#captionLibraryTree [data-selection-key="base"] button').last.click()
            page.wait_for_function("()=>document.getElementById('captionLibraryText').value.includes('Driving guitars')")
            assert page.locator('#captionSaveRevision').is_hidden()
            assert page.get_by_label('BPM',exact=True).input_value()=='115'
            page.locator('#generationTab').click()
            page.get_by_role('searchbox',name='Find captions',exact=True).fill('rock-punk-2')
            page.locator('#genCaptionClusters [data-selection-key="rock-punk-2"] button').last.click()
            page.wait_for_function("()=>document.getElementById('captionLibraryText').value.includes('105–127 BPM')")
            assert page.locator('#writingCaptions').is_visible()
            full.fill(full.input_value().replace('105–127 BPM','A restless pulse'))
            page.get_by_label('Maximum BPM',exact=True).fill('132')
            page.wait_for_selector('#cdConflict')
            assert page.locator('#captionSaveRevision').is_disabled()
            assert 'A restless pulse' in full.input_value()
            page.locator('#cdKeep').click()
            assert page.locator('#captionSaveRevision').is_enabled()
            page.on('dialog',lambda d:d.accept())
            before=full.input_value()
            page.locator('#cdImport').click()
            importer=page.get_by_role('dialog',name='Paste / Import Caption')
            importer.get_by_label('Pasted caption').fill('**Global Metadata**\n**Basic Attributes:** Rock. 110 BPM.\n**Arrangement**\n**Primary:** acoustic guitar, strange zorbophone.')
            importer.get_by_role('button',name='Parse caption').click()
            importer.locator('.cd-match-exact').first.wait_for()
            assert importer.locator('.cd-match-unmatched').count()>0
            importer.get_by_role('button',name='Apply',exact=True).click()
            page.wait_for_function("()=>document.getElementById('captionLibraryText').value.includes('strange zorbophone')")
            assert page.get_by_label('BPM',exact=True).input_value()=='110'
            page.get_by_label('BPM',exact=True).fill('111')
            page.wait_for_function("()=>document.getElementById('captionLibraryText').value.includes('111 BPM')")
            assert 'strange zorbophone' in full.input_value()
            page.locator('#cdUndoImport').click()
            page.wait_for_function("()=>document.getElementById('captionLibraryText').value.includes('A restless pulse')")
            assert full.input_value()==before
            assert not errors,errors
            browser.close();print(json.dumps({'base_and_variant':'passed','reusable_caption_designer':'passed','1440_3840_390_layout':'passed','js_errors':errors}))
    finally:
        server.should_exit=True;thread.join(timeout=10)
        try:next(fixture)
        except StopIteration:pass


if __name__=='__main__':main()
