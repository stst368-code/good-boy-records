"""User-owned processor for the cloud queue; never creates or rents a worker."""
import importlib.util
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from functools import lru_cache
from urllib.request import urlopen

from .client import Client,CloudError

ROOT=Path(__file__).resolve().parents[2]
_speed=None


@lru_cache(maxsize=8)
def _alignment_probe(candidate,period):
    try:
        result=subprocess.run([str(candidate),'-c',"import importlib.util,sys; sys.exit(0 if all(importlib.util.find_spec(n) for n in ('torch','demucs','whisperx')) else 1)"],capture_output=True,timeout=8)
        return result.returncode==0
    except (OSError,subprocess.SubprocessError):return False


def alignment_python():
    configured=os.environ.get('GBR_ALIGNMENT_PYTHON')
    candidates=([Path(configured)] if configured else [])+[ROOT/'_99_tools/_workers_processing/.venv'/('Scripts/python.exe' if os.name=='nt' else 'bin/python')]
    for candidate in candidates:
        if candidate.is_file() and _alignment_probe(candidate,int(time.monotonic()//60)):return candidate
    if all(importlib.util.find_spec(n) for n in ['torch','demucs','whisperx']):return Path(sys.executable)
    return None


def benchmark(directory):
    """A short local encode measures CPU speed; it is advice, not a render guarantee."""
    global _speed
    if _speed is not None:return _speed or None
    _speed=0
    try:
        with tempfile.TemporaryDirectory(prefix='.cpu-check-',dir=directory) as temporary:
            started=time.monotonic()
            result=subprocess.run([shutil.which('ffmpeg'),'-nostdin','-v','error','-f','lavfi','-i',
                'anoisesrc=duration=10:sample_rate=48000:amplitude=0.1','-ac','2','-af',
                'equalizer=f=500:t=q:w=1:g=2,acompressor=threshold=0.2:ratio=2,alimiter=limit=0.89',
                '-c:a','flac','-sample_fmt','s32',str(Path(temporary)/'test.flac')],capture_output=True,timeout=30)
            if result.returncode==0:_speed=10/max(.05,time.monotonic()-started)
    except (OSError,subprocess.TimeoutExpired):pass
    return _speed or None


@lru_cache(maxsize=4)
def hardware(comfy,period):
    import psutil
    gpu=None
    if comfy:
        try:
            with urlopen(comfy.rstrip('/')+'/system_stats',timeout=2) as response:
                devices=json.load(response).get('devices',[])
            gpu=next(({'name':d['name'],'vram_bytes':d['vram_total']} for d in devices
                      if d.get('type') in {'cuda','hip','xpu','mps'} and d.get('vram_total',0)>0),None)
        except (OSError,ValueError,KeyError):pass
    comfy_gpu=bool(gpu)
    if gpu is None and (command:=shutil.which('nvidia-smi')):
        try:
            result=subprocess.run([command,'--query-gpu=name,memory.total','--format=csv,noheader,nounits'],
                                  capture_output=True,text=True,timeout=2,check=True)
            devices=[(name.strip(),int(memory)) for line in result.stdout.splitlines() if ',' in line
                     for name,memory in [line.rsplit(',',1)] if memory.strip().isdecimal()]
            if devices:
                name,memory=max(devices,key=lambda device:device[1]);gpu={'name':name,'vram_bytes':memory*1024**2}
        except (OSError,ValueError,subprocess.SubprocessError):pass
    return {'cpu_name':platform.processor() or platform.machine(),'cpu_cores':psutil.cpu_count() or 1,
            'ram_total_bytes':psutil.virtual_memory().total,'gpu':gpu},comfy_gpu


@lru_cache(maxsize=2)
def running_apps(period):
    """Only report known GBR-related process categories, never command lines."""
    import psutil
    observed=set()
    for process in psutil.process_iter(['name','cmdline']):
        try:
            name=(process.info.get('name') or '').lower()
            args=' '.join(process.info.get('cmdline') or []).lower().replace('\\','/')
            if 'ffmpeg' in name:observed.add('FFmpeg')
            if 'demucs' in args:observed.add('Demucs')
            if 'whisperx' in args:observed.add('WhisperX')
            if 'comfyui' in args and 'main.py' in args:observed.add('ComfyUI')
        except (psutil.AccessDenied,psutil.NoSuchProcess):continue
    return sorted(observed)


@lru_cache(maxsize=4)
def comfy_nodes(address,period):
    try:
        from .generation_worker import worker_modules
        ComfyClient,_=worker_modules()
        return ComfyClient(address).request('/object_info',timeout=5)
    except (OSError,ValueError,RuntimeError):return {}

def capabilities(directory,alignment=False,comfy=None,fallback_only=False,job_defaults=None):
    import psutil
    from _gbr_render_policy import RELEASE_TEMPO_VERSION
    ffmpeg=shutil.which('ffmpeg')
    audio=bool(ffmpeg and all(importlib.util.find_spec(n) for n in ['numpy','soundfile']))
    supported=['audio_render','release_tempo'] if audio else []
    if alignment and alignment_python():supported.append('lyric_alignment')
    if audio and shutil.which('ffprobe') and importlib.util.find_spec('PIL'):supported.append('video_render')
    profile,comfy_gpu=hardware(comfy,int(time.monotonic()//30))
    image_models=[]
    if comfy_gpu:
        from .worker_parameters import DEFAULTS
        from .native_image import supported_models
        jobs=job_defaults or DEFAULTS
        inventory=comfy_nodes(comfy,int(time.monotonic()//30))
        if 'video_render' in supported:
            try:
                from _gbr_preparation.video_workflow import compile_workflow
                compile_workflow('crop.png','probe',512,512,5,0,'probe',inventory,jobs['video_generate']['models'])
                supported.append('video_generate')
            except (ValueError,OSError,KeyError):pass
        image_models=supported_models(inventory,jobs['image_generate']['models'])
        if image_models:supported.append('image_generate')
    try:battery=psutil.sensors_battery()
    except (OSError,NotImplementedError):battery=None
    return {**profile,'running_apps':running_apps(int(time.monotonic()//15)),'tools':{'FFmpeg':bool(ffmpeg),'FFprobe':bool(shutil.which('ffprobe')),'NumPy':bool(importlib.util.find_spec('numpy')),'SoundFile':bool(importlib.util.find_spec('soundfile')),'Pillow':bool(importlib.util.find_spec('PIL')),'Alignment runtime':bool(alignment and alignment_python()),'ComfyUI GPU detected':comfy_gpu},'capabilities':supported,'image_models':image_models,'memory_available_bytes':psutil.virtual_memory().available,
            'scratch_available_bytes':shutil.disk_usage(directory).free,
            'on_battery':bool(battery and not battery.power_plugged),'busy':False,'fallback_only':fallback_only,
            'audio_realtime_factor':benchmark(directory) if audio else None,
            **({'tempo_render_version':RELEASE_TEMPO_VERSION} if audio else {})}


def execute(client,task,cache,stop=None,comfy=None,*,gpu_alignment=False):
    stop=stop or threading.Event();directory=Path(cache);directory.mkdir(parents=True,exist_ok=True)
    assets={a['id']:a for a in task['assets']}
    if task['kind']=='image_generate':
        from .native_image import execute as generate_image
        with tempfile.TemporaryDirectory(prefix='.cloud-image-',dir=directory) as temporary:
            started=time.monotonic();folder=Path(temporary)
            result=generate_image(client,task,folder,directory,stop,comfy)
            return upload_result(client,task,result,folder,started)
    source_id=task['source_asset'];source=client.download(assets[source_id],directory)
    project=task['recipe']['song_project']
    from _gbr_preparation.project_model import validate
    from _gbr_render_policy import requirements,assess
    validate(project,task['source']['duration'],project['words'])
    from .worker_parameters import DEFAULTS
    jobs={**DEFAULTS,**({'video_generate':{'models':task['recipe'].get('model_catalogue',DEFAULTS['video_generate']['models'])}} if task['kind']=='video_clip' else {})}
    advice=assess({**capabilities(directory,task['kind']=='lyric_alignment',comfy,job_defaults=jobs),'id':task.get('worker_id')},task['requirements'])
    if not advice['eligible']:raise ValueError('; '.join(advice['reasons']))
    recipe={**task['recipe'],'clips':{}}
    stems={}
    for identifier in ({s['clip_id'] for s in project['sounds']} if task['kind']!='lyric_alignment' else []):
        asset=assets.get(identifier)
        if not asset:raise ValueError('A sound clip is unavailable')
        path=client.download(asset,directory)
        import soundfile as sf
        try:info=sf.info(path)
        except RuntimeError:
            normalized=directory/(asset['sha256']+'-decoded.flac')
            reply=subprocess.run([shutil.which('ffmpeg'),'-nostdin','-v','error','-y','-i',str(path),'-t','121','-ar','48000','-ac','2',str(normalized)],capture_output=True,timeout=180)
            if reply.returncode:raise ValueError('Cannot decode imported sound')
            path=normalized;info=sf.info(path)
        if not 0<info.duration<=120.001:raise ValueError('Sound clip is outside its allowed duration')
        from .client import digest
        recipe['clips'][identifier]={'path':str(path),'sha256':digest(path),'duration':info.duration}
    if project.get('stem_task_id') and task['kind']!='lyric_alignment':
        for kind,label in [('stem_vocals','vocals'),('stem_accompaniment','accompaniment')]:
            asset=next((a for a in assets.values() if a['kind']==kind and json.loads(a['metadata_json']).get('processing_task_id')==project['stem_task_id']),None)
            if not asset:raise ValueError('A selected stem has not finished uploading')
            stems[label]=str(client.download(asset,directory))
    with tempfile.TemporaryDirectory(prefix='.cloud-render-',dir=directory) as temporary:
        folder=Path(temporary);progress=folder/'progress.json'
        request={'kind':task['kind'],'source':str(source),'source_sha256':task['input_sha256'],
                 'duration':task['source']['duration'],'recipe':recipe,'output':str(folder/'result'),
                 'progress_file':str(progress),'stems':stems or None}
        interpreter=sys.executable
        started=time.monotonic()
        if task['kind']=='lyric_alignment':
            request['recipe']={**recipe,'words':project['words'],'language':project['language']}
            script=ROOT/'_99_tools/_workers_processing/alignment.py'
            interpreter=str(alignment_python() or sys.executable)
            # The hosted queues hold mutually exclusive leases. Dedicated pods
            # can free cached diffusion weights and use CUDA for alignment.
            request['_device']='auto' if gpu_alignment else 'cpu'
            if gpu_alignment and comfy:
                from urllib.request import Request
                with urlopen(Request(comfy.rstrip('/')+'/free',data=b'{"unload_models":true,"free_memory":true}',headers={'Content-Type':'application/json'}),timeout=15) as reply:
                    reply.read()
                stop.wait(2)
        elif task['kind'].startswith('video_'):
            from .native_video import execute as render_video
            result=render_video(client,task,assets,folder,directory,stop,comfy)
            return upload_result(client,task,result,folder,started)
        elif task['kind']=='release_prepare':
            from .release import prepare
            request['context']=task['manifest']
            result=prepare(request,client,assets,folder)
            return upload_result(client,task,result,folder,started)
        else:script=ROOT/'_99_tools/_workers_processing/worker.py'
        environment=os.environ.copy();environment.update(PYTHONUTF8='1',PYTHONIOENCODING='utf-8')
        if gpu_alignment and (libraries:=environment.get('GBR_ALIGNMENT_LD_LIBRARY_PATH')):
            environment['LD_LIBRARY_PATH']=libraries+os.pathsep+environment.get('LD_LIBRARY_PATH','')
        with (folder/'stdout.json').open('w+b') as stdout,(folder/'stderr.log').open('w+b') as stderr:
            environment['PYTHONPATH']=os.pathsep.join([str(ROOT),str(ROOT/'_04_preparation'),environment.get('PYTHONPATH','')])
            process=subprocess.Popen([interpreter,str(script)],stdin=subprocess.PIPE,stdout=stdout,stderr=stderr,env=environment)
            process.stdin.write(json.dumps(request,ensure_ascii=False).encode());process.stdin.close()
            started=time.monotonic();next_report=0
            try:
                while process.poll() is None:
                    if stop.wait(.5):raise InterruptedError('Processor stopped')
                    if time.monotonic()-started>max(900,min(21600,task['source']['duration']*12+300)):
                        raise RuntimeError('Processing exceeded the project runtime limit. The saved project is retained; retry on another machine')
                    if time.monotonic()>=next_report:
                        values={'phase':'processing','message':'Processing on this machine','elapsed_seconds':round(time.monotonic()-started,1)}
                        if progress.is_file():
                            try:values.update(json.loads(progress.read_text(encoding='utf-8')))
                            except (OSError,ValueError):pass
                        client.request('/api/cloud/tasks/'+task['id']+'/progress',{'lease':task['lease'],'progress':values})
                        next_report=time.monotonic()+5
                if process.returncode:
                    stderr.seek(0);raise RuntimeError(stderr.read()[-3000:].decode('utf-8',errors='replace'))
                stdout.seek(0);result=json.load(stdout)
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:process.wait(timeout=5)
                    except subprocess.TimeoutExpired:process.kill();process.wait()
        return upload_result(client,task,result,folder,started)


def upload_result(client,task,result,folder,started):
    compute_seconds=round(time.monotonic()-started,3)
    assets=[]
    for item in [{'output':result['output'],'artifact_kind':result['artifact_kind'],'metadata':result.get('metadata',{})},*result.get('additional_outputs',[])]:
        # Ordinary alignment uses stems as local scratch files. A user who
        # needs separate tracks for the mixer can explicitly run Demucs-only.
        if (task['kind']=='lyric_alignment' and not task['recipe'].get('stems_only')
                and item['artifact_kind'] in ('stem_vocals','stem_accompaniment')):
            continue
        path=Path(item['output']).resolve()
        if not path.is_file() or not path.is_relative_to(Path(folder).resolve()):raise ValueError('Processor returned an invalid output')
        uploaded=client.upload(path)
        assets.append({**uploaded,'kind':item['artifact_kind'],'metadata':item.get('metadata',{})})
    payload={'lease':task['lease'],'assets':assets,'measurements':{**result.get('measurements',{}),'compute_seconds':compute_seconds}}
    if result.get('release'):payload['release']=result['release']
    return client.request('/api/cloud/tasks/'+task['id']+'/complete',payload)


_defaults_cache={}
def worker_defaults(client):
    from .worker_parameters import DEFAULTS
    key=client.url if hasattr(client,'url') else str(client)
    stamp=time.monotonic()
    if key in _defaults_cache and stamp-_defaults_cache[key][0]<60:return _defaults_cache[key][1]
    try:value=client.request('/api/cloud/worker-parameters')['jobs']
    except (OSError,ValueError,RuntimeError,KeyError):value=_defaults_cache.get(key,(0,DEFAULTS))[1]
    _defaults_cache[key]=(stamp,value);return value

def run(config,cache,*,alignment=False,once=False,stop=None,comfy=None,fallback_only=False,externally_busy=None,agent_mode=None,alignment_only=False,gpu_alignment=False,allow_archive=True):
    stop=stop or threading.Event();Path(cache).mkdir(parents=True,exist_ok=True)
    client=Client.load(config)
    comfy=comfy or json.loads(Path(config).read_text(encoding='utf-8')).get('comfy_url')
    signal_due=0
    while not stop.is_set():
        jobs=worker_defaults(client)
        values=capabilities(cache,alignment,comfy,fallback_only,jobs)
        values['tools']['GPU alignment']=bool(gpu_alignment and 'lyric_alignment' in values['capabilities'])
        if alignment_only:values['capabilities']=[cap for cap in values['capabilities'] if cap=='lyric_alignment']
        values['busy']=bool(externally_busy and externally_busy())
        if agent_mode:values['agent_mode']=agent_mode
        client.request('/api/cloud/heartbeat',values)
        task=client.request('/api/cloud/claim',{}).get('task') if not values['busy'] else None
        if not task:
            # Archive work is secondary to ordinary processing. A failed
            # archive must not stop an otherwise healthy Studio worker.
            if allow_archive and not alignment_only and not values['busy'] and values.get('tools',{}).get('FFmpeg') and values.get('tools',{}).get('FFprobe'):
                from .opus_worker import run_once
                archive_stop=threading.Event()
                def report_archive():
                    while not archive_stop.wait(8):
                        try:client.request('/api/cloud/heartbeat',{**values,'busy':True})
                        except (OSError,CloudError):pass
                reporter=threading.Thread(target=report_archive,daemon=True);reporter.start()
                try:
                    try:archived=run_once(client,Path(cache)/'archive')
                    except CloudError as error:
                        if error.status not in (403,404):raise
                        archived=False
                    if not archived and time.monotonic()>=signal_due:
                        signal_due=time.monotonic()+60
                        from .signal_worker import run_once as analyse_once
                        if analyse_once(client,Path(cache)/'signal'):signal_due=0
                except (OSError,ValueError,RuntimeError) as error:
                    if not isinstance(error,CloudError) or error.status not in (403,404):print('Archive optimisation: '+str(error),file=sys.stderr,flush=True)
                finally:archive_stop.set();reporter.join(timeout=2)
            if once:return
            stop.wait(10);continue
        heartbeat_stop=threading.Event()
        def heartbeat():
            while not heartbeat_stop.wait(8):
                try:
                    client.request('/api/cloud/heartbeat',{**values,'busy':True,**({'agent_mode':agent_mode} if agent_mode else {})})
                    client.request('/api/cloud/tasks/'+task['id']+'/progress',{'lease':task['lease'],'progress':{}})
                except (OSError,CloudError):pass
        reporter=threading.Thread(target=heartbeat,daemon=True);reporter.start()
        try:
            print('Processing '+task['kind']+' · '+task['generation_id'][:12],flush=True)
            if gpu_alignment:execute(client,task,cache,stop,comfy,gpu_alignment=True)
            else:execute(client,task,cache,stop,comfy)
            print('Completed and verified upload.',flush=True)
        except (OSError,ValueError,RuntimeError) as error:
            if not stop.is_set():
                try:client.request('/api/cloud/tasks/'+task['id']+'/fail',{'lease':task['lease'],'error':str(error)[:3000]})
                except (OSError,CloudError):pass
            print(str(error),file=sys.stderr,flush=True)
        finally:heartbeat_stop.set();reporter.join(timeout=2)
        if once:return
