"""Exercise the built Studio shell in a real browser before releasing UI changes."""
import os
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
                expect(page.locator('#cloudReviewTab')).to_be_visible()
                page.locator('#cloudReviewTab').click()
                expect(page.locator('#cloudReview')).to_be_visible()
                expect(page.locator('.cloud-review-transport #reviewPlay')).to_have_count(1)
                expect(page.locator('.cloud-review-transport #submitReview')).to_have_count(1)
                expect(page.locator('.cloud-review-transport #reviewDownload')).to_have_count(1)
                assert not errors,errors
                page.reload()
                expect(page.locator('#cloudLogin')).to_be_hidden(timeout=10000)
                expect(page.locator('#cloudReviewTab')).to_be_visible()
                assert not errors,errors
                if width==1440:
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
            page.wait_for_function("""()=>{const c=document.querySelector('.pg-wave canvas');if(!c?.width)return false;const d=c.getContext('2d').getImageData(0,0,c.width,c.height).data;for(let i=0;i<d.length;i+=4)if(d[i]===130&&d[i+1]===186&&d[i+2]===197)return true;return false;}""",timeout=10000)
            assert not errors,errors
            browser.close()
    finally:server.should_exit=True;thread.join(timeout=10)
