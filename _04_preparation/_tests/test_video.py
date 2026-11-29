"""Video gates, coordinates, review state, recovery and real FFmpeg output."""
from copy import deepcopy
import io
import json
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import pytest
from PIL import Image
from test_preparation import prepared, promote, ROOT
from _gbr_preparation.video_model import validate, cycle_seconds, placements
from _gbr_preparation.video_workflow import compile_workflow, output_file
from _gbr_preparation.video_render import probe, subtitles
from _gbr_preparation.service import digest


def approved_lyrics(prep,gid):
    current=prep.editorial(gid);words=deepcopy(current['words'])
    for i,word in enumerate(words):word.update(start=i*.4,end=i*.4+.35,estimated=False,confirmed=True)
    return prep.save_editorial(gid,'lyric_edit',dict(parent_task_id=current['lyric_task_id'],source_sha256=current['source_sha256'],lyrics_sha256=current['lyrics_sha256'],words=words,approved=True))


def artwork(prep,gid,size=(800,700)):
    stream=io.BytesIO();Image.new('RGB',size,'#29415a').save(stream,format='PNG')
    return prep.import_artwork(gid,stream.getvalue())['id']


def ready(data):
    _,prep,_,_,gid,_=data;promote(data);approved_lyrics(prep,gid);art=artwork(prep,gid)
    initial=prep.video.get(gid,artwork_id=art)
    initial['project']['zones']=[dict(id='z1',name='Fridge',x=40,y=50,w=350,h=350,prompt='A fridge opens slowly',seconds=5,seed=42)]
    result=prep.video.save(gid,dict(parent_revision_id=None,input_artifact_id=None,artwork_id=art,project=initial['project']))
    return prep,gid,art,result


def save(prep,gid,art,state,document):
    return prep.video.save(gid,dict(parent_revision_id=state['revision_id'],input_artifact_id=None,artwork_id=art,project=document))


def wait(prep,identifier):
    until=time.monotonic()+45
    while time.monotonic()<until:
        task=prep.db.one('SELECT * FROM processing_tasks WHERE id=?',(identifier,))
        if task['status'] in ('done','failed','interrupted','cancelled'):
            assert task['status']=='done',task['error'];return task
        time.sleep(.03)
    raise AssertionError('Video task timed out')


@pytest.fixture
def clip(tmp_path):
    path=tmp_path/'clip.webm'
    subprocess.run(['ffmpeg','-y','-v','error','-f','lavfi','-i','testsrc2=size=64x64:rate=16:duration=5','-an','-c:v','libvpx-vp9','-crf','35','-b:v','0','-cpu-used','8',str(path)],check=True)
    return path


def test_workflow_preserves_fast_models_and_replaces_every_dataset_link():
    source=json.loads((ROOT/'_04_preparation/_workflows/albumcoveranimator2.json').read_text())
    graph=compile_workflow('z.png','Only the fridge opens',350,319,5,123,'gbr-video/job')
    assert graph['198:11']['inputs']['text']=='Only the fridge opens'
    assert graph['198:10']==source['198:10']
    assert graph['203:201:176']==source['203:201:176']
    assert graph['203:200:216']==source['203:200:216']
    assert graph['203:202']['inputs']['width']%16==0
    assert graph['203:202']['inputs']['height']%16==0
    assert graph['203:202']['inputs']['length']==81
    assert compile_workflow('z.png','open',350,350,20,5,'x')['203:202']['inputs']['length']==321
    assert all(n['inputs']['steps']==4 and n['inputs']['noise_seed']==123 for n in graph.values() if n['class_type']=='KSamplerAdvanced')
    for node in graph.values():
        for value in node['inputs'].values():
            if isinstance(value,list):assert value[0] in graph
    assert output_file({'outputs':{'108':{'images':[dict(filename='a.webm',subfolder='video',type='output')]}}})['filename']=='a.webm'
    with pytest.raises(ValueError,match='missing video node'):compile_workflow('a','p',350,350,5,1,'x',{})


def test_gates_require_song_approval_real_lyrics_and_artwork(prepared):
    _,prep,_,_,gid,_=prepared;promote(prepared)
    result=prep.video.get(gid)
    assert not result['eligible'] and 'approve lyrics' in result['reason']
    current=prep.editorial(gid)
    prep.save_editorial(gid,'lyric_edit',dict(parent_task_id=current['lyric_task_id'],source_sha256=current['source_sha256'],lyrics_sha256=current['lyrics_sha256'],approved=True))
    assert 'estimated' in prep.video.get(gid)['reason']
    approved_lyrics(prep,gid)
    assert 'artwork' in prep.video.get(gid)['reason']
    art=artwork(prep,gid)
    assert prep.video.get(gid,artwork_id=art)['eligible']
    prep.db.execute("UPDATE publishing_selection SET status='removed' WHERE generation_id=?",(gid,))
    assert 'distribution' in prep.video.get(gid,artwork_id=art)['reason']


def test_coordinates_overlap_validation_and_optimistic_revisions(prepared):
    prep,gid,art,state=ready(prepared)
    doc=deepcopy(state['project']);doc['zones'].append({**doc['zones'][0],'id':'z2','x':389})
    with pytest.raises(ValueError,match='overlap'):save(prep,gid,art,state,doc)
    doc['zones'][1]['x']=390;saved=save(prep,gid,art,state,doc)
    assert saved['project']['zones'][0]['x']==40 and saved['project']['zones'][0]['w']==350
    with pytest.raises(ValueError,match='elsewhere'):save(prep,gid,art,state,doc)
    for value in [float('nan'),True,21,4]:
        broken=deepcopy(saved['project']);broken['zones'][0]['seconds']=value
        with pytest.raises(ValueError):save(prep,gid,art,saved,broken)


def test_import_review_regeneration_gate_crop_edits_and_local_export(prepared,clip):
    prep,gid,art,state=ready(prepared)
    imported=prep.video.import_clip(gid,'z1',clip.read_bytes());task_id=imported['project']['zones'][0]['clip_task_id']
    assert prep.video.media(gid,task_id)['width']==64
    with pytest.raises(ValueError,match='Approve every'):prep.video.render(gid)
    prep.video.review(gid,'z1',False)
    prep.video.generation=type('G',(),{'workers':type('W',(),{'get':lambda _,id:dict(enabled=True,connection=dict(backend='comfyui',address='http://127.0.0.1:8189')),'entries':lambda _:[]})()})()
    with pytest.raises(ValueError,match='Review the rejected'):prep.video.generate(gid,['z1'],'local')
    approved=prep.video.review(gid,'z1',True)
    doc=deepcopy(approved['project']);doc['zones'][0]['edit'].update(trim_start=.5,trim_end=1.5,left=13,right=8,freeze_start=.25,freeze_end=.25)
    doc['timeline']=[dict(id='p',zone_id='z1',at=0,repeats=2,gap=0)]
    saved=save(prep,gid,art,approved,doc)
    assert cycle_seconds(saved['project']['zones'][0],5)==2.5
    result=prep.video.render(gid,preview=True,seconds=2);wait(prep,result['id'])
    path=prep.video.download(gid,result['id']+'-output')
    assert path.is_relative_to(prep.tracks)
    assert probe(path)['width']==1920 and probe(path)['height']==1080
    assert probe(path)['duration']==pytest.approx(2,abs=.05)
    exported=prep.video.render(gid,zone_id='z1');wait(prep,exported['id'])
    assert prep.video.download(gid,exported['id']+'-output').suffix=='.webm'
    changed=deepcopy(saved['project']);changed['zones'][0]['prompt']='The fridge closes'
    newer=save(prep,gid,art,saved,changed)
    assert newer['project']['zones'][0]['clip_task_id'] is None and newer['project']['zones'][0]['review']=='pending'
    with pytest.raises(ValueError,match='Approve every'):prep.video.download(gid,task_id+'-output')


def test_saved_approval_cannot_be_forged_and_foreign_clip_cannot_be_assigned(prepared):
    prep,gid,art,state=ready(prepared);doc=deepcopy(state['project']);doc['zones'][0]['review']='approved'
    with pytest.raises(ValueError,match='review controls'):save(prep,gid,art,state,doc)
    doc['zones'][0].update(review='pending',clip_task_id='other-song-clip')
    with pytest.raises(ValueError,match='review controls'):save(prep,gid,art,state,doc)


def test_loop_midpoint_freezes_repeats_and_collisions():
    doc=validate({'zones':[dict(id='z',x=0,y=0,w=350,h=350,edit=dict(trim_start=1,trim_end=3,freeze_start=.5,freeze_end=1))],
                  'timeline':[dict(id='p',zone_id='z',at=0,repeats=3,gap=1)]},700,700,30)
    assert cycle_seconds(doc['zones'][0],5)==5.5
    assert [p['at'] for p in placements(doc,{'z':5})]==[0,6.5,13]
    doc['timeline'].append(dict(id='collision',zone_id='z',at=2,repeats=1,gap=0))
    with pytest.raises(ValueError,match='cannot overlap'):placements(doc,{'z':5})


def test_running_video_uses_the_existing_local_gpu_controller_lock(prepared):
    prep,gid,art,state=ready(prepared);address='http://127.0.0.1:8189'
    prep._insert(gid,'video_clip',{'address':address},state['context']['source_sha256'],'running')
    assert not prep.local_generation_busy()
    from _gbr_worker.hardware import gpu_lock
    with gpu_lock('gbr-controller:comfyui:'+address):assert prep.local_generation_busy()
    assert not prep.local_generation_busy()


def test_captions_include_partial_word_highlights_and_safe_ass_text(tmp_path):
    doc=validate({},100,100,10)
    words=[dict(text='waterfall',start=1,end=2,line=0,parts=[dict(text='water',start=0,end=.6),dict(text='fall',start=.6,end=1)]),dict(text='{\\pos(1,1)}',start=2,end=3,line=0)]
    text=subtitles(words,doc['captions'],tmp_path,10).read_text()
    assert 'water' in text and 'fall' in text and '\\pos(960,950)' in text
    assert '｛＼pos(1,1)｝' in text and '0:00:01.60' in text


def test_comfy_upload_frozen_graph_history_download_and_resume_without_resubmit(prepared,clip):
    prep,gid,art,state=ready(prepared);prompts=[]
    graph=compile_workflow('crop.png','p',350,350,5,1,'out');inventory={n['class_type']:{'input':{'required':{}}} for n in graph.values()}
    video_bytes=clip.read_bytes()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_GET(self):
            if self.path=='/system_stats':body={'system':{}}
            elif self.path=='/object_info':body=inventory
            elif self.path.startswith('/history/prompt1'):body={'prompt1':{'status':{'completed':True},'outputs':{'108':{'images':[dict(filename='clip.webm',type='output',subfolder='video')]}}}}
            elif self.path.startswith('/view?'):
                self.send_response(200);self.end_headers();self.wfile.write(video_bytes);return
            else:body={'queue_running':[],'queue_pending':[]}
            self.send_response(200);self.end_headers();self.wfile.write(json.dumps(body).encode())
        def do_POST(self):
            raw=self.rfile.read(int(self.headers['Content-Length']))
            if self.path=='/upload/image':
                assert b'Content-Type: image/png' in raw;body=dict(name='uploaded.png',subfolder='',type='input')
            else:prompts.append(json.loads(raw));body=dict(prompt_id='prompt1',node_errors={})
            self.send_response(200);self.end_headers();self.wfile.write(json.dumps(body).encode())
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);threading.Thread(target=server.serve_forever,daemon=True).start()
    address=f'http://127.0.0.1:{server.server_port}'
    prep.video.generation=type('G',(),{'workers':type('W',(),{'get':lambda _,id:dict(enabled=True,connection=dict(backend='comfyui',address=address)),'entries':lambda _:[]})()})()
    try:
        result=prep.video.generate(gid,['z1'],'local');identifier=result['project']['zones'][0]['clip_task_id'];task=wait(prep,identifier)
        assert len(prompts)==1 and prompts[0]['prompt']['gbr_crop']['inputs']['image']=='uploaded.png'
        assert prompts[0]['extra_data']['gbr_video_task']==identifier and json.loads(task['telemetry_json'])['prompt_id']=='prompt1'
        assert digest(prep.video.media(gid,identifier)['path'])==digest(clip)
        prep.db.execute("UPDATE processing_tasks SET status='interrupted' WHERE id=?",(identifier,))
        until=time.monotonic()+2
        while identifier in prep.video.active and time.monotonic()<until:time.sleep(.01)
        assert prep.video.resume(gid)['resumed']==[identifier];wait(prep,identifier)
        assert len(prompts)==1
    finally:server.shutdown();server.server_close()


def test_caption_fades_keep_edited_lines_and_backing_vocals_in_video(tmp_path):
    from _gbr_preparation.video_render import lyric_fade_end,caption_groups
    assert lyric_fade_end(2,2.5)==pytest.approx(2.49)
    assert lyric_fade_end(3,10)==pytest.approx(9.3)
    doc=validate({},100,100,12)
    words=[dict(text='gangster',start=1,end=2,line=0,break_before=False),dict(text='of',start=2.5,end=3,line=0,break_before=False),dict(text='(fluff)',start=10,end=11,line=0,break_before=True,backing=True)]
    assert len(caption_groups(words,6))==2
    for mode in ['word','sweep']:
        doc['captions']['mode']=mode
        text=subtitles(words,doc['captions'],tmp_path,12).read_text()
        assert r'\i1' in text and r'\alpha&HFF&' in text
        assert '6300' in text or '8300' in text  # Fade ends 9.3 s, relative to a 3 s / 1 s event.


def test_burned_caption_pixels_are_blank_at_gap_deadlines_in_both_modes(tmp_path):
    import io
    from PIL import Image
    doc=validate({},100,100,12);doc['captions'].update(size=64,x=50,y=50,background=False)
    words=[dict(text='gangster',start=1,end=2,line=0),dict(text='of',start=2.5,end=3,line=0),dict(text='fluff',start=10,end=11,line=1,backing=True)]
    for mode in ['word','sweep']:
        doc['captions']['mode']=mode;path=subtitles(words,doc['captions'],tmp_path,12)
        for time,visible in [(1.5,True),(2.49,False),(2.5,True),(9.3,False),(10.1,True)]:
            raw=subprocess.check_output(['ffmpeg','-v','error','-f','lavfi','-i','color=black:s=1920x1080:r=100',
                '-vf',f'setpts=PTS+{time}/TB,ass={path}','-frames:v','1','-c:v','png','-f','image2pipe','-'])
            with Image.open(io.BytesIO(raw)) as image:present=image.convert('L').getbbox() is not None
            assert present==visible,(mode,time,present)
