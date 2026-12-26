"""Run hosted music jobs on a paired ComfyUI machine or dedicated RunPod."""
import json
import logging
import random
import shutil
from pathlib import Path
import sys
import threading
import time
from urllib.parse import urlsplit

from _gbr_lyrics import model_lyrics

from .client import Client, CloudError
from .codec import sha

ROOT=Path(__file__).resolve().parents[2]
LOG=logging.getLogger(__name__)


def worker_modules():
    for folder in ('_02_generation','_03_review/_generation_review','_04_preparation',
                   '_99_tools/_workers_infdit','_99_tools/_workers_comfyui'):
        path=str(ROOT/folder)
        if path not in sys.path:sys.path.insert(0,path)
    from _gbr_generation.executor import ComfyClient
    from client import gpu_available
    return ComfyClient,gpu_available


def output_payload(job,attempt,result,directory,client):
    from _gbr_generation.executor import publish_bundle
    from _gbr_preparation.waveform import source_waveform
    from _review.indexer import audio_identity

    source=job['yaml'].encode()
    if sha(source)!=job['source_sha256']:
        raise ValueError('The frozen Writing snapshot failed its checksum')
    output=directory/'verified'
    run={'id':job['run_id'],'source_sha256':job['source_sha256'],'effective':attempt['parameters'],
         'execution':attempt['execution'],'song_id':job['metadata']['song_id'],'variant_id':job['metadata']['variant_id'],
         'title':job['metadata']['title']}
    state={'output_directory':str(output),'output_stem':'take','model_revision':result['models']['revision']}
    marker=publish_bundle(directory,run,state,result,source,job['attempt_id'],'Europe/London')
    path=output/'take.flac'
    pcm,info=audio_identity(path)
    analysis=None
    try:
        from .signal_worker import analyse
        from .signal_analysis import clean
        analysis=clean(analyse(path,marker['files']['take.flac']),{**info,'sha256':marker['files']['take.flac']})
    except Exception as error:
        # Never lose a successful generation because optional CPU analysis
        # failed. The cloud background queue retries from the original FLAC.
        LOG.warning('Original audio analysis deferred: %s',error)
    # Retry the already generated audio, not the GPU generation, on transient
    # transport failure. Failed attempts keep their local recovery files.
    for retry in range(5):
        try:
            uploaded=client.upload(path)
            break
        except (CloudError,OSError) as error:
            if retry==4 or isinstance(error,CloudError) and error.status not in (408,429,500,502,503,504):raise
            time.sleep(min(30,2**(retry+1)))
    if uploaded['sha256']!=marker['files']['take.flac']:
        raise ValueError('Uploaded take differs from the verified Comfy output')
    elapsed=None
    events=directory/'events.ndjson'
    if events.is_file():
        for line in events.read_text(encoding='utf-8').splitlines():
            item=json.loads(line)
            if item.get('event')=='stage_end' and item.get('stage')=='comfy_execution':
                elapsed=item.get('duration_seconds')
    return {'source':{**uploaded,**info},'pcm_sha256':pcm,'models':result['models'],
            'hardware':result['hardware'],'waveform':source_waveform(path,uploaded['sha256']),
            'audio_analysis':analysis,'completed_yaml':(output/'take.yaml').read_bytes().decode('utf-8-sig'),'compute_seconds':elapsed}


def execute(client,comfy,job,cache,stop):
    from _gbr_worker.control import Cancelled
    from _gbr_worker.runpod import RemotePending

    identifier=job['run_id'];directory=Path(cache)/identifier/job['attempt_id']
    directory.mkdir(parents=True,exist_ok=True)
    url='/api/cloud-generation/jobs/'+identifier
    headers={'X-GBR-Lease':job['lease']}
    finished=threading.Event()
    lost=threading.Event()
    progress={'phase':'starting'}

    def keep_lease():
        while not finished.is_set() and not stop.is_set():
            try:client.request(url+'/progress',{'progress':progress},headers=headers)
            except CloudError as error:
                if error.status in (401,403,404,409):
                    lost.set();return
            except OSError:pass
            finished.wait(15)

    def report(phase,**values):
        nonlocal progress
        progress={'phase':phase,**{k:v for k,v in values.items()
                                   if k in ('prompt_id','node','node_label','progress_unit','step','steps','message','execution_started_at')}}

    target={'backend':'comfyui','address':comfy.address}
    attempt={'protocol':1,'run_id':identifier,'attempt_id':job['attempt_id'],
             'parameters':{**job['parameters'],'caption':job['metadata']['caption']},
             'lyrics':model_lyrics(job['metadata']['lyrics']),'workflow':job['workflow'],'model_catalogue':job.get('model_catalogue',[]),
             'execution':{'conditioning':target,'diffusion':target}}
    monitor=threading.Thread(target=keep_lease,daemon=True)
    monitor.start()
    try:
        from _gbr_generation.parameters import output_changes
        from _gbr_generation.yaml_document import YamlDocument
        output_changes(YamlDocument(job['yaml'].encode()),attempt['parameters'])
        result_file=directory/'result.json'
        comfy.progress=report
        comfy.cancelled=lambda:lost.is_set()
        if result_file.is_file():
            result=json.loads(result_file.read_text(encoding='utf-8'))
        else:
            deadline=time.monotonic()+180
            while True:
                try:
                    result=comfy.run(attempt,directory)
                    break
                except RemotePending:
                    if time.monotonic()>=deadline or stop.wait(10) or lost.is_set():raise
        if lost.is_set() or stop.is_set():return
        report('uploading')
        payload=output_payload(job,attempt,result,directory,client)
        while not lost.is_set() and not stop.is_set():
            try:
                receipt=client.request(url+'/complete',payload,headers=headers)
                if receipt['status']!='succeeded':raise ValueError('Cloud Studio did not confirm this take')
                try:
                    comfy.acknowledge(attempt,directory)
                    # Only hosted attempt scratch is removed, never Dorne's historical library.
                    shutil.rmtree(directory)
                except (OSError,ValueError,RuntimeError) as error:
                    LOG.info('Take saved in R2. Comfy output cleanup remains available: %s',error)
                return receipt
            except CloudError as error:
                if 400<=error.status<500 and error.status not in {408,429}:raise
            except OSError:pass
            stop.wait(10)
    except (Cancelled,CloudError,RemotePending,ValueError,RuntimeError,OSError) as error:
        if not lost.is_set() and not stop.is_set():
            try:client.request(url+'/fail',{'error':str(error)[:850],'retryable':isinstance(error,(RemotePending,OSError))},headers=headers)
            except (CloudError,OSError):pass
        LOG.warning('Hosted generation %s: %s',identifier,error)
    finally:
        finished.set()
        monitor.join(timeout=1)


def local_comfy_url(value):
    """A desktop endpoint must stay on that machine; blank enables discovery."""
    if not isinstance(value,str):raise ValueError('Enter a local ComfyUI URL')
    address=value.strip().rstrip('/')
    if not address:return ''
    parts=urlsplit(address)
    if (parts.scheme not in ('http','https') or parts.hostname not in ('localhost','127.0.0.1','::1')
            or parts.username or parts.password or parts.path or parts.query or parts.fragment):
        raise ValueError('Use a local ComfyUI address, for example http://127.0.0.1:8188')
    if parts.port is not None and not 1<=parts.port<=65535:raise ValueError('Invalid ComfyUI port')
    return address


def reachable_local_comfy(address):
    comfy_client,_=worker_modules()
    try:
        stats=comfy_client(address).request('/system_stats',timeout=2)
        return isinstance(stats,dict) and 'system' in stats
    except (OSError,ValueError,RuntimeError):return False


def discovered_comfy_url(generation, *, local_only=False, configured=''):
    from _gbr_generation.workers import generation_worker_order,is_local

    if local_only:
        if configured:return local_comfy_url(configured)
        registered=[entry for entry in generation.workers.list()
                    if not entry.get('runpod') and (entry.get('connection') or {}).get('backend')=='comfyui'
                    and is_local(entry['connection']['address'])]
        addresses=[entry['connection']['address'] for entry in registered if generation.workers.automatic(entry)]
        if not registered or addresses:
            disabled={entry['connection']['address'].rstrip('/') for entry in registered if not generation.workers.automatic(entry)}
            addresses.extend(address for address in ('http://127.0.0.1:8188','http://127.0.0.1:8000','http://127.0.0.1:8189') if address not in disabled and address not in addresses)
        return next((address for address in addresses if reachable_local_comfy(address)),None)

    candidates = []
    for entry in generation.workers.list():
        if not generation.workers.automatic(entry) or (local_only and (entry.get('runpod') or not is_local(entry['connection'].get('address','')))) or (not local_only and not entry.get('runpod')):
            continue
        status = entry['status']
        if (entry['connection']['backend'] == 'comfyui' and status.get('online')
                and status.get('compatible') and not status.get('busy')):
            candidates.append((entry, status))
    if candidates:
        return min(candidates, key=generation_worker_order)[0]['connection']['address']
    return None


def run(config, cache, comfy_url=None, *, discover=None, once=False, stop=None, respect_local_queue=False, externally_busy=None, enabled=None):
    from .hosted_generation import music_workflow

    comfy_client, gpu_available = worker_modules()
    from _gbr_worker.hardware import gpu_lock

    fixed = comfy_client(comfy_url) if comfy_url else None
    if fixed is None and discover is None:
        raise ValueError('Choose a ComfyUI worker or a discovery source')
    stop = stop or threading.Event()
    frozen=music_workflow();workflow=frozen['sha256']
    inventory_due=0;last_address=None;report={};last_status=None
    backoff=5
    while not stop.is_set():
        delay=15
        client=None
        try:
            client=Client.load(config)
            active=enabled is None or enabled()
            address = (fixed.address if fixed else discover()) if active else None
            if not address:
                if time.monotonic()>=inventory_due or last_address:
                    client.request('/api/cloud-generation/inventory',{'status':'unchecked','reachable':False,'reason':'Music generation disabled in worker settings' if not active else 'No reachable enabled local ComfyUI endpoint. Check Workers → Configure ComfyUI & tasks or Desktop → Local ComfyUI.' if respect_local_queue else 'No eligible idle ComfyUI endpoint discovered.'})
                    inventory_due=time.monotonic()+30;last_address=None;last_status=None
            else:
                comfy = fixed or comfy_client(address)
                with gpu_lock('gbr-controller:comfyui:' + comfy.address):
                    probe_due=time.monotonic()>=inventory_due or address!=last_address
                    if probe_due:
                        system=comfy.request('/system_stats',timeout=10)
                        nodes=comfy.request('/object_info',timeout=10)
                        report=describe_inventory(system,nodes,frozen,gpu_available)
                        if respect_local_queue:
                            try:report['endpoint']=local_comfy_url(address)
                            except ValueError:pass
                        inventory_due=time.monotonic()+30;last_address=address
                    current=report
                    if respect_local_queue and report['status']=='ready':
                        queue=comfy.prompt_queue(timeout=3)
                        if queue['queue_running'] or queue['queue_pending'] or (externally_busy and externally_busy()):
                            current={**report,'status':'busy','reason':'Local ComfyUI or desktop generation queue is occupied'}
                    if probe_due or current['status']!=last_status:
                        client.request('/api/cloud-generation/inventory',current)
                        last_status=current['status']
                    if current['status']=='ready':
                        value=client.request('/api/cloud-generation/claim',{'workflow_sha256':workflow,'gpu':report['gpu'][:240],'parameter_schema':2})
                        delay=max(5,min(40,value.get('poll_after',15)))
                        if job := value.get('job'):
                            delay=5
                            journal=Path(cache)/job['run_id']/job['attempt_id']/'comfy.json'
                            previous=comfy.address
                            if journal.is_file():previous=json.loads(journal.read_text(encoding='utf-8'))['hardware']['address']
                            if previous==comfy.address:execute(client,comfy,job,cache,stop)
                            else:
                                with gpu_lock('gbr-controller:comfyui:'+previous):execute(client,comfy_client(previous),job,cache,stop)
            backoff=5
        except (CloudError,OSError,ValueError,RuntimeError,KeyError) as error:
            backoff=min(60,max(15,backoff*2));delay=backoff
            LOG.warning('Hosted generation worker waiting: %s',error)
            if isinstance(error,CloudError) and error.status in (429,503):
                if once:raise
                stop.wait(delay+random.uniform(0,3));continue
            last_address=None;report={}
            if client and (last_status!='unavailable' or time.monotonic()>=inventory_due):
                try:client.request('/api/cloud-generation/inventory',{'status':'unavailable','reachable':False,'reason':'ComfyUI or inventory probe failed: '+type(error).__name__})
                except (CloudError,OSError):pass
                inventory_due=time.monotonic()+15;last_status='unavailable'
            if once:raise
        if once:return
        stop.wait(delay+random.uniform(0,3))


def describe_inventory(system,nodes,workflow,gpu_available):
    def choices(node,key):
        value=nodes.get(node,{}).get('input',{}).get('required',{}).get(key,[[]])[0]
        return [v[:240] for v in value if isinstance(v,str)][:120] if isinstance(value,list) else []
    models={label:choices(node,key) for label,node,key in [
        ('Text encoders','CLIPLoader','clip_name'),('Diffusion models','UNETLoader','unet_name'),('VAEs','VAELoader','vae_name'),('Image checkpoints','CheckpointLoaderSimple','ckpt_name'),('Video LoRAs','LoraLoaderModelOnly','lora_name')]}
    missing=sorted({n['class_type'] for n in workflow['graph'].values()}-set(nodes))
    missing_models=[label for label in ('Text encoders','Diffusion models','VAEs') if not any('minimax' in v.casefold() for v in models[label])]
    gpu=next((d.get('name') for d in system.get('devices',[]) if d.get('vram_total')),None) or 'No GPU'
    reason=[]
    if not gpu_available(system):reason.append('No compatible GPU detected')
    if missing:reason.append('Missing workflow nodes: '+', '.join(missing))
    if missing_models:reason.append('No MiniMax models in: '+', '.join(missing_models))
    return {'status':'incompatible' if reason else 'ready','reachable':True,'gpu':gpu,
            'version':str(system.get('system',{}).get('comfyui_version','Unknown'))[:100],
            'workflow_sha256':workflow['sha256'],'reason':'; '.join(reason) or 'Required nodes and MiniMax model families detected',
            'models':models,'missing_nodes':missing,'samplers':choices('KSampler','sampler_name'),
            'schedulers':choices('KSampler','scheduler')}
