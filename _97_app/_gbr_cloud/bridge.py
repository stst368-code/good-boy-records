"""Desktop cache/sync and authenticated streaming proxy for the existing Studio UI."""
from contextlib import closing
import json
import os
from pathlib import Path
import threading
from urllib.error import HTTPError
from urllib.request import Request,build_opener

from .client import Client,CloudError,NoRedirect,request_headers


class Bridge:
    def __init__(self,root,prep,generation=None,publisher=None):
        self.root,self.prep=Path(root),prep
        self.config=self.root/'_97_app/_runtime/cloud-device.json'
        self.state_path=self.config.with_name('cloud-sync-state.json')
        self.state=json.loads(self.state_path.read_text(encoding='utf-8')) if self.state_path.is_file() else {}
        self.stop=threading.Event();self.processor_stop=threading.Event();self.wake=threading.Event();self.thread=None;self.worker=None;self.error='';self.last_sync=None;self.active=''
        self.controller=None
        self.local_media=None
        self.music_worker=None
        if generation is not None and publisher is not None:
            from .controller import DesktopController
            from .local_media import LocalMedia
            self.controller=DesktopController(self,generation,publisher)
            self.local_media=LocalMedia(self.config,prep)
    @property
    def configured(self):return self.config.is_file()
    def settings(self):return json.loads(self.config.read_text(encoding='utf-8')) if self.configured else {}
    def status(self):
        config=self.settings()
        return {'configured':bool(config),'url':config.get('url'),'name':config.get('name'),
                'render':config.get('render',False),'syncing':self.active,'last_sync':self.last_sync,'error':self.error,
                'recording_worker':{**self.local_media.status,'error':self.local_media.error} if self.local_media else {},
                'desktop_controller_error':(self.controller.failure or self.controller.catalogue_error) if self.controller else ''}
    def start(self):
        if not self.configured:return
        if self.controller:self.controller.start()
        if self.local_media:self.local_media.start()
        def loop():
            while not self.stop.is_set():
                try:self.sync_once()
                except (OSError,ValueError,RuntimeError) as error:self.error=str(error)
                self.wake.wait(10);self.wake.clear()
        if not self.thread or not self.thread.is_alive():
            self.stop.clear();self.thread=threading.Thread(target=loop,daemon=True,name='gbr-cloud-sync');self.thread.start()
        if not self.settings().get('standalone_worker') and self.controller and (not self.music_worker or not self.music_worker.is_alive()):
            from .generation_worker import discovered_comfy_url,run
            self.music_worker=threading.Thread(target=run,name='gbr-cloud-generation',daemon=True,
                args=(self.config,self.config.parent/'cloud-generation'),
                kwargs={'discover':lambda:discovered_comfy_url(self.controller.generation,local_only=True,configured=self.settings().get('comfy_url') or ''),'stop':self.stop,'respect_local_queue':True,'externally_busy':self.local_generation_busy})
            self.music_worker.start()
        if not self.settings().get('standalone_worker') and self.settings().get('render') and (not self.worker or not self.worker.is_alive()):
            self.processor_stop=threading.Event();worker_stop=self.processor_stop
            def process():
                from .worker import run
                while not worker_stop.is_set():
                    try:run(self.config,self.root/'_97_app/_runtime/cloud-media',alignment=True,stop=worker_stop,externally_busy=self.local_generation_busy)
                    except (OSError,ValueError,RuntimeError) as error:self.error=str(error);worker_stop.wait(10)
            self.worker=threading.Thread(target=process,daemon=True,name='gbr-cloud-processor');self.worker.start()
    def local_generation_busy(self):
        if not self.controller:return False
        from _gbr_generation.workers import is_local
        # Interrupted attempts can still be marked running in the generation ledger.
        for task in self.controller.generation.tasks(include_logs=False,live_only=True):
            connection=task.get('connection') or {}
            on_this_machine=connection.get('backend')=='local' or (connection.get('backend')=='comfyui' and is_local(connection.get('address','')))
            if on_this_machine:return True
        return False
    def close(self):
        if self.controller:self.controller.close()
        if self.local_media:self.local_media.close()
        self.stop.set();self.processor_stop.set();self.wake.set()
        if self.thread:self.thread.join(timeout=1)
        if self.worker:self.worker.join(timeout=1)
        if self.music_worker:self.music_worker.join(timeout=1)

    def processing(self,enabled):
        if not self.configured:raise ValueError('Connect Cloud Studio first')
        from _review.util import atomic_text
        config=self.settings();config['render']=enabled is True;atomic_text(self.config,json.dumps(config))
        try:self.config.chmod(0o600)
        except OSError:pass
        if not enabled:self.processor_stop.set()
        else:self.start()
        return self.status()

    def request_sync(self):
        if not self.configured:raise ValueError('Connect Cloud Studio first')
        self.start();self.wake.set()

    def save_state(self):
        from .codec import canonical
        self.state_path.parent.mkdir(parents=True,exist_ok=True)
        temporary=self.state_path.with_suffix('.tmp');temporary.write_text(canonical(self.state),encoding='utf-8');temporary.replace(self.state_path)

    def sync_once(self,*,force=False):
        from .sync import sync_recording
        from .codec import canonical
        from .core import now
        if not self.configured:return
        client=Client.load(self.config)
        from .generation_upload import upload_pending
        from .review_outbox import upload_pending as upload_review_copies
        errors=upload_review_copies(self.prep,client,self.stop)
        errors.extend(upload_pending(self.prep.db,client,self.root/'_02_generation'/'_runtime'/'cloud-review',self.stop))
        state=client.request('/api/cloud/sync-state')
        cloud={r['generation_id']:r for r in state['projects']}
        sync_issues=[]
        rows=self.prep.db.all("""WITH saved_bookmarks AS (
            SELECT generation_id,MAX(updated_at) updated_at FROM bookmarks GROUP BY generation_id
            )
            SELECT g.id generation_id,p.status,p.updated_at selection_updated_at,b.updated_at bookmarked_at,
            (SELECT id FROM processing_tasks t WHERE t.generation_id=g.id AND t.kind='song_project' AND t.status='done' ORDER BY t.rowid DESC LIMIT 1) head,
            (SELECT COALESCE(MAX(rowid),0) FROM processing_tasks t WHERE t.generation_id=g.id AND t.status='done') last_task,
            (SELECT COUNT(*) FROM processing_tasks t WHERE t.generation_id=g.id AND t.status='done') tasks
            FROM generations g JOIN songs s ON s.id=g.song_id
            LEFT JOIN publishing_selection p ON p.generation_id=g.id
            LEFT JOIN saved_bookmarks b ON b.generation_id=g.id
            WHERE b.updated_at IS NOT NULL OR (p.generation_id IS NOT NULL AND
                EXISTS(SELECT 1 FROM reviews r WHERE r.audio_id=g.audio_id))
            ORDER BY CASE WHEN b.updated_at IS NOT NULL AND lower(replace(s.title,' ','-'))='good-boy-records' THEN 0
                          WHEN p.status IN ('selected','published') THEN 1 ELSE 2 END,
                     coalesce(b.updated_at,p.selected_at) DESC,g.id""")
        if not state.get('bookmark_sync') and any(row['bookmarked_at'] and row['status'] not in {'selected','published'} for row in rows):
            errors.append('Update the hosted Cloud Studio to sync bookmarks')
        for row in rows:
            if self.stop.is_set():return
            gid=row['generation_id'];self.active=gid
            try:
                previous=self.state.get(gid,{});known=cloud.get(gid)
                if known and known['status']!=row['status'] and row['status']!='published':
                    stamp=known.get('selection_updated_at')
                    # A phone can flag a synced bookmark without the source machine online.
                    if known['status']=='published' or known['status']=='selected' and stamp and stamp>(row['selection_updated_at'] or ''):
                        changed=self.prep.db.execute('''INSERT INTO publishing_selection(generation_id,status,selected_at,published_at,updated_at)
                            VALUES(?,?,?,?,?) ON CONFLICT(generation_id) DO UPDATE SET status=excluded.status,
                              selected_at=coalesce(publishing_selection.selected_at,excluded.selected_at),
                              published_at=coalesce(publishing_selection.published_at,excluded.published_at),updated_at=excluded.updated_at
                            WHERE publishing_selection.updated_at IS ? AND publishing_selection.status<>'published' ''',
                            (gid,known['status'],known.get('selected_at'),known.get('published_at'),stamp or now(),row['selection_updated_at']))
                        if not changed:continue
                        row['status']=known['status']
                selection_guard={'expected_updated_at':known.get('selection_updated_at')} if known and 'selection_updated_at' in known else {}
                bookmark=bool(row['bookmarked_at']) and row['status'] not in {'selected','published'}
                if row['status'] not in {'selected','published'}:
                    if known and row['status'] and known['status']=='selected' and previous.get('status')!=row['status']:
                        client.request('/api/cloud/selection/'+gid,{'status':'not_selected',**selection_guard})
                        known={**known,'status':'not_selected'}
                        self.state[gid]={**previous,'status':row['status']};self.save_state()
                    if not bookmark or not state.get('bookmark_sync') or (known and known['status'] in {'selected','published'}):
                        continue
                if known and row['status']=='selected' and known['status'] not in {'selected','published'}:
                    client.request('/api/cloud/selection/'+gid,{'status':'selected',**selection_guard})
                sync_status='bookmarked' if bookmark else row['status']
                marker=[row['head'],row['last_task'],row['tasks']]
                if known and known['head_id']==row['head'] and previous.get('marker')==marker and previous.get('status')==sync_status:continue
                if not force and self.prep.db.one("SELECT 1 FROM processing_tasks WHERE generation_id=? AND kind='lyric_alignment' AND status IN ('waiting','queued','running')",(gid,)):continue
                local=self.prep.song_projects.get(gid,ready=not bookmark)
                signature=self.prep.db.one("SELECT COALESCE(MAX(rowid),0) n,COUNT(*) total FROM processing_tasks WHERE generation_id=? AND status='done'",(gid,))
                marker=[local['revision_id'],signature['n'],signature['total']]
                try:remote=client.request('/api/preparation/projects/'+gid+'/song-project')
                except CloudError as error:
                    if error.status!=404:raise
                    remote=None
                if remote and remote['revision_id']!=local['revision_id'] and remote['revision_id']!=previous.get('head'):
                    if previous.get('head')!=local['revision_id']:
                        raise ValueError('Both machines have unsynchronised versions of '+gid[:12]+'. Local and cloud versions were retained')
                    if remote['source_sha256']!=local['source_sha256']:raise ValueError('Cloud source differs; original local files were retained')
                    from _gbr_preparation.project_model import validate
                    clean=validate(remote['project'],remote['source_duration'],local['project']['words'])
                    recipe={'version':1,'project':clean,'input_artifact_id':remote.get('source_artifact_id'),
                            'source_duration':remote['source_duration'],'lyrics_sha256':remote['lyrics_sha256'],
                            'lyric_task_id':remote.get('lyric_task_id'),'label':'Cloud edit','parent_revision_id':local['revision_id'],'clip_hashes':{}}
                    identifier=remote['revision_id']
                    if identifier:
                        self.prep.db.execute("INSERT OR IGNORE INTO processing_tasks(id,generation_id,kind,status,fingerprint,recipe_json,input_sha256,created_at,completed_at) VALUES(?,?,'song_project','done',?,?,?,?,?)",
                            (identifier,gid,identifier,canonical(recipe),remote['source_sha256'],now(),now()))
                    local=remote;marker[0]=identifier
                    signature=self.prep.db.one("SELECT COALESCE(MAX(rowid),0) n,COUNT(*) total FROM processing_tasks WHERE generation_id=? AND status='done'",(gid,))
                    marker=[identifier,signature['n'],signature['total']]
                    self.state[gid]={'head':identifier,'marker':marker,'status':sync_status}
                    self.save_state()
                    self.last_sync=now();self.error=''
                    continue
                if remote and previous.get('marker')==marker and previous.get('status')==sync_status:continue
                result=sync_recording(self.prep,client,gid,expected_head=remote['revision_id'] if remote else None,
                                      bookmark=bookmark,packed=state.get('packed_sync') is True)
                self.state[gid]={'head':result['revision_id'],'marker':marker,'status':sync_status}
                self.save_state()
                self.last_sync=now();self.error=''
            except (OSError,ValueError,RuntimeError,KeyError) as error:
                errors.append(gid[:12]+': '+str(error))
                sync_issues.append({'generation_id':gid,'error':str(error) or type(error).__name__})
            finally:self.active=''
        try:
            self.report_sync_issues(client,sync_issues)
        except CloudError as error:
            if error.status!=404:errors.append('Could not send the sync issue report: '+str(error))
        except OSError as error:
            errors.append('Could not send the sync issue report: '+str(error))
        self.error='; '.join(errors[:3])+(f'; {len(errors)-3} more recordings need attention' if len(errors)>3 else '')

    def report_sync_issues(self,client,issues):
        report={'phase':'preparation','issues':issues[:200]}
        marker=(client.url,report)
        if marker!=getattr(self,'last_sync_issue_report',None):
            client.request('/api/local-media/sync-issues',report)
            self.last_sync_issue_report=marker

    def handles(self,path):
        # These scripts and styles belong to the local UI bundle. Proxy only
        # the data routes so desktop can load with an older hosted deployment.
        if path.startswith('/api/preparation/lyric-assets/') or path == '/api/censorship/matcher.js':
            return False
        return self.configured and (path.startswith('/api/preparation/') or path.startswith('/api/censorship') or
              path.startswith('/api/releases/projects/') or path.startswith('/api/releases/activity') or
              path.startswith('/api/releases/library/recordings/') and path.endswith('/prepare') or
              path in {'/api/releases/library/settings'} or path.startswith('/api/cloud/'))

    async def proxy(self,request):
        from fastapi.responses import StreamingResponse,JSONResponse
        from starlette.concurrency import run_in_threadpool
        from starlette.background import BackgroundTask
        client=Client.load(self.config)
        # The outer Studio middleware has already checked its login, CSRF and pairing.
        headers=request_headers({'Authorization':'Bearer '+client.token,'Accept':'*/*'})
        for name in ['Range','Content-Type','If-None-Match']:
            if name in request.headers:headers[name]=request.headers[name]
        data=await request.body() if request.method not in {'GET','HEAD'} else None
        def connect():
            try:return build_opener(NoRedirect()).open(Request(client.url+request.url.path+('?' + request.url.query if request.url.query else ''),data=data,method=request.method,headers=headers),timeout=90)
            except HTTPError as error:return error
        try:response=await run_in_threadpool(connect)
        except OSError:return JSONResponse({'detail':'Cloud Studio is unavailable. Your local files and saved edits are retained.'},status_code=503)
        def chunks():
            try:
                while block:=response.read(256*1024):yield block
            finally:response.close()
        allowed={'content-type','content-length','content-range','accept-ranges','etag','cache-control'}
        return StreamingResponse(chunks(),status_code=response.status,headers={k:v for k,v in response.headers.items() if k.lower() in allowed},background=BackgroundTask(response.close))
