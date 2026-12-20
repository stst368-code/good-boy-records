"""Bind Simon's fast Wan 2.2 / Lightx2v workflow to a single uploaded crop."""
from copy import deepcopy
import json
import math
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[1]/'_workflows/albumcoveranimator2.json'


def compile_workflow(image, prompt, width, height, seconds, seed, prefix, inventory=None,model_catalogue=()):
    if not 5 <= seconds <= 20:raise ValueError('Video clips must be 5–20 seconds')
    graph=json.loads(WORKFLOW.read_text(encoding='utf-8'))
    # Remove the dataset loader and preview nodes, which are UI-only outputs.
    for key in list(graph):
        if key.startswith('214:'):del graph[key]
    graph['gbr_crop']={'class_type':'LoadImage','inputs':{'image':image}}
    graph['198:11']['inputs']['text']=prompt
    inputs=graph['203:202']['inputs']
    # Wan expects spatial multiples of 16 and 4n+1 frames. The compositor maps
    # this resized result back to the EXACT source rectangle, never the preview.
    inputs.update(width=max(32,round(width/16)*16),height=max(32,round(height/16)*16),
                  length=math.ceil((seconds*16-1)/4)*4+1,batch_size=1,start_image=['gbr_crop',0])
    graph['203:166']['inputs']['fps']=16
    graph['108']['inputs'].update(filename_prefix=prefix,format='webm',codec='auto')
    graph['108']['inputs'].pop('format.codec',None)
    for node in graph.values():
        if node['class_type']=='KSamplerAdvanced':node['inputs']['noise_seed']=seed
    if inventory is not None:
        for node in graph.values():
            kind=node['class_type']
            if kind not in inventory:raise ValueError('ComfyUI is missing video node '+kind)
            schema=inventory[kind].get('input',{})
            for key,value in node['inputs'].items():
                option=schema.get('required',{}).get(key,schema.get('optional',{}).get(key))
                if option and isinstance(option[0],list) and not isinstance(value,list) and value not in option[0]:
                    candidates=[r['filename'] for r in model_catalogue if value in r.get('aliases',[]) and r['filename'] in option[0]]
                    if len(set(candidates))==1:node['inputs'][key]=candidates[0]
                    else:raise ValueError(f'ComfyUI {kind}: missing/unsupported {key}: {value}')
    return graph


def output_file(history):
    files=[]
    for output in history.get('outputs',{}).values():
        for key in ('images','videos','gifs'):
            files.extend(item for item in output.get(key,[]) if isinstance(item,dict) and
                         str(item.get('filename','')).lower().endswith(('.webm','.mp4','.mkv')))
    if len(files)!=1:raise ValueError('Expected one generated video in ComfyUI history')
    return {key:files[0].get(key,'output' if key=='type' else '') for key in ('filename','subfolder','type')}
