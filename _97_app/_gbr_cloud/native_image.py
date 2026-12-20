"""Checkpoint-based ComfyUI text-to-image, with a fenced task receipt."""
import json
import time
from pathlib import Path
from urllib.parse import urlencode

NODES={'CheckpointLoaderSimple','CLIPTextEncode','EmptyLatentImage','KSampler','VAEDecode','SaveImage'}

def supported_models(inventory,rows):
    if not NODES<=set(inventory):return []
    choices=inventory['CheckpointLoaderSimple'].get('input',{}).get('required',{}).get('ckpt_name',[[]])[0]
    return [r['filename'] for r in rows if r['role']=='checkpoint' and r['filename'] in choices]


def graph(image,model,identifier):
    def node(kind,**inputs):return {'class_type':kind,'inputs':inputs}
    return {'1':node('CheckpointLoaderSimple',ckpt_name=model),
            '2':node('CLIPTextEncode',clip=['1',1],text=image['prompt']),
            '3':node('CLIPTextEncode',clip=['1',1],text=image['negative']),
            '4':node('EmptyLatentImage',width=image['width'],height=image['height'],batch_size=1),
            '5':node('KSampler',model=['1',0],positive=['2',0],negative=['3',0],latent_image=['4',0],seed=int(image['seed']),steps=image['steps'],cfg=image['cfg'],sampler_name='euler',scheduler='normal',denoise=1.0),
            '6':node('VAEDecode',samples=['5',0],vae=['1',2]),
            '7':node('SaveImage',images=['6',0],filename_prefix='gbr-image/'+identifier)}

def execute(client,task,folder,cache,stop,comfy):
    from .generation_worker import worker_modules
    from PIL import Image
    ComfyClient,_=worker_modules()
    if not comfy:raise ValueError('ComfyUI is not configured')
    worker=ComfyClient(comfy);identifier=task['id'];image=task['recipe']['image']
    receipt=cache/(identifier+'-image.json')
    def save(state):
        tmp=receipt.with_suffix('.tmp');tmp.write_text(json.dumps(state));tmp.replace(receipt)
    state=json.loads(receipt.read_text()) if receipt.exists() else {}
    def progress(phase):
        client.request('/api/cloud/tasks/'+identifier+'/progress',{'lease':task['lease'],'progress':{'phase':phase}})
    models=supported_models(worker.request('/object_info'),task['recipe']['model_catalogue'])
    model=next((m for m in image['models'] if m in models),None)
    if not model:raise ValueError('Requested image checkpoint is not available on this worker')
    if state and not state.get('prompt_id'):
        candidates=[r[1] for rows in worker.prompt_queue().values() for r in rows if len(r)>3 and r[3].get('gbr_image_task')==identifier]
        candidates += [pid for pid,h in worker.request('/history?max_items=300').items() if len(h.get('prompt',[]))>3 and h['prompt'][3].get('gbr_image_task')==identifier]
        if len(set(candidates))!=1:raise ValueError('Image prompt acknowledgement is uncertain; inspect ComfyUI before retrying')
        state['prompt_id']=candidates[0];save(state)
    if not state:
        state={'model':model};save(state)
        response=worker.request('/prompt',{'prompt':graph(image,model,identifier),'client_id':identifier,'extra_data':{'gbr_image_task':identifier}})
        if not response.get('prompt_id') or response.get('node_errors'):raise ValueError('ComfyUI rejected image workflow')
        state['prompt_id']=response['prompt_id'];save(state)
    pid=state['prompt_id'];deadline=time.monotonic()+3600
    while not stop.is_set() and time.monotonic()<deadline:
        progress('Generating image')
        history=worker.request('/history/'+pid).get(pid,{})
        if history.get('status',{}).get('status_str')=='error':raise RuntimeError('ComfyUI image generation failed')
        if history.get('status',{}).get('completed'):
            files=[f for o in history.get('outputs',{}).values() for f in o.get('images',[]) if f.get('type')=='output']
            if len(files)!=1 or not files[0]['filename'].startswith(identifier) or files[0].get('subfolder')!='gbr-image':raise ValueError('Unexpected image output')
            output=folder/'cover.png';worker._prefix(15)
            with worker._open(worker.prefix+'/view?'+urlencode(files[0]),timeout=90) as r:raw=r.read(14*1024**2+1)
            if len(raw)>14*1024**2:raise ValueError('Image exceeded output size limit')
            output.write_bytes(raw)
            with Image.open(output) as im:
                if im.format!='PNG' or im.size!=(image['width'],image['height']):raise ValueError('Invalid image result')
                im.verify()
            return {'output':str(output),'artifact_kind':'cover_artwork','metadata':{'model':state['model'],'seed':image['seed']}}
        stop.wait(5)
    raise InterruptedError('Image generation stopped or timed out')
