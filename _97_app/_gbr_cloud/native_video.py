"""Reuse the existing native video compositor and ComfyUI workflow."""
import json
from pathlib import Path
import threading
import time
from types import SimpleNamespace


def execute(client,task,assets,folder,cache,stop,comfy=None):
    from _gbr_preparation import video_render
    from _gbr_preparation.video_model import validate
    recipe=task['recipe']['video'];folder=Path(folder)
    last=[0.]
    def update(**value):
        fraction=value.pop('progress',value.get('fraction'))
        if fraction is not None:value['fraction']=fraction
        if time.monotonic()-last[0]<2 and fraction is not None and fraction<1:return
        client.request('/api/cloud/tasks/'+task['id']+'/progress',{'lease':task['lease'],'progress':value});last[0]=time.monotonic()
    def asset(identifier):
        if identifier not in assets:raise ValueError('Required video asset is unavailable')
        return client.download(assets[identifier],cache)
    if task['kind']=='video_import':
        path=asset(task['recipe']['import_asset_id']);video_render.probe(path)
        output=folder/'clip.webm'
        video_render.run(['-i',str(path),'-an','-c:v','libvpx-vp9','-crf','24','-b:v','0','-cpu-used','4',str(output)],folder,stop,lambda value:update(phase='converting_video',progress=value),recipe['zone']['seconds'])
        metadata={'video':video_render.probe(output)};kind='video_clip'
    elif task['kind']=='video_clip':
        if not comfy:raise ValueError('This paired machine has no configured ComfyUI connection')
        from _gbr_preparation.video import VideoStudio
        # Its durable local receipt reconnects to an acknowledged prompt after a restart.
        receipt=Path(cache)/(task['id']+'-comfy.json')
        state=json.loads(receipt.read_text(encoding='utf-8')) if receipt.is_file() else {}
        def progress(identifier,**values):
            state.update(values);temporary=receipt.with_suffix('.tmp');temporary.write_text(json.dumps(state),encoding='utf-8');temporary.replace(receipt)
            update(**{k:v for k,v in values.items() if k in {'phase','message','elapsed_seconds','progress'}})
        processor=VideoStudio.__new__(VideoStudio)
        processor.prep=SimpleNamespace(artifact=asset)
        processor.db=SimpleNamespace(one=lambda *args:{'telemetry_json':json.dumps(state)})
        processor.stopped=stop;processor.update=progress
        output=processor.generate_clip(task,{**recipe,'address':comfy,'model_catalogue':task['recipe'].get('model_catalogue',[])},folder,stop)
        metadata={'video':video_render.probe(output)};kind='video_clip'
    else:
        project=validate(recipe['project'],recipe['artwork_width'],recipe['artwork_height'],recipe['duration'])
        clips={zid:{**info,'path':asset(info['artifact_id'])} for zid,info in recipe['clips'].items()}
        if task['kind']=='video_export':
            zone=next(z for z in project['zones'] if z['id']==recipe['zone_id'])
            output=video_render.cycle(zone,clips[zone['id']]['path'],folder,project['fps'],stop,webm=True)
        else:
            output=video_render.render(project,asset(recipe['artwork_id']),asset(recipe['input_artifact_id']),clips,recipe['words'],recipe['duration'],folder,stop,
                lambda value:update(phase='rendering_video',progress=value),recipe.get('start',0),recipe.get('seconds'))
        metadata={};kind=task['kind']
    return {'output':str(output),'artifact_kind':kind,'metadata':metadata}
