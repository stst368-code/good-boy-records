"""Stage 4 orchestration on the existing database, move journal and artifact registry."""
from base64 import b64decode, b64encode
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import zlib
from .artwork import brief
from .editorial import lyric_words,position_lyrics,validate_lyrics,lighting
from .mastering import validate_effects, DEFAULT_MIX, mix_recipe


def canonical(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,allow_nan=False,separators=(',',':'))


def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for data in iter(lambda:stream.read(1024**2),b''):h.update(data)
    return h.hexdigest()


def now():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds')



class Preparation:
    def __init__(self,root,review):
        self.root,self.review,self.db=Path(root),review,review.db
        self.tracks=self.root/'_04_preparation/_tracks'
        self.showcase=self.root/'_05_showcase'
        self.references=self.root/'_04_preparation/_references/_artwork'
        self.worker=self.root/'_99_tools/_workers_processing/worker.py'
        self.lock=threading.RLock()
        self.submitted=set()
        self.owner_nonce=uuid.uuid4().hex
        self.closed=False;self.next_auto_sweep=0
        self.publisher=None
        self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='gbr-preparation')
        self.enabled=self.db.one("SELECT COUNT(*) n FROM sqlite_master WHERE type='table' AND name IN ('generation_artifacts','worker_sessions','platform_migration_report')")['n']==3
        if self.enabled:
            # Additive and idempotent: no copied metadata, history reset or second DB.
            with self.db.transaction() as c:
                sql=(self.root/'_98_database/_gbr_database/processing.sql').read_text(encoding="utf-8")
                for statement in sql.split(';'):
                    if statement.strip():c.execute(statement)
            self.review.archiver.preparation_root=self.tracks
            self.review.archiver.showcase_root=self.showcase
        self.review.preparation=self
        from .metadata import PreparationMetadata
        self.metadata=PreparationMetadata(self)
        from .processing import ProcessingQueue
        from .remote_processing import RemoteProcessing
        self.remote=RemoteProcessing(self)
        self.processing=ProcessingQueue(self)
        from .sounds import SoundLibrary
        from .song_projects import SongProjects
        self.sounds=SoundLibrary(self)
        self.song_projects=SongProjects(self)
        from .video import VideoStudio
        self.video=VideoStudio(self)
        from .capture import Capture
        self.capture=Capture(self)
        self.review.archiver.on_preparation_ready=self.auto_align

    def metadata_row(self,gid):
        data=self.metadata.read(gid)
        return {'parsed_json':canonical(data['metadata']),'yaml_sha256':data['sha256'],'yaml_revision_id':data['revision_id']}

    def lyric_recipe(self,gid,recipe):
        from _gbr_lyrics import language_value
        data=self.metadata.read(gid)
        text=data['metadata'].get('lyrics','');language=language_value(recipe.get('language') or data['metadata'].get('language'),text)
        result={**recipe,'alignment_version':4,'language':language,'lyrics_sha256':data['lyrics_sha256'],'words':lyric_words(text,language)}
        if not result.get('stems_only'):
            from _gbr_alignment_study import window_seconds
            result.update(alignment_window_seconds=window_seconds(result.get('alignment_window_seconds',24)),alignment_yaml=data.get('yaml'))
        return result

    def close(self):
        self.closed=True
        self.video.close()
        self.processing.close()
        self.pool.shutdown(wait=False,cancel_futures=True)
        for identifier in self.submitted:
            self.db.execute("UPDATE processing_tasks SET status='interrupted',error='Application closed before execution' WHERE id=? AND status='queued'",(identifier,))

    def require(self):
        if not self.enabled:raise ValueError('Stage 4 requires the existing shared platform database')

    def owner(self):
        import psutil
        try:created=psutil.Process().create_time()
        except (psutil.Error,OSError):created=None
        return {'pid':os.getpid(),'created_at':created,'host':socket.gethostname(),'nonce':self.owner_nonce}

    def queue_promotion(self,c,gid):
        if not self.enabled:return
        row=c.execute('''SELECT g.audio_id,a.archive_path,r.id AS review_id,r.bucket
            FROM generations g JOIN audio a ON a.id=g.audio_id JOIN latest_reviews r ON r.audio_id=g.audio_id
            JOIN publishing_selection p ON p.generation_id=g.id WHERE g.id=? AND p.status IN ('selected','published')''',(gid,)).fetchone()
        if not row:return
        if row['archive_path'] and any(Path(row['archive_path']).resolve().is_relative_to(p.resolve()) for p in (self.tracks,self.showcase)):return
        if c.execute("SELECT 1 FROM archive_operations WHERE audio_id=? AND operation_type='prepare' AND status IN ('pending','running','failed') AND review_id=?",(row['audio_id'],row['review_id'])).fetchone():return
        c.execute('''INSERT INTO archive_operations(id,audio_id,generation_id,review_id,bucket,operation_type,created_at,updated_at)
            VALUES(?,?,?,?,?,'prepare',?,?)''',(uuid.uuid4().hex,row['audio_id'],gid,row['review_id'],row['bucket'],now(),now()))

    def sync_selection(self):
        if not self.enabled:return
        with self.db.transaction() as c:
            for row in c.execute("SELECT generation_id FROM publishing_selection WHERE status IN ('selected','published')").fetchall():
                self.queue_promotion(c,row[0])

    def local_generation_busy(self):
        return self.processing.generation_busy()

    def launch_waiting(self,task):
        if self.closed:return task
        reason=self.processing.reason(task)
        if reason:
            self.db.execute("UPDATE processing_tasks SET error=? WHERE id=? AND status='waiting'",(reason,task['id']))
            return {**task,'error':reason}
        if self.db.execute("""UPDATE processing_tasks SET status='queued',error=NULL,telemetry_json=?
                WHERE id=? AND status='waiting' AND coalesce(json_extract(telemetry_json,'$.queue_worker'),'@local')='@local'""",
                (canonical({'owner':self.owner()}),task['id'])):
            self.submitted.add(task['id']);self.pool.submit(self._run,task['id'])
            return {'id':task['id'],'status':'queued'}
        return self.db.one('SELECT id,status FROM processing_tasks WHERE id=?',(task['id'])) or task

    def auto_align(self,gid):
        if self.closed or not self.enabled:return
        if not self.db.one("SELECT 1 FROM publishing_selection WHERE generation_id=? AND status='selected'",(gid,)):return
        with self.lock:
            data=self.metadata.read(gid)
            self.db.execute("UPDATE processing_tasks SET status='cancelled',completed_at=?,error='Superseded by changed Preparation lyrics or language' WHERE generation_id=? AND kind='lyric_alignment' AND status IN ('waiting','queued') AND COALESCE(json_extract(recipe_json,'$.stems_only'),0)=0 AND COALESCE(json_extract(recipe_json,'$.lyrics_sha256'),?)<>?",(now(),gid,data['original_lyrics_sha256'],data['lyrics_sha256']))
            previous=self.db.one("SELECT * FROM processing_tasks WHERE generation_id=? AND kind IN ('lyric_alignment','lyric_edit') AND status<>'cancelled' AND COALESCE(json_extract(recipe_json,'$.stems_only'),0)=0 AND COALESCE(json_extract(recipe_json,'$.lyrics_sha256'),?)=? ORDER BY rowid DESC LIMIT 1",(gid,data['original_lyrics_sha256'],data['lyrics_sha256']))
            if previous:
                if previous['status']=='waiting':return self.launch_waiting(previous)
                return previous
            row,source=self.source(gid)
            language=json.loads(row['parsed_json']).get('language') or 'en'
            identifier=self._insert(gid,'lyric_alignment',self.lyric_recipe(gid,{'version':2,'language':language,'refine':False}),digest(source),'waiting')
            self.db.execute("UPDATE processing_tasks SET error=? WHERE id=?",('Waiting for a free local GPU and the processing environment',identifier))
            return self.launch_waiting(self.db.one('SELECT * FROM processing_tasks WHERE id=?',(identifier,)))

    def auto_align_sweep(self):
        if self.closed or not self.enabled or time.monotonic()<self.next_auto_sweep:return
        self.next_auto_sweep=time.monotonic()+5
        self.processing.resume()
        rows=self.db.all("""SELECT p.generation_id,a.archive_path FROM publishing_selection p JOIN generations g ON g.id=p.generation_id
            JOIN audio a ON a.id=g.audio_id WHERE p.status='selected' AND a.archive_path IS NOT NULL""")
        for row in rows:
            path=Path(row['archive_path'])
            if not path.resolve().is_relative_to(self.tracks.resolve()) or not path.is_file():continue
            try:
                self.auto_align(row['generation_id'])
                self.db.execute('DELETE FROM scan_errors WHERE path=?',('lyric-alignment:'+row['generation_id'],))
            except (OSError,ValueError) as exc:
                self.review.indexer.error('lyric-alignment:'+row['generation_id'],str(exc))

    def projects(self,include_completed=False, *, focused=None, published_only=False, flagged_only=True):
        if not self.enabled:return {'enabled':False,'projects':[]}
        rows=self.db.all('''SELECT g.id AS generation_id,g.audio_id,s.title,m.parsed_json,a.duration,a.archive_path,p.status
            FROM publishing_selection p JOIN generations g ON g.id=p.generation_id JOIN songs s ON s.id=g.song_id
            JOIN generation_metadata m ON m.generation_id=g.id JOIN audio a ON a.id=g.audio_id
            WHERE ((p.status IN ('selected','published') AND (EXISTS(SELECT 1 FROM reviews r WHERE r.audio_id=g.audio_id)
                OR EXISTS(SELECT 1 FROM processing_tasks t WHERE t.generation_id=g.id AND t.kind='library_import' AND t.status='done')))
                OR a.archive_path LIKE ?)
            AND (?=0 OR p.status='published')
            AND (?=1 OR (p.status<>'published' AND (?=0 OR p.status='selected') AND NOT EXISTS(SELECT 1 FROM processing_tasks t
                WHERE t.generation_id=g.id AND t.kind='release_prepare' AND t.status='done')))
            ORDER BY p.selected_at,g.id''',(str(self.tracks)+'%', published_only, include_completed, flagged_only))
        tracks, showcase = self.tracks.resolve(), self.showcase.resolve()
        for row in rows:
            path = Path(row['archive_path']).resolve() if row['archive_path'] else None
            row['completed'] = bool(path and path.is_relative_to(showcase))
            row['ready'] = bool(path and (row['completed'] or path.is_relative_to(tracks)) and path.is_file())
        rows = [row for row in rows if include_completed or not row['completed']]
        if focused is not None and rows and not any(row['generation_id'] == focused for row in rows):
            focused = rows[0]['generation_id']
        recording_names={}
        for item in self.db.all("SELECT generation_id,recipe_json FROM processing_tasks WHERE kind='recording_metadata' AND status='done' ORDER BY rowid DESC"):
            recording_names.setdefault(item['generation_id'],json.loads(item['recipe_json']).get('display_name',''))
        for row in rows:
            detailed = focused is None or focused == row['generation_id']
            if detailed:
                try:row.update(self.metadata_row(row['generation_id']))
                except (ValueError,OSError) as exc:row['yaml_error']=str(exc)
            meta=json.loads(row.pop('parsed_json'))
            row['yaml_sha256']=row.get('yaml_sha256')
            row['parent_title']=meta.get('title') or row['title']
            row['title']=recording_names.get(row['generation_id']) or row['parent_title']
            row.update(cluster=meta.get('cluster'),style=meta.get('style') or meta.get('style_primary'),
                       song_id=meta.get('song_id'),variant_id=meta.get('variant_id'))
            if not detailed:
                continue
            from .release_catalogue import release_genre
            row['preview_genre']=release_genre(meta)
            row['tasks']=self.tasks(row['generation_id'])
            row['masters']=[{'id':item['id'],'created_at':item['created_at']} for item in self.db.all("SELECT a.id,a.uri,t.created_at FROM generation_artifacts a JOIN processing_tasks t ON t.id=json_extract(a.metadata_json,'$.processing_task_id') WHERE t.generation_id=? AND t.status='done' AND a.kind='master_candidate' ORDER BY t.rowid DESC",(row['generation_id'],)) if Path(item['uri']).is_file()]
            row['artworks'] = [
                {'id': item['id'], 'created_at': item['created_at']}
                for item in self.db.all(
                    """SELECT a.id, a.uri, t.created_at FROM generation_artifacts a
                       LEFT JOIN processing_tasks t ON t.id=json_extract(a.metadata_json, '$.processing_task_id')
                       WHERE a.kind IN ('album_artwork','cover_artwork')
                         AND json_extract(a.metadata_json, '$.source_generation_id')=?
                       ORDER BY a.rowid DESC""", (row['generation_id'],))
                if Path(item['uri']).is_file()
            ]
            row['promotion']=self.db.one("SELECT id,status,error FROM archive_operations WHERE audio_id=? AND operation_type='prepare' ORDER BY rowid DESC LIMIT 1",(row['audio_id'],))
        return {'enabled':True,'projects':rows,'ffmpeg':bool(shutil.which('ffmpeg')),
                'reference_root':str(self.references),'worker_root':str(self.worker.parent)}

    def source(self,gid,ready=True,artifact_id=None):
        row=self.db.one('''SELECT g.audio_id,a.archive_path,a.duration,m.parsed_json,m.yaml_sha256
                          FROM generations g JOIN audio a ON a.id=g.audio_id
                          JOIN generation_metadata m ON m.generation_id=g.id WHERE g.id=?''',(gid,))
        if not row:raise KeyError('Recording not found')
        row.update(self.metadata_row(gid))
        source=self.review.archiver.available(row['audio_id'])
        if not source:raise FileNotFoundError('Recording unavailable')
        if ready and not any(source.resolve().is_relative_to(p.resolve()) for p in (self.tracks,self.showcase)):
            raise ValueError('Wait for verified promotion into Stage 4 before processing')
        if artifact_id:
            artifact=self.db.one("SELECT a.* FROM generation_artifacts a JOIN processing_tasks t ON t.id=json_extract(a.metadata_json,'$.processing_task_id') WHERE a.id=? AND t.generation_id=? AND a.kind='master_candidate' AND t.status='done'",(artifact_id,gid))
            if not artifact:raise ValueError('Choose a master candidate belonging to this recording')
            source=self.artifact(artifact_id)
            if digest(source)!=artifact['sha256']:raise ValueError('Master candidate bytes changed')
            import soundfile as sf
            row['duration']=sf.info(source).duration
        return row,source

    def tasks(self,gid):
        rows=self.db.all("SELECT * FROM processing_tasks WHERE generation_id=? AND kind NOT LIKE 'video_%' AND kind<>'capture_alignment' ORDER BY created_at DESC,id DESC LIMIT 100",(gid,))
        for row in rows:
            row['recipe']=json.loads(row.pop('recipe_json'));row['telemetry']=json.loads(row.pop('telemetry_json'))
            if row['kind']=='preparation_yaml':
                row['recipe'].pop('yaml_bytes_b64', None)
            if row['kind']=='song_project':
                document=row['recipe'].pop('project',{})
                row['recipe'].update(sections=len(document.get('segments',[])),sounds=len(document.get('sounds',[])))
            row['recipe'].pop('song_project',None)
            row['recipe'].pop('clips',None)
            if row['kind'].startswith('video_'):
                row['recipe'].pop('project',None)
                row['recipe'].pop('words',None)
                row['telemetry'].pop('workflow',None)
            row['artifacts']=self.db.all("SELECT id,kind,size_bytes,uri FROM generation_artifacts WHERE json_extract(metadata_json,'$.processing_task_id')=?",(row['id'],))
            for artifact in row['artifacts']:
                artifact['available']=Path(artifact.pop('uri')).is_file()
        return rows

    def artifact(self,identifier):
        row=self.db.one('SELECT * FROM generation_artifacts WHERE id=?',(identifier,))
        if not row:raise KeyError('Artifact not found')
        path=Path(row['uri']).resolve()
        if not any(path.is_relative_to(p.resolve()) for p in (self.tracks,self.showcase)) or not path.is_file():raise FileNotFoundError('Preparation artifact unavailable')
        return path

    def editable(self,gid):
        published=self.db.one("SELECT 1 FROM publishing_selection WHERE generation_id=? AND status='published'",(gid,))
        if published:
            if self.db.one("SELECT 1 FROM processing_tasks WHERE generation_id=? AND kind IN ('release_publish','release_prepare','showcase_move','lyric_alignment','mix_master') AND status IN ('queued','running')",(gid,)):raise ValueError('Wait for active work on this Library recording')
            return
        if self.db.one("SELECT 1 FROM processing_tasks t JOIN generations g ON g.id=t.generation_id WHERE g.audio_id=(SELECT audio_id FROM generations WHERE id=?) AND t.kind='showcase_move' AND t.status<>'cancelled'",(gid,)):
            raise ValueError('This recording is being completed or lives in Showcase; retry its publication from Publishing')

    def bundle(self,gid):
        row,source=self.source(gid)
        return source.parent.parent if source.resolve().is_relative_to(self.showcase.resolve()) and source.parent.name=='_source' else self.tracks/row['audio_id']

    def replace_lyrics(self,gid,text,language=None):
        self.editable(gid);current=self.editorial(gid)
        words=position_lyrics(lyric_words(text),current['duration'])
        payload={'format':'gbr-lyrics-v1','source_sha256':current['source_sha256'],'language':language or current['language'],
                 'words':words,'raw_lyrics':text,'approved':False,'unmatched_recognition':[]}
        raw=canonical(payload).encode('utf-8');sha=hashlib.sha256(raw).hexdigest();path=self.bundle(gid)/'_derived'/(sha+'.json');path.parent.mkdir(parents=True,exist_ok=True)
        if not path.exists():path.write_bytes(raw)
        identifier=self._insert(gid,'lyric_edit',{'parent_task_id':current['lyric_task_id'],'replaced_text':True},current['source_sha256'],'done')
        self.db.execute('INSERT INTO generation_artifacts VALUES(?,NULL,?,?,?,?,NULL,?)',(identifier+'-output','lyric_edit',sha,str(path),len(raw),canonical({'processing_task_id':identifier,'source_generation_id':gid})))
        return identifier

    def import_artwork(self,gid,raw):
        import io
        from PIL import Image, ImageOps
        self.require()
        if not raw or len(raw)>10*1024**2:raise ValueError('Choose an image smaller than 10 MiB')
        with self.lock:
            self.editable(gid);row,_=self.source(gid)
            try:
                with Image.open(io.BytesIO(raw)) as image:
                    if image.format not in {'PNG','JPEG','WEBP'} or image.width*image.height>25_000_000:
                        raise ValueError('Choose a PNG, JPEG or WebP image under 25 megapixels')
                    clean=ImageOps.exif_transpose(image).convert('RGB');output=io.BytesIO();clean.save(output,format='PNG')
            except (OSError,Image.DecompressionBombError) as exc:
                raise ValueError('Cannot read this PNG, JPEG or WebP image') from exc
            content=output.getvalue();sha=hashlib.sha256(content).hexdigest()
            destination=self.bundle(gid)/'_derived';destination.mkdir(parents=True,exist_ok=True)
            path=destination/(sha+'.png')
            if path.exists():
                if digest(path)!=sha:raise ValueError('Artwork collision; retained both files')
            else:
                with path.open('xb') as stream:stream.write(content);stream.flush();os.fsync(stream.fileno())
            identifier=self._insert(gid,'artwork_import',{'sha256':sha},row['yaml_sha256'] or row['audio_id'],'done')
            aid=identifier+'-artwork'
            self.db.execute('INSERT INTO generation_artifacts VALUES(?,NULL,?,?,?,?,NULL,?)',(aid,'album_artwork',sha,str(path),len(content),canonical({'processing_task_id':identifier,'source_generation_id':gid})))
            return {'id':aid}

    def reference_list(self):
        self.require()
        for group in ['_global','_songs','_clusters']:(self.references/group).mkdir(parents=True,exist_ok=True)
        found={}
        for path in sorted(self.references.rglob('*')):
            if not path.is_file() or path.suffix.lower() not in {'.png','.jpg','.jpeg','.webp'}:continue
            if not path.resolve().is_relative_to(self.references.resolve()):raise ValueError('Reference symlinks must stay inside the reference folder')
            sha=digest(path);identifier='ref-'+sha
            found.setdefault(identifier,{'id':identifier,'sha256':sha,'name':path.relative_to(self.references).as_posix()})
            with self.db.transaction() as c:
                c.execute('INSERT OR IGNORE INTO generation_artifacts VALUES(?,NULL,?,?,?,?,NULL,?)',
                    (identifier,'artwork_reference',sha,str(path),path.stat().st_size,canonical({'source_relative':str(path.relative_to(self.references))})))
            if len(found)>1000:raise ValueError('Reference collection exceeds 1000 images; narrow the collection')
        return list(found.values())

    def artwork(self,gid,data):
        self.require();self.editable(gid);row,_=self.source(gid)
        references={r['id'] for r in self.reference_list()}
        if set(data.get('references',[]))-references:raise ValueError('A selected reference is missing or changed')
        recipe=brief(json.loads(row['parsed_json']),data.get('family','comfyui'),data.get('direction',''),data.get('references',[]),data.get('seed',0))
        recipe['source_yaml_sha256']=row['yaml_sha256']
        with self.lock:
            self.editable(gid)
            identifier=self._insert(gid,'artwork_brief',recipe,row['yaml_sha256'] or row['audio_id'],'done')
        return {'id':identifier,**recipe}

    def _insert(self,gid,kind,recipe,source_hash,status='queued'):
        if kind=='lyric_edit':recipe={**recipe,'lyrics_sha256':self.metadata.read(gid)['lyrics_sha256']}
        identifier=uuid.uuid4().hex
        fingerprint=hashlib.sha256(canonical([gid,kind,recipe,source_hash]).encode()).hexdigest()
        if kind=='artwork_brief':
            previous=self.db.one("SELECT id FROM processing_tasks WHERE fingerprint=? AND status='done'",(fingerprint,))
            if previous:return previous['id']
        try:
            self.db.execute('''INSERT INTO processing_tasks(id,generation_id,kind,status,fingerprint,recipe_json,input_sha256,created_at,completed_at)
                VALUES(?,?,?,?,?,?,?,?,?)''',(identifier,gid,kind,status,fingerprint,canonical(recipe),source_hash,now(),now() if status=='done' else None))
        except sqlite3.IntegrityError:
            raise ValueError('A matching task is already queued; refresh processing history') from None
        if status=='queued':
            import psutil
            self.db.execute('UPDATE processing_tasks SET telemetry_json=? WHERE id=?',(canonical({'owner':self.owner()}),identifier))
        return identifier

    def submit(self,gid,kind,data):
        self.require();self.editable(gid);row,source=self.source(gid,artifact_id=data.get('input_artifact_id'))
        if kind not in {'mix_preview','mix_master','visuals','lyric_alignment'}:raise ValueError('This processing adapter is not installed')
        recipe={'mix':mix_recipe(data.get('mix',{}))} if kind.startswith('mix_') else {'version':2,'fps':10,'energy':'channel_rms'}
        if data.get('song_project_id') and kind!='lyric_alignment':
            if kind not in {'mix_preview','mix_master'}:raise ValueError('Render the song before calculating final-audio features')
            saved=self.song_projects.render_recipe(gid,data['song_project_id'])
            if saved.get('input_artifact_id')!=data.get('input_artifact_id') or saved['source_sha256']!=digest(source):
                raise ValueError('The song project belongs to a different source')
            from .project_model import duration
            recipe={'mix':saved['project']['mix'],'song_project':saved['project'],
                    'song_project_id':data['song_project_id'],'clips':saved['clips'],'lyrics_sha256':saved['lyrics_sha256']}
            if saved['project'].get('tempo'):
                from _gbr_render_policy import RELEASE_TEMPO_VERSION
                recipe['tempo_render_version']=RELEASE_TEMPO_VERSION
            row['duration']=duration(saved['project'])
            data={**data,'stem_task_id':saved['project'].get('stem_task_id')}
        if kind.startswith('mix_'):
            for effect in recipe['mix'].get('effects', []):
                if effect.get('range', {}).get('end', 0) > row['duration'] + .001 or any(p['time'] > row['duration'] + .001 for p in effect.get('automation', [])):
                    raise ValueError('Effect ranges and automation must fit inside the working audio')
        if kind=='lyric_alignment':
            from _gbr_lyrics import language_value
            language=data.get('language') or json.loads(row['parsed_json']).get('language') or 'en'
            recipe={'version':2,'language':language_value(language),'refine':bool(data.get('refine'))}
            if data.get('stems_only'):recipe.update(stems_only=True,refine=False)
            else:recipe['alignment_window_seconds']=data.get('alignment_window_seconds',24)
            if data.get('device')=='cpu':recipe['execution_device']='cpu'
            recipe=self.lyric_recipe(gid,recipe)
            if data.get('song_project_id'):
                saved=self.song_projects.get(gid,data['song_project_id'])
                if saved['source_artifact_id']!=data.get('input_artifact_id') or saved['source_sha256']!=digest(source):
                    raise ValueError('The lyric project belongs to different audio')
                recipe.update(words=saved['project']['words'],language=language_value(saved['project']['language']),
                              project_revision_id=saved['revision_id'])
            from _gbr_alignment import ordered_timings
            if not recipe.get('stems_only'):ordered_timings(recipe['words'],row['duration'])  # Reject contradictory checked anchors before loading GPU models.
            if recipe.get('refine'):
                for previous in self.db.all("SELECT id,recipe_json FROM processing_tasks WHERE generation_id=? AND kind='lyric_alignment' AND status='done' AND input_sha256=? ORDER BY rowid DESC LIMIT 10",(gid,digest(source))):
                    owner=json.loads(previous['recipe_json']).get('reuse_stem_task_id') or previous['id']
                    try:self.stems(gid,owner,digest(source))
                    except (ValueError,FileNotFoundError):continue
                    recipe['reuse_stem_task_id']=owner;break
            if not self.alignment_python().is_file() and (data.get('device')=='cpu' or not self.remote.configured()):raise ValueError('Install processing on this PC for local alignment, or pair another PC and use automatic alignment.')
        if data.get('input_artifact_id'):recipe['input_artifact_id']=data['input_artifact_id']
        if kind=='mix_preview':
            start=data.get('start',0);seconds=data.get('seconds',30)
            if isinstance(start,bool) or not isinstance(start,(float,int)) or not math.isfinite(start) or not 0<=start<row['duration']:raise ValueError('Preview start is outside the recording')
            if type(seconds) is not int or not 1<=seconds<=60:raise ValueError('Preview length must be 1–60 seconds')
            recipe.update(start=start,seconds=min(seconds,row['duration']-start))
        source_hash=digest(source)
        if kind.startswith('mix_') and data.get('stem_task_id'):
            stems=self.stems(gid,data['stem_task_id'],source_hash)
            recipe.update(stem_task_id=data['stem_task_id'],stem_hashes={key:value['sha256'] for key,value in stems.items()})
        elif kind.startswith('mix_') and (recipe['mix']['vocal_db'] or recipe['mix']['accompaniment_db']):raise ValueError('Enable the separated stems to use vocal/accompaniment faders')
        fingerprint=hashlib.sha256(canonical([gid,kind,recipe,source_hash]).encode()).hexdigest()
        with self.lock:
            self.editable(gid)
            if kind=='lyric_alignment' and data.get('force'):
                self.db.execute("UPDATE processing_tasks SET status='cancelled',completed_at=?,error='Replaced by a newer explicit alignment request' WHERE generation_id=? AND kind='lyric_alignment' AND status='waiting' AND input_sha256=? AND fingerprint<>?",
                    (now(),gid,source_hash,fingerprint))
            if kind=='lyric_alignment' and data.get('device')=='cpu' and data.get('force'):
                self.db.execute("UPDATE processing_tasks SET status='cancelled',completed_at=?,error='Replaced by an explicit CPU alignment' WHERE generation_id=? AND kind='lyric_alignment' AND status='waiting' AND input_sha256=? AND json_extract(recipe_json,'$.language')=? AND COALESCE(json_extract(recipe_json,'$.execution_device'),'auto')<>'cpu'",
                    (now(),gid,source_hash,recipe['language']))
            cached=self.db.one("SELECT * FROM processing_tasks WHERE fingerprint=? AND status IN ('waiting','queued','running','done') ORDER BY rowid DESC LIMIT 1",(fingerprint,))
            if cached:
                if cached['status']=='waiting':return self.launch_waiting(cached)
                artifacts=self.db.all("SELECT uri FROM generation_artifacts WHERE json_extract(metadata_json,'$.processing_task_id')=?",(cached['id'],))
                if cached['status']!='done' or not (kind=='lyric_alignment' and data.get('force')) and artifacts and all(Path(a['uri']).is_file() for a in artifacts):return cached
            identifier=self._insert(gid,kind,recipe,source_hash,'waiting' if kind=='lyric_alignment' else 'queued')
            if kind=='lyric_alignment':return self.launch_waiting(self.db.one('SELECT * FROM processing_tasks WHERE id=?',(identifier,)))
            self.submitted.add(identifier)
            self.pool.submit(self._run,identifier)
            return {'id':identifier,'status':'queued'}

    def _run(self,identifier):
        task=self.db.one('SELECT * FROM processing_tasks WHERE id=?',(identifier,))
        capturing=task['kind']=='capture_alignment'
        aligning=task['kind']=='lyric_alignment' or capturing
        clock=time.perf_counter();failure_telemetry={}
        try:
            import psutil
            owner=self.owner()
            with self.db.transaction() as c:
                claimed=c.execute("UPDATE processing_tasks SET status='running',started_at=?,telemetry_json=? WHERE id=? AND status='queued'",(now(),canonical({'owner':owner}),identifier)).rowcount
                if not claimed:return
            recipe=json.loads(task['recipe_json'])
            if capturing:
                row,source=self.capture.source(task['generation_id'])
                destination=self.capture.directory/'derived'
            else:
                row,source=self.source(task['generation_id'],artifact_id=recipe.get('input_artifact_id'))
                destination=self.bundle(task['generation_id'])/'_derived'
            if digest(source)!=task['input_sha256']:raise ValueError('Source bytes changed after job creation')
            destination.mkdir(parents=True,exist_ok=True)
            with tempfile.TemporaryDirectory(prefix='.gbr-processing-',dir=destination) as temporary:
                request={'kind':task['kind'],'source':str(source),'source_sha256':task['input_sha256'],'duration':row['duration'],'recipe':recipe,'output':str(Path(temporary)/'result')}
                command=[sys.executable,str(self.worker)]
                stems={}
                if recipe.get('stem_task_id'):
                    stems=self.stems(task['generation_id'],recipe['stem_task_id'],task['input_sha256'])
                    if {key:value['sha256'] for key,value in stems.items()}!=recipe['stem_hashes']:raise ValueError('Stem identities changed')
                    request['stems']={key:value['path'] for key,value in stems.items()}
                timeout=max(600,min(21600,math.ceil(row['duration']*12+300)))
                if aligning:
                    request['recipe']['words']=recipe.get('words',lyric_words(json.loads(row['parsed_json']).get('lyrics','')))
                    if recipe.get('reuse_stem_task_id'):request['vocal_source']=self.stems(task['generation_id'],recipe['reuse_stem_task_id'],task['input_sha256'])['vocals']['path']
                    command=[str(self.alignment_python()),str(self.worker.with_name('alignment.py'))];timeout=7200
                environment=os.environ.copy()
                environment.update(PYTHONUTF8='1',PYTHONIOENCODING='utf-8')
                if recipe.get('execution_device')=='cpu':environment['GBR_PROCESSING_DEVICE']='cpu'
                environment.setdefault('HF_HOME',str(self.worker.parent/'_runtime/huggingface'))
                environment.setdefault('TORCH_HOME',str(self.worker.parent/'_runtime/torch'))
                process=self.processing.execute(identifier,command,request,environment,temporary,timeout) if aligning else subprocess.run(command,input=canonical(request).encode('utf-8'),capture_output=True,timeout=timeout,env=environment)
                if process.returncode:
                    tail = process.stderr.decode('utf-8', errors='replace')[-6000:]
                    failure_telemetry = {'log_tail': tail} if tail else {}
                    resource_file=Path(temporary)/'resources.ndjson'
                    if resource_file.is_file():
                        observations=[json.loads(line) for line in resource_file.read_text(encoding="utf-8").splitlines()]
                        ended=[row for row in observations if row.get('event')=='stage_end']
                        if ended:failure_telemetry['resources']=ended[-1]['resource']
                    from .processing import worker_error
                    raise RuntimeError(worker_error(tail))
                result=json.loads(process.stdout.decode('utf-8'));output=Path(result['output'])
                if not output.resolve().is_relative_to(Path(temporary).resolve()) or not output.is_file():raise ValueError('Invalid worker output')
                if aligning:
                    from _gbr_alignment import alignment_result
                    payload=json.loads(output.read_text(encoding='utf-8'))
                    if payload.get('source_sha256')!=task['input_sha256'] or payload.get('language')!=recipe['language']:raise ValueError('Alignment belongs to different audio or language')
                    if recipe.get('stems_only'):
                        if not payload.get('stems_only') or not {'stem_vocals','stem_accompaniment'}<={a['artifact_kind'] for a in result.get('additional_outputs',[])}:
                            raise ValueError('Update the processing worker for Demucs-only separation')
                    else:output.write_text(canonical(alignment_result(payload,recipe['words'],row['duration'])),encoding='utf-8')
                if digest(source)!=task['input_sha256']:raise ValueError('Source changed while processing; result was not published')
                if any(digest(value['path'])!=value['sha256'] for value in stems.values()):raise ValueError('Stem bytes changed while processing')
                published=[]
                for item in [{'output':str(output),'artifact_kind':result['artifact_kind']},*result.get('additional_outputs',[])]:
                    output=Path(item['output'])
                    if not output.resolve().is_relative_to(Path(temporary).resolve()) or not output.is_file():raise ValueError('Invalid additional worker output')
                    sha=digest(output);target=destination/(sha+output.suffix)
                    if task['kind']=='mix_master' and item['artifact_kind']=='master_candidate' and not recipe.get('song_project'):
                        from _review.indexer import audio_identity
                        if audio_identity(output)[0]==row['audio_id']:target=source;sha=task['input_sha256']
                    if target.exists():
                        if digest(target)!=sha:raise ValueError('Derived artifact collision')
                    else:output.replace(target)
                    published.append((item['artifact_kind'],sha,target))
                software=result['software'];environment=canonical({'python':platform.python_version(),**software})
                address=result.get('hardware',{}).get('address') or 'local://'+socket.gethostname()+'/processing'
                hardware=canonical({'cpu':platform.processor() or None,'ram_total_bytes':psutil.virtual_memory().total,**result.get('hardware',{})})
                session='processing-'+hashlib.sha256((address+hardware+environment).encode()).hexdigest()
                with self.db.transaction() as c:
                    c.execute('INSERT OR IGNORE INTO worker_sessions VALUES(?,?,?,?,?,?,?,?,?,?)',
                        (session,address,'local',None,now(),result.get('hardware',{}).get('gpu_uuid'),result.get('hardware',{}).get('gpu_name'),result.get('hardware',{}).get('usable_vram_bytes'),hardware,environment))
                    for index,(kind,sha,target) in enumerate(published):
                        c.execute('INSERT OR IGNORE INTO generation_artifacts VALUES(?,NULL,?,?,?,?,NULL,?)',
                            (identifier+('-output' if index==0 else '-'+str(index)),kind,sha,str(target),target.stat().st_size,canonical({'processing_task_id':identifier,'source_generation_id':task['generation_id']})))
                    c.execute("UPDATE processing_tasks SET worker_session_id=? WHERE id=?",(session,identifier))
                    if capturing:
                        self.capture.register(c,task,published,row['duration'])
                if not capturing:
                    self.song_projects.attach_render(task,published)
            cleanup={}
            if task['kind']=='mix_preview':
                try:cleanup=self.clean_previews(task['generation_id'],keep=identifier)
                except Exception as error:cleanup={'error':str(error)}
            previous=json.loads(self.db.one('SELECT telemetry_json FROM processing_tasks WHERE id=?',(identifier,))['telemetry_json'])
            self.db.execute("UPDATE processing_tasks SET status='done',completed_at=?,telemetry_json=? WHERE id=?",(now(),canonical({**previous,'phase':'complete','message':'Processing complete','wall_seconds':time.perf_counter()-clock,'measurements':result.get('measurements',{}),'cleanup':cleanup}),identifier))
        except Exception as error:
            waiting=aligning and 'Another GBR worker is already using this GPU' in str(error)
            previous=json.loads(self.db.one('SELECT telemetry_json FROM processing_tasks WHERE id=?',(identifier,))['telemetry_json'])
            status='waiting' if waiting else 'interrupted' if self.closed and aligning else 'failed'
            self.db.execute("UPDATE processing_tasks SET status=?,completed_at=?,error=?,telemetry_json=? WHERE id=?",(status,None if waiting else now(),str(error),canonical({**previous,'phase':'waiting_gpu' if waiting else status,'wall_seconds':time.perf_counter()-clock,**failure_telemetry,**({'retry_after':time.time()+15} if waiting else {})}),identifier))

    def retry(self,identifier):
        self.require()
        task=self.db.one('SELECT * FROM processing_tasks WHERE id=?',(identifier,))
        if not task:raise KeyError('Processing task not found')
        if task['kind'] in {'release_prepare','release_publish'}:
            if not self.publisher:raise ValueError('Open Publishing to retry this release')
            return self.publisher.retry(identifier)
        if task['kind'] not in {'lyric_alignment','mix_preview','mix_master','visuals'}:
            raise ValueError('This task needs its own recovery action; release and archive work must be recovered from Publishing')
        if task['kind']=='lyric_alignment' and self.processing.alive(json.loads(task['telemetry_json']).get('child',{})):
            raise ValueError('The alignment worker process is still running; inspect the local processing queue before retrying')
        if task['status'] in {'queued','running'}:
            owner=json.loads(task['telemetry_json']).get('owner')
            if not owner or owner.get('host')!=socket.gethostname():
                raise ValueError('Previous controller state is unknown; verify that it stopped before recovering this task')
            if owner.get('nonce')==self.owner_nonce:
                raise ValueError('This task still belongs to a live controller')
            import psutil
            try:
                created=psutil.Process(owner['pid']).create_time()
                if owner.get('created_at') is None:
                    raise ValueError('Previous controller identity is unknown; recovery was not attempted')
                if abs(created-owner['created_at'])<.01:
                    raise ValueError('This task still belongs to a live controller')
            except psutil.NoSuchProcess:pass
            except psutil.AccessDenied:raise ValueError('Cannot verify that the previous controller stopped') from None
        elif task['status'] not in {'failed','interrupted'}:
            raise ValueError('Only a failed or stopped processing task can be retried')
        row,source=self.source(task['generation_id'],artifact_id=json.loads(task['recipe_json']).get('input_artifact_id'))
        if digest(source)!=task['input_sha256']:raise ValueError('Source changed; start a new processing recipe')
        with self.lock:
            self.editable(task['generation_id'])
            self.db.execute("UPDATE processing_tasks SET status='interrupted' WHERE id=? AND status IN ('queued','running')",(identifier,))
            recipe=json.loads(task['recipe_json'])
            if task['kind']=='lyric_alignment':
                current=self.metadata.read(task['generation_id'])
                if recipe.get('lyrics_sha256',current['original_lyrics_sha256'])!=current['lyrics_sha256']:recipe['language']=current['metadata'].get('language') or 'en'
                if not recipe.get('project_revision_id'):recipe=self.lyric_recipe(task['generation_id'],recipe)
            new_id=self._insert(task['generation_id'],task['kind'],recipe,task['input_sha256'],'waiting' if task['kind']=='lyric_alignment' else 'queued')
            if task['kind']=='lyric_alignment':
                result=self.launch_waiting(self.db.one('SELECT * FROM processing_tasks WHERE id=?',(new_id,)))
                return {'id':new_id,'status':result['status'],'previous_task_id':identifier}
            self.submitted.add(new_id);self.pool.submit(self._run,new_id)
        return {'id':new_id,'status':'queued','previous_task_id':identifier}

    def clean_previews(self,gid,keep=None):
        removed,locked=0,0
        for artifact in self.db.all("SELECT a.* FROM generation_artifacts a JOIN processing_tasks t ON t.id=json_extract(a.metadata_json,'$.processing_task_id') WHERE t.generation_id=? AND t.kind='mix_preview' AND t.status='done' AND t.id<>?",(gid,keep or '')):
            path=Path(artifact['uri']).resolve()
            if not path.is_relative_to(self.tracks.resolve()):raise ValueError('Preview cache path escaped preparation storage')
            if path.parent.name!='_derived' or path.suffix.lower()!='.wav':continue
            if self.db.one("SELECT 1 FROM generation_artifacts WHERE uri=? AND (kind<>'preview_audio' OR json_extract(metadata_json,'$.processing_task_id')=?)",(str(path),keep or '')):
                continue
            try:
                if path.exists() and digest(path)!=artifact['sha256']:continue
                path.unlink(missing_ok=True);removed+=1
            except OSError:locked+=1
        return {'removed':removed,'in_use':locked}


    def alignment_python(self):
        return self.worker.parent/'.venv'/('Scripts/python.exe' if os.name=='nt' else 'bin/python')

    def _editorial_sidecar(self, gid, artifact, source_sha, *, ready=True):
        checksum = artifact['sha256']
        if not isinstance(checksum, str) or not re.fullmatch(r'[a-f0-9]{64}', checksum):
            return None

        def verified_json(raw):
            if hashlib.sha256(raw).hexdigest() != checksum:
                return None
            try:
                data = json.loads(raw)
            except (UnicodeError, ValueError):
                return None
            return data if isinstance(data, dict) and data.get('source_sha256') == source_sha else None

        roots = (self.tracks.resolve(), self.showcase.resolve())

        def read(path):
            try:
                resolved = path.resolve()
                if any(resolved.is_relative_to(root) for root in roots):
                    return verified_json(resolved.read_bytes())
            except OSError:
                pass
            return None

        stored = Path(artifact['uri'])
        data = read(stored)
        if data is not None:
            return data
        if ready:
            bundle = self.bundle(gid) / '_derived'
            for filename in dict.fromkeys((checksum + '.json', stored.name)):
                candidate = bundle / filename
                if candidate == stored:
                    continue
                data = read(candidate)
                if data is not None:
                    self.db.execute('UPDATE generation_artifacts SET uri=? WHERE id=? AND uri=?',
                                    (str(candidate), artifact['id'], artifact['uri']))
                    return data
        backup = json.loads(artifact['metadata_json']).get('lyrics_backup_zlib')
        size = artifact['size_bytes']
        if not backup or not isinstance(size, int) or size <= 0:
            return None
        try:
            unpack = zlib.decompressobj()
            raw = unpack.decompress(b64decode(backup, validate=True), size + 1)
        except (TypeError, ValueError, zlib.error):
            return None
        if unpack.eof and len(raw) == size:
            return verified_json(raw)
        return None

    def editorial(self,gid,artifact_id=None,*,alignment_only=False,alignment_language=None,alignment_task=None,ready=True):
        self.require();row,source=self.source(gid,ready=ready,artifact_id=artifact_id);sha=digest(source)
        metadata=self.metadata.read(gid)
        fields=metadata['metadata']
        from _gbr_lyrics import language_value
        language=language_value(fields.get('language'),fields.get('lyrics',''))
        result={'source_sha256':sha,'lyrics_sha256':metadata['lyrics_sha256'],'duration':row['duration'],'language':language,
                'words':lyric_words(fields.get('lyrics',''),language),'approved':False,'lyric_task_id':None,
                'features':None,'feature_artifact_id':None,'lighting_task_id':None,'sensitivity':1,'sections':[]}
        # Rendered lyric revisions use final-timeline IDs and offsets; they
        # cannot serve as alignment for the original source words.
        layers=[(('lyric_alignment',) if alignment_only else ('lyric_edit','lyric_alignment'),'lyric')]
        if not alignment_only:layers.extend([(('visuals',),'visual'),(('visual_edit',),'light')])
        for kinds,key in layers:
            placeholders=','.join('?' for _ in kinds)
            extra=" AND COALESCE(json_extract(recipe_json,'$.lyrics_sha256'),?)=?" if key=='lyric' else ''
            args=(gid,sha,*kinds,*((metadata['original_lyrics_sha256'],metadata['lyrics_sha256']) if key=='lyric' else ()))
            if key=='lyric':extra+=" AND COALESCE(json_extract(recipe_json,'$.stems_only'),0)=0"
            if alignment_only and alignment_language:
                extra+=" AND json_extract(recipe_json,'$.language')=?"
                args+= (alignment_language,)
            if alignment_only and alignment_task:
                extra+=" AND id=?";args+=(alignment_task,)
            tasks = self.db.all(f"""SELECT id,kind,recipe_json FROM processing_tasks WHERE generation_id=? AND input_sha256=?
                AND kind IN ({placeholders}) AND status='done'{extra} ORDER BY rowid DESC LIMIT 25""", args)
            for index, task in enumerate(tasks):
                artifact = self.db.one("""SELECT id,uri,sha256,size_bytes,metadata_json FROM generation_artifacts
                    WHERE json_extract(metadata_json,'$.processing_task_id')=? AND kind=?""",
                    (task['id'], 'visual_features' if key == 'visual' else task['kind']))
                data = self._editorial_sidecar(gid, artifact, sha, ready=ready) if artifact else None
                if data is None:
                    continue
                if key == 'lyric':
                    if not isinstance(data.get('words'), list):
                        continue
                    if task['kind']=='lyric_alignment':
                        from _gbr_alignment import alignment_result
                        expected=json.loads(task['recipe_json']).get('words') or lyric_words(fields.get('lyrics',''),language)
                        data=alignment_result(data,expected,row['duration'])
                    timing = 'WhisperX alignment' if task['kind'] == 'lyric_alignment' else 'Saved lyric corrections'
                    if index:
                        timing = 'Latest lyric revision unavailable · showing earlier saved lyrics'
                        result['lyric_revision_missing'] = True
                    result.update(language=data.get('language', result['language']), words=data['words'],
                                  approved=index == 0 and data.get('approved', False), lyric_task_id=task['id'],
                                  alignment_warnings=data.get('refinement',{}).get('warnings',[]),
                                  unmatched_recognition=data.get('unmatched_recognition', []), timing_source=timing,
                                  song_project_id=data.get('song_project_id'),raw_lyrics=data.get('raw_lyrics'))
                elif key == 'visual':
                    result.update(features=data, feature_artifact_id=artifact['id'])
                else:
                    result.update(sensitivity=data['sensitivity'], sections=data['sections'], lighting_task_id=task['id'])
                break
            else:
                if key == 'lyric' and tasks:
                    result['timing_source'] = 'Saved lyric timings unavailable · showing estimated words from the YAML'
                    result['lyric_revision_missing'] = True
        from _gbr_vocals import annotate
        result['words']=position_lyrics(annotate(result['words'],lyric_words(fields.get('lyrics',''),language)),result['duration'])
        if hasattr(self,'censorship'):result['words']=self.censorship.matcher().annotate(result['words'])
        result['timing_source']=result.get('timing_source','Estimated positions only; audio alignment has not completed')
        result['timed_words']=sum(w.get('start') is not None and w.get('end') is not None and not w.get('estimated') for w in result['words'])
        return result

    def alignment_review(self,gid):
        from _gbr_alignment_study import export_review
        song=self.song_projects.get(gid)
        identifier=song['project'].get('alignment_task_id') or song.get('lyric_task_id')
        task=self.db.one("SELECT recipe_json FROM processing_tasks WHERE id=? AND generation_id=? AND input_sha256=? AND kind='lyric_alignment' AND status='done' AND coalesce(json_extract(recipe_json,'$.stems_only'),0)=0",(identifier,gid,song['source_sha256']))
        if not task:raise ValueError('Load an automatic alignment and save a version before exporting the comparison')
        artifact=self.db.one("SELECT id,uri,sha256,size_bytes,metadata_json FROM generation_artifacts WHERE kind='lyric_alignment' AND json_extract(metadata_json,'$.processing_task_id')=?",(identifier,))
        automatic=self._editorial_sidecar(gid,artifact,song['source_sha256'],ready=True) if artifact else None
        if not automatic:raise ValueError('The automatic alignment sidecar is unavailable')
        yaml=json.loads(task['recipe_json']).get('alignment_yaml')
        return {**export_review(song,{**automatic,'lyric_task_id':identifier},yaml),'yaml_frozen_at_alignment':yaml is not None}

    def preview_alignment(self,gid,data):
        """Validate a read-only merge against the current, possibly unsaved draft."""
        from _gbr_alignment import merge_alignment
        from _gbr_lyrics import language_value
        result=self.editorial(gid,data.get('input_artifact_id'),alignment_only=True,
                              alignment_language=language_value(data['language']),alignment_task=data.get('task_id'))
        if data.get('source_sha256')!=result['source_sha256']:raise ValueError('The alignment belongs to different audio. Reload this recording.')
        if not result['lyric_task_id']:raise ValueError('No completed alignment is available for this audio and language. Check the processing queue.')
        current=validate_lyrics({'words':data.get('words')},result['words'],result['duration'])
        words,order=merge_alignment(current,result['words'],result['duration'])
        warnings=list(result.get('alignment_warnings',[]))
        if order['rejected_timings']:
            warnings.append(str(order['rejected_timings'])+' automatic timings conflict with current checked edits; those words remain source-ordered estimates')
        if order['unresolved_words']:
            message=f"{order['unresolved_words']} words left unplaced: no plausible timing window"
            if message not in warnings:warnings.append(message)
        return {**result,'words':words,'approved':False,'alignment_warnings':warnings,
                'timed_words':sum(w.get('start') is not None and not w.get('estimated') and not w.get('omitted') for w in words)}

    def save_editorial(self,gid,kind,data):
        self.require()
        with self.lock:
            self.editable(gid)
            current=self.editorial(gid,data.get('input_artifact_id'))
            key='lyric_task_id' if kind=='lyric_edit' else 'lighting_task_id'
            if data.get('parent_task_id')!=current[key]:raise ValueError('This draft is stale; reload the latest saved revision before editing')
            if data.get('source_sha256')!=current['source_sha256']:raise ValueError('Audio changed; reload the timeline')
            if kind=='lyric_edit':
                approved=data.get('approved',False)
                if type(approved) is not bool:raise ValueError('Invalid lyric approval')
                approval_only = approved and 'words' not in data
                if (approval_only or 'lyrics_sha256' in data) and data.get('lyrics_sha256') != current['lyrics_sha256']:
                    raise ValueError('Lyrics changed; reload the timeline')
                draft = {'words': current['words']} if approval_only else data
                words = validate_lyrics(draft, current['words'], current['duration'])
                payload={'format':'gbr-lyrics-v1','source_sha256':current['source_sha256'],'language':current['language'],
                         'words':words,'approved':approved,'unmatched_recognition':current.get('unmatched_recognition',[])}
            elif kind=='visual_edit':
                if not current['features']:raise ValueError('Calculate visual features before saving light settings')
                payload=lighting(data,current['features'])
            else:raise ValueError('Unknown editorial kind')
            recipe={'parent_task_id':current[key],'input_artifact_id':data.get('input_artifact_id'),'feature_artifact_id':current['feature_artifact_id'] if kind=='visual_edit' else None}
            if kind=='lyric_edit':recipe['lyrics_sha256']=current['lyrics_sha256']
            raw=canonical(payload).encode('utf-8');sha=hashlib.sha256(raw).hexdigest();recipe['output_sha256']=sha
            destination = self.bundle(gid) / '_derived'
            destination.mkdir(parents=True, exist_ok=True)
            path=destination/(sha+'.json')
            if path.exists():
                if digest(path)!=sha:raise ValueError('Editorial artifact collision')
            else:
                with path.open('xb') as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
            identifier=uuid.uuid4().hex
            fingerprint=hashlib.sha256(canonical([gid,kind,recipe,current['source_sha256']]).encode()).hexdigest()
            artifact_metadata = {'processing_task_id': identifier, 'source_generation_id': gid}
            if kind == 'lyric_edit':
                artifact_metadata['lyrics_backup_zlib'] = b64encode(zlib.compress(raw)).decode('ascii')
            with self.db.transaction() as c:
                c.execute('INSERT INTO processing_tasks(id,generation_id,kind,status,fingerprint,recipe_json,input_sha256,created_at,completed_at) VALUES(?,?,?,?,?,?,?,?,?)',
                    (identifier,gid,kind,'done',fingerprint,canonical(recipe),current['source_sha256'],now(),now()))
                c.execute('INSERT INTO generation_artifacts VALUES(?,NULL,?,?,?,?,NULL,?)',
                    (identifier+'-output',kind,sha,str(path),len(raw),canonical(artifact_metadata)))
            return {'id':identifier,**self.editorial(gid,data.get('input_artifact_id'))}


    def stems(self,gid,task_id,source_hash):
        task=self.db.one("SELECT id,recipe_json FROM processing_tasks WHERE id=? AND generation_id=? AND kind='lyric_alignment' AND status='done' AND input_sha256=?",(task_id,gid,source_hash))
        if not task:raise ValueError('Choose completed separation for this working audio')
        reused=json.loads(task['recipe_json']).get('reuse_stem_task_id')
        if reused and reused!=task_id:return self.stems(gid,reused,source_hash)
        result={}
        for kind in ['vocals','accompaniment']:
            item=self.db.one("SELECT id,sha256 FROM generation_artifacts WHERE kind=? AND json_extract(metadata_json,'$.processing_task_id')=?",('stem_'+kind,task_id))
            if not item:raise ValueError('Required separated stem is unavailable')
            path=self.artifact(item['id'])
            if digest(path)!=item['sha256']:raise ValueError('Separated stem bytes changed')
            result[kind]={'path':str(path),'sha256':item['sha256']}
        return result
