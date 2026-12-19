"""Run hosted music jobs on a paired ComfyUI machine or dedicated RunPod."""
import json
import logging
from pathlib import Path
import sys
import threading
import time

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
    uploaded=client.upload(path)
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
            'completed_yaml':(output/'take.yaml').read_bytes().decode('utf-8-sig'),'compute_seconds':elapsed}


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
             'lyrics':model_lyrics(job['metadata']['lyrics']),'workflow':job['workflow'],
             'execution':{'conditioning':target,'diffusion':target}}
    monitor=threading.Thread(target=keep_lease,daemon=True)
    monitor.start()
    try:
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
                try:comfy.acknowledge(attempt,directory)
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


def discovered_comfy_url(generation, *, local_only=False):
    from _gbr_generation.workers import generation_worker_order,is_local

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


def run(config, cache, comfy_url=None, *, discover=None, once=False, stop=None):
    from .hosted_generation import music_workflow

    comfy_client, gpu_available = worker_modules()
    from _gbr_worker.hardware import gpu_lock

    fixed = comfy_client(comfy_url) if comfy_url else None
    if fixed is None and discover is None:
        raise ValueError('Choose a ComfyUI worker or a discovery source')
    stop = stop or threading.Event()
    frozen=music_workflow();workflow=frozen['sha256']
    inventory_due=0;last_address=None;report={}
    while not stop.is_set():
        client=None
        try:
            client=Client.load(config)
            address = fixed.address if fixed else discover()
            if not address:
                if time.monotonic()>=inventory_due or last_address:
                    client.request('/api/cloud-generation/inventory',{'status':'unchecked','reachable':False,'reason':'No eligible idle ComfyUI endpoint discovered. It may be stopped, busy, disabled, or incompatible.'})
                    inventory_due=time.monotonic()+30;last_address=None
            else:
                comfy = fixed or comfy_client(address)
                with gpu_lock('gbr-controller:comfyui:' + comfy.address):
                    if time.monotonic()>=inventory_due or address!=last_address:
                        system=comfy.request('/system_stats',timeout=10)
                        nodes=comfy.request('/object_info',timeout=10)
                        report=describe_inventory(system,nodes,frozen,gpu_available)
                        client.request('/api/cloud-generation/inventory',report)
                        inventory_due=time.monotonic()+30;last_address=address
                    if report['status']=='ready':
                        value=client.request('/api/cloud-generation/claim',{'workflow_sha256':workflow,'gpu':report['gpu'][:240]})
                        if job := value.get('job'):
                            journal=Path(cache)/job['run_id']/job['attempt_id']/'comfy.json'
                            previous=comfy.address
                            if journal.is_file():previous=json.loads(journal.read_text(encoding='utf-8'))['hardware']['address']
                            if previous==comfy.address:execute(client,comfy,job,cache,stop)
                            else:
                                with gpu_lock('gbr-controller:comfyui:'+previous):execute(client,comfy_client(previous),job,cache,stop)
        except (CloudError,OSError,ValueError,RuntimeError,KeyError) as error:
            if once:raise
            LOG.warning('Hosted generation worker waiting: %s',error)
            last_address=None;report={}
            if client and time.monotonic()>=inventory_due:
                try:client.request('/api/cloud-generation/inventory',{'status':'unavailable','reachable':False,'reason':'ComfyUI or inventory probe failed: '+type(error).__name__})
                except (CloudError,OSError):pass
                inventory_due=time.monotonic()+15
        if once:return
        stop.wait(5)


def describe_inventory(system,nodes,workflow,gpu_available):
    def choices(node,key):
        value=nodes.get(node,{}).get('input',{}).get('required',{}).get(key,[[]])[0]
        return [v[:240] for v in value if isinstance(v,str)][:120] if isinstance(value,list) else []
    models={label:choices(node,key) for label,node,key in [
        ('Text encoders','CLIPLoader','clip_name'),('Diffusion models','UNETLoader','unet_name'),('VAEs','VAELoader','vae_name')]}
    missing=sorted({n['class_type'] for n in workflow['graph'].values()}-set(nodes))
    missing_models=[label for label,values in models.items() if not any('minimax' in v.casefold() for v in values)]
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
