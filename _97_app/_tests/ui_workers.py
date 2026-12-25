"""Cloud-only worker management, with no connected desktop controller."""
import argparse
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
import uuid

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT),str(ROOT/'_97_app'),str(Path(__file__).parent)]
from test_cloud import cloud,device,run,Bucket
from _gbr_cloud.api import create_app
from _gbr_cloud.auth import password_hash
from _gbr_cloud.client import Client
from _gbr_cloud.hosted_generation import music_workflow
from cloud_commands import build


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--browser',required=True);args=parser.parse_args()
    from fastapi.responses import FileResponse,Response
    from playwright.sync_api import sync_playwright,expect
    import uvicorn
    with tempfile.TemporaryDirectory() as temporary:
        folder=Path(temporary);fixture=cloud.__wrapped__(folder);core,_=next(fixture)
        worker,token=device(core,'RunPod A40')
        old,_=device(core,'RunPod old')
        run(core.db.batch([('UPDATE gbr_cloud_devices SET last_seen=0 WHERE id=?',(old,))]))
        run(core.db.batch([("INSERT INTO publishing_selection(generation_id,status,updated_at) VALUES('generation','published','2026-12-19') ON CONFLICT(generation_id) DO UPDATE SET status='published'",())]))
        run(core.db.batch([("INSERT OR IGNORE INTO gbr_cloud_review_takes(generation_id,song_key,created_at) VALUES('generation','999','2026-12-20')",())]))
        public=build(folder/'build')/'public'
        async def assets(path):
            file=(public/path).resolve()
            return FileResponse(file) if file.is_relative_to(public.resolve()) and file.is_file() else Response(status_code=404)
        app=create_app(core.db,core.bucket,secret='ui-test',password=password_hash('ui-test-password-only'),assets=assets,public=Bucket())
        sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=port,log_level='error',loop='asyncio'))
        thread=threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=True);thread.start()
        try:
            deadline=time.monotonic()+10
            while not server.started and time.monotonic()<deadline:time.sleep(.05)
            assert server.started
            url=f'http://127.0.0.1:{port}'
            pod=Client(url,token)
            info={'gpu':'NVIDIA A40','parameter_schema':2,'workflow_sha256':music_workflow()['sha256']}
            assert pod.request('/api/cloud-generation/claim',info)['job'] is None
            pod.request('/api/cloud-generation/inventory',{'status':'ready','reachable':True,'version':'QA','models':{'Text encoders':['minimax-test.safetensors']},'reason':'Required models detected'})
            with sync_playwright() as pw:
                browser=pw.chromium.launch(executable_path=args.browser,headless=True,args=['--no-sandbox','--disable-dev-shm-usage'])
                page=browser.new_page(viewport={'width':1440,'height':900},service_workers='block');errors=[]
                page.on('pageerror',lambda error:errors.append(str(error)));page.on('dialog',lambda dialog:dialog.accept())
                page.goto(url);page.locator('#loginPassword').fill('ui-test-password-only');page.locator('#loginForm button').click()
                page.locator('#workersButton').click()
                workspace=page.locator('#cloudWorkersDialog')
                expect(workspace).to_be_visible()
                expect(workspace.get_by_role('row').filter(has_text='RunPod old')).to_have_count(0)
                device_row=workspace.locator('#cloudWorkerOverview').get_by_role('row').filter(has_text='RunPod A40')
                expect(device_row).to_be_visible()
                expect(device_row).to_contain_text('minimax-test.safetensors')
                # Dedication now uses the independent capability switches.
                device_row.get_by_label('RunPod A40 · Audio render',exact=True).uncheck()
                expect(device_row.get_by_label('RunPod A40 · Audio render',exact=True)).not_to_be_checked()
                expect(device_row.get_by_label('RunPod A40 · Studio music',exact=True)).to_be_checked()
                if device_row.get_by_label('RunPod A40 · Test Bench',exact=True).count():
                    device_row.get_by_label('RunPod A40 · Test Bench',exact=True).uncheck()
                    expect(device_row.get_by_label('RunPod A40 · Test Bench',exact=True)).not_to_be_checked()
                device_row.get_by_label('Enable RunPod A40').uncheck()
                expect(device_row).to_contain_text('Disabled')
                device_row.get_by_label('Enable RunPod A40').check()
                expect(device_row).not_to_contain_text('Disabled')
                page.locator('#cloudGenerationTab').click()
                input_id=page.evaluate("""async()=>{const r=await fetch('/api/cloud-generation/inputs',{method:'POST',headers:{'Content-Type':'application/json','X-GBR-Request':'1'},body:JSON.stringify({title:'Worker browser test',caption:'Guitar',lyrics:'Verse',style:'Rock',expected_revision:0})});return (await r.json()).id;}""")
                batch=uuid.uuid4().hex
                assert page.evaluate("""async([id,batch])=>{const r=await fetch('/api/cloud-generation/batches',{method:'POST',headers:{'Content-Type':'application/json','X-GBR-Request':'1'},body:JSON.stringify({id:batch,input:id,revision:1,repetitions:2})});return r.ok;}""",[input_id,batch])
                page.locator('#schedulerButton').click()
                workspace=page.locator('#cloudScheduler')
                workspace.get_by_label('Job status').select_option('')
                job=workspace.locator('#cloudWorkerJobs').get_by_role('row').filter(has_text='Worker browser test').first
                expect(job).to_contain_text('waiting',timeout=15000)
                job.get_by_label('Assign',exact=False).select_option(worker)
                expect(job.get_by_label('Assign',exact=False)).to_have_value(worker)
                active=pod.request('/api/cloud-generation/claim',info)['job']
                pod.request('/api/cloud-generation/jobs/'+active['run_id']+'/progress',{'progress':{'phase':'comfy_generating','step':12,'steps':30}},headers={'X-GBR-Lease':active['lease']})
                active_row=workspace.locator('[data-job-key="cloud|'+active['run_id']+'"]')
                expect(active_row).to_contain_text('12 / 30 steps',timeout=12000)
                active_row.get_by_role('button',name='Cancel',exact=True).click()
                expect(active_row).to_contain_text('cancelled')
                expect(active_row.get_by_role('button',name='Cancel',exact=True)).to_have_count(0)
                queued=workspace.locator('#cloudWorkerJobs').get_by_role('row').filter(has_text='Worker browser test')
                expect(queued).to_have_count(2)
                # A transient API failure must retain known jobs without allowing stale actions.
                page.route('**/api/cloud/worker-queue',lambda route:route.fulfill(status=500,content_type='application/json',body='{}'))
                workspace.get_by_role('button',name='Refresh jobs').click()
                expect(workspace.locator('#cloudWorkerJobs')).to_contain_text('Queue refresh failed')
                expect(queued).to_have_count(2)
                expect(workspace.get_by_role('button',name='Cancel all',exact=True)).to_be_disabled()
                page.unroute('**/api/cloud/worker-queue')
                workspace.get_by_role('button',name='Refresh jobs').click()
                expect(workspace.get_by_role('button',name='Cancel all',exact=True)).to_be_enabled()
                workspace.get_by_label('Select all visible cancellable jobs').check()
                workspace.get_by_role('button',name='Cancel selected',exact=True).click()
                expect(queued).to_have_count(2)
                workspace.get_by_label('Job status').select_option('active')
                expect(queued).to_have_count(0)
                workspace.get_by_label('Job status').select_option('cancelled')
                expect(queued).to_have_count(2)
                workspace.get_by_label('Job status').select_option('')
                page.locator('#cloudWritingTab').click()
                page.locator('#writingCaptionsTab').click()
                expect(page.locator('#cloudCaptionDesigner')).to_be_visible()
                page.locator('#captionClear').click()
                page.locator('#captionCluster').select_option('Hip-Hop & Rap')
                expect(page.locator('#captionComponents')).to_be_visible()
                page.locator('#writingLyricsTab').click()
                if not page.locator('#hostedWritingLibraryPane').is_visible():
                    page.locator('#hostedWritingLibraryToggle').click()
                page.locator('#hostedWritingLibrary [data-id="'+input_id+'"]').click()
                expect(page.locator('#hostedWritingRevision')).to_have_value('1')
                expect(page.locator('#hostedWritingForm textarea[name=lyrics]')).to_have_value('Verse')
                page.locator('#hostedWritingForm textarea[name=lyrics]').fill('An unsaved draft')
                page.locator('#writingCaptionsTab').click()
                expect(page.locator('#captionCluster')).to_have_value('Hip-Hop & Rap')
                page.locator('#writingLyricsTab').click()
                expect(page.locator('#hostedWritingForm textarea[name=lyrics]')).to_have_value('An unsaved draft')
                page.locator('#hostedSaveLyrics').click()
                expect(page.locator('#hostedWritingStatus')).to_contain_text('Saved revision 2.')
                page.locator('#hostedWritingRevision').select_option('1')
                expect(page.locator('#hostedWritingForm textarea[name=lyrics]')).to_have_value('Verse')
                if not page.locator('#hostedWritingLibraryPane').is_visible():
                    page.locator('#hostedWritingLibraryToggle').click()
                page.locator('#hostedWritingLibrary [data-id="'+input_id+'"]').click()
                expect(page.locator('#hostedWritingForm textarea[name=lyrics]')).to_have_value('An unsaved draft')
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                page.locator('#cloudGenerationTab').click()
                page.locator('#generationStudio').click()
                expect(page.locator('#hostedTrackBrowser')).to_be_visible()
                expect(page.locator('#hostedCaptionBrowser')).to_be_visible()
                assert page.locator('#hostedQueueForm details').count()==0
                assert {'alphabetical','caption','shuffle','newest','oldest','selection','album','filename'}==set(page.locator('#hostedQueueForm select[name=order] option').evaluate_all('nodes=>nodes.map(n=>n.value)'))
                page.locator('#hostedTrackAge').select_option('1')
                expect(page.locator('#hostedTrackTable')).to_contain_text('Worker browser test')
                page.locator('#hostedCaptionSearch').fill('UK Drill')
                expect(page.locator('#hostedCaptionTable')).to_contain_text('UK Drill')
                page.locator('#hostedTrackTable .generation-card').first.click()
                page.locator('#hostedCaptionTable .generation-card').first.click()
                expect(page.locator('#hostedPlanCount')).to_have_text('1 takes')
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                page.locator('#generationBench').click()
                page.locator('#benchInput').select_option(input_id)
                expect(page.locator('#cloudBench [data-field=lyrics]')).to_have_value('An unsaved draft')
                page.locator('#cloudBench [data-field=lyrics]').fill('A short trial')
                page.locator('#benchQueue').click()
                expect(page.locator('#benchTrials')).to_contain_text('queued')
                expect(page.locator('#benchDiff ins')).to_have_text(['A','short','trial'])
                expect(page.locator('#benchDiff del')).to_have_text(['An','unsaved','draft'])
                page.locator('#cloudLibraryTab').click()
                expect(page.locator('#libResults')).to_contain_text('Example')
                page.locator('#libResults').get_by_role('button',name='Generation details',exact=True).click()
                expect(page.locator('.library-generation-details')).to_contain_text('Generation parameters')
                expect(page.locator('.library-take-title')).not_to_contain_text('Take 1')
                page.locator('#libResults').get_by_role('button',name='Remix',exact=True).click()
                expect(page.locator('#cloudGenerationStudio')).to_be_visible()
                expect(page.locator('#hostedRecordedSource')).to_be_visible()
                expect(page.locator('#hostedRecordedTitle')).to_contain_text('Example')
                page.locator('#cloudLibraryTab').click()
                page.locator('#libResults').get_by_role('button',name='Download',exact=True).click()
                expect(page.get_by_role('dialog')).to_contain_text('Original audio')
                page.get_by_role('button',name='Close',exact=True).click()
                page.locator('#preparationTab').click()
                page.locator('#prepModePublished').click()
                expect(page.locator('#prepTrackSidebar')).to_be_visible()
                expect(page.locator('#prepProjectCards button[data-id]')).to_have_count(1)
                page.locator('#prepProjectCards button[data-id]').first.click()
                expect(page.locator('#workbenchTab-lyrics')).to_be_visible()
                expect(page.locator('#songAlign')).to_be_visible()
                page.locator('.workbench-primary [data-mode=details]').click()
                expect(page.locator('#workbenchTab-details')).to_be_visible()
                page.locator('.workbench-primary [data-mode=publish]').click()
                expect(page.locator('#prepRetire')).to_be_visible()
                page.locator('#prepBackLibrary').click()
                expect(page.locator('#prepTrackSidebar')).to_be_visible()
                page.locator('#workersButton').click()
                page.set_viewport_size({'width':390,'height':844})
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                assert not errors,errors
                browser.close()
        finally:server.should_exit=True;thread.join(timeout=5);fixture.close()
    print('Cloud worker page, dedication, live progress, cancellation and mobile passed.')


if __name__=='__main__':main()
