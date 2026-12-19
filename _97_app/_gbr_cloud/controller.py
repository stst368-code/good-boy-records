"""Run the phone's requests in the desktop's normal Studio services."""
from concurrent.futures import ThreadPoolExecutor
import json
import logging
import mimetypes
from pathlib import Path
import threading
import time

from .client import Client, CloudError
from .codec import canonical
from .core import now

LOG = logging.getLogger(__name__)
SCORES = ('audio_quality', 'composition', 'consistency', 'realism')


class DesktopController:
    def __init__(self, bridge, generation, publisher):
        self.bridge, self.generation, self.publisher = bridge, generation, publisher
        self.prep = bridge.prep
        self.review = self.prep.review
        self.db = self.review.db
        self.stop = threading.Event()
        self.thread = None
        self.failure = ''
        self._catalogue = []
        self._catalogue_due = 0
        self._catalogue_sent = None
        self._writing_seeded = {}
        self._writing_issues = {}
        self.catalogue_error = ''

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.stop.clear()
        self.thread = threading.Thread(target=self.run, name='gbr-desktop-controller', daemon=True)
        self.thread.start()

    def close(self):
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=1)

    def snapshot(self):
        from _gbr_generation.workers import is_local
        workers=[]
        for entry in self.generation.workers.list():
            connection = entry.get('connection') or {}
            backend = connection.get('backend')
            # Serverless submissions can scale up a new paid worker. The phone
            # controller offers already registered desktop and dedicated workers.
            if backend == 'runpod_serverless' or not entry['enabled']:
                continue
            report=entry.get('status') or {}
            local_comfy=backend=='comfyui' and is_local(connection['address']) and bool(entry['launcher']['path'])
            workers.append({'id':entry['id'],'label':entry.get('name') or entry.get('label') or backend,
                            'online':report.get('online'), 'busy':bool(report.get('busy')), 'local_comfy':local_comfy})
        submissions=self.generation.submissions.listing()['submissions']
        jobs=[{key:row[key] for key in ('id','status','queued','checked','total','invalid','batch_id')} for row in submissions[:8]]
        for job in jobs:
            if job['batch_id']:
                job['runs']={row['status']:row['count'] for row in self.db.all('SELECT status,count(*) count FROM generation_runs WHERE batch_id=? GROUP BY status',(job['batch_id'],))}
        latest=self.db.all('''SELECT g.id,s.title,a.duration FROM generations g JOIN audio a ON a.id=g.audio_id
                               JOIN songs s ON s.id=g.song_id WHERE NOT EXISTS(
                                   SELECT 1 FROM reviews r WHERE r.audio_id=g.audio_id)
                               AND NOT EXISTS(SELECT 1 FROM publishing_selection p WHERE p.generation_id=g.id AND p.status='published')
                               ORDER BY g.rowid DESC LIMIT 30''')
        # Older hosted builds still read this snapshot. Put every master ahead
        # of variants so new tracks remain assignable while the Worker updates.
        legacy_inputs=[{key:row[key] for key in ('file','title','version','song_key')} for row in self._catalogue]
        snapshot={'workers':workers,'inputs':legacy_inputs,'jobs':jobs,'recent':latest,'worker_queue_supported':True}
        # Cap the catalogue per D1 row. The local app retains the full list.
        while len(canonical(snapshot).encode())>85*1024 and snapshot['inputs']:
            snapshot['inputs']=snapshot['inputs'][:max(0,len(snapshot['inputs'])-50)]
        return snapshot

    def sync_catalogue(self,client):
        try:
            writing=getattr(self.review,'writing',None)
            credits=writing.credits.assignments() if writing and writing.ready else {}
            catalogue=self.generation.catalogue(lightweight=True)
            available=[row for row in catalogue['inputs']
                       if row['exists'] and row.get('song_id') and row.get('variant_id') and not row['issues']]
            available.sort(key=lambda row:(row['variant_id']!='1',-int(row['song_id']),int(row['variant_id'])))
            inputs=[]
            for row in available:
                song,variant=row['song_id'],row['variant_id']
                item={'file':row['relative'],'title':row['title'],'version':Path(row['relative']).stem,
                      'song_key':song,'variant_id':variant}
                if credit:=credits.get((song,variant)) or credits.get((song,'1')):item['credits']=credit
                inputs.append(item)
            self._catalogue=inputs
            signature=(client.url,client.token,canonical(inputs))
            if signature!=self._catalogue_sent:
                try:client.request('/api/controller/catalogue',{'inputs':inputs})
                except CloudError as error:
                    if error.status==404:return  # The rolling snapshot still carries the writing tracks.
                    raise
                self._catalogue_sent=signature
            if catalogue.get('root'):
                self.seed_writing(client,Path(catalogue['root']),available)
            details=list(self._writing_issues.values())
            self.catalogue_error=('Writing: '+'; '.join(details[:3])+f' ({len(details)} total)') if details else ''
        except (OSError,ValueError,RuntimeError,KeyError) as error:
            self.catalogue_error='Writing catalogue: '+str(error)

    def seed_writing(self,client,root,rows):
        from _gbr_generation.hosted import writing_source
        from _gbr_generation.yaml_document import YamlDocument

        pending=[]
        for row in rows:
            path=root/row['relative']
            identity=(client.url,row['song_id'],row['variant_id'])
            try:
                stat=path.stat()
                marker=(stat.st_mtime_ns,stat.st_size)
                if self._writing_seeded.get(identity)==marker:continue
                document=YamlDocument(path.read_bytes())
                source=writing_source(document,row['song_id'],row['variant_id'],row['title'])
            except (OSError,ValueError) as error:
                self._writing_issues[identity]=path.name+': '+str(error)
                continue
            pending.append((identity,marker,source))
            if len(pending)==2:
                if not self.send_writing_seeds(client,pending):return
                pending=[]
        if pending:self.send_writing_seeds(client,pending)

    def send_writing_seeds(self,client,entries):
        try:
            result=client.request('/api/cloud-generation/seed',{'inputs':[value for _,_,value in entries]})
        except CloudError as error:
            if error.status==404:return False
            raise
        saved={(row['song_key'],row['variant_key']):row for row in result['inputs']}
        errors={issue['index']:issue['error'] for issue in result.get('issues',[])}
        for index,(identity,marker,source) in enumerate(entries):
            row=saved.get(identity[1:])
            if row is None:
                self._writing_issues[identity]=source['title']+': '+errors.get(index,'cloud did not confirm the Writing input')
                continue
            self._writing_seeded[identity]=marker
            if row.get('seed_state')=='different':
                self._writing_issues[identity]=source['title']+': desktop and cloud Writing revisions differ; both were retained'
            else:
                self._writing_issues.pop(identity,None)
        return True

    def run(self):
        snapshot_due=0; last_stream=0
        with ThreadPoolExecutor(max_workers=3,thread_name_prefix='gbr-desktop-request') as pool:
            command=stream=catalogue=None
            while not self.stop.is_set():
                try:
                    client=Client.load(self.bridge.config)
                    if command is not None and command.done():
                        retry=command.result()
                        command=pool.submit(self.execute,client,retry) if retry is not None else None
                    stamp=time.monotonic()
                    poll={'command_ready':command is None or command.done(), 'stream_ready':stream is None or stream.done()}
                    if stamp>=snapshot_due:
                        try:poll.update(snapshot=self.snapshot(),cleanup=True)
                        except (ValueError,OSError,RuntimeError):LOG.exception('Could not refresh the desktop snapshot')
                    result=client.request('/api/controller/poll',poll)
                    if stamp>=self._catalogue_due and (catalogue is None or catalogue.done()):
                        catalogue=pool.submit(self.sync_catalogue,client)
                        self._catalogue_due=stamp+10
                    if 'snapshot' in poll:snapshot_due=stamp+10
                    if result['commands']:command=pool.submit(self.execute,client,result['commands'][0])
                    if result['streams']:
                        last_stream=stamp
                        stream=pool.submit(self.stream,client,result['streams'][0])
                    self.failure=''
                except (CloudError,OSError,ValueError,KeyError) as error:
                    self.failure=str(error)
                    self.stop.wait(5)
                    continue
                self.stop.wait(.85 if time.monotonic()-last_stream<12 else 2.4)

    def journal(self, identifier, value):
        self.db.execute('''INSERT INTO platform_settings(key,value_json,updated_at) VALUES(?,?,?)
                           ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json,updated_at=excluded.updated_at''',
                        ('desktop-command:'+identifier,canonical(value),now()))

    def execute(self, client, row):
        from _review.reviewers import Conflict
        identifier=row['id']; action=row['action']
        previous=self.db.one('SELECT value_json FROM platform_settings WHERE key=?',('desktop-command:'+identifier,))
        state=json.loads(previous['value_json']) if previous else None
        if state is not None and not state.get('begun'):
            result=state
        else:
            try:
                if action=='restart_comfy' and state is None:self.journal(identifier,{'begun':True})
                result={'result':self.apply(row['username'],action,json.loads(row['payload_json']),identifier,recovered=bool(state))}
            except (KeyError,ValueError,RuntimeError,OSError,Conflict) as error:
                result={'error':str(error).strip("'")[:850]}
            except Exception:
                LOG.exception('Desktop command %s failed',action)
                result={'error':'Desktop request failed. Check the Studio log on the desktop.'}
            if len(canonical(result).encode())>90*1024:
                result={'error':'Desktop response is too large. Select a single recording.'}
            self.journal(identifier,result)
        try:client.request('/api/controller/commands/'+identifier+'/result',result,headers={'X-GBR-Lease':row['lease']})
        except (CloudError,OSError) as error:
            if isinstance(error,CloudError) and error.status in {403,409}:return None
            LOG.info('Desktop command result will be acknowledged after reconnect: %s',identifier)
            return row
        return None

    def media(self, path, **identity):
        stat=path.stat()
        return {**identity,'size':stat.st_size,'mtime_ns':str(stat.st_mtime_ns),
                'mime':mimetypes.guess_type(path.name)[0] or 'audio/flac'}

    def stream(self, client, row):
        target='/api/controller/ranges/'+row['id']
        headers={'X-GBR-Lease':row['lease']}
        try:
            media=json.loads(row['media_json'])
            if media['kind']=='capture':
                clip=self.prep.capture.clip(media['gid'],media['clip'])
                source=self.prep.capture.render(clip,media['start'],media['end'])
            else:
                source=self.review.archiver.available(media['audio_id'])
            if source is None:raise FileNotFoundError('Recording unavailable')
            stat=source.stat()
            if stat.st_size!=media['size'] or str(stat.st_mtime_ns)!=media['mtime_ns']:
                raise ValueError('Recording bytes changed during playback')
            amount=int(row['byte_count']); start=int(row['byte_start'])
            if not 0<amount<=1024**2 or not 0<=start<=stat.st_size-amount:raise ValueError('Invalid range')
            with source.open('rb') as recording:
                recording.seek(start); raw=recording.read(amount)
            if len(raw)!=amount:raise OSError('Could not read the entire range')
            client.request(target,raw,method='PUT',headers=headers)
        except (CloudError,OSError,ValueError,KeyError):
            try:client.request(target+'/failed',{},headers=headers)
            except (CloudError,OSError):pass

    def apply(self, user, action, value, identifier, *, recovered=False):
        from _gbr_generation.workers import is_local, restart_comfy
        if action in {'worker_queue','generation_schedule','local_processing_schedule','generation_cancel'}:
            from _gbr_generation.jobs import Jobs
            jobs=Jobs(self.generation)
            if action=='worker_queue':
                offset=value.get('offset',0)
                if type(offset) is not int or offset<0:raise ValueError('Invalid job page')
                data=jobs.worker_queue(offset)
                if offset==0:data['local_processing']=self.prep.processing.worker_queue()
                return data
            if action=='generation_schedule':return jobs.schedule(value['job_id'],value['change'])
            if action=='generation_cancel':return jobs.cancel_selected([value['job_id']])
            return self.prep.processing.schedule(value['job_id'],value['change'])
        if action in ('generate','generate_review'):
            return self.generate(value,identifier,scoped=action=='generate_review')
        if action in {'start_comfy','restart_comfy'}:
            worker=self.generation.workers.get(value.get('worker_id'))
            connection=worker['connection']
            if connection['backend']!='comfyui' or not is_local(connection['address']) or not worker['launcher']['path']:
                raise ValueError('Choose a configured local ComfyUI launcher')
            if action=='restart_comfy' and not recovered:
                restart_comfy(connection,worker['launcher'],self.generation.runtime)
            report=self.generation.workers.query(worker,activate=True)
            if not report.get('online'):raise ValueError(report.get('error') or 'ComfyUI is unavailable')
            return {'online':True,'recovered':recovered}
        rid=self.review.queues.select(user.title())['id']
        if action.startswith('capture_'):
            return self.capture(action,value,rid)
        gid=value.get('generation_id')
        if action=='review_heartbeat':
            return self.review.queues.heartbeat(rid,gid,False)
        if action=='review_skip':
            session=self.db.one('SELECT current_generation_id FROM sessions WHERE reviewer_id=?',(rid,))
            if session and session['current_generation_id']==gid:self.review.skip(gid,reviewer_id=rid)
            return {'skipped':True}
        if action=='review_save':
            from _review.app import ReviewBody
            body=ReviewBody.model_validate({**value.get('review',{}),'mode':'full','submission_id':identifier})
            return self.review.review(gid,{key:getattr(body,key) for key in SCORES},body.mode,body.expected_review_id,
                                      body.listening,body.reassessment,reviewer_id=rid,reason=body.reason,
                                      distribution=body.distribution,bookmarked=body.bookmarked,
                                      expected_publishing_status=body.expected_publishing_status,submission_id=identifier,
                                      rejected=body.rejected,tags=body.tags)
        if action not in {'review_open','review_next'}:raise ValueError('Unknown desktop action')
        session=self.db.one('SELECT current_generation_id FROM sessions WHERE reviewer_id=?',(rid,))
        current=session['current_generation_id'] if session else None
        if action=='review_next' and current:
            self.review.queues.heartbeat(rid,current,False)
            reserved=self.db.one('SELECT 1 FROM queue_reservations WHERE generation_id=? AND reviewer_id=?',(current,rid))
            track=self.review.public_track(current,reviewer_id=rid) if reserved else None
        else:
            track=None
        if track is None:
            data=self.review.queues.open(rid,gid,False) if action=='review_open' else self.review.next(reviewer_id=rid,include_counts=False)
            track=data['track']
        if not track:return {'track':None}
        source=self.review.archiver.available(track['audio_id'])
        if source is None:raise FileNotFoundError('Recording unavailable on the desktop')
        return {'track':track,'media':self.media(source,kind='review',audio_id=track['audio_id'])}

    def generate(self, value, identifier, *, scoped=False):
        from _gbr_generation.web_api import Submit
        keys=('id','status','queued','checked','total','invalid','batch_id')
        if self.db.one('SELECT 1 FROM generation_submissions WHERE id=?',(identifier,)):
            saved=self.generation.submissions.get(identifier)
            return {key:saved[key] for key in keys}
        registry=self.generation.workers
        eligible=[worker for worker in registry.entries() if worker['enabled'] and worker['connection']['backend']!='runpod_serverless'
                  and (not scoped or worker['connection']['backend']=='comfyui')
                  and (not worker.get('runpod') or worker['runpod']['state']=='RUNNING')]
        requested=value.get('worker_id')
        if requested=='auto':
            with ThreadPoolExecutor(max_workers=4) as pool:
                reports=list(pool.map(registry.query,eligible))
            ready=[(worker,report) for worker,report in zip(eligible,reports) if report.get('online') and report.get('compatible',True)]
            if not ready:raise ValueError('No enabled generation worker is online')
            worker=min(ready,key=lambda item:bool(item[1].get('busy')))[0]
        else:
            worker=next((entry for entry in eligible if entry['id']==requested),None)
            if worker is None:raise ValueError('Choose an enabled desktop or running dedicated worker')
        available={row['relative']:row['song_id'] for row in self.generation.catalogue()['inputs'] if row['exists']}
        file=value.get('file'); repetitions=value.get('repetitions',1)
        if not isinstance(file,str) or file not in available or type(repetitions) is not int or not 1<=repetitions<=100:
            raise ValueError('Choose a catalogue track and between 1 and 100 repetitions')
        if scoped and available[file]!=value.get('song_key'):
            raise ValueError('The writing input no longer belongs to the assigned track')
        spec=Submit.model_validate({'input_root':'','worker_id':worker['id'],'files':[file],
                                   'experiments':{'repetitions':repetitions},'submission_key':identifier,
                                   'cloud_review':scoped or value.get('cloud_review') is True})
        row=self.generation.submissions.submit(spec.model_dump())
        return {key:row[key] for key in keys}

    def capture(self, action, value, rid):
        from _gbr_preparation.capture_api import BookmarkedSong,ProcessCapture,ReviewClip
        capture=self.prep.capture
        gid=value.get('generation_id'); clip_id=value.get('clip_id')
        if action=='capture_list':return {'recordings':capture.list()}
        if action=='capture_details':return capture.details(gid)
        if action=='capture_mark':return capture.mark(gid)
        if action=='capture_import':return {'added':capture.import_bookmarks(BookmarkedSong.model_validate(value).title,rid)}
        if action=='capture_process':return capture.start(gid,cpu=ProcessCapture.model_validate({'cpu':value.get('cpu',False)}).cpu)
        if action=='capture_review':return capture.save(gid,clip_id,**ReviewClip.model_validate(value.get('review')).model_dump())
        if action=='capture_upload':return capture.upload(gid,self.publisher)
        if action=='capture_audio':
            clip=capture.clip(gid,clip_id)
            start,end=capture.bounds(clip,value.get('start',clip['start']),value.get('end',clip['end']))
            path=capture.render(clip,start,end)
            return {'media':self.media(path,kind='capture',gid=gid,clip=clip_id,start=start,end=end)}
        raise ValueError('Unknown Capture action')
