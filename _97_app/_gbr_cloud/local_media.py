"""Publish a machine's recording inventory and serve Studio's leased source requests."""
from concurrent.futures import ThreadPoolExecutor
import json
import logging
import mimetypes
import os
from pathlib import Path
import threading
import time

from .client import Client, CloudError, digest
from .codec import canonical, sha
from .source_manifest import initial_bundle

LOG=logging.getLogger(__name__)
PAGE=16
MIME_OVERRIDES={'.flac':'audio/flac','.wav':'audio/wav','.aif':'audio/aiff','.aiff':'audio/aiff',
                '.ogg':'audio/ogg','.opus':'audio/opus','.m4a':'audio/mp4','.aac':'audio/aac'}

CATALOGUE_SQL="""SELECT g.id generation_id,g.audio_id,g.song_id,g.metadata_key,g.original_filename,
       g.created_at,g.generation_timestamp,s.title,s.genre,s.cluster,a.pcm_sha256,a.duration,a.sample_rate,a.channels,
       coalesce(json_extract(m.parsed_json,'$.song_id'),json_extract(m.parsed_json,'$.canonical_song_id')) song_key,
       coalesce(json_extract(m.parsed_json,'$.style_primary'),json_extract(m.parsed_json,'$.style'),s.genre) style,
       coalesce(p.status,'not_selected') publication_status,
       EXISTS(SELECT 1 FROM generations public JOIN publishing_selection publication ON publication.generation_id=public.id
              WHERE public.audio_id=g.audio_id AND publication.status='published') released_audio,
       EXISTS(SELECT 1 FROM bookmarks b WHERE b.generation_id=g.id) bookmarked,
       EXISTS(SELECT 1 FROM latest_reviewer_reviews r WHERE r.audio_id=g.audio_id AND json_extract(CASE WHEN json_valid(r.flags_json) THEN r.flags_json ELSE '{}' END,'$.rejected')=1) rejected
       FROM generations g JOIN songs s ON s.id=g.song_id JOIN audio a ON a.id=g.audio_id
       LEFT JOIN generation_metadata m ON m.generation_id=g.id
       LEFT JOIN publishing_selection p ON p.generation_id=g.id ORDER BY g.rowid DESC"""


def clean_text(value,limit):
    return str(value or '')[:limit]


def inventory(db, *, flac_only=False):
    from _review.metadata_identity import worker_intermediate

    registered=db.all("""SELECT audio_id,path,sha256,size,mtime_ns FROM media_files
        WHERE storage_state IN ('input','archived') ORDER BY id""")
    registry={row['path']:row for row in registered}
    archives=db.all("SELECT id AS audio_id,archive_path path FROM audio WHERE archive_path IS NOT NULL")
    paths={}
    for row in [*archives,*registered]:
        path=Path(row['path'])
        if row['audio_id'] in paths or worker_intermediate(path) or not path.is_file() or (flac_only and path.suffix.casefold()!='.flac'):
            continue
        paths[row['audio_id']]=(path,registry.get(row['path']))
    for row in db.all(CATALOGUE_SQL):
        location=paths.get(row['audio_id'])
        yield row,location


def source_entry(row,path,record=None):
    stat=path.stat()
    known=record and record['size']==stat.st_size and record['mtime_ns']==stat.st_mtime_ns
    checksum=record['sha256'] if known and record['sha256'] else digest(path)
    return {
        **{key:row[key] for key in ('generation_id','audio_id','song_id','metadata_key','pcm_sha256','duration',
                                    'sample_rate','channels','song_key')},
        'released_audio':bool(row['released_audio']),'title':clean_text(row['title'],500),'style':clean_text(row['style'],240),'cluster':clean_text(row['cluster'],240),
        'created_at':clean_text(row['created_at'],50),'generation_timestamp':clean_text(row['generation_timestamp'],50),
        'original_filename':path.name[:500],'mtime_ns':str(stat.st_mtime_ns),
        'sha256':checksum,'size':stat.st_size,
        'mime':MIME_OVERRIDES.get(path.suffix.lower(),mimetypes.guess_type(path.name)[0] or 'audio/mpeg'),
    }


def source_bundle(db,row,source,waveform=None):
    gid=row['generation_id']
    meta=db.one('SELECT parsed_json,raw_yaml,raw_yaml_bytes FROM generation_metadata WHERE generation_id=?',(gid,)) or {}
    fields=json.loads(meta.get('parsed_json') or '{}')
    yaml=meta.get('raw_yaml') or (meta.get('raw_yaml_bytes') or b'').decode('utf-8-sig',errors='replace')
    summary={key:row[key] for key in ('generation_id','audio_id','song_key','title','style','cluster')}
    media={key:source[key] for key in ('sha256','size','duration','sample_rate','channels')}
    return initial_bundle(summary,media,fields,yaml,waveform)


def managed_files(prep):
    rows=prep.db.all("""SELECT a.id,a.kind,a.uri,
         coalesce(json_extract(a.metadata_json,'$.source_generation_id'),t.generation_id) generation_id
         FROM generation_artifacts a LEFT JOIN processing_tasks t ON t.id=json_extract(a.metadata_json,'$.processing_task_id')
         WHERE t.generation_id IS NOT NULL OR json_extract(a.metadata_json,'$.source_generation_id') IS NOT NULL""")
    files={}
    for row in rows:
        gid=row['generation_id']
        try:
            path=prep.artifact(row['id']);stat=path.stat()
        except (OSError,ValueError,KeyError):
            continue
        if not stat.st_size:continue
        files.setdefault(gid,[]).append({'id':row['id'],'name':path.name[:220],'kind':row['kind'],'size':stat.st_size,
             'mtime_ns':str(stat.st_mtime_ns),'mime':MIME_OVERRIDES.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] or 'application/octet-stream'})
    return files


def source_file(db,archiver,gid):
    row=db.one('SELECT audio_id FROM generations WHERE id=?',(gid,))
    path=archiver.available(row['audio_id']) if row else None
    if not path:
        raise FileNotFoundError('The original recording is unavailable on this worker')
    return path


class LocalMedia:
    def __init__(self,config,prep):
        self.config,self.prep=config,prep
        self.db=prep.db
        self.stop=threading.Event()
        self.thread=None
        self.status={}
        self.error=''
        self.signature=None
        self.sent={}

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.stop.clear()
        self.thread=threading.Thread(target=self.run,name='gbr-recording-worker',daemon=True)
        self.thread.start()

    def close(self):
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=1)

    def sync(self,client):
        if self.signature!=(client.url,client.token):
            self.signature=(client.url,client.token)
            self.sent={}
            self.catalogue_issues={}
            self.last_catalogue_issue_report=None
        entries=[];present=set()
        catalogue_issues=getattr(self,'catalogue_issues',{}).copy()
        files=managed_files(self.prep)

        def send():
            receipt=client.request('/api/local-media/catalogue',{'takes':[value for _,value in entries]})
            errors={row['id']:row['error'] for row in receipt['conflicts']}
            for signature,value in entries:
                gid=value['generation_id']
                self.sent[gid]=signature
                if gid in errors:
                    catalogue_issues[gid]=errors[gid]
                else:
                    catalogue_issues.pop(gid,None)
            entries.clear()

        for row,location in inventory(self.db):
            if self.stop.is_set():return
            gid=row['generation_id']
            if location is None:
                continue
            path,record=location
            try:
                stat=path.stat()
                mark=(str(path),stat.st_size,stat.st_mtime_ns,row['song_key'],row['title'],row['style'],row['released_audio'],canonical(files.get(gid,[])[:64]))
                if self.sent.get(gid)!=mark:
                    source=source_entry(row,path,record)
                    source['files']=files.get(gid,[])[:64]
                    if len(entries)>=4:send()
                    entries.append((mark,source))
                    if len(entries)==PAGE:send()
                present.add(gid)
            except OSError:
                continue
        if entries:send()
        missing=sorted(self.sent.keys()-present)
        for start in range(0,len(missing),100):
            batch=missing[start:start+100]
            client.request('/api/local-media/unavailable',{'takes':batch})
            for gid in batch:self.sent.pop(gid,None)
        self.catalogue_issues={gid:error for gid,error in catalogue_issues.items() if gid in present}
        conflicts=[gid[:12]+': '+error for gid,error in self.catalogue_issues.items()]
        report=[{'generation_id':gid,'error':error} for gid,error in list(self.catalogue_issues.items())[:200]]
        if report!=getattr(self,'last_catalogue_issue_report',None):
            try:
                client.request('/api/local-media/sync-issues',{'phase':'catalogue','issues':report})
            except CloudError as error:
                if error.status!=404:conflicts.append(str(error))
            else:self.last_catalogue_issue_report=report
        self.status={'indexed':len(present),'catalogue_conflicts':conflicts[:8]}

    def stream(self,client,row):
        target='/api/local-media/ranges/'+row['id']
        headers={'X-GBR-Lease':row['lease']}
        try:
            media=json.loads(row['media_json'])
            if identifier:=media.get('asset_id'):
                linked=self.db.one("""SELECT 1 FROM generation_artifacts a LEFT JOIN processing_tasks t
                    ON t.id=json_extract(a.metadata_json,'$.processing_task_id') WHERE a.id=?
                    AND coalesce(json_extract(a.metadata_json,'$.source_generation_id'),t.generation_id)=?""",(identifier,media['generation_id']))
                if not linked:raise ValueError('Asset no longer belongs to this recording')
                path=self.prep.artifact(identifier)
            else:
                path=source_file(self.db,self.prep.review.archiver,media['generation_id'])
            count=int(row['byte_count']);start=int(row['byte_start'])
            with path.open('rb') as audio:
                info=os.fstat(audio.fileno())
                if info.st_size!=media['size'] or str(info.st_mtime_ns)!=media['mtime_ns']:
                    raise ValueError('The original file changed since this take was indexed')
                if not 0<count<=1024**2 or not 0<=start<=info.st_size-count:
                    raise ValueError('Invalid recording range')
                audio.seek(start);block=audio.read(count)
            if len(block)!=count:raise OSError('Could not read the complete range')
            client.request(target,block,method='PUT',headers=headers)
        except (OSError,ValueError,RuntimeError,KeyError):
            try:client.request(target+'/failed',{},headers=headers)
            except (CloudError,OSError):pass

    def stage(self,client,job):
        from _gbr_preparation.waveform import source_waveform

        gid=job['generation_id']
        url='/api/local-media/stage/'+gid
        headers={'X-GBR-Lease':job['lease']}
        done=threading.Event()

        def keep_lease():
            while not done.wait(30) and not self.stop.is_set():
                try:client.request(url+'/renew',{},headers=headers)
                except (CloudError,OSError):return

        keeper=threading.Thread(target=keep_lease,daemon=True)
        keeper.start()
        try:
            row=self.db.one(CATALOGUE_SQL.replace('ORDER BY g.rowid DESC','WHERE g.id=?'),(gid,))
            if row is None:raise KeyError('The original recording is unavailable on this worker')
            path=source_file(self.db,self.prep.review.archiver,gid)
            source=source_entry(row,path)
            if source['sha256']!=job['sha256']:raise ValueError('The original file changed since this take was indexed')
            waves=source_waveform(path,job['sha256'])
            payload=source_bundle(self.db,row,source,waves)
            uploaded=client.upload(path)
            if uploaded['sha256']!=source['sha256'] or uploaded['size']!=source['size']:
                raise ValueError('Uploaded audio differs from the registered original')
            client.request(url+'/complete',payload,headers=headers)
        except (OSError,ValueError,RuntimeError,KeyError) as error:
            description=str(error) if not isinstance(error,OSError) else 'The original file could not be read'
            try:client.request(url+'/failed',{'error':description[:400]},headers=headers)
            except (CloudError,OSError):pass
        finally:
            done.set()
            keeper.join(timeout=1)

    def run(self):
        scan_due=cleanup_due=last_stream=0
        with ThreadPoolExecutor(max_workers=3,thread_name_prefix='gbr-source') as pool:
            scan=stream=stage=None
            while not self.stop.is_set():
                try:
                    client=Client.load(self.config)
                    stamp=time.monotonic()
                    if scan is not None and scan.done():
                        scan.result()
                        scan=None
                    result=client.request('/api/local-media/poll',{
                        'stream':stream is None or stream.done(),'stage':stage is None or stage.done(),
                        'cleanup':stamp>=cleanup_due,
                    })
                    if stamp>=cleanup_due:cleanup_due=stamp+60
                    if stamp>=scan_due and scan is None:
                        scan=pool.submit(self.sync,client)
                        scan_due=stamp+120
                    if result['streams']:
                        last_stream=stamp
                        stream=pool.submit(self.stream,client,result['streams'][0])
                    if result['stage']:
                        stage=pool.submit(self.stage,client,result['stage'])
                    self.error=''
                except (ValueError,KeyError,OSError,RuntimeError) as error:
                    self.error=str(error)
                    if scan is not None and scan.done():
                        scan=None
                        scan_due=0
                    self.stop.wait(15)
                    continue
                self.stop.wait(.85 if time.monotonic()-last_stream<12 else 2.4)
