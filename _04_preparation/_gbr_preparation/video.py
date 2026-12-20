"""Artwork animations, clip reviews and local renders on the shared GBR ledger."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import time
from urllib.parse import urlencode
from urllib.parse import urlsplit
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import uuid
from .video_model import validate, cycle_seconds, placements, FONTS
from .video_workflow import compile_workflow, output_file
from . import video_render

MAX_IMPORT=128*1024**2


class VideoStudio:
    def __init__(self, prep):
        self.prep=prep;self.db=prep.db;self.generation=None
        self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='gbr-video')
        self.stopped=threading.Event();self.active=set();self.cancelled={};self.lock=threading.RLock()

    def close(self):
        self.stopped.set()
        for stop in list(self.cancelled.values()):stop.set()
        self.pool.shutdown(wait=False,cancel_futures=True)

    def revision(self, gid, identifier=None):
        row=self.db.one("SELECT * FROM processing_tasks WHERE generation_id=? AND kind='video_project' AND status='done'"+
            (' AND id=?' if identifier else ' ORDER BY rowid DESC LIMIT 1'),(gid,identifier) if identifier else (gid,))
        if identifier and not row:raise KeyError('Video project not found')
        if row:row['recipe']=json.loads(row['recipe_json'])
        return row

    def context(self, gid, audio_id=None, artwork_id=None):
        from PIL import Image
        from .service import digest, canonical
        self.prep.require();audio_id=audio_id or None
        row,source=self.prep.source(gid,artifact_id=audio_id)
        reviewed=self.db.one('SELECT r.id FROM latest_reviews r JOIN generations g ON g.audio_id=r.audio_id WHERE g.id=?',(gid,))
        imported=self.db.one("SELECT id FROM processing_tasks WHERE generation_id=? AND kind='library_import' AND status='done'",(gid,))
        selected=self.db.one("SELECT 1 FROM publishing_selection WHERE generation_id=? AND status IN ('selected','published')",(gid,))
        if not selected or not (reviewed or imported):raise ValueError('Approve the song for distribution before creating its video')
        editorial=self.prep.editorial(gid,audio_id)
        if not editorial['approved'] or not editorial['lyric_task_id'] or editorial.get('lyric_revision_missing'):
            raise ValueError('Align, check and approve lyrics for this exact audio before creating its video')
        if any(w.get('estimated') for w in editorial['words'] if not w.get('omitted')):
            raise ValueError('Resolve estimated lyric timings and approve lyrics before creating a video')
        if not artwork_id:raise ValueError('Attach and select album artwork before creating its video')
        art=self.db.one("SELECT * FROM generation_artifacts WHERE id=? AND kind IN ('album_artwork','cover_artwork') AND json_extract(metadata_json,'$.source_generation_id')=?",(artwork_id,gid))
        if not art:raise ValueError('Choose artwork attached to this recording')
        artwork=self.prep.artifact(artwork_id)
        if digest(artwork)!=art['sha256']:raise ValueError('Album artwork changed; attach a fresh copy')
        latest_song=self.prep.song_projects.revision(gid)
        if latest_song and editorial.get('song_project_id')!=latest_song['id']:
            raise ValueError('Render and select the latest song master so video lyrics follow the saved song timeline')
        with Image.open(artwork) as image:width,height=image.size
        return dict(input_artifact_id=audio_id,source_sha256=editorial['source_sha256'],artwork_id=artwork_id,
                    artwork_sha256=art['sha256'],artwork_width=width,artwork_height=height,duration=row['duration'],
                    lyrics_sha256=hashlib.sha256(canonical(editorial['words']).encode()).hexdigest(),
                    words=editorial['words'],lyric_task_id=editorial['lyric_task_id'],song_project_id=editorial.get('song_project_id'))

    def options(self):
        entries=self.generation.workers.entries() if self.generation else []
        return dict(fonts=FONTS,ffmpeg=bool(shutil.which('ffmpeg') and shutil.which('ffprobe')),
            workers=[dict(id=e['id'],name=e.get('name') or e['connection']['address']) for e in entries
                     if e.get('enabled') and (e.get('connection') or {}).get('backend')=='comfyui' and not e.get('runpod')])

    def get(self, gid, audio_id=None, artwork_id=None):
        latest=self.revision(gid);recipe=latest['recipe'] if latest else {}
        # Explicit choices come from the same Preparation recording, never a URL.
        audio_id=audio_id if audio_id is not None else recipe.get('input_artifact_id')
        artwork_id=artwork_id or recipe.get('artwork_id')
        context=None;reason=None
        try:context=self.context(gid,audio_id,artwork_id)
        except (ValueError,FileNotFoundError,KeyError) as error:reason=str(error)
        document=deepcopy(recipe.get('project')) or validate({},1254,1254,context['duration'] if context else 1)
        jobs=self.jobs(gid)
        return dict(eligible=not reason,reason=reason,revision_id=latest['id'] if latest else None,
                    context=context,project=document,jobs=jobs,options=self.options(),
                    stale=bool(context and latest and any(context[k]!=recipe.get(k) for k in ('source_sha256','artwork_sha256','lyrics_sha256'))),
                    versions=self.db.all("SELECT id,created_at FROM processing_tasks WHERE generation_id=? AND kind='video_project' ORDER BY rowid DESC LIMIT 50",(gid,)))

    def save(self, gid, body, internal=False):
        from .service import canonical
        with self.prep.lock:
            self.prep.editable(gid)
            latest=self.revision(gid)
            if body.get('parent_revision_id')!=(latest['id'] if latest else None):raise ValueError('Video changed elsewhere. Reload its saved project before saving')
            context=self.context(gid,body.get('input_artifact_id'),body.get('artwork_id'))
            document=validate(body.get('project'),context['artwork_width'],context['artwork_height'],context['duration'])
            previous={z['id']:z for z in latest['recipe']['project']['zones']} if latest else {}
            for zone in document['zones']:
                old=previous.get(zone['id'],{})
                if not internal and (zone.get('clip_task_id')!=old.get('clip_task_id') or zone['review']!=old.get('review','pending')):
                    raise ValueError('Approve or reject clips using their review controls')
                if zone.get('clip_task_id'):
                    task=self.clip_task(gid,zone['clip_task_id']);frozen=json.loads(task['recipe_json'])
                    expected=[context['artwork_sha256'],*[zone[k] for k in ('x','y','w','h')],zone['prompt'],zone['seconds'],zone['seed']]
                    actual=[frozen['artwork_sha256'],*[frozen['zone'][k] for k in ('x','y','w','h')],frozen['zone']['prompt'],frozen['zone']['seconds'],frozen['zone']['seed']]
                    if expected!=actual:
                        zone.update(clip_task_id=None,review='pending')
                    elif task['status']=='done':
                        media=self.media(gid,task['id']);cycle_seconds(zone,media['duration'])
                    elif zone['review']=='approved':raise ValueError('Wait for the clip to finish before approval')
            ready={z['id']:self.media(gid,z['clip_task_id'])['duration'] for z in document['zones'] if z.get('clip_task_id') and self.clip_task(gid,z['clip_task_id'])['status']=='done'}
            if all(p['zone_id'] in ready for p in document['timeline']):placements(document,ready,context['duration'])
            recipe={**context,'project':document,'parent_revision_id':body.get('parent_revision_id')}
            if latest and canonical({k:v for k,v in recipe.items() if k!='parent_revision_id'})==canonical({k:v for k,v in latest['recipe'].items() if k!='parent_revision_id'}):return self.get(gid,context['input_artifact_id'],context['artwork_id'])
            self.prep._insert(gid,'video_project',recipe,context['source_sha256'],'done')
        return self.get(gid,context['input_artifact_id'],context['artwork_id'])

    def save_document(self, gid, latest, document):
        recipe=latest['recipe']
        return self.save(gid,dict(parent_revision_id=latest['id'],input_artifact_id=recipe['input_artifact_id'],artwork_id=recipe['artwork_id'],project=document),internal=True)

    def clip_task(self, gid, task_id):
        task=self.db.one("SELECT * FROM processing_tasks WHERE id=? AND generation_id=? AND kind='video_clip'",(task_id,gid))
        if not task:raise ValueError('Choose a video clip belonging to this recording')
        return task

    def media(self, gid, task_id):
        task=self.clip_task(gid,task_id)
        if task['status']!='done':raise ValueError('This clip has not finished generating')
        artifact=self.db.one("SELECT * FROM generation_artifacts WHERE json_extract(metadata_json,'$.processing_task_id')=? AND kind='video_clip'",(task_id,))
        if not artifact:raise FileNotFoundError('Generated clip is unavailable')
        details=json.loads(artifact['metadata_json'])
        return dict(path=self.prep.artifact(artifact['id']),artifact_id=artifact['id'],sha256=artifact['sha256'],**details['video'])

    def jobs(self, gid):
        rows=self.db.all("SELECT id,kind,status,created_at,started_at,completed_at,error,telemetry_json,recipe_json FROM processing_tasks WHERE generation_id=? AND kind IN ('video_clip','video_render','video_preview','video_export') ORDER BY rowid DESC LIMIT 300",(gid,))
        latest=self.revision(gid)
        present={row['id'] for row in rows}
        missing=[z['clip_task_id'] for z in latest['recipe']['project']['zones'] if z.get('clip_task_id') and z['clip_task_id'] not in present] if latest else []
        if missing:
            marks=','.join('?' for _ in missing)
            rows+=self.db.all(f'SELECT id,kind,status,created_at,started_at,completed_at,error,telemetry_json,recipe_json FROM processing_tasks WHERE generation_id=? AND id IN ({marks})',(gid,*missing))
        for row in rows:
            recipe=json.loads(row.pop('recipe_json'));row['zone_id']=recipe.get('zone',{}).get('id') or recipe.get('zone_id')
            row['telemetry']=json.loads(row.pop('telemetry_json'))
            row['telemetry'].pop('workflow',None)
            if row['kind']=='video_clip' and row['status']=='done':
                artifact=self.db.one("SELECT metadata_json FROM generation_artifacts WHERE json_extract(metadata_json,'$.processing_task_id')=? AND kind='video_clip'",(row['id'],))
                if artifact:row['telemetry']['video_duration']=json.loads(artifact['metadata_json'])['video']['duration']
            row['artifacts']=self.db.all("SELECT id,kind FROM generation_artifacts WHERE json_extract(metadata_json,'$.processing_task_id')=?",(row['id'],))
        return rows

    def worker(self, identifier):
        if not self.generation:raise ValueError('Configure a local ComfyUI worker in Settings')
        worker=self.generation.workers.get(identifier)
        connection=worker.get('connection') or {}
        if not worker.get('enabled') or worker.get('runpod') or connection.get('backend')!='comfyui':raise ValueError('Select an enabled desktop ComfyUI worker')
        return worker

    def generate(self, gid, zone_ids, worker_id, reviewed=False):
        from .service import digest
        worker=self.worker(worker_id)
        with self.prep.lock:
            latest=self.revision(gid)
            if not latest:raise ValueError('Save crop zones and prompts first')
            recipe=latest['recipe'];self.assert_context(gid,recipe)
            document=deepcopy(recipe['project']);chosen=[z for z in document['zones'] if z['id'] in zone_ids]
            if not chosen:raise ValueError('Select at least one crop zone')
            identifiers=[]
            for zone in chosen:
                if not zone['prompt'].strip():raise ValueError('Enter a positive prompt for '+zone['name'])
                if zone['review']=='rejected' and not reviewed:raise ValueError('Review the rejected clip’s prompt before requeueing it')
                if zone.get('clip_task_id') and self.clip_task(gid,zone['clip_task_id'])['status'] in ('queued','running'):
                    raise ValueError('This zone already has a clip in the queue')
            for zone in chosen:
                frozen={k:recipe[k] for k in ('artwork_id','artwork_sha256','input_artifact_id','source_sha256','lyrics_sha256')}
                frozen.update(zone=deepcopy(zone),worker_id=worker_id,address=worker['connection']['address'],attempt_nonce=uuid.uuid4().hex)
                task_id=self.prep._insert(gid,'video_clip',frozen,recipe['source_sha256'])
                zone.update(clip_task_id=task_id,review='pending');identifiers.append(task_id)
            result=self.save_document(gid,latest,document)
            for task_id in identifiers:self.enqueue(task_id)
            return result

    def assert_context(self, gid, recipe):
        current=self.context(gid,recipe['input_artifact_id'],recipe['artwork_id'])
        if any(current[key]!=recipe[key] for key in ('source_sha256','artwork_sha256','lyrics_sha256')):
            raise ValueError('Audio, artwork or lyrics changed. Save the video project against the current recording before continuing')
        return current

    def review(self, gid, zone_id, approved):
        with self.prep.lock:
            latest=self.revision(gid)
            if not latest:raise ValueError('Save the video project first')
            document=deepcopy(latest['recipe']['project'])
            zone=next((z for z in document['zones'] if z['id']==zone_id),None)
            if not zone or not zone.get('clip_task_id'):raise ValueError('Generate a clip for this zone first')
            self.media(gid,zone['clip_task_id'])
            zone['review']='approved' if approved else 'rejected'
            if not approved:document['timeline']=[p for p in document['timeline'] if p['zone_id']!=zone_id]
            return self.save_document(gid,latest,document)

    def all_approved(self, recipe):
        if any(z['review']!='approved' or not z.get('clip_task_id') for z in recipe['project']['zones']):
            raise ValueError('Approve every remaining clip or delete its zone before exporting')

    def render(self, gid, preview=False, start=0, seconds=10, zone_id=None):
        from .service import digest
        with self.prep.lock:
            latest=self.revision(gid)
            if not latest:raise ValueError('Save a video project first')
            recipe=deepcopy(latest['recipe']);self.assert_context(gid,recipe);self.all_approved(recipe)
            recipe['video_revision_id']=latest['id']
            recipe['clips']={}
            for zone in recipe['project']['zones']:
                media=self.media(gid,zone['clip_task_id'])
                if digest(media['path'])!=media['sha256']:raise ValueError('A generated clip changed; regenerate it before rendering')
                recipe['clips'][zone['id']]={k:v for k,v in media.items() if k!='path'}
            placements(recipe['project'],{k:v['duration'] for k,v in recipe['clips'].items()},recipe['duration'])
            if preview:
                if not 0<=start<recipe['duration'] or not 1<=seconds<=30:raise ValueError('Choose a preview of 1–30 seconds inside the song')
                recipe.update(start=start,seconds=seconds)
            if zone_id:
                if zone_id not in recipe['clips']:raise ValueError('Choose an approved zone to export')
                recipe['zone_id']=zone_id
            kind='video_export' if zone_id else 'video_preview' if preview else 'video_render'
            identifier=self.prep._insert(gid,kind,recipe,recipe['source_sha256'])
            self.enqueue(identifier)
            return {'id':identifier}

    def enqueue(self, identifier):
        from .service import canonical
        with self.lock:
            if identifier in self.active or self.stopped.is_set():return
            self.active.add(identifier);self.cancelled[identifier]=threading.Event()
            telemetry=json.loads(self.db.one('SELECT telemetry_json FROM processing_tasks WHERE id=?',(identifier,))['telemetry_json'])
            self.db.execute('UPDATE processing_tasks SET telemetry_json=? WHERE id=?',(canonical({**telemetry,'owner':self.prep.owner()}),identifier))
            self.pool.submit(self.run,identifier)

    def update(self, identifier, **fields):
        from .service import canonical
        with self.lock:
            row=self.db.one('SELECT telemetry_json FROM processing_tasks WHERE id=?',(identifier,))
            if row:self.db.execute('UPDATE processing_tasks SET telemetry_json=? WHERE id=?',(canonical({**json.loads(row['telemetry_json']),**fields}),identifier))

    def cancel(self, gid, identifier):
        task=self.db.one("SELECT id,kind,status FROM processing_tasks WHERE generation_id=? AND id=? AND kind IN ('video_clip','video_render','video_preview','video_export')",(gid,identifier))
        if not task:raise KeyError('Video task not found')
        if task['status'] not in ('queued','running','interrupted'):return {'id':identifier,'status':task['status']}
        with self.lock:
            if identifier in self.cancelled:self.cancelled[identifier].set()
        # Deliberately never send ComfyUI's global interrupt: other work can run.
        self.db.execute("UPDATE processing_tasks SET status='cancelled',error='Removed from this video queue; an already submitted ComfyUI prompt may finish on its worker' WHERE id=?",(identifier,))
        return {'id':identifier,'status':'cancelled'}

    def resume(self, gid):
        rows=self.db.all("SELECT * FROM processing_tasks WHERE generation_id=? AND kind IN ('video_clip','video_render','video_preview','video_export') AND status IN ('queued','running','interrupted','failed')",(gid,))
        launched=[]
        for row in rows:
            if row['id'] in self.active:continue
            if json.loads(row['recipe_json']).get('imported'):continue
            owner=json.loads(row['telemetry_json']).get('owner',{})
            if owner.get('nonce')!=self.prep.owner_nonce and self.prep.processing.alive(owner):continue
            self.db.execute("UPDATE processing_tasks SET status='queued',error=NULL WHERE id=?",(row['id'],));self.enqueue(row['id']);launched.append(row['id'])
        return {'resumed':launched}

    def register(self, task, path, kind, extra=None):
        from .service import digest,canonical
        sha=digest(path);target=self.directory(task['generation_id'])/(sha+path.suffix)
        target.parent.mkdir(parents=True,exist_ok=True)
        if target.exists():
            if digest(target)!=sha:raise ValueError('Video output checksum collision')
        else:path.replace(target)
        identifier=task['id']+'-output'
        metadata={'processing_task_id':task['id'],'source_generation_id':task['generation_id'],**(extra or {})}
        self.db.execute('INSERT OR IGNORE INTO generation_artifacts VALUES(?,NULL,?,?,?,?,NULL,?)',
                        (identifier,kind,sha,str(target),target.stat().st_size,canonical(metadata)))
        return identifier

    def directory(self,gid):
        bundle=self.prep.bundle(gid);directory=bundle/'_video'
        if directory.is_symlink() or not directory.resolve().is_relative_to(bundle.resolve()):raise ValueError('Video files must stay inside the recording bundle')
        directory.mkdir(parents=True,exist_ok=True)
        return directory

    def run(self, identifier):
        from .service import now,digest
        stop=self.cancelled[identifier];task=self.db.one('SELECT * FROM processing_tasks WHERE id=?',(identifier,))
        try:
            if stop.is_set() or task['status']=='cancelled':return
            self.db.execute("UPDATE processing_tasks SET status='running',started_at=?,error=NULL WHERE id=?",(now(),identifier))
            recipe=json.loads(task['recipe_json']);gid=task['generation_id']
            directory=self.directory(gid)
            with tempfile.TemporaryDirectory(prefix='.render-',dir=directory) as temporary:
                folder=Path(temporary)
                if task['kind']=='video_clip':
                    path=self.generate_on_worker(task,recipe,folder,stop)
                    video=video_render.probe(path)
                    self.register(task,path,'video_clip',{'video':video})
                else:
                    self.assert_context(gid,recipe)
                    clips={z['id']:self.media(gid,z['clip_task_id']) for z in recipe['project']['zones']}
                    for zid,clip in clips.items():
                        if digest(clip['path'])!=recipe['clips'][zid]['sha256']:raise ValueError('Clip bytes changed after render was queued')
                    self.update(identifier,phase='Rendering local video',progress=0)
                    if task['kind']=='video_export':
                        zone=next(z for z in recipe['project']['zones'] if z['id']==recipe['zone_id'])
                        path=video_render.cycle(zone,clips[zone['id']]['path'],folder,recipe['project']['fps'],stop,webm=True)
                    else:
                        _,audio=self.prep.source(gid,artifact_id=recipe['input_artifact_id'])
                        path=video_render.render(recipe['project'],self.prep.artifact(recipe['artwork_id']),audio,clips,recipe['words'],recipe['duration'],folder,stop,
                            lambda value:self.update(identifier,progress=value),recipe.get('start',0),recipe.get('seconds'))
                    self.assert_context(gid,recipe)
                    self.register(task,path,task['kind'])
                if stop.is_set():raise InterruptedError('Video task cancelled')
            self.update(identifier,phase='Complete',progress=1)
            self.db.execute("UPDATE processing_tasks SET status='done',completed_at=?,error=NULL WHERE id=? AND status<>'cancelled'",(now(),identifier))
        except Exception as error:
            interrupted=self.stopped.is_set() or isinstance(error,InterruptedError)
            self.db.execute("UPDATE processing_tasks SET status=?,completed_at=?,error=? WHERE id=? AND status<>'cancelled'",('interrupted' if interrupted else 'failed',now(),str(error),identifier))
        finally:
            with self.lock:self.active.discard(identifier);self.cancelled.pop(identifier,None)

    def generate_on_worker(self,task,recipe,folder,stop):
        """Use the existing controller lock; local alignment must finish first."""
        sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'_99_tools/_workers_infdit'))
        from _gbr_worker.hardware import gpu_lock
        local=urlsplit(recipe['address']).hostname in ('127.0.0.1','localhost','::1')
        while not stop.is_set() and not self.stopped.is_set():
            alignment=self.db.one("SELECT id FROM processing_tasks WHERE kind='lyric_alignment' AND status IN ('running','queued') AND COALESCE(json_extract(recipe_json,'$.execution_device'),'auto')<>'cpu' AND json_extract(telemetry_json,'$.remote.id') IS NULL LIMIT 1") if local else None
            if local and (alignment or self.prep.local_generation_busy()):
                self.update(task['id'],phase='Waiting for the local GPU');stop.wait(2);continue
            with ExitStack() as stack:
                try:stack.enter_context(gpu_lock('gbr-controller:comfyui:'+recipe['address'].rstrip('/')))
                except RuntimeError:
                    self.update(task['id'],phase='Waiting for the ComfyUI worker controller');stop.wait(2);continue
                return self.generate_clip(task,recipe,folder,stop)
        raise InterruptedError('Video generation interrupted')

    def generate_clip(self, task, recipe, folder, stop):
        from PIL import Image
        from .service import digest
        sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'_99_tools/_workers_comfyui'))
        from client import Client,HEADERS
        client=Client(recipe['address']);identifier=task['id']
        artwork=self.prep.artifact(recipe['artwork_id'])
        if digest(artwork)!=recipe['artwork_sha256']:raise ValueError('Crop artwork changed since queueing')
        zone=recipe['zone'];telemetry=json.loads(self.db.one('SELECT telemetry_json FROM processing_tasks WHERE id=?',(identifier,))['telemetry_json'])
        prompt_id=telemetry.get('prompt_id')
        if telemetry.get('submission_started') and not prompt_id:
            candidates=[]
            queue=client.prompt_queue()
            for entry in queue['queue_running']+queue['queue_pending']:
                if len(entry)>3 and entry[3].get('gbr_video_task')==identifier:candidates.append(entry[1])
            for pid,history in client.request('/history?max_items=300').items():
                prompt=history.get('prompt',[])
                if len(prompt)>3 and prompt[3].get('gbr_video_task')==identifier:candidates.append(pid)
            if len(set(candidates))!=1:raise ValueError('ComfyUI submission acknowledgement is unavailable. Inspect its queue/history before generating a new attempt; this task was not submitted twice')
            prompt_id=candidates[0];self.update(identifier,prompt_id=prompt_id)
        if not prompt_id:
            self.update(identifier,phase='Checking Wan workflow and models')
            inventory=client.request('/object_info')
            graph=compile_workflow('crop.png',zone['prompt'],zone['w'],zone['h'],zone['seconds'],zone['seed'],'gbr-video/'+identifier,inventory,recipe.get('model_catalogue',()))
            with Image.open(artwork) as image:
                cropped=image.convert('RGB').crop((zone['x'],zone['y'],zone['x']+zone['w'],zone['y']+zone['h']))
                cropped=cropped.resize((graph['203:202']['inputs']['width'],graph['203:202']['inputs']['height']),Image.Resampling.LANCZOS)
                stream=io.BytesIO();cropped.save(stream,format='PNG');raw=stream.getvalue()
            client._prefix(15)
            boundary='gbr'+uuid.uuid4().hex
            body=(f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="{identifier}.png"\r\nContent-Type: image/png\r\n\r\n'.encode()+raw+f'\r\n--{boundary}--\r\n'.encode())
            request=Request(client.address+client.prefix+'/upload/image',data=body,headers={**HEADERS,'Content-Type':'multipart/form-data; boundary='+boundary})
            with urlopen(request,timeout=45) as response:uploaded=json.load(response)
            image_name='/'.join(x for x in (uploaded.get('subfolder'),uploaded['name']) if x)
            graph['gbr_crop']['inputs']['image']=image_name
            if stop.is_set():raise InterruptedError('Video task cancelled')
            self.update(identifier,submission_started=True,phase='Sending crop to ComfyUI',workflow=graph)
            try:response=client.request('/prompt',dict(prompt=graph,client_id=identifier,extra_data={'gbr_video_task':identifier}))
            except HTTPError as error:
                if error.code==400:
                    self.update(identifier,submission_started=False)
                    raise ValueError('ComfyUI rejected video workflow: '+error.read(8000).decode('utf-8',errors='replace')) from None
                raise
            if response.get('node_errors') or not response.get('prompt_id'):
                self.update(identifier,submission_started=False)
                raise ValueError('ComfyUI rejected video workflow: '+json.dumps(response))
            prompt_id=response['prompt_id'];self.update(identifier,prompt_id=prompt_id)
        start=time.monotonic();live=None
        try:
            while not stop.is_set() and not self.stopped.is_set():
                history=client.request('/history/'+prompt_id).get(prompt_id)
                if history:
                    if history.get('status',{}).get('status_str')=='error':raise RuntimeError('ComfyUI video error: '+json.dumps(history['status']))
                    if history.get('status',{}).get('completed'):
                        ref=output_file(history);break
                queue=client.prompt_queue();running=any(row[1]==prompt_id for row in queue['queue_running'])
                self.update(identifier,phase='Generating animation' if running else 'Waiting in ComfyUI queue',elapsed_seconds=round(time.monotonic()-start))
                if time.monotonic()-start>14400:raise RuntimeError('ComfyUI video is still pending after four hours. Resume to reconnect to the same prompt')
                if running:
                    if live is None:
                        from live_progress import PromptProgress
                        frozen=json.loads(self.db.one('SELECT telemetry_json FROM processing_tasks WHERE id=?',(identifier,))['telemetry_json'])
                        live=PromptProgress(client.address,client.prefix,identifier,frozen.get('workflow',{}),HEADERS['User-Agent'])
                    def report():
                        snapshot=live.snapshot();values={**snapshot}
                        if snapshot['step'] is not None and snapshot['steps']:
                            # The two advanced samplers each cover half of the
                            # four-step schedule. This is step progress only.
                            half=.5 if live.node=='203:200:219' else 0
                            values['progress']=min(.95,max(0,(half+snapshot['step']/snapshot['steps']*.5)*.9))
                        self.update(identifier,**values)
                    live.wait(prompt_id,1,report)
                else:stop.wait(2)
            else:raise InterruptedError('Video task interrupted; resume reconnects to the same ComfyUI prompt')
        finally:
            if live:live.close()
        self.update(identifier,phase='Downloading generated clip')
        target=folder/'clip.webm'
        with client._open(client.prefix+'/view?'+urlencode(ref),timeout=180) as response,target.open('wb') as output:
            total=0
            while chunk:=response.read(1024**2):
                total+=len(chunk)
                if total>MAX_IMPORT:raise ValueError('Generated crop video exceeds 128 MiB')
                output.write(chunk)
        return target

    def import_clip(self, gid, zone_id, raw):
        """Existing experiments can be assigned to a saved crop without diffusion."""
        from .service import now
        with self.prep.lock:
            latest=self.revision(gid)
            if not latest:raise ValueError('Save a video project first')
            recipe=latest['recipe'];self.assert_context(gid,recipe)
            document=deepcopy(recipe['project']);zone=next((z for z in document['zones'] if z['id']==zone_id),None)
            if not zone:raise ValueError('Choose a saved crop zone')
            if zone.get('clip_task_id') and self.clip_task(gid,zone['clip_task_id'])['status'] in ('queued','running'):
                raise ValueError('Cancel this zone’s queued generation before importing a clip')
            if not raw or len(raw)>MAX_IMPORT:raise ValueError('Choose a video up to 128 MiB')
            frozen={**{k:recipe[k] for k in ('source_sha256','artwork_id','artwork_sha256')},'zone':deepcopy(zone),'imported':True,'attempt_nonce':uuid.uuid4().hex}
            identifier=self.prep._insert(gid,'video_clip',frozen,recipe['source_sha256'],'done')
            directory=self.directory(gid)
            try:
                with tempfile.TemporaryDirectory(prefix='.import-',dir=directory) as temporary:
                    folder=Path(temporary);source=folder/'input.video';source.write_bytes(raw)
                    info=video_render.probe(source)
                    if not 4.5<=info['duration']<=21:raise ValueError('Import a clip between 5 and 20 seconds')
                    target=folder/'clip.webm'
                    video_render.run(['-i',str(source),'-an','-c:v','libvpx-vp9','-crf','24','-b:v','0','-cpu-used','4',str(target)],folder)
                    self.register({'id':identifier,'generation_id':gid},target,'video_clip',{'video':video_render.probe(target)})
                zone.update(clip_task_id=identifier,review='pending')
                return self.save_document(gid,latest,document)
            except Exception as error:
                self.db.execute("UPDATE processing_tasks SET status='failed',error=? WHERE id=?",(str(error),identifier));raise

    def download(self, gid, artifact_id):
        latest=self.revision(gid)
        if not latest:raise ValueError('Save a video project first')
        self.all_approved(latest['recipe'])
        row=self.db.one("SELECT a.id,t.kind FROM generation_artifacts a JOIN processing_tasks t ON t.id=json_extract(a.metadata_json,'$.processing_task_id') WHERE a.id=? AND t.generation_id=? AND t.status='done' AND t.kind IN ('video_clip','video_render','video_preview','video_export')",(artifact_id,gid))
        if not row:raise KeyError('Video output not found')
        return self.prep.artifact(artifact_id)
