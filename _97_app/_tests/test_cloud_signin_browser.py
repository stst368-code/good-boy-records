"""Exercise the built Studio shell in a real browser before releasing UI changes."""
import os
from pathlib import Path
import socket
import threading
import time

import pytest
from test_cloud import cloud, Bucket, save
from _gbr_cloud.api import create_app
from _gbr_cloud.auth import password_hash
from cloud_commands import build


@pytest.mark.parametrize('width',[1440,390])
def test_cold_signin_and_review_transport(cloud,tmp_path,width):
    executable=os.environ.get('GBR_TEST_BROWSER')
    if not executable:
        pytest.skip('Set GBR_TEST_BROWSER to run the real-browser sign-in regression')
    from fastapi.responses import FileResponse, Response
    from playwright.sync_api import sync_playwright, expect
    import uvicorn

    core,_=cloud
    save(core)
    public=build(tmp_path/'build')/'public'

    async def assets(path):
        file=(public/path).resolve()
        if not file.is_relative_to(public.resolve()) or not file.is_file():
            return Response(status_code=404)
        return FileResponse(file)

    app=create_app(core.db,core.bucket,secret='ui-test',password=password_hash('ui-test-password-only'),
                   assets=assets,public=Bucket())
    sock=socket.socket()
    sock.bind(('127.0.0.1',0))
    port=sock.getsockname()[1]
    server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=port,log_level='error'))
    thread=threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=True)
    thread.start()
    try:
        deadline=time.monotonic()+15
        while not server.started and time.monotonic()<deadline:
            time.sleep(.05)
        assert server.started
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=executable,headless=True,args=['--no-sandbox','--disable-dev-shm-usage'])
            try:
                page=browser.new_page(viewport={'width':width,'height':900},is_mobile=width<600,has_touch=width<600)
                errors=[]
                page.on('pageerror',lambda e:errors.append(str(e)))
                page.goto(f'http://127.0.0.1:{port}/')
                assert not errors,errors
                expect(page.get_by_role('button',name='Sign in',exact=True)).to_be_enabled(timeout=10000)
                page.locator('#loginPassword').fill('wrong-test-password')
                page.get_by_role('button',name='Sign in',exact=True).click()
                expect(page.get_by_role('button',name='Sign in',exact=True)).to_be_enabled(timeout=10000)
                expect(page.locator('#loginMessage')).not_to_be_empty()
                expect(page.locator('#cloudLogin')).to_be_visible()
                page.locator('#loginPassword').fill('ui-test-password-only')
                with page.expect_response(lambda r:r.url.endswith('/api/cloud/login') and r.status==200,timeout=10000):
                    page.get_by_role('button',name='Sign in',exact=True).click()
                expect(page.locator('#cloudLogin')).to_be_hidden()
                if width<600:page.locator('#cloudNavToggle').click()
                expect(page.locator('#cloudReviewTab')).to_be_visible()
                with page.expect_response(lambda r:r.url.endswith('/api/collaboration/review-queue') and r.status==200,timeout=10000):
                    page.locator('#cloudReviewTab').click()
                if width<600:expect(page.locator('#cloudPrimaryNav')).to_be_hidden()
                expect(page.locator('#cloudReview')).to_be_visible()
                expect(page.locator('.cloud-review-transport #reviewPlay')).to_have_count(1)
                expect(page.locator('.cloud-review-transport #submitReview')).to_have_count(1)
                expect(page.locator('.cloud-review-transport #reviewDownload')).to_have_count(1)
                expect(page.locator('#selectRange,#nextPoint,#ratingReminder')).to_have_count(0)
                expect(page.locator('#back')).to_have_text('Previous')
                expect(page.locator('#reviewOrder option')).to_have_count(3)
                expect(page.locator('#reviewPriority option')).to_have_count(6)
                expect(page.locator('#reviewSongFilter')).to_have_count(1)
                expect(page.locator('#reviewStyleFilter')).to_have_count(1)
                expect(page.locator('#moreQueue')).to_be_hidden()
                # An overloaded snapshot must not restart the old pagination loop
                # or the shared API retry loop.
                attempts=[]
                def limited(route):
                    attempts.append(route.request.url)
                    route.fulfill(status=429,content_type='application/json',body='{"detail":"Rate limited"}')
                page.route('**/api/collaboration/review-queue',limited)
                # The queue can be collapsed on mobile; click via DOM so this
                # test verifies the request policy rather than layout.
                expect(page.locator('#reviewRefresh')).to_be_enabled()
                page.locator('#reviewRefresh').evaluate('(button)=>button.click()')
                expect(page.locator('#reviewFilterCount')).to_contain_text('Queue unavailable')
                page.wait_for_timeout(1200)
                assert len(attempts)==1
                page.unroute('**/api/collaboration/review-queue',limited)
                expect(page.locator('#reason')).to_have_attribute('placeholder','Optional Comment')
                assert not errors,errors
                page.reload()
                expect(page.locator('#cloudLogin')).to_be_hidden(timeout=10000)
                if width<600:page.locator('#cloudNavToggle').click()
                expect(page.locator('#cloudReviewTab')).to_be_visible()
                assert not errors,errors
                if width==1440:
                    # Exercise the actual Writing API and browser against saved
                    # inputs, rather than relying on mocked empty catalogues.
                    def post(path,value):
                        response=page.evaluate('''async ({path,value})=>{
                            const r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json','X-GBR-Request':'1'},body:JSON.stringify(value)});
                            return {ok:r.ok,data:await r.json()};
                        }''',{'path':path,'value':value})
                        assert response['ok'],response['data']
                        return response['data']
                    path='/api/cloud-generation/inputs'
                    enabled=post(path,{'title':'Enabled fixture song','lyrics':'Saved lyric text','caption':'Caption','expected_revision':0})
                    disabled=post(path,{'title':'Disabled fixture song','lyrics':'Disabled lyric text','caption':'Caption','expected_revision':0})
                    post('/api/cloud-generation/availability',{'kind':'lyrics','id':disabled['id'],'enabled':False})
                    page.locator('#cloudWritingTab').click()
                    page.locator('#writingLyricsTab').click()
                    expect(page.locator('#hostedWritingLibraryPane')).to_be_hidden()
                    page.locator('#hostedWritingLibraryToggle').click()
                    expect(page.locator('#hostedWritingLibrary .matrix-heading')).to_contain_text('Enabled fixture song')
                    expect(page.locator('#hostedWritingLibrary')).not_to_contain_text('Disabled fixture song')
                    page.locator('#hostedShowDisabled').check()
                    expect(page.locator('#hostedWritingLibrary')).to_contain_text('Disabled fixture song')
                    page.locator('#hostedWritingLibrary button[data-id="'+enabled['id']+'"]').click()
                    expect(page.locator('#hostedWritingForm textarea[name=lyrics]')).to_have_value('Saved lyric text')
                    expect(page.locator('#hostedWritingLibraryPane')).to_be_hidden()
                    page.locator('#hostedWritingForm textarea[name=lyrics]').fill('Unsaved draft remains')
                    page.locator('#writingCaptionsTab').click()
                    expect(page.locator('#cdLibrary')).to_be_visible()
                    expect(page.locator('#captionLibraryTree .matrix-level-1 .matrix-heading').first).to_be_visible(timeout=20000)
                    page.screenshot(path=str(tmp_path/'caption-browser.png'))
                    page.locator('#captionLibraryTree .caption-availability-item button[data-id]').first.click()
                    expect(page.locator('#cdLibrary')).to_be_hidden(timeout=20000)
                    expect(page.locator('#captionCluster')).not_to_have_value('')
                    page.locator('#cdBrowse').click()
                    expect(page.locator('#cdLibrary')).to_be_visible()
                    page.locator('#writingLyricsTab').click()
                    expect(page.locator('#hostedWritingForm textarea[name=lyrics]')).to_have_value('Unsaved draft remains')
                    assert not errors,errors
                    # Simulate a faulty optional workspace module. The owner
                    # must still be able to authenticate and navigate elsewhere.
                    isolated=browser.new_context(service_workers='block').new_page()
                    isolated.route('**/cloud-review.js',lambda route:route.fulfill(
                        status=200,content_type='text/javascript',
                        body='throw new Error("Fixture broken review module");'))
                    isolated.goto(f'http://127.0.0.1:{port}/')
                    isolated.locator('#loginPassword').fill('ui-test-password-only')
                    isolated.get_by_role('button',name='Sign in',exact=True).click()
                    expect(isolated.locator('#cloudLogin')).to_be_hidden()
                    isolated.locator('#cloudReviewTab').click()
                    expect(isolated.locator('#toast')).to_contain_text('Fixture broken review module')
                    isolated.locator('#preparationTab').click()
                    expect(isolated.locator('#preparationView')).to_be_visible()
                    isolated.context.close()
                    # A genuinely broken shell must show an explicit error
                    # rather than presenting an inert password form.
                    broken=browser.new_context(service_workers='block').new_page()
                    broken.route('**/cloud.js',lambda route:route.fulfill(
                        status=200,content_type='text/javascript',
                        body='throw new Error("Fixture broken shell");'))
                    broken.goto(f'http://127.0.0.1:{port}/')
                    expect(broken.locator('#loginMessage')).to_contain_text('Studio could not start')
                    expect(broken.get_by_role('button',name='Sign in',exact=True)).to_be_disabled()
                    broken.context.close()
            finally:
                browser.close()
    finally:
        server.should_exit=True
        thread.join(timeout=10)


def test_playground_recovers_missing_waveform_and_compares_measurements(cloud,tmp_path):
    executable=os.environ.get('GBR_TEST_BROWSER')
    if not executable:pytest.skip('Set GBR_TEST_BROWSER for browser regression')
    import io,math,struct,wave
    from fastapi.responses import FileResponse,Response
    from playwright.sync_api import sync_playwright,expect
    import uvicorn
    from test_cloud import run
    from _gbr_cloud.codec import canonical
    core,_=cloud
    run(core.db.batch([
        ("INSERT INTO catalogue_songs VALUES('research-song','Research fixture','{}')",()),
        ("INSERT INTO catalogue_variants VALUES('research-song','1','one.yaml','{}')",()),
        ("INSERT INTO generation_metadata(generation_id,parsed_json,embedded_json,metadata_status,model,dit,text_encoder,hardware,generation_duration) VALUES('generation',?,'{}','ok',?,?,?,?,?)",
         (canonical({'song_id':'research-song','variant_id':'1','vae':'minimax_music3_dav.safetensors'}),'MiniMaxAI/MiniMax-Music3','minimax_music3_dit_fp32.safetensors','minimax_music3_text_encoder_bf16.safetensors','cuda:0 NVIDIA GeForce RTX 4070 Ti : cudaMallocAsync',122)),
    ]))
    stream=io.BytesIO()
    with wave.open(stream,'wb') as f:
        f.setnchannels(1);f.setsampwidth(2);f.setframerate(16000)
        f.writeframes(b''.join(struct.pack('<h',int(16000*math.sin(i*.05))) for i in range(16000)))
    public=build(tmp_path/'build')/'public'
    async def assets(path):
        file=(public/path).resolve()
        return FileResponse(file) if file.is_relative_to(public.resolve()) and file.is_file() else Response(status_code=404)
    app=create_app(core.db,core.bucket,secret='ui-test',password=password_hash('ui-test-password-only'),assets=assets,public=Bucket())
    sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=port,log_level='error'))
    thread=threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=True);thread.start()
    try:
        deadline=time.monotonic()+15
        while not server.started and time.monotonic()<deadline:time.sleep(.05)
        assert server.started
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=executable,headless=True,args=['--no-sandbox','--disable-dev-shm-usage'])
            page=browser.new_page(viewport={'width':1440,'height':900},service_workers='block')
            errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
            page.route('**/api/collaboration/takes/generation/audio',lambda route:route.fulfill(status=200,content_type='audio/wav',body=stream.getvalue()))
            page.route('**/api/collaboration/takes/generation/waveform',lambda route:route.fulfill(status=200,content_type='application/json',body='{"peaks":[]}'))
            page.route('**/api/research/playground/analysis/generation',lambda route:route.fulfill(status=200,content_type='application/json',body='{"metrics":{"clipped_samples":2,"true_peak_dbtp_4x":0.3},"events":[]}'))
            page.goto(f'http://127.0.0.1:{port}/');page.locator('#loginPassword').fill('ui-test-password-only');page.get_by_role('button',name='Sign in',exact=True).click()
            page.locator('#cloudResearchTab').click()
            page.get_by_role('button',name='Playground',exact=True).click()
            page.locator('.pg-top select').first.select_option('research-song')
            expect(page.locator('.pg-candidate')).to_have_count(1)
            page.locator('.pg-candidate').click()
            table=page.locator('.pg-difference')
            expect(table).to_contain_text('MiniMax-Music3')
            expect(table).to_contain_text('fp32')
            expect(table).to_contain_text('bf16')
            expect(table).to_contain_text('RTX4070 Ti')
            expect(table).to_contain_text('2:02.0')
            expect(table).to_contain_text('Review ratings')
            expect(table).to_contain_text('Automated audio analysis')
            expect(table).not_to_contain_text('Caption ID')
            expect(table).not_to_contain_text('cudaMallocAsync')
            expect(table.locator('tr').filter(has_text='Clipped samples').locator('.pg-bad')).to_have_text('2')
            page.get_by_role('button',name='Export data',exact=True).click()
            dialog=page.locator('.gbr-export-dialog')
            dialog.get_by_label('Dataset').select_option('playground-comparison')
            with page.expect_download() as downloaded:
                dialog.get_by_role('button',name='Export',exact=True).click()
            assert 'generation' in Path(downloaded.value.path()).read_text(encoding='utf-8-sig')

            page.wait_for_function("""()=>{const c=document.querySelector('.pg-wave canvas');if(!c?.width)return false;const d=c.getContext('2d').getImageData(0,0,c.width,c.height).data;for(let i=0;i<d.length;i+=4)if(d[i]===130&&d[i+1]===186&&d[i+2]===197)return true;return false;}""",timeout=10000)
            result=page.evaluate("""async()=>{
                const {baselineDifferences,decodeSignature}=await import('/research-playground.js');
                const a=new Uint8Array(75),b=new Uint8Array(50);
                for(let i=0;i<75;i+=25)a[i]=85;
                for(let i=0;i<50;i+=25)b[i]=85;
                a[26]=255;b[27]=255;
                const base={duration:2,signature:b},track={duration:3,signature:a};
                const full=baselineDifferences(track,base);
                const same=baselineDifferences(base,base);
                const envelope=baselineDifferences({duration:2,peaks:[.2,.9]}, {duration:2,peaks:[.2,.2]});
                return {full,same,envelope,decoded:decodeSignature({step:1,stride:25,data:btoa(String.fromCharCode(...b))}).length};
            }""")
            assert result['full']['method']=='signal'
            assert result['full']['windows'][0]['score']==0
            assert result['full']['windows'][1]['score']>.65
            assert result['full']['tail']=={'start':2,'end':3}
            assert result['same']['windows']==[]
            assert result['envelope']['windows'][1]['score']>.28
            assert result['decoded']==50
            page.get_by_role('button',name='Ratings',exact=True).click()
            expect(page.locator('.research-body .rx-kpis')).to_be_visible()
            expect(page.locator('.research-body').get_by_text('Partial results',exact=False)).to_have_count(0)
            expect(page.get_by_role('button',name='Refresh D1 data')).to_be_enabled()
            page.get_by_role('button',name='Export data',exact=True).click()
            dialog=page.locator('.gbr-export-dialog')
            dialog.get_by_label('Export format').select_option('parquet')
            with page.expect_download() as downloaded:
                dialog.get_by_role('button',name='Export',exact=True).click()
            binary=Path(downloaded.value.path()).read_bytes()
            assert downloaded.value.suggested_filename.endswith('.parquet')
            assert binary[:4]==binary[-4:]==b'PAR1'
            assert not errors,errors
            browser.close()
    finally:server.should_exit=True;thread.join(timeout=10)


def test_remix_drafts_preserve_settings_and_library_position(cloud,tmp_path):
    executable=os.environ.get('GBR_TEST_BROWSER')
    if not executable:pytest.skip('Set GBR_TEST_BROWSER for browser regression')
    from fastapi.responses import FileResponse,Response
    from playwright.sync_api import sync_playwright,expect
    import uvicorn
    core,_=cloud
    public=build(tmp_path/'build')/'public'

    async def assets(path):
        file=(public/path).resolve()
        return FileResponse(file) if file.is_relative_to(public.resolve()) and file.is_file() else Response(status_code=404)

    app=create_app(core.db,core.bucket,secret='ui-test',password=password_hash('ui-test-password-only'),assets=assets,public=Bucket())
    sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=port,log_level='error'))
    thread=threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=True);thread.start()
    try:
        deadline=time.monotonic()+15
        while not server.started and time.monotonic()<deadline:time.sleep(.05)
        assert server.started
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=executable,headless=True,args=['--no-sandbox','--disable-dev-shm-usage'])
            page=browser.new_page(viewport={'width':1440,'height':900},service_workers='block')
            errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
            rows=[{'generation_id':f'fixture-{i:08d}','song_key':str(i),'variant_key':'1','title':f'Song {i}', 'style':'Rock','cluster':'Rock','created_at':'2026-12-20','parent_exists':True,'variant_exists':True,'caption_id':'rock','duration':60} for i in range(1,25)]
            inputs=[{'id':'input-'+r['song_key'],'song_key':r['song_key'],'variant_key':'1','title':r['title'],'revision':1,'updated_at':'2026-12-20'} for r in rows]
            submissions=[];reads=[]
            def records(route):
                reads.append(route.request.url)
                route.fulfill(json={'takes':rows,'next_cursor':None,'facets':{'roots':['Rock'],'variants':['1']}})
            def details(route):
                gid=route.request.url.split('/')[-2]
                row=next(r for r in rows if r['generation_id']==gid)
                route.fulfill(json={**row,'parameters':{'sampler_steps':35,'sampler_seed':str(int(row['song_key'])+100),'encoder_seed':'999999999999999999','dit':'old_dit','vae':'old_vae','text_encoder':'old_encoder','sampler':'euler','scheduler':'ddim_uniform'},'caption':'Recorded caption','lyrics':'Recorded lyrics','warnings':[],'missing':[]})
            def batches(route):
                if route.request.method=='POST':
                    submissions.append(route.request.post_data_json);route.fulfill(json={'id':submissions[-1]['id']})
                else:route.fulfill(json={'batches':[],'workers':[],'online':0,'max_submission':500})
            page.route('**/api/collaboration/library/index',lambda route:route.fulfill(json={'more':False}))
            page.route('**/api/collaboration/takes?queue=all&library=true*',records)
            page.route('**/api/collaboration/takes/*/generation-settings',details)
            page.route('**/api/cloud-generation/inputs',lambda route:route.fulfill(json={'inputs':inputs}))
            page.route('**/api/writing/caption-library',lambda route:route.fulfill(json={'captions':[]}))
            page.route('**/api/cloud-generation/batches',batches)
            page.goto(f'http://127.0.0.1:{port}/');page.locator('#loginPassword').fill('ui-test-password-only');page.get_by_role('button',name='Sign in',exact=True).click()
            page.locator('#cloudLibraryTab').click()
            expect(page.locator('.library-take')).to_have_count(24)
            page.locator('#libSearch').fill('Song')
            expect(page.locator('.library-take')).to_have_count(24)
            first=page.locator('.library-take[data-id="fixture-00000020"] input[type=checkbox]')
            second=page.locator('.library-take[data-id="fixture-00000021"] input[type=checkbox]')
            first.check();second.check()
            assert len(reads)==2
            # Export requests must use the active filter and traverse every page.
            def export_pages(route):
                from urllib.parse import urlsplit,parse_qs
                params=parse_qs(urlsplit(route.request.url).query)
                assert params['search']==['Song']
                second_page=params.get('page_cursor')==['next-page']
                route.fulfill(json={'takes':rows[12:] if second_page else rows[:12],'next_cursor':None if second_page else 'next-page'})
            page.unroute('**/api/collaboration/takes?queue=all&library=true*',records)
            page.route('**/api/collaboration/takes?queue=all&library=true*',export_pages)
            page.locator('#libExport').click()
            dialog=page.locator('.gbr-export-dialog')
            with page.expect_download() as downloaded:
                dialog.get_by_role('button',name='Export',exact=True).click()
            import csv
            with open(downloaded.value.path(),encoding='utf-8-sig',newline='') as f:
                exported=list(csv.DictReader(f))
            assert {r['generation_id'] for r in exported}=={r['generation_id'] for r in rows}
            page.unroute('**/api/collaboration/takes?queue=all&library=true*',export_pages)
            page.route('**/api/collaboration/takes?queue=all&library=true*',records)

            # Trigger the toolbar from a scrolled position without autoscroll.
            page.evaluate('window.scrollTo(0,500)')
            before=page.evaluate('window.scrollY')
            assert before>0
            page.evaluate("window.savedLibraryCard=document.querySelector('.library-take[data-id=fixture-00000020]')")
            page.locator('#libRemixSelected').evaluate('(button)=>button.click()')
            expect(page.locator('#hostedRemixCards button')).to_have_count(2)
            form=page.locator('#hostedQueueForm')
            for name in ['dit','vae','text_encoder']:expect(form.locator(f'[name={name}]')).to_have_value('')
            expect(form.locator('[name=sampler_seed]')).to_have_value('120')
            form.locator('[name=sampler_steps]').fill('42')
            page.locator('#hostedRemixCards button').nth(1).click()
            expect(form.locator('[name=sampler_steps]')).to_have_value('35')
            expect(form.locator('[name=sampler_seed]')).to_have_value('121')
            page.locator('#hostedRemixCards button').first.click()
            expect(form.locator('[name=sampler_steps]')).to_have_value('42')
            form.locator('[type=submit]').click()
            expect(form.locator('[name=sampler_seed]')).to_have_value('121')
            assert len(submissions)==1
            assert submissions[0]['input']=='input-20'
            assert submissions[0]['parameters']['sampler_steps']=='42'
            assert not {'dit','vae','text_encoder'}&submissions[0]['parameters'].keys()
            assert submissions[0]['caption_selection']=={'recording':'fixture-00000020'}
            form.locator('[type=submit]').click()
            expect(page.locator('#hostedRemixList')).to_be_hidden()
            assert len(submissions)==2
            assert submissions[1]['input']=='input-21'
            assert submissions[1]['caption_selection']=={'recording':'fixture-00000021'}
            page.locator('#cloudLibraryTab').click()
            expect(page.locator('#libSearch')).to_have_value('Song')
            expect(first).to_be_checked();expect(second).to_be_checked()
            assert len(reads)==2
            assert page.evaluate("window.savedLibraryCard===document.querySelector('.library-take[data-id=fixture-00000020]')")
            page.wait_for_function('(before)=>Math.abs(window.scrollY-before)<4',arg=before)
            assert not errors,errors
            browser.close()
    finally:
        server.should_exit=True
        thread.join(timeout=10)


@pytest.mark.parametrize('width',[1440,390])
def test_release_browser_website_and_pending_filters(cloud,tmp_path,width,monkeypatch):
    executable=os.environ.get('GBR_TEST_BROWSER')
    if not executable:pytest.skip('Set GBR_TEST_BROWSER to run the real-browser regression')
    from fastapi.responses import FileResponse, Response
    from playwright.sync_api import sync_playwright, expect
    import uvicorn
    from test_cloud import run
    from _gbr_cloud import release_catalogue
    from _gbr_cloud.codec import canonical
    from _gbr_preparation.release_catalogue import destination
    core,_=cloud
    monkeypatch.setattr(release_catalogue,'website_seed',lambda:{'public':[{'id':'legacy-unlinked','title':'Legacy website song'}]})
    bucket=Bucket()
    path,fmt=destination('public')
    run(bucket.put(path,canonical({'format':fmt,'tracks':[{'id':'gbr-unlinked','displayTitle':'New website song'}]}).encode(),'application/json'))
    public=build(tmp_path/'build')/'public'
    async def assets(path):
        f=(public/path).resolve()
        return FileResponse(f) if f.is_relative_to(public.resolve()) and f.is_file() else Response(status_code=404)
    app=create_app(core.db,core.bucket,secret='ui-test',password=password_hash('ui-test-password-only'),assets=assets,public=bucket)
    sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    server=uvicorn.Server(uvicorn.Config(app,log_level='error'))
    thread=threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=True);thread.start()
    try:
        deadline=time.monotonic()+15
        while not server.started and time.monotonic()<deadline:time.sleep(.05)
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=executable,headless=True,args=['--no-sandbox','--disable-dev-shm-usage'])
            page=browser.new_page(viewport={'width':width,'height':900},is_mobile=width<600,has_touch=width<600)
            errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
            page.goto(f'http://127.0.0.1:{port}/')
            page.locator('#loginPassword').fill('ui-test-password-only')
            page.get_by_role('button',name='Sign in',exact=True).click()
            expect(page.locator('#cloudLogin')).to_be_hidden(timeout=10000)
            if width<600:page.locator('#cloudNavToggle').click()
            page.locator('#preparationTab').click()
            expect(page.locator('#prepModeDrafts')).to_have_attribute('aria-pressed','true')
            expect(page.locator('#prepProjectCards [data-id=generation]')).to_contain_text('Pending release')
            assert page.locator('#prepTrackSidebar').evaluate("e=>getComputedStyle(e).position")=='relative'
            page.locator('#prepModePublished').click()
            expect(page.locator('#prepProjectCount')).to_contain_text('2 website releases')
            expect(page.locator('#prepProjectCards [data-id=legacy-unlinked]')).to_contain_text('No linked Studio recording')
            page.locator('#prepProjectSearch').fill('new website')
            expect(page.locator('#prepProjectCount')).to_contain_text('1 website releases')
            expect(page.locator('#prepProjectCards [data-id=gbr-unlinked]')).to_be_visible()
            assert not errors,errors
            browser.close()
    finally:
        server.should_exit=True;thread.join(timeout=10)
