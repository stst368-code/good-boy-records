"""Use the hosted app shell and real shared APIs on desktop/mobile, including offline saves."""
import argparse
from array import array
from copy import deepcopy
import io
import math
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
import wave

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'_97_app'),str(Path(__file__).parent),str(ROOT/'_04_preparation/_tests')]
import timeline_ui as ui
from test_cloud import cloud,run,save,device,Bucket
from _gbr_cloud.api import create_app
from _gbr_cloud.auth import password_hash
from _gbr_cloud.client import Client
from _gbr_cloud.hosted_generation import music_workflow
from cloud_commands import build


def scrub_waveform(page,mobile):
    """Real mouse/touch drags schedule non-silent Web Audio at the drag rate."""
    page.locator('#songTimeline').scroll_into_view_if_needed()
    page.locator('#songPlay').click()
    page.wait_for_function("()=>document.getElementById('songPlay').textContent.includes('Pause')")
    page.locator('#songPlay').click()
    canvas=page.locator('#songTimeline');canvas.evaluate("c=>c.scrollIntoView({block:'center',behavior:'instant'})")
    start,span=ui.view(page);rect=canvas.bounding_box()
    height=float(canvas.get_attribute('data-logical-height'));music_y=(30+float(canvas.get_attribute('data-music-bottom')))/2
    def point(at):return {'x':rect['x']+90+(rect['width']-100)*(at-start)/span,'y':rect['y']+music_y*rect['height']/height}
    session=page.context.new_cdp_session(page) if mobile else None
    def send(kind,at):
        pos=point(at)
        if session:session.send('Input.dispatchTouchEvent',{'type':kind,'touchPoints':[] if kind=='touchEnd' else [dict(pos,id=1)]})
        elif kind=='touchStart':page.mouse.move(**pos);page.mouse.down()
        elif kind=='touchMove':page.mouse.move(**pos)
        else:page.mouse.up()
    rates=[]
    try:
        for first,last,seconds in [(.3,.4,.3),(.4,3.4,.08),(3.4,.9,.12)]:
            # Resolve the rectangle after each gesture; a mobile browser
            # can shift the viewport while the player controls change.
            canvas.evaluate("c=>c.scrollIntoView({block:'center',behavior:'instant'})")
            # Touch coordinates use Chromium's composited viewport, which
            # can lag the DOM after scrolling/rotation. Wait for two paints
            # and the element to stop moving before issuing physical input.
            canvas.evaluate("c=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))")
            page.wait_for_timeout(120)
            # Responsive layout can still resize after scrolling or rotating.
            rect=page.wait_for_function("""({first,start,span,musicY,height})=>{
                const c=document.getElementById('songTimeline'),r=c.getBoundingClientRect();
                const x=r.x+90+(r.width-100)*(first-start)/span,y=r.y+musicY*r.height/height;
                return document.elementFromPoint(x,y)===c?{x:r.x-(visualViewport?.offsetLeft||0),y:r.y-(visualViewport?.offsetTop||0),width:r.width,height:r.height}:null;
            }""",arg={'first':first,'start':start,'span':span,'musicY':music_y,'height':height}).json_value()

            send('touchStart',first)
            page.wait_for_function("()=>document.getElementById('songTimeline').dataset.scrubbing==='true'")
            for step in range(1,9):
                page.wait_for_timeout(seconds/8*1000);send('touchMove',first+(last-first)*step/8)
            rates.append(float(canvas.get_attribute('data-scrub-rate')))
            page.wait_for_timeout(150)
            assert page.evaluate('window.scrubProbe.context.currentTime>=Math.max(...window.scrubProbe.fragments.map(f=>f.until))')
            send('touchEnd',last)
            assert canvas.get_attribute('data-scrubbing') is None
    finally:
        if session:session.detach()
    assert 0<rates[0]<1 and rates[1]>1 and rates[2]<0,rates
    assert abs(float(page.locator('#songClock').get_attribute('data-time'))-.9)<.025
    assert page.evaluate('window.scrubProbe.fragments.some(f=>f.energy>.001)')
    assert page.locator('#songPlay').get_attribute('aria-label')=='Play song'


def navigate(page,selector):
    target=page.locator(selector)
    if not target.is_visible():
        page.locator('#cloudNavToggle').click()
    target.click()


def main():
    from fastapi.responses import FileResponse,Response
    import uvicorn
    from playwright.sync_api import expect, sync_playwright
    parser=argparse.ArgumentParser();parser.add_argument('--browser',required=True);parser.add_argument('--width',type=int,default=1440)
    parser.add_argument('--height',type=int,default=1050);parser.add_argument('--touch',action='store_true');parser.add_argument('--screenshots',type=Path)
    args=parser.parse_args();errors=[];failed=[]
    with tempfile.TemporaryDirectory(prefix='gbr-cloud-ui-') as temporary:
        audio=io.BytesIO()
        with wave.open(audio,'wb') as wav:
            tone=array('h',(int(6000*math.sin(2*math.pi*220*(i//2)/48000)) for i in range(4800*2)))
            wav.setnchannels(2);wav.setsampwidth(2);wav.setframerate(48000);wav.writeframes(tone.tobytes()*100)
        folder=Path(temporary);fixture=cloud.__wrapped__(folder,audio_bytes=audio.getvalue());core,source_payload=next(fixture);save(core)
        core.db.connection.execute("INSERT INTO generations(id,audio_id,song_id,metadata_key,original_filename,original_directory,created_at) SELECT 'waiting-upload',audio_id,song_id,'waiting-meta',original_filename,original_directory,created_at FROM generations WHERE id='generation'")
        core.db.connection.execute("INSERT INTO publishing_selection(generation_id,status,updated_at) VALUES('waiting-upload','selected','2026-12-07T00:00:00Z')");core.db.connection.commit()
        payload=deepcopy(source_payload)
        payload['recording'].update(generation_id='ready-bookmark',title='Ready bookmark')
        core.db.connection.execute("""INSERT INTO generations(id,audio_id,song_id,metadata_key,original_filename,original_directory,created_at)
            SELECT 'ready-bookmark',audio_id,song_id,'ready-bookmark-meta',original_filename,original_directory,created_at FROM generations WHERE id='generation'""")
        core.db.connection.commit()
        run(core.ingest(payload,bookmark=True))
        run(core.db.batch([("INSERT INTO gbr_cloud_review_takes VALUES('ready-bookmark','11',0,'2026-12-17T00:00:00Z')",())]))
        other=deepcopy(payload)
        other['recording'].update(generation_id='another-take',title='Another take')
        other['yaml']['metadata']['caption']='Original caption for Another take'
        # Distinct synthetic recordings must not be deduplicated by the review queue.
        core.db.connection.execute("""INSERT INTO audio(id,pcm_sha256,duration,sample_rate,channels,created_at)
            SELECT 'another-audio',?,duration,sample_rate,channels,created_at FROM audio WHERE id='audio'""",('d'*64,))
        other['recording']['audio_id']='another-audio'
        core.db.connection.execute("""INSERT INTO generations(id,audio_id,song_id,metadata_key,original_filename,original_directory,created_at)
            SELECT 'another-take','another-audio',song_id,'another-take-meta',original_filename,original_directory,created_at FROM generations WHERE id='generation'""")
        core.db.connection.commit()
        run(core.ingest(other))
        recording=run(core.project('ready-bookmark'))
        saved_bookmark=run(core.save_project('ready-bookmark',{'parent_revision_id':recording['revision_id'],'source_sha256':recording['source_sha256'],
            'input_artifact_id':None,'project':recording['project']}))
        identifier,token=device(core,low=True)
        second,second_token=device(core,'Dorne',low=True)
        public=build(folder/'build')/'public'
        async def assets(path):
            file=(public/path).resolve()
            if not file.is_relative_to(public.resolve()) or not file.is_file():return Response(status_code=404)
            return FileResponse(file)
        app=create_app(core.db,core.bucket,secret='ui-test',password=password_hash('ui-test-password-only'),assets=assets,public=Bucket())
        sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=port,log_level='error',loop='asyncio'))
        thread=threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=True);thread.start()
        try:
            until=time.monotonic()+15
            while not server.started and time.monotonic()<until:time.sleep(.05)
            assert server.started
            transport=Client(f'http://127.0.0.1:{port}',token)
            second_transport=Client(f'http://127.0.0.1:{port}',second_token)
            with sync_playwright() as pw:
                browser=pw.chromium.launch(executable_path=args.browser,headless=True,args=['--no-sandbox','--disable-dev-shm-usage'])
                mobile=args.touch or args.width<=760
                context=browser.new_context(viewport={'width':args.width,'height':args.height},has_touch=mobile,is_mobile=mobile)
                context.add_init_script('''
window.scrubProbe={fragments:[],context:null};
const create=AudioContext.prototype.createBufferSource;
AudioContext.prototype.createBufferSource=function(...args){
 const context=this,node=create.apply(this,args),start=node.start;
 node.start=function(...params){
  if(document.getElementById('songTimeline')?.dataset.scrubbing==='true'){
   scrubProbe.context=context;const samples=node.buffer.getChannelData(0);
   scrubProbe.fragments.push({rate:node.playbackRate.value,until:params[0]+node.buffer.duration/node.playbackRate.value,energy:samples.reduce((sum,n)=>sum+Math.abs(n),0)/samples.length});
  }
  return start.apply(this,params);
 };return node;
};
''')
                page=context.new_page();page.on('pageerror',lambda error:errors.append(str(error)))
                page.on('response',lambda response:failed.append((response.status,response.url)) if response.status>=400 and not response.url.endswith(('/api/cloud/session','/api/cloud/selection/ready-bookmark')) else None)
                page.goto(f'http://127.0.0.1:{port}')
                page.locator('#loginPassword').fill('ui-test-password-only');page.locator('#loginForm button').click()
                try:page.wait_for_function("()=>document.getElementById('songSaveState')?.textContent.startsWith('Saved')")
                except Exception:
                    print({'errors':errors,'requests':failed,'toast':page.locator('#toast').all_text_contents(),'login':page.locator('#loginMessage').all_text_contents()},flush=True);raise
                assert page.locator('#songTimeline').is_visible()
                assert page.locator('#songLyricPreview').is_visible()
                assert page.locator('#prepPairWorker').is_hidden()
                # Search the bounded catalogue without changing the active recording.
                if not page.locator('#prepTrackSidebar').is_visible():page.locator('#prepTrackPicker').click()
                page.locator('#prepProjectSearch').fill('waiting-upload')
                expect(page.locator('#prepProjectCards [data-id=waiting-upload]')).to_have_count(1)
                expect(page.locator('#prepProjectCards [data-id=generation]')).to_have_count(0)
                expect(page.locator('#prepProjectCount')).to_have_text('1 loaded matching recordings')
                assert page.locator('#prepTrackPicker').inner_text().endswith('Example')
                page.locator('#prepProjectSearch').fill('')
                expect(page.locator('#prepProjectCards [data-id=generation]')).to_have_count(1)
                page.locator('#prepPickerClose').click()
                page.locator('.workbench-primary [data-mode=publish]').click()
                expect(page.locator('#prepReadiness')).to_contain_text('Render and select a master')
                expect(page.locator('#prepReadiness')).to_contain_text('Timeline saved')
                expect(page.locator('#prepListingFields')).to_contain_text('Example')
                name=page.locator('#prepListingNameInput')
                name.fill('Release test title')
                if mobile:ui.tap(page,page.locator('#prepListingNameSave'))
                else:page.locator('#prepListingNameSave').click()
                expect(page.locator('#prepListingFields')).to_contain_text('Release test title')
                expect(name).to_have_value('Release test title')
                name.fill('')
                expect(page.locator('#prepListingNameSave')).to_be_enabled()
                name.press('Enter')
                expect(page.locator('#prepListingFields')).not_to_contain_text('Release test title')
                # Readiness links navigate to the existing controls without
                # submitting a render or changing the recording.
                page.locator('#prepReadiness').get_by_role('button',name='Open controls: Render and select a master',exact=False).click()
                expect(page.locator('#preparationView')).to_have_attribute('data-prep-mode','master')
                page.locator('.workbench-primary [data-mode=publish]').click()
                navigate(page,'#cloudReviewTab')
                navigate(page,'#preparationTab')
                expect(page.locator('#preparationView')).to_have_attribute('data-prep-mode','publish')
                expect(page.locator('#prepTrackSidebar')).to_be_hidden()
                expect(page.locator('#prepProject')).to_have_value('generation')
                page.locator('#prepModePublished').click()
                expect(page.locator('#prepModePublished')).to_have_attribute('aria-pressed','true')
                expect(page.locator('#prepTrackSidebar')).to_be_visible()
                page.locator('#prepProjectSearch').fill('published only')
                if mobile:page.locator('#prepPickerClose').click()
                page.locator('#prepModeDrafts').click()
                expect(page.locator('#prepModeDrafts')).to_have_attribute('aria-pressed','true')
                expect(page.locator('#prepProjectSearch')).to_have_value('')
                expect(page.locator('#prepProject')).to_have_value('generation')
                expect(page.locator('#preparationView')).to_have_attribute('data-prep-mode','publish')
                page.locator('.workbench-primary [data-mode=edit]').click()
                # Preparation opens its recording browser by default. Close
                # it before interacting with the timeline underneath it.
                if page.locator('#prepTrackSidebar').is_visible():
                    page.locator('#prepPickerClose').click()
                assert page.locator('#prepTrackSidebar').is_hidden()
                page.locator('#workbenchTab-lyrics').click()
                assert page.locator('.song-lyric-rail,#songRangeStart,#songBack,#songLoop').count()==0
                if mobile:
                    assert page.locator('#songTimeline').bounding_box()['width']>=args.width-45
                    # Same player, two synchronized controllers, and no lyric list.
                    ui.set_speed(page,25,bottom=True)
                    assert page.locator('#songSpeed').get_attribute('aria-valuetext')=='25%'
                    page.locator('#songPlayBottom').click()
                    page.wait_for_function("()=>document.getElementById('songPlay').textContent.includes('Pause')")
                    initial=float(page.locator('#songClock').get_attribute('data-time'));page.wait_for_timeout(300)
                    assert float(page.locator('#songClock').get_attribute('data-time'))>initial
                    page.locator('#songPlay').click()
                    page.wait_for_function("()=>document.getElementById('songPlayBottom').textContent.includes('Play')")
                    ui.set_speed(page,100)
                    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
                    if args.screenshots:
                        args.screenshots.mkdir(parents=True,exist_ok=True)
                        page.locator('#songTimeline').scroll_into_view_if_needed()
                        page.screenshot(path=str(args.screenshots/f'mobile-lyrics-{args.width}x{args.height}.png'))
                page.locator('#songFit').click()
                scrub_waveform(page,mobile)
                # Double-clicking or double-tapping selects the word without changing timing.
                first=ui.occurrence(page,0)
                before_word=ui.project(page)['words'][0]
                position=ui.relative_point(page,(first['start']+first['end'])/2)
                if mobile:
                    for _ in range(2):ui.tap(page,page.locator('#songTimeline'),position)
                else:page.locator('#songTimeline').dblclick(position=position)
                assert page.locator('#songInlineWords').count()==0
                assert ui.project(page)['words'][0]==before_word
                ui.pick_word(page,0)
                part=page.locator('#songInspector [data-word-parts]')
                part.fill('Hello');part.press('Enter')
                corrected=ui.project(page)['words'][0]
                assert corrected['text']=='Hello' and (corrected['start'],corrected['end'])==(before_word['start'],before_word['end'])
                page.locator('#songUndo').click()
                assert ui.project(page)['words'][0]==before_word
                part.click();part.press('Home');part.press('ArrowRight');part.press('ArrowRight')
                separator=page.get_by_role('button',name='Insert emphasis separator',exact=True)
                if mobile:separator.tap()
                else:separator.click()
                assert part.input_value()=='he|llo' and part.evaluate('e=>document.activeElement===e&&e.selectionStart===3')
                assert len(ui.project(page)['words'][0]['parts'])==2
                ui.retime(page,0,start=.15)
                if not mobile:
                    page.locator('#songTimeline').evaluate("""canvas=>{
                        const ctx=canvas.getContext('2d');let path=[];
                        for(const name of ['beginPath','moveTo','lineTo','stroke']){
                            const original=ctx[name].bind(ctx);
                            ctx[name]=(...args)=>{
                                if(name==='beginPath')path=[];
                                if(name==='moveTo'||name==='lineTo')path.push(args);
                                if(name==='stroke'&&ctx.strokeStyle==='#ffd079'&&path.length===4)window.wordGuide=path.slice();
                                return original(...args);
                            };
                        }
                    }""")
                    word=ui.occurrence(page,0);middle=(word['start']+word['end'])/2
                    left=ui.point(page,middle);right=ui.point(page,middle+.1)
                    page.mouse.move(**left);page.mouse.down();page.mouse.move(**right,steps=5);page.mouse.up()
                    guide=page.evaluate('window.wordGuide')
                    assert guide and guide[0][0]==guide[1][0]<guide[2][0]==guide[3][0]
                    assert guide[1][1]==guide[2][1]<guide[0][1]==guide[3][1]
                    page.locator('#songUndo').click()
                word=ui.pick_word(page,0)
                page.locator('#workbenchTab-lyrics').click();page.locator('#songWordLight').click()
                cue=ui.project(page)['lighting']['cues'][-1]
                assert abs(cue['at']-word['start'])<1e-8 and abs(cue['at']+cue['duration']-word['end'])<1e-8
                page.locator('#songSave').click()
                page.wait_for_function("()=>document.getElementById('songSaveState')?.textContent.startsWith('Saved')")
                saved=transport.request('/api/preparation/projects/generation/song-project');assert abs(saved['project']['words'][0]['start']-.15)<.001
                page.locator('#songMaster').click()
                page.get_by_role('button',name='Defer · manual start',exact=True).click()
                page.wait_for_function("()=>document.getElementById('toast')?.textContent.includes('queued')||document.getElementById('songSaveState')?.textContent.startsWith('Saved')")
                until=time.monotonic()+10
                while not transport.request('/api/preparation/processing')['waiting'] and time.monotonic()<until:time.sleep(.05)
                assert transport.request('/api/preparation/processing')['waiting']==1 and transport.request('/api/cloud/claim',{})['task'] is None
                page.locator('#activityButton').click();page.locator('#activityDialog').get_by_text('Deferred — manual start required',exact=True).wait_for()
                page.locator('#activityDialog [aria-label="Close activity"]').click()
                second_transport.request('/api/cloud/heartbeat',{'capabilities':['audio_render'],'memory_available_bytes':8*2**30,
                    'scratch_available_bytes':32*2**30,'audio_realtime_factor':2})
                navigate(page,'#workersButton');page.locator('#cloudWorkersDialog').wait_for(state='visible')
                capability=page.locator('tr').filter(has_text='Dorne').get_by_role('checkbox',name='Dorne · Audio render')
                capability.wait_for();assert capability.is_checked()
                navigate(page,'#schedulerButton')
                job=page.locator('#cloudWorkerJobs').get_by_role('row').filter(has_text='Mix master')
                job.get_by_role('checkbox',name='Select Example').check()
                page.get_by_label('Selected jobs priority').select_option('2')
                page.get_by_role('button',name='Apply priority',exact=True).click()
                page.locator('#cloudWorkerJobs').get_by_text('Priority applied to selected waiting jobs.',exact=True).wait_for()
                if mobile:job.get_by_label('Assign',exact=False).select_option(second)
                else:job.get_by_role('rowheader').drag_to(page.locator('.worker-drop-targets').get_by_role('button',name='Dorne',exact=True))
                page.locator('#cloudWorkerJobs').get_by_text('Job updated.',exact=True).wait_for()
                queued=transport.request('/api/cloud/worker-queue')['jobs'][0]
                assert queued['priority']==2 and queued['target_worker_id']==second
                navigate(page,'#preparationTab')
                navigate(page,'#cloudSettings');page.locator('#cloudDictionary').click()
                page.locator('#censorshipDialog').wait_for();page.locator('#censorshipDialog [data-close]').click()
                page.locator('#cloudDeviceDialog [data-close]').click()
                # Download once, then reopen the complete editor with no network.
                navigate(page,'#cloudSettings');page.locator('#cloudOfflineDownload').click()
                page.wait_for_function("()=>document.getElementById('toast')?.textContent.includes('downloaded for offline')")
                context.set_offline(True)
                page.reload()
                page.wait_for_function("()=>document.getElementById('songSaveState')?.textContent.startsWith('Saved')")
                assert page.locator('#songTimeline').is_visible()
                if not page.locator('#prepTrackSidebar').is_visible():page.locator('#prepTrackPicker').click()
                page.locator('#prepProjectSearch').fill('not-a-downloaded-recording')
                expect(page.locator('#prepProjectCards [data-id=generation]')).to_have_count(0)
                page.locator('#prepProjectSearch').fill('generation')
                expect(page.locator('#prepProjectCards [data-id=generation]')).to_have_count(1)
                page.locator('#prepProjectSearch').fill('')
                if page.locator('#prepTrackSidebar').is_visible():
                    page.locator('#prepPickerClose').click()
                page.locator('#workbenchTab-lyrics').click()
                page.locator('#songFit').click();scrub_waveform(page,mobile)
                ui.retime(page,0,start=.2,project_data=saved['project'])
                page.locator('#songSave').click();page.wait_for_function("()=>document.getElementById('songSaveState').textContent.includes('Offline')")
                assert page.evaluate("Object.keys(JSON.parse(localStorage.getItem('gbr-cloud-outbox'))).length")==1
                # Keep editing after queuing the offline version. Its later
                # acknowledgement advances the save base without losing edits.
                ui.retime(page,0,end=1.2)
                context.set_offline(False)
                try:page.wait_for_function("()=>Object.keys(JSON.parse(localStorage.getItem('gbr-cloud-outbox'))).length===0")
                except Exception:
                    pending=page.evaluate("Object.fromEntries(Object.entries(JSON.parse(localStorage.getItem('gbr-cloud-outbox'))).map(([path,body])=>[path,{parent:body.parent_revision_id,source:body.source_sha256}]))")
                    print({'pending':pending,'online':page.evaluate('navigator.onLine'),'server_revision':transport.request('/api/preparation/projects/generation/song-project')['revision_id'],'toast':page.locator('#toast').all_text_contents(),'failed':failed,'errors':errors},flush=True);raise
                assert abs(ui.project(page)['words'][0]['end']-1.2)<.026
                page.locator('#songSave').click()
                page.wait_for_function("()=>document.getElementById('songSaveState').textContent.startsWith('Saved')")
                assert abs(transport.request('/api/preparation/projects/generation/song-project')['project']['words'][0]['start']-.2)<.001
                assert abs(transport.request('/api/preparation/projects/generation/song-project')['project']['words'][0]['end']-1.2)<.026
                if mobile:
                    # Selecting a recording not uploaded yet must not leave the
                    # previous recording's floating play/save controls active.
                    if not page.locator('#prepTrackSidebar').is_visible():page.locator('#prepTrackPicker').click()
                    page.locator('#prepProjectCards [data-id=waiting-upload]').click()
                    page.locator('#prepWorkspace').wait_for(state='hidden')
                    assert page.locator('#songPlay').is_hidden() and page.locator('#songSave').is_hidden()
                    page.locator('#prepProjectCards [data-id=generation]').click()
                    page.locator('#prepWorkspace').wait_for(state='visible')
                    page.wait_for_function("()=>!document.getElementById('prepWorkspace').inert")
                    assert page.locator('#songPlay').is_visible()
                # The Activity shortcut can open a private master while the flag filter is on.
                second_transport.request('/api/cloud/heartbeat',{'capabilities':['audio_render'],'memory_available_bytes':8*2**30,'scratch_available_bytes':32*2**30})
                master=second_transport.request('/api/preparation/projects/ready-bookmark/jobs',{'kind':'mix_master','song_project_id':saved_bookmark['revision_id'],'target_device_id':second})
                task=second_transport.request('/api/cloud/claim',{})['task']
                assert task and task['id']==master['id']
                second_transport.request('/api/cloud/tasks/'+task['id']+'/complete',{'lease':task['lease'],
                    'assets':[{'kind':'master_candidate','sha256':payload['source']['sha256'],'size':payload['source']['size']}]})
                assert page.locator('#prepFlaggedOnly').is_checked()
                page.locator('#activityButton').click()
                page.get_by_role('button',name='Open master',exact=True).click()
                page.locator('#prepFlagForPublishing').wait_for(state='visible')
                assert page.locator('#prepProject').input_value()=='ready-bookmark'
                assert page.locator('#songMasterChoice').input_value()==master['id']+'-0'
                assert page.locator('#prepComplete').is_hidden()
                page.locator('#prepFlagForPublishing').click()
                expect(page.locator('#toast')).to_contain_text('Save all four ratings')
                assert page.locator('#prepComplete').is_hidden()
                assert not transport.request('/api/preparation/projects?published=true')['projects']
                navigate(page,'#cloudSettings')
                page.locator('#cloudTeamButton').click()
                team=page.locator('#cloudTeamDialog')
                page.wait_for_function("()=>Array.from(document.getElementById('teamTrack').options).some(o=>o.value==='11')")
                team.get_by_label('Username').fill('reviewer')
                team.get_by_label('Display name').fill('Reviewer')
                team.get_by_label('Assign track').select_option('11')
                team.get_by_role('button',name='Add track',exact=True).click()
                team.get_by_role('button',name='Save account').click()
                team.get_by_role('button',name='Create setup link').click()
                page.wait_for_function("()=>document.getElementById('teamLink').value.includes('#setup=reviewer')")
                link=team.get_by_label('Private setup link').input_value()
                team.get_by_role('button',name='Close',exact=True).click()
                core.db.connection.execute("INSERT INTO gbr_cloud_review_takes VALUES('another-take','11',0,'2026-12-17T00:00:00Z')")
                core.db.connection.commit()
                navigate(page,'#cloudReviewTab')
                page.locator('#jumpQueue').wait_for(state='attached')
                if page.locator('#jumpQueue').is_visible():
                    page.locator('#jumpQueue').click()
                another=page.locator('#queueList [data-review-id=another-take]')
                ready=page.locator('#queueList [data-review-id=ready-bookmark]')
                expect(another.locator('button')).to_have_count(1)
                expect(page.locator('#autoplayNext')).not_to_be_checked()
                ready.get_by_role('button',name='Play Ready bookmark').click()
                expect(page.locator('#trackTitle')).to_have_text('Ready bookmark')
                another.get_by_role('button',name='Play Another take').click()
                expect(page.locator('#trackTitle')).to_have_text('Another take')
                expect(page.locator('#cloudReview [data-mode]')).to_have_count(0)
                expect(page.locator('#reviewPrep')).to_have_count(0)
                expect(page.locator('#reviewCaption')).to_be_visible()
                expect(page.locator('#reviewCaptionText')).to_have_text('Original caption for Another take')
                expect(page.locator('#distributionFlag')).to_be_enabled()
                expect(another.get_by_role('button',name='Pause Another take')).to_be_visible()
                end_full_take="audio => {audio.currentTime = audio.duration - .15;}"
                review_audio=page.locator('#reviewCard audio')
                page.wait_for_function("() => Number.isFinite(document.querySelector('#reviewCard audio').duration)")
                review_audio.evaluate(end_full_take)
                page.wait_for_function("() => document.querySelector('#reviewCard audio').ended")
                expect(page.locator('#trackTitle')).to_have_text('Another take')
                page.locator('#autoplayNext').check()
                another.get_by_role('button',name='Play Another take').click()
                expect(another.get_by_role('button',name='Pause Another take')).to_be_visible()
                page.wait_for_function("() => Number.isFinite(document.querySelector('#reviewCard audio').duration)")
                review_audio.evaluate(end_full_take)
                expect(page.locator('#trackTitle')).to_have_text('Ready bookmark')
                expect(ready.get_by_role('button',name='Pause Ready bookmark')).to_be_visible()
                ready.get_by_role('button',name='Pause Ready bookmark').click()
                expect(ready.get_by_role('button',name='Play Ready bookmark')).to_be_visible()
                # Team access is still assigned server-side; the share toggle
                # is no longer part of the review workspace.
                assert page.locator('#reviewShare').count()==0
                core.db.connection.execute("UPDATE gbr_cloud_review_takes SET shared=1 WHERE generation_id='ready-bookmark'")
                core.db.connection.commit()
                guest=browser.new_page(viewport={'width':args.width,'height':args.height},has_touch=mobile,is_mobile=mobile)
                guest.on('pageerror',lambda error:errors.append(str(error)))
                guest.goto(link)
                guest.locator('#accountSetupForm [name=password]').fill('fixture-reviewer-password')
                guest.get_by_role('button',name='Set up sign-in').click()
                guest.get_by_text('Password set. Sign in to Studio.').wait_for()
                guest.locator('#loginPassword').fill('fixture-reviewer-password')
                guest.get_by_role('button',name='Sign in',exact=True).click()
                guest.locator('#trackTitle').wait_for()
                assert guest.locator('#preparationTab,#publishedTab,#desktopTab,#workersButton,#reviewShare,#reviewLabelQueue').evaluate_all(
                    'buttons=>buttons.every(button=>button.hidden)')
                guest.locator('#autoSubmit').uncheck()
                for label in ('Audio Quality','Composition','Consistency','Realism'):
                    guest.locator('#reviewCard').get_by_role('button',name=label+': 4 out of 5').click()
                guest.locator('#bookmarkFlag').click()
                expect(guest.locator('#bookmarkFlag')).to_have_attribute('aria-pressed','true')
                guest.locator('#reviewDefects summary').click()
                guest.get_by_role('button',name='Mark review complete').click()
                guest.get_by_text('Complete · No defects',exact=True).wait_for()
                guest.locator('#reviewCard').get_by_label('Optional Comment',exact=True).fill('Good candidate')
                guest.get_by_role('button',name='Save review').click()
                guest.get_by_text('Review saved.',exact=True).wait_for()
                expect(guest.locator('#reviewCard .player')).to_be_visible()
                expect(guest.locator('#reviewCard .ratings')).to_be_visible()
                if args.width<760:
                    assert guest.locator('#reviewCard .player').bounding_box()['width'] >= args.width-42
                guest.get_by_role('button',name='Flag for label').click()
                expect(guest.locator('#distributionFlag')).to_have_attribute('aria-pressed','true')
                navigate(page,'#cloudLibraryTab')
                page.locator('#libState').select_option('label')
                expect(page.locator('.library-take')).to_have_count(1)
                library_row=page.locator('.library-take').bounding_box()
                library_grid=page.locator('.library-grid').bounding_box()
                # The matrix grid has intentional padding. Compare the card
                # edges with the content box, not the outer bounding box.
                insets=page.locator('.library-grid').evaluate('''(el) => {
                    const style=getComputedStyle(el), px=(key)=>parseFloat(style[key])||0;
                    return {left:px('paddingLeft')+px('borderLeftWidth'),
                            right:px('paddingRight')+px('borderRightWidth')};
                }''')
                assert abs(library_row['x']-library_grid['x']-insets['left'])<=2, (library_row,library_grid,insets)
                assert abs(library_row['x']+library_row['width']-(library_grid['x']+library_grid['width']-insets['right']))<=2, (library_row,library_grid,insets)
                assert page.locator('.library-state').evaluate('(el) => el.scrollWidth <= el.clientWidth+2')
                expect(page.locator('.library-label-recommendation')).to_contain_text('Flagged for label by')
                details=page.get_by_role('button',name='Generation details',exact=True)
                if mobile:ui.tap(page,details)
                else:details.click()
                page.get_by_text('Good candidate',exact=False).wait_for()
                handled=page.get_by_role('button',name='Mark handled')
                if mobile:ui.tap(page,handled)
                else:handled.click()
                expect(page.locator('.library-take')).to_have_count(0)
                navigate(page,'#cloudWritingTab')
                page.locator('#writingLyricsTab').click()
                writing=page.locator('#hostedWritingForm')
                writing.get_by_label('Song title',exact=True).fill('Hosted browser fixture')
                writing.get_by_label('Lyrics',exact=True).fill('A test verse')
                page.locator('#hostedSaveLyrics').click()
                expect(page.locator('#hostedWritingStatus')).to_have_text('Saved revision 1.')
                writing.get_by_label('Lyrics',exact=True).fill('A test verse\nA new line')
                page.locator('#hostedSaveLyrics').click()
                expect(page.locator('#hostedWritingStatus')).to_have_text('Saved revision 2.')
                writing.get_by_label('Lyrics',exact=True).fill('A test verse')
                page.once('dialog',lambda dialog:dialog.accept())
                page.locator('#hostedNewVariant').click()
                expect(page.locator('#hostedWritingStatus')).to_have_text('Saved new lyric variant 2.')
                page.locator('#hostedWritingLibraryToggle').click()
                page.locator('#hostedWritingSearch').fill('Hosted browser fixture')
                group=page.locator('#hostedWritingLibrary .matrix-group').filter(has_text='Hosted browser fixture')
                expect(group.locator('.writing-library-item')).to_have_count(2)
                group.locator('.matrix-heading input').check()
                expect(page.locator('#hostedCompareLyrics')).to_have_text('Compare (2)')
                page.locator('#hostedCompareLyrics').click()
                comparison=page.locator('#hostedWriting .writing-compare-result')
                expect(comparison.locator('th')).to_have_count(2)
                expect(comparison.locator('.diff-removed, .diff-added')).to_have_text('A new line')
                comparison.get_by_role('checkbox',name='Differences only').check()
                expect(comparison.locator('tbody tr')).to_have_count(1)
                comparison.get_by_role('button',name='Back to library').click()
                expect(writing.get_by_label('Lyrics',exact=True)).to_have_value('A test verse')
                expect(group.locator('.writing-library-item input:checked')).to_have_count(2)
                page.locator('#hostedExportLyrics').click()
                export=page.locator('.gbr-export-dialog')
                expect(export.get_by_role('checkbox',name='Full lyrics')).not_to_be_checked()
                export.get_by_role('checkbox',name='Full lyrics').check()
                export.get_by_role('button',name='Cancel').click()
                page.locator('#writingCaptionsTab').click()
                cards=page.locator('#captionLibraryTree .caption-availability-item input.writing-compare-check')
                cards.nth(0).check();cards.nth(1).check()
                page.locator('#hostedCompareCaptions').click()
                comparison=page.locator('#writingCaptions .writing-compare-result')
                expect(comparison.locator('th')).to_have_count(2)
                expect(comparison.locator('tbody tr').first).to_be_visible()
                comparison.get_by_role('button',name='Back to library').click()
                page.locator('#hostedExportCaptions').click()
                expect(page.locator('.gbr-export-dialog').get_by_role('checkbox',name='Full caption')).not_to_be_checked()
                page.locator('.gbr-export-dialog').get_by_role('button',name='Cancel').click()
                navigate(page,'#cloudGenerationTab')
                page.locator('#generationStudio').click()
                page.locator('#hostedTrackTable .matrix-group').filter(has_text='Hosted browser fixture').locator('.generation-card').first.click()
                page.locator('#hostedCaptionSearch').fill('UK Drill')
                page.locator('#hostedCaptionTable .generation-card').first.click()
                page.locator('#hostedQueueForm').get_by_role('button',name='Queue in Studio').click()
                expect(page.locator('#hostedQueueStatus')).to_have_text('1 / 1 takes queued.')
                guest.close()
                page.bring_to_front()
                navigate(page,'#schedulerButton')
                hosted=page.locator('#cloudWorkerJobs').get_by_role('row').filter(has_text='Hosted browser fixture')
                expect(hosted).to_contain_text('waiting')
                job=transport.request('/api/cloud-generation/claim',{'gpu':'NVIDIA A40','parameter_schema':2,
                    'workflow_sha256':music_workflow()['sha256']})['job']
                transport.request('/api/cloud-generation/jobs/'+job['run_id']+'/progress',
                    {'progress':{'phase':'comfy_generating'}},headers={'X-GBR-Lease':job['lease']})
                expect(hosted).to_contain_text('Generating in ComfyUI',timeout=14000)
                expect(hosted).to_contain_text('A40')
                if mobile:
                    navigate(page,'#preparationTab')
                    context_page_size={'width':args.width,'height':args.height}
                    page.set_viewport_size({'width':1400,'height':900})
                    assert page.locator('.song-playback').count()==2
                    page.set_viewport_size(context_page_size)
                    assert page.locator('.song-playback').count()==2
                assert not errors,errors
                assert not failed,failed
                browser.close()
        finally:
            server.should_exit=True;thread.join(timeout=5);fixture.close()
    print('Hosted Studio save, manual deferral, offline reconnect and scoped review passed.')


if __name__=='__main__':main()
