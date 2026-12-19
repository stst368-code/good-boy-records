"""Approved web releases on the existing processing/artifact/publishing ledger."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import csv
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import uuid
from urllib.parse import urlparse, quote
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from .service import canonical, digest, now
from .editorial import lighting
from .release_catalogue import (POINTER, FIRST_PUBLICATION_SQL, destination, display_title,
                                generation_inputs, read_catalogue, remove_other, release_url,
                                retain_release_date, write_catalogue, ROSTER_POINTER)
from _gbr_generation_lineage import LEDGER_ROWS, public_lineage, rank_history

PUBLIC_BASE = 'https://pub-a5c11159f6144ae885f7795a5bf7086a.r2.dev'
DEFAULTS = {'endpoint': '', 'bucket': '', 'public_base': PUBLIC_BASE,
            'website_url': 'https://stst368-code.github.io/good-boy-records/',
            'profile': '', 'rclone_remote':'', 'access_key_env': 'GBR_R2_ACCESS_KEY_ID', 'secret_key_env': 'GBR_R2_SECRET_ACCESS_KEY'}
DUPLICATE_RELEASE = 'This recording already has a release under another generation. Open it in Library or retry its publication.'


def encoded(value):return (canonical(value)+'\n').encode('utf-8')


def write(path, raw):
    from _review.util import atomic_text
    atomic_text(path, raw.decode('utf-8'))


def public_flac(source, destination):
    """Strip private metadata from a public copy, preserving every PCM sample."""
    from mutagen.flac import FLAC
    from _review.indexer import audio_identity
    shutil.copyfile(source, destination)
    tags = FLAC(destination)
    tags.metadata_blocks = [block for block in tags.metadata_blocks if block.code in {0, 3}]
    tags.tags = None
    tags.cuesheet = None
    tags.save(deleteid3=True, padding=lambda _: 0)
    if audio_identity(destination)[0] != audio_identity(source)[0]:
        raise ValueError('Public FLAC did not preserve decoded audio')


def error_text(exc):
    # SDK exceptions can include endpoint/request details; never return credentials.
    if hasattr(exc, 'response'):
        operation = getattr(exc, 'operation_name', 'request')
        code = str(exc.response.get('Error', {}).get('Code', 'unknown'))
        if code in {'AccessDenied','403'}:
            return f'R2 {operation} denied access to the configured bucket. Check its Object Read & Write credentials in Publishing settings.'
        return f'R2 {operation} failed ({code})'
    return str(exc)[:1500]


class R2:
    def __init__(self, settings):
        import boto3
        from botocore.config import Config
        self.settings = settings
        session = boto3.Session(profile_name=settings['profile'] or None)
        kwargs = {'endpoint_url': settings['endpoint'], 'region_name': 'auto',
                  'config': Config(signature_version='s3v4', retries={'max_attempts':2}, connect_timeout=10, read_timeout=60,
                                   request_checksum_calculation='when_required', response_checksum_validation='when_required')}
        if settings.get('rclone_remote'):
            key,secret=settings.get('_access_key'),settings.get('_secret_key')
            if settings.get('_session_token'):kwargs['aws_session_token']=settings['_session_token']
        else:
            key, secret = (os.environ.get(settings[name]) or settings.get(local) for name,local in
                           (('access_key_env','_access_key'),('secret_key_env','_secret_key')))
        if bool(key) != bool(secret):raise ValueError('Set both R2 credential environment variables')
        if key:kwargs.update(aws_access_key_id=key, aws_secret_access_key=secret)
        self.client = session.client('s3', **kwargs)
        self.bucket = settings['bucket']

    def read(self, key):
        try:
            result = self.client.get_object(Bucket=self.bucket, Key=key)
            with closing(result['Body']) as stream:
                raw = stream.read(8*1024**2+1)
            if len(raw)>8*1024**2:raise ValueError('Public catalogue exceeds 8 MiB')
            return raw, result['ETag']
        except self.client.exceptions.ClientError as exc:
            if exc.response['Error']['Code'] in {'NoSuchKey', '404'}:return None, None
            raise

    def compare_put(self, key, raw, etag=None, content_type='application/json', immutable=False):
        self.client.put_object(Bucket=self.bucket, Key=key, Body=raw, ContentType=content_type,
            CacheControl='public,max-age=31536000,immutable' if immutable else 'no-cache,max-age=0,must-revalidate',
            **({'IfMatch':etag} if etag else {'IfNoneMatch':'*'}))

    def upload(self, item):
        path=Path(item['path'])
        if digest(path)!=item['sha256']:raise ValueError('Prepared asset changed; build a new preview')
        try:
            with path.open('rb') as stream:
                self.client.put_object(Bucket=self.bucket, Key=item['key'], Body=stream, ContentLength=item['size'],
                    ContentType=item['content_type'], Metadata={'sha256':item['sha256']},
                    CacheControl='public,max-age=31536000,immutable', IfNoneMatch='*')
        except self.client.exceptions.ClientError as exc:
            if exc.response['Error']['Code'] not in {'PreconditionFailed', '412'}:raise
        # Verify exact remote bytes, including on retry of an existing object.
        self.verify(item)

    def verify(self, item):
        # Verification also works after a disposable local render has been removed.
        result=self.client.get_object(Bucket=self.bucket,Key=item['key']);h=hashlib.sha256();size=0
        with closing(result['Body']) as stream:
            for block in iter(lambda:stream.read(1024**2),b''):h.update(block);size+=len(block)
        if h.hexdigest()!=item['sha256'] or size!=item['size']:raise ValueError('Uploaded object failed checksum verification')

    def public_check(self, url, origin, expected=None):
        request=Request(url,headers={'Origin':origin, 'Range':'bytes=0-1023',
                                     'User-Agent':'Mozilla/5.0 (compatible; GBR-Publisher/1.0)',
                                     'Accept':'*/*'})
        try:
            response=urlopen(request,timeout=20)
        except HTTPError as exc:
            exc.close()
            raise ValueError(f'Public verification returned HTTP {exc.code} for {url}. The asset upload may already have succeeded; retry after resolving public access.') from None
        with response as result:
            data=result.read(1024)
            if result.headers.get('Access-Control-Allow-Origin') not in {'*', origin}:
                raise ValueError('R2 CORS must allow '+origin+' for GET/HEAD requests with the Range header')
            if not data:raise ValueError('Public object is empty')
            if expected and hashlib.sha256(data).hexdigest()!=expected:raise ValueError('Public content does not match the uploaded probe')


class Publisher:
    def __init__(self, root, review, preparation, store_factory=R2):
        self.root,self.review,self.prep,self.db=Path(root),review,preparation,review.db
        self.config_path=self.root/'_97_app/_runtime/publishing.json'
        self.secrets_path=self.config_path.with_name('publishing.secrets.json')
        self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='gbr-publishing')
        self.lock=threading.RLock();self.store_factory=store_factory
        self.stopping=False
        self.waiting=set();self.wake=threading.Event();self.wait_thread=None
        from .showcase import Showcase
        self.showcase=Showcase(self)
        from .legacy_showcase import LegacyShowcase
        self.legacy=LegacyShowcase(self)
        from .easter_egg import EasterEgg
        self.easter=EasterEgg(self)
        from .library import Library
        self.library=Library(self)
        from .library_import import LibraryImport
        self.library_import=LibraryImport(self)
        preparation.publisher=self
        from .studio import Studio
        self.studio=Studio(self)
        # Interrupted requests are never replayed automatically. Publish retries
        # reconcile the remote pointer before changing local release state.
        if preparation.enabled:
            self.pool.submit(self.studio.backfill)
            self.db.execute("UPDATE processing_tasks SET status='interrupted',error='Application restarted; retry explicitly to reconcile publication' WHERE kind IN ('release_prepare','release_publish','release_metadata') AND status IN ('queued','running')")
            self.db.execute("UPDATE processing_tasks SET status='interrupted',error='Application restarted. Retry the move through Publish or Library.' WHERE kind='showcase_move' AND status IN ('queued','running')")
            self.wait_thread=threading.Thread(target=self._resume_waiting,name='gbr-publication-wait',daemon=True)
            self.wait_thread.start()

    def close(self):
        with self.lock:
            self.stopping=True;self.wake.set()
        if self.wait_thread:self.wait_thread.join()
        self.pool.shutdown(wait=True,cancel_futures=True)
        if self.prep.enabled:
            self.db.execute("UPDATE processing_tasks SET status='interrupted',error='Application closed; retry publication to continue',completed_at=? WHERE kind IN ('release_publish','release_metadata') AND status IN ('queued','running')",(now(),))
        if self.prep.enabled and self.library_import.running:
            state=self.library_import.state()
            if state['status']=='running':
                state.update(status='interrupted',message='Application closed; resume the import in Library');self.library_import.persist(state)
            self.library_import.running=False

    def settings(self):
        return {**DEFAULTS, **(json.loads(self.config_path.read_text(encoding="utf-8")) if self.config_path.is_file() else {})}

    def save_settings(self, values):
        if set(values)-set(DEFAULTS)-{'access_key','secret_key'}:raise ValueError('Unknown publishing setting')
        from .rclone import connection,REMOTE
        values=dict(values);previous=self.settings()
        endpoint=values.get('endpoint','').strip()
        if endpoint and REMOTE.fullmatch(endpoint.removesuffix(':')):
            if values.get('access_key') or values.get('secret_key'):raise ValueError('Leave key fields blank to reuse rclone, or enter a full endpoint for manual keys')
            remote=endpoint.removesuffix(':');saved=connection(remote)
            values.update(endpoint=saved['endpoint'],rclone_remote=remote,profile='')
        elif 'rclone_remote' not in values and (values.get('access_key') or values.get('secret_key') or values.get('profile') or 'endpoint' in values and endpoint!=previous['endpoint']):
            values['rclone_remote']=''
        settings={**previous, **{k:v for k,v in values.items() if k in DEFAULTS}}
        if settings['rclone_remote'] and (not REMOTE.fullmatch(settings['rclone_remote']) or settings['profile'] or values.get('access_key') or values.get('secret_key')):
            raise ValueError('Use either a saved rclone connection or manual credentials')
        for name in ('public_base','website_url'):
            url=urlparse(settings[name])
            if url.scheme!='https' or not url.netloc or url.username or url.password or url.query or url.fragment:
                raise ValueError(name+' must be a public HTTPS URL without credentials/query parameters')
        if settings['endpoint'] and not re.fullmatch(r'https://[a-zA-Z0-9.-]+\.r2\.cloudflarestorage\.com/?',settings['endpoint']):
            raise ValueError('Use the R2 S3 API endpoint from the Cloudflare bucket settings')
        if settings['bucket'] and not re.fullmatch(r'[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]',settings['bucket']):raise ValueError('Invalid bucket name')
        for name in ('access_key_env','secret_key_env'):
            if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*',settings[name]):raise ValueError('Enter an environment variable name, not a credential')
        settings['public_base']=settings['public_base'].rstrip('/')
        if values.get('access_key') or values.get('secret_key'):
            if not values.get('access_key') or not values.get('secret_key'):raise ValueError('Enter both R2 key fields, or leave both blank to retain saved credentials')
            write(self.secrets_path,encoded({'access_key':values['access_key'],'secret_key':values['secret_key']}))
            try:self.secrets_path.chmod(0o600)
            except OSError:pass
        write(self.config_path,encoded(settings));return self.configuration()

    def use_rclone(self,remote='r2',**values):
        from .rclone import REMOTE
        if not REMOTE.fullmatch(remote.removesuffix(':')):raise ValueError('Choose a valid saved rclone connection name')
        return self.save_settings({**{k:v for k,v in values.items() if v is not None},
            'endpoint':remote,'bucket':values.get('bucket') or self.settings()['bucket'] or 'good-boy-records'})

    def configuration(self):
        settings=self.settings()
        return {'settings':settings,'configured':bool(settings['endpoint'] and settings['bucket']),
                'credentials_available':bool(settings['rclone_remote'] or self.secrets_path.is_file() or settings['profile'] or os.environ.get(settings['access_key_env']) and os.environ.get(settings['secret_key_env'])),
                'rclone_available':bool(shutil.which('rclone')),
                'catalogue_url':settings['public_base']+'/'+POINTER}

    def store(self):
        settings=self.settings()
        if not settings['endpoint'] or not settings['bucket']:raise ValueError('Configure Publishing in Settings and run the connection check first')
        if settings.get('rclone_remote'):
            from .rclone import connection
            saved=connection(settings['rclone_remote'])
            if saved['endpoint'].rstrip('/')!=settings['endpoint'].rstrip('/'):raise ValueError('The saved rclone endpoint changed. Use the rclone connection again in Publishing settings before uploading.')
            settings={**settings,**saved}
        elif self.secrets_path.is_file():
            credentials=json.loads(self.secrets_path.read_text(encoding="utf-8"))
            settings={**settings,'_access_key':credentials['access_key'],'_secret_key':credentials['secret_key']}
        return self.store_factory(settings)

    def check(self):
        store=self.store();s=self.settings()
        for room in self.library.room_ids():
            store.read(destination(room)[0])
        # A tiny public probe checks real write/read, URL mapping and browser CORS.
        raw=b'GBR public release connection check\n';sha=hashlib.sha256(raw).hexdigest()
        item={'key':'gbr/v2/check/'+sha+'.txt','sha256':sha,'size':len(raw),'content_type':'text/plain'}
        with __import__('tempfile').TemporaryDirectory(prefix='gbr-publish-check-') as directory:
            path=Path(directory)/'check.txt';path.write_bytes(raw);store.upload({**item,'path':str(path)})
        origin=urlparse(s['website_url']);store.public_check(s['public_base']+'/'+item['key'],origin.scheme+'://'+origin.netloc,sha)
        return {'ready':True,'catalogue_url':s['public_base']+'/'+POINTER}

    def publish_research(self):
        self.prep.require()
        import sys,tempfile
        sys.path.insert(0,str(self.root/'_96_website/_tools'))
        from export_platform import export
        settings=self.settings();store=self.store();pointer='gbr/v2/research.json'
        _,etag=store.read(pointer)
        with tempfile.TemporaryDirectory(prefix='gbr-public-research-') as directory:
            path=Path(directory)/'platform.json'
            payload=export(self.db.path,output=path,styles=self.root/'_01_writing/_references/styles.csv')
            sha=digest(path);key='gbr/v2/research/'+sha+'.json'
            store.upload({'path':str(path),'key':key,'sha256':sha,'size':path.stat().st_size,'content_type':'application/json'})
            origin=urlparse(settings['website_url']);store.public_check(settings['public_base']+'/'+key,origin.scheme+'://'+origin.netloc)
            manifest={'format':'gbr-public-research-v1','url':settings['public_base']+'/'+key,'sha256':sha,'recordings':payload['count'],'generated_at':payload['generated_at']}
            manifest['generation_lineage']=self.research_lineage(store,payload['generated_at'][:10])
            store.compare_put(pointer,encoded(manifest),etag=etag)
        self.db.execute("INSERT INTO review_history(action,details_json,created_at) VALUES('public_research_published',?,?)",(canonical(manifest),now()))
        return manifest

    def roster_profiles(self, sync=False):
        from _gbr_roster import profile_document
        roster=self.review.writing.credits
        configured=self.configuration()['configured']
        if sync and configured:
            try:
                raw,_=self.store().read(ROSTER_POINTER)
                roster.merge_published(profile_document(raw)['labels'])
            except Exception as exc:
                return {'labels':roster.roster(include_archived=True),'sync_error':error_text(exc)}
        return {'labels':roster.roster(include_archived=True),'refresh_public':configured}

    def publish_roster(self):
        from _gbr_roster import FORMAT, IMAGES, find_profile, image_name, image_type, merge_labels, overlay, profile_document, qualified
        self.prep.require()
        roster=self.review.writing.credits
        settings=self.settings();store=self.store()
        previous,etag=store.read(ROSTER_POINTER)
        published=profile_document(previous)
        roster.merge_published(published['labels'])
        local,edits=roster.publish_snapshot()
        patches=[]
        for label,artist,row in qualified(local):
            public=find_profile(published['labels'],label,artist)
            if public and (label,artist) not in edits:
                continue
            fields={key:row[key] for key in ('name','caption','archived')}
            fields['image']=None
            if name:=row['image']:
                kind=image_type(name)
                path=roster.images/name
                object_key=IMAGES+name
                if not public or image_name(public.get('image'))!=name:
                    if not path.is_file():
                        raise ValueError('Choose a new image for '+row['name'])
                    store.upload({'path':str(path),'key':object_key,'sha256':path.stem,'size':path.stat().st_size,'content_type':kind})
                fields['image']=settings['public_base']+'/'+object_key
            patches.append(overlay(label,artist,fields))
        labels=merge_labels(published['labels'],patches)

        live,_=read_catalogue(store)
        catalogue=self.root/'_96_website/_data/catalogue.json'
        saved=json.loads(catalogue.read_text(encoding='utf-8-sig')).get('tracks',[]) if catalogue.is_file() else []
        active={track['id']:track for track in [*saved,*live['tracks']]
                if track['id'] not in live.get('withdrawn',[]) and track.get('visibility') in (None,'public')}
        credits={identifier:credit for identifier,credit in published['tracks'].items() if identifier in active}
        for identifier,track in active.items():
            if track.get('song_id') and (credit:=roster.assignment(track['song_id'],track.get('variant_id') or '1')):
                credits[identifier]={key:credit[key] for key in ('label','artists','label_name','artist_names')}
        raw=encoded({'format':FORMAT,'labels':labels,'tracks':credits})
        if raw!=previous:
            store.compare_put(ROSTER_POINTER,raw,etag=etag)
        roster.mark_published(edits)
        return {'labels':len(labels),'profiles':roster.roster(include_archived=True),'tracks':len(credits)}

    def publish_story_inputs(self):
        self.prep.require()
        store=self.store();updated=0
        # Join by the live release receipt. A renamed or re-rendered recording
        # retains the original generation, even if its display title has changed.
        for room in self.library.room_ids():
            data,etag=read_catalogue(store,room);count=0
            for track in data['tracks']:
                if track.get('generation_inputs') or not track.get('release_id'):continue
                row=self.db.one("""SELECT m.parsed_json FROM processing_tasks t
                    JOIN generation_metadata m ON m.generation_id=t.generation_id
                    WHERE t.id=? AND t.kind='release_prepare' AND t.status='done'
                    AND json_extract(t.recipe_json,'$.track.id')=?""",(track['release_id'],track['id']))
                if row and (inputs:=generation_inputs(row['parsed_json'])):
                    track['generation_inputs']=inputs;count+=1
            if count:
                write_catalogue(store,{**data,'generated_at':now()},etag,room)
                updated+=count
        return {'updated':updated}

    def research_lineage(self,store,through):
        live,_=read_catalogue(store)
        catalogue=self.root/'_96_website/_data/catalogue.json'
        historical=self.root/'_96_website/_data/_analytics/generations.json'
        saved=json.loads(catalogue.read_text(encoding='utf-8-sig')).get('tracks',[]) if catalogue.is_file() else []
        legacy_rows=json.loads(historical.read_text(encoding='utf-8')).get('generations',[]) if historical.is_file() else []
        active={track['id']:track for track in [*saved,*live['tracks']]}
        for identifier in live.get('withdrawn',[]):
            active.pop(identifier,None)
        records=self.db.all(LEDGER_ROWS)
        receipts=self.db.all("""SELECT g.audio_id recording_id,
            coalesce(json_extract(t.recipe_json,'$.track.id'),json_extract(t.recipe_json,'$.legacy_track.id')) release_id
            FROM processing_tasks t JOIN generations g ON g.id=t.generation_id
            WHERE t.status='done' AND t.kind IN ('release_prepare','showcase_move')""")
        ranks=rank_history(records,scope='studio',through=through)
        return public_lineage(active.values(),records,ranks,legacy_rows=legacy_rows,receipts=receipts)

    def eligible(self, gid):
        self.prep.require()
        row=self.db.one('''SELECT g.id,g.audio_id,p.status,m.parsed_json,m.yaml_sha256 FROM generations g
            JOIN publishing_selection p ON p.generation_id=g.id JOIN generation_metadata m ON m.generation_id=g.id
            WHERE g.id=? AND p.status IN ('selected','published') AND (EXISTS(SELECT 1 FROM reviews r WHERE r.audio_id=g.audio_id)
            OR EXISTS(SELECT 1 FROM processing_tasks t WHERE t.generation_id=g.id AND t.kind='library_import' AND t.status='done'))''',(gid,))
        if not row:raise ValueError('Choose a reviewed recording flagged for distribution')
        row.update(self.prep.metadata_row(gid))
        return row

    def projects(self):
        if not self.prep.enabled:
            return {'projects': [], 'releases': [], 'already_published': 0}
        rows = self.db.all("""SELECT g.id AS generation_id,g.audio_id,a.archive_path,p.status,
                prepared.id AS prepared_id,prepared.recipe_json
            FROM publishing_selection p JOIN generations g ON g.id=p.generation_id
            JOIN audio a ON a.id=g.audio_id
            JOIN processing_tasks prepared ON prepared.id=(
                SELECT id FROM processing_tasks
                WHERE generation_id=g.id AND kind='release_prepare' AND status='done' ORDER BY rowid DESC LIMIT 1)
            WHERE p.status='selected' AND a.archive_path IS NOT NULL
            AND (EXISTS(SELECT 1 FROM reviews r WHERE r.audio_id=g.audio_id)
                OR EXISTS(SELECT 1 FROM processing_tasks t WHERE t.generation_id=g.id AND t.kind='library_import' AND t.status='done'))
            ORDER BY p.selected_at,g.id""")
        published = {row['audio_id'] for row in self.db.all("""SELECT g.audio_id FROM generations g
            JOIN publishing_selection p ON p.generation_id=g.id WHERE p.status='published'""")}
        roots = (self.prep.tracks.resolve(), self.prep.showcase.resolve())
        queue, already_published = [], set()
        for row in rows:
            if row['audio_id'] in published:
                already_published.add(row['audio_id'])
                continue
            source = Path(row.pop('archive_path')).resolve()
            if not any(source.is_relative_to(root) for root in roots) or not source.is_file():
                continue
            pid, gid = row['prepared_id'], row['generation_id']
            recipe = json.loads(row.pop('recipe_json'))
            queue.append({**row, 'track': recipe['track'], 'files': recipe['files'], 'options': recipe['options'],
                          'can_return': not self.retained_preview(pid, gid, recipe),
                          'publication': self.publication_state(gid),
                          'archive': self.review.archiver.unresolved(row['audio_id'])})
        releases = [row for row in self.releases() if row['audio_id'] not in published]
        return {'projects': queue, 'releases': releases, 'already_published': len(already_published)}

    def retry_archive(self, prepared_id):
        self.prep.require()
        row = self.db.one("""SELECT g.audio_id FROM processing_tasks t JOIN generations g ON t.generation_id=g.id
            WHERE t.id=? AND t.kind='release_prepare' AND t.status='done'""", (prepared_id,))
        if not row:
            raise KeyError('Prepared recording unavailable')
        self.review.archiver.retry(audio_id=row['audio_id'])
        return {'scheduled': True}

    @staticmethod
    def published_alias(connection, gid):
        return connection.execute("""SELECT 1 FROM generations g JOIN publishing_selection p ON p.generation_id=g.id
            WHERE g.audio_id=(SELECT audio_id FROM generations WHERE id=?) AND g.id<>? AND p.status='published' LIMIT 1""",
                                  (gid, gid)).fetchone()

    def publication_state(self,gid):
        # Query each pending recording directly: the global recent-job limit must
        # not hide its failure or let an older failure override a newer attempt.
        row=self.db.one("SELECT id,status,error,telemetry_json,created_at,started_at,completed_at,recipe_json FROM processing_tasks WHERE generation_id=? AND kind='release_publish' ORDER BY rowid DESC LIMIT 1",(gid,))
        if row:
            request=json.loads(row.pop('recipe_json'))
            row.update(progress=json.loads(row.pop('telemetry_json')),prepared_id=request.get('prepared_id'),visibility=request.get('visibility'))
        return row

    def processing_blockers(self,gid):
        return self.db.all("""SELECT t.id,t.kind,t.status FROM processing_tasks t
            JOIN generations g ON g.id=t.generation_id
            WHERE g.audio_id=(SELECT audio_id FROM generations WHERE id=?)
            AND t.kind IN ('lyric_alignment','visuals','mix_preview','mix_master','release_prepare')
            AND t.status IN ('queued','running')""",(gid,))

    def defer_publication(self,identifier,blockers):
        with self.lock:
            if self.stopping:raise ValueError('Publication paused while processing; retry after restarting')
            message='Waiting for '+', '.join(dict.fromkeys(t['kind'].replace('_',' ') for t in blockers))+' before moving files'
            self.progress(identifier,phase='waiting_processing',message=message,blocking_tasks=blockers)
            self.waiting.add(identifier)

    def _resume_waiting(self):
        # Waiting for one track's GPU work must release the single publication
        # executor, so unrelated prepared recordings can still be uploaded.
        while not self.wake.wait(.5):
            with self.lock:
                if self.stopping:return
                for identifier in list(self.waiting):
                    try:
                        task=self.db.one('SELECT generation_id,status FROM processing_tasks WHERE id=?',(identifier,))
                        if not task or task['status'] not in {'queued','running'}:
                            self.waiting.discard(identifier);continue
                        if self.processing_blockers(task['generation_id']):continue
                        self.waiting.remove(identifier)
                        self.pool.submit(self._publish,identifier)
                    except Exception:
                        logging.getLogger(__name__).exception('Unable to resume waiting publication %s',identifier)

    def finish_preparation(self,gid,options):
        with self.lock:
            self.prep.editable(gid)
            active=self.db.one("SELECT id FROM processing_tasks WHERE generation_id=? AND kind='release_prepare' AND status IN ('queued','running')",(gid,))
            return {'id':active['id']} if active else self.start_prepare(gid,{**options,'finish_preparation':True,'complete_publish':True})

    def releases(self):
        if not self.prep.enabled:return []
        rows=self.db.all("""SELECT t.id,t.generation_id,g.audio_id,t.kind,t.status,t.error,t.recipe_json,t.telemetry_json,t.created_at,s.title AS source_title
            FROM processing_tasks t JOIN generations g ON g.id=t.generation_id JOIN songs s ON s.id=g.song_id
            WHERE t.kind IN ('release_prepare','release_publish','showcase_move') ORDER BY t.rowid DESC LIMIT 100""")
        for row in rows:
            recipe=json.loads(row.pop('recipe_json'));row['progress']=json.loads(row.pop('telemetry_json'))
            source_title=row.pop('source_title')
            row['title']=recipe.get('track',{}).get('displayTitle') or (recipe.get('legacy_track') or {}).get('displayTitle') or recipe.get('title') or display_title(source_title or 'Release')
            row['legacy_migration']=bool(recipe.get('legacy_root'))
            row['prepared_id']=recipe.get('prepared_id');row['track']=recipe.get('track')
            row['visibility']=recipe.get('visibility') or recipe.get('options',{}).get('visibility','public')
            row['files']=recipe.get('files',[])
            row['can_retry']=row['kind'] in {'release_prepare','release_publish'} and row['status'] in {'failed','interrupted'}
            row['retained']=self.retained_preview(row['id'],row['generation_id'],recipe) if row['kind']=='release_prepare' else False
        return rows

    def retained_preview(self,pid,gid,recipe):
        if recipe.get('showcase'):return True
        moves=self.db.all("SELECT recipe_json FROM processing_tasks WHERE kind='showcase_move' AND status<>'cancelled' AND input_sha256=(SELECT audio_id FROM generations WHERE id=?)",(gid,))
        return any(any(f['relative'].startswith('_release/'+pid+'/') for f in json.loads(m['recipe_json'])['items']) for m in moves)

    def require_poi(self,gid):
        selection=self.eligible(gid)
        if selection['status']=='published' or self.legacy.identity(gid):return
        revision=self.prep.song_projects.revision(gid)
        if not revision or revision['recipe']['project'].get('poi') is None:
            raise ValueError('Set and save the Point of Interest in the Preparation timeline before publishing')

    def start_complete(self,gid,options):
        # One explicit action from Preparation. MP3 is always prepared; R2 work
        # follows the verified local move, without requiring another UI action.
        self.store()
        with self.lock:
            active=self.db.one("SELECT id FROM processing_tasks WHERE generation_id=? AND kind IN ('release_prepare','release_publish','release_metadata') AND status IN ('queued','running')",(gid,))
            if active:return {'id':active['id']}
            return self.start_prepare(gid,{**options,'complete_publish':True})

    def start_prepare(self,gid,options):
        destination(options.get('visibility','public'))
        self.library.room(options.get('visibility','public'))
        self.eligible(gid);_,source=self.prep.source(gid,artifact_id=options.get('master_id'))
        if not options.get('reuse_release_id'):self.prep.song_projects.assert_release(gid,options.get('master_id'),options.get('artwork_id'))
        if options.get('artwork_id'):
            art=self.db.one("SELECT * FROM generation_artifacts WHERE id=? AND kind IN ('album_artwork','cover_artwork') AND json_extract(metadata_json,'$.source_generation_id')=?",(options['artwork_id'],gid))
            if not art:raise ValueError('Artwork does not belong to this recording')
        if options.get('timed_lyrics'):
            from .track_censorship import get_rules
            options={**options,'track_censor_phrases':get_rules(self.db,gid)}
        identifier=uuid.uuid4().hex
        with self.db.transaction() as c:
            c.execute('''INSERT INTO processing_tasks(id,generation_id,kind,status,fingerprint,recipe_json,input_sha256,created_at)
                         VALUES(?,?,'release_prepare','queued',?,?,?,?)''',(identifier,gid,identifier,canonical(options),digest(source),now()))
        self.pool.submit(self._prepare,identifier);return {'id':identifier}

    def retry(self,identifier):
        """Resume a failed release through its publisher, preserving its intent."""
        self.prep.require()
        with self.lock:
            task=self.db.one("SELECT * FROM processing_tasks WHERE id=? AND kind IN ('release_prepare','release_publish')",(identifier,))
            if not task:raise KeyError('Release task not found')
            if task['status'] not in {'failed','interrupted'}:
                raise ValueError('Only a failed or interrupted release can be retried')
            recipe=json.loads(task['recipe_json'])
            if task['kind']=='release_publish':
                result=self.start_publish(recipe['prepared_id'],recipe.get('visibility'))
            else:
                gid=task['generation_id']
                active=self.db.one("SELECT id FROM processing_tasks WHERE generation_id=? AND kind IN ('release_prepare','release_publish','release_metadata') AND status IN ('queued','running') ORDER BY rowid DESC LIMIT 1",(gid,))
                if active:return {'id':active['id'],'previous_task_id':identifier}
                # Early failures retain the input options; later failures may
                # already contain a built preview with those options nested.
                options=recipe.get('options',recipe)
                _,source=self.prep.source(gid,artifact_id=options.get('master_id'))
                if digest(source)!=task['input_sha256']:
                    raise ValueError('Release audio changed; finish Preparation again to create a new release')
                if options.get('complete_publish'):result=self.start_complete(gid,options)
                elif options.get('finish_preparation'):result=self.finish_preparation(gid,options)
                else:result=self.start_prepare(gid,options)
            return {**result,'previous_task_id':identifier}

    def progress(self,identifier,**data):
        self.db.execute('UPDATE processing_tasks SET telemetry_json=? WHERE id=?',(canonical(data),identifier))

    def catalogue_song(self,meta):
        from _review.song_names import identifier
        sid=identifier(str(meta.get('song_id') or '').strip())
        if not sid:raise ValueError('Choose a valid Song ID in Preparation → YAML details')
        path=self.root/'_01_writing/_built/track_list.csv'
        if not path.is_file():raise ValueError(f'Master catalogue is unavailable at {path}. Update this checkout before retrying preparation.')
        with path.open(encoding='utf-8-sig',newline='') as stream:
            matches=[r for r in csv.DictReader(stream) if identifier(str(r.get('song_id') or '').strip())==sid]
        if not matches:raise ValueError(f'Song ID {sid} is missing from the master catalogue at {path}. Update this checkout, or choose a listed song in Preparation → YAML details.')
        if len(matches)>1:raise ValueError(f'Song ID {sid} matches {len(matches)} master catalogue rows at {path}. Each Song ID must have exactly one entry.')
        song=matches[0];title=song.get('song_name') or song.get('title')
        if not title:raise ValueError('Master catalogue title is missing')
        return song,title

    def _prepare(self,identifier):
        directory=None
        try:
            task=self.db.one('SELECT * FROM processing_tasks WHERE id=?',(identifier,));gid=task['generation_id']
            options=json.loads(task['recipe_json']);row=self.eligible(gid);meta=json.loads(row['parsed_json'])
            reuse=None
            if options.get('reuse_release_id'):
                saved=self.db.one("SELECT recipe_json FROM processing_tasks WHERE id=? AND generation_id=? AND kind='release_prepare' AND status='done'",(options['reuse_release_id'],gid))
                if not saved:raise ValueError('Previous library release is unavailable')
                reuse=json.loads(saved['recipe_json'])
            patch={}
            if options.get('library_draft'):
                draft=self.db.one("SELECT recipe_json FROM processing_tasks WHERE id=? AND generation_id=? AND kind='library_edit' AND status='done'",(options['library_draft'],gid))
                if not draft:raise ValueError('Library revision is unavailable')
                patch=json.loads(draft['recipe_json'])['changes'];meta.update(patch)
            _,source=self.prep.source(gid,artifact_id=options.get('master_id'))
            if not reuse:self.prep.song_projects.assert_release(gid,options.get('master_id'),options.get('artwork_id'))
            if digest(source)!=task['input_sha256']:raise ValueError('Working audio changed before preparation')
            import soundfile as sf
            info=sf.info(source)
            if info.frames<=0:raise ValueError('Working audio is empty')
            if not reuse and any(not re.fullmatch(r'[1-9][0-9]*',str(meta.get(key) or '')) for key in ('song_id','variant_id')):
                raise ValueError('Set song_id and variant_id in Preparation → YAML details using Save song / variant IDs, or edit the current Preparation YAML file shown there')
            # Title/album identity comes from the current master catalogue.
            if reuse:
                previous=reuse['track'];song={'album_name':previous.get('album',{}).get('name'),'album_position':previous.get('album',{}).get('position')};title=previous.get('displayTitle') or meta.get('title')
            else:song,title=self.catalogue_song(meta)
            group_title=(reuse['track'].get('group_title') or reuse['track'].get('displayTitle')) if reuse else display_title(title)
            title=display_title(patch.get('title',title))
            for key in ('album_name','album_position'):
                if key in patch:song[key]=patch[key]
            original=self.prep.source(gid)[1]
            bundle=original.parent.parent if original.resolve().is_relative_to(self.prep.showcase.resolve()) else self.prep.tracks/row['audio_id']
            directory=bundle/'_release'/identifier;directory.mkdir(parents=True)
            self.db.execute("UPDATE processing_tasks SET status='running',started_at=? WHERE id=?",(now(),identifier))
            self.progress(identifier,phase='encoding',message='Encoding web audio')
            ffmpeg=shutil.which('ffmpeg')
            if not ffmpeg:raise ValueError('FFmpeg is required to prepare web audio')
            mp3=directory/'audio.mp3'
            paths=[]
            if reuse and reuse['source_sha256']==task['input_sha256']:
                for item in reuse['files']:
                    if item['content_type'] in {'audio/mpeg','audio/flac'}:
                        path=Path(item['path'])
                        if not path.is_file() or digest(path)!=item['sha256']:raise ValueError('Existing release audio changed; rebuild its audio explicitly')
                        if item['content_type']!='audio/flac' or options.get('include_flac',True):paths.append((path,item['content_type']))
            if not any(mime=='audio/mpeg' for _,mime in paths):
                result=subprocess.run([ffmpeg,'-nostdin','-v','error','-n','-i',str(source),'-map','0:a:0','-map_metadata','-1',
                                   '-c:a','libmp3lame','-q:a','2','-ar','44100','-ac','2',str(mp3)],capture_output=True,text=True,timeout=900, encoding="utf-8", errors="replace")
                if result.returncode:raise ValueError('Web audio encoding failed: '+result.stderr[-1200:])
                paths.append((mp3,'audio/mpeg'))
            if options.get('include_flac',True) and info.format=='FLAC' and not any(mime=='audio/flac' for _,mime in paths):
                flac=directory/'audio.flac';public_flac(source,flac)
                paths.append((flac,'audio/flac'))
            art=None
            if options.get('artwork_id'):
                from PIL import Image,ImageOps
                artifact=self.db.one('SELECT * FROM generation_artifacts WHERE id=?',(options['artwork_id'],))
                source_art=self.prep.artifact(artifact['id'])
                if digest(source_art)!=artifact['sha256']:raise ValueError('Artwork changed')
                art=directory/'cover.jpg'
                with Image.open(source_art) as image:
                    ImageOps.fit(ImageOps.exif_transpose(image).convert('RGB'),(1024,1024)).save(art,format='JPEG',quality=93)
                paths.append((art,'image/jpeg'))
            elif reuse:
                paths.extend((Path(f['path']),f['content_type']) for f in reuse['files'] if f['content_type'].startswith('image/'))
            editorial=self.prep.editorial(gid,options.get('master_id'))
            legacy=self.legacy.identity(gid)
            lyrics_url=None
            if options.get('timed_lyrics'):
                if not editorial['approved']:raise ValueError('Approve lyrics for this exact working audio in Preparation first')
                from _gbr_vocals import public_lines
                from .track_censorship import apply_rules
                payload={'format':'gbr-lyrics-public-v1','language':editorial['language'],'vocal_version':1,
                         'lines':public_lines(apply_rules(editorial['words'],options.get('track_censor_phrases',[])))}
                lyrics_url=directory/'lyrics.json';lyrics_url.write_bytes(encoded(payload));paths.append((lyrics_url,'application/json'))
            playback=None
            if editorial['features']:
                features=editorial['features'];payload=lighting({'sensitivity':editorial['sensitivity'],'sections':editorial['sections']},features)
                # Section labels are private editing notes; only numeric events ship.
                payload={k:payload[k] for k in ('format','duration','dance')}
                playback=directory/'playback.json';playback.write_bytes(encoded(payload));paths.append((playback,'application/json'))
            # Previously public sidecars can follow an unchanged legacy source.
            # They never become approvals for a different master or new edits.
            if legacy and options.get('legacy_migration_id')==legacy['task_id'] and not options.get('master_id'):
                for role,name in [('lyrics','lyrics.json'),('playback','playback.json')]:
                    item=legacy.get('legacy_public',{}).get(role)
                    if not item or (directory/name).exists():continue
                    path=Path(legacy['destination'])/item['relative']
                    if digest(path)!=item['sha256']:raise ValueError('Legacy public sidecar changed; retained the existing release')
                    output=directory/name;shutil.copyfile(path,output);paths.append((output,'application/json'))
            settings=self.settings();base=settings['public_base']
            files=[];urls={}
            for path,mime in paths:
                logical='audio.mp3' if mime=='audio/mpeg' else 'audio.flac' if mime=='audio/flac' else 'cover.jpg' if mime.startswith('image/') else path.name
                sha=digest(path);key='gbr/v2/objects/'+sha[:2]+'/'+sha+path.suffix
                if reuse:
                    previous=next((f for f in reuse['files'] if f['sha256']==sha and f['content_type']==mime and Path(f['path']).is_file()),None)
                    if previous and digest(previous['path'])==sha:
                        old=Path(previous['path'])
                        if path!=old and path.is_relative_to(directory):path.unlink()
                        path=old
                files.append({'path':str(path),'sha256':sha,'key':key,'size':path.stat().st_size,'content_type':mime})
                urls[logical]=base+'/'+key
            track_id='gbr-'+str(meta.get('song_id'))+'-'+str(meta.get('variant_id') or '1')+'-'+row['audio_id'][:16]
            from .release_catalogue import share_token,release_genre
            track={'id':track_id,'displayTitle':title,'title':title,'composition':str(meta.get('song_id') or ''),
                'shareToken':share_token(track_id,'release'),
                'variant':str(meta.get('style') or meta.get('style_primary') or ''),'version':str(meta.get('style') or meta.get('style_primary') or ''),
                'song_id':meta.get('song_id'),'variant_id':meta.get('variant_id'),'language':meta.get('language') or 'en',
                'explicit':meta.get('explicit'),'duration':info.duration,'album':{'name':song.get('album_name') or None,'position':song.get('album_position') or None},
                'genre':release_genre(meta),
                'audio':{'sources':{'mp3':urls['audio.mp3'],'flac':urls.get('audio.flac')}},
                'artwork_url':urls.get('cover.jpg'),'lyrics':{'raw':str(editorial.get('raw_lyrics') if editorial.get('song_project_id') else meta.get('lyrics') or '')},
                'lyrics_url':urls.get('lyrics.json'),'playback_url':urls.get('playback.json'),
                'release_id':identifier,'generation_datetime':meta.get('generation_datetime')}
            track['visibility']=options.get('visibility','public')
            timeline=self.prep.song_projects.revision(gid)
            project=timeline['recipe']['project'] if timeline else {}
            if project.get('poi') is not None and not reuse:
                from .project_tempo import TempoMap
                track['poi']=min(info.duration-.001,TempoMap(project.get('tempo')).output(project['poi']))
            elif reuse and reuse['track'].get('poi') is not None:
                track['poi']=reuse['track']['poi']
            track['lyric_contrast']=project.get('lyric_contrast',1)
            if inputs:=generation_inputs(self.prep.metadata.original(gid)['parsed_json']):
                track['generation_inputs']=inputs
            writing=getattr(self.review,'writing',None)
            if writing and writing.ready:
                credit=writing.credits.assignment(meta.get('song_id'),meta.get('variant_id') or '1')
                if credit:track['credits']=credit
            name=self.studio.name(gid)
            track['group_title']=group_title
            if name['display_name']:track.update(displayTitle=name['display_name'],title=name['display_name'])
            if reuse:
                track.update(id=reuse['track']['id'],shareToken=reuse['track']['shareToken'])
                if reuse['track'].get('legacy_id'):track['legacy_id']=reuse['track']['legacy_id']
                if reuse['track'].get('release_date'):track['release_date']=reuse['track']['release_date']
                if not patch.get('cluster') and reuse['track'].get('genre'):track['genre']={**reuse['track']['genre'],'child_genre':patch.get('style') or reuse['track']['genre'].get('child_genre','Unspecified')}
            if 'display_order' in patch:track['display_order']=patch['display_order']
            def checkpoint(value):return str(value or '').replace('\\','/').rsplit('/',1)[-1]
            track['model']={'name':checkpoint(meta.get('model')),'dit':checkpoint(meta.get('dit')),'textEncoder':checkpoint(meta.get('text_encoder'))}
            from _review.indexer import number
            track['generation']={name:number(meta.get(key)) for name,key in [('encoderCfg','encoder_cfg'),('topK','top_k'),('samplerCfg','sampler_cfg'),('steps','sampler_steps')]}
            for name,key in [('encoderSeed','encoder_seed'),('samplerSeed','sampler_seed'),('sampler','sampler'),('scheduler','scheduler')]:
                value=meta.get(key)
                track['generation'][name]=str(value) if value is not None and isinstance(value,(str,int)) else None
            if legacy and legacy.get('legacy_track'):
                old=legacy['legacy_track']
                track.update(id=old['id'],shareToken=old.get('shareToken') or share_token(old['id'],str(old.get('variant') or old.get('version') or '')))
                track['legacy_id']=old['id']
                if not (meta.get('style') or meta.get('style_primary')):
                    # Old public labels remain useful when a legacy YAML has
                    # not yet acquired the new cluster/style fields. Do not
                    # infer style from an unrelated YAML version field.
                    for key in ('genre','variant','version'):
                        if key in old:track[key]=old[key]
                for key in ('story','style','provenance','release_date'):
                    if key in old:track[key]=old[key]
                if track.get('lyrics_url') and old.get('lyrics',{}).get('wordTiming') and not options.get('timed_lyrics'):
                    track['lyrics']['wordTiming']={**old['lyrics']['wordTiming'],'src':track['lyrics_url']}
            history=rank_history(self.db.all(LEDGER_ROWS),scope='studio',through=now()[:10])
            if lineage:=history.get(row['audio_id']):
                track['generation_lineage']=lineage
            recipe={'options':options,'track':track,'files':files,'source_sha256':task['input_sha256'],
                    'yaml_sha256':row['yaml_sha256'],'editorial':{k:editorial[k] for k in ('lyric_task_id','lighting_task_id','feature_artifact_id')},
                    'destination':{k:settings[k] for k in ('endpoint','bucket','public_base','website_url')}}
            if reuse and reuse.get('showcase'):recipe['showcase']=reuse['showcase']
            self.eligible(gid)
            with self.db.transaction() as c:
                c.execute("UPDATE processing_tasks SET status='done',recipe_json=?,telemetry_json=?,completed_at=?,error=NULL WHERE id=?",(canonical(recipe),canonical({'phase':'prepared','message':'Preview ready; nothing uploaded'}),now(),identifier))
                for index,item in enumerate(files):
                    c.execute('INSERT INTO generation_artifacts VALUES(?,NULL,?,?,?,?,NULL,?)',(identifier+'-'+str(index),'release_asset',item['sha256'],item['path'],item['size'],canonical({'processing_task_id':identifier,'public_key':item['key']})))
            # A metadata-only revision can reuse every asset from the previous
            # release; keep no empty revision directory in that case.
            try:directory.rmdir()
            except OSError:pass
            if options.get('complete_publish'):self.start_publish(identifier)
        except Exception as exc:
            self.db.execute("UPDATE processing_tasks SET status='failed',error=?,completed_at=? WHERE id=?",(error_text(exc),now(),identifier))
            if directory:shutil.rmtree(directory,ignore_errors=True)

    def start_publish(self,identifier,visibility=None):
        self.prep.require()
        task=self.db.one("SELECT * FROM processing_tasks WHERE id=? AND kind='release_prepare' AND status='done'",(identifier,))
        if not task:raise ValueError('Prepare and review a release first')
        gid = task['generation_id']
        selection = self.eligible(gid)
        recipe=json.loads(task['recipe_json'])
        visibility=visibility or recipe.get('options',{}).get('visibility','public')
        destination(visibility)
        self.library.room(visibility)
        if not recipe.get('track'):raise ValueError('Release preview is incomplete')
        if not recipe.get('showcase') and not all(Path(f['path']).is_file() for f in recipe.get('files',[])):
            # A move may have committed before its receipt was saved. Its own
            # journal recovers those paths; pre-upgrade disposable previews do not.
            if not self.db.one("SELECT 1 FROM processing_tasks WHERE kind='showcase_move' AND input_sha256=(SELECT audio_id FROM generations WHERE id=?) AND status<>'cancelled'",(task['generation_id'],)):
                raise ValueError('Historical preview files are unavailable; prepare a fresh release to create its local MP3')
        publish_id=uuid.uuid4().hex
        with self.db.transaction() as c:
            status = c.execute('SELECT status FROM publishing_selection WHERE generation_id=?', (gid,)).fetchone()
            if not status or status[0] not in {'selected', 'published'}:
                raise ValueError('Distribution selection changed')
            if status[0] != 'published' and self.published_alias(c, gid):
                raise ValueError(DUPLICATE_RELEASE)
            active = c.execute("""SELECT t.id,t.generation_id FROM processing_tasks t
                JOIN generations g ON g.id=t.generation_id WHERE g.audio_id=?
                AND t.kind='release_publish' AND t.status IN ('queued','running') LIMIT 1""", (selection['audio_id'],)).fetchone()
            if active:
                if active['generation_id'] != gid:
                    raise ValueError('Another preparation of this recording is publishing')
                return {'id': active['id']}
            c.execute("INSERT INTO processing_tasks(id,generation_id,kind,status,fingerprint,recipe_json,input_sha256,created_at,telemetry_json) VALUES(?,?,'release_publish','queued',?,?,?,?,?)",
                      (publish_id,gid,'publish:'+identifier,canonical({'prepared_id':identifier,'title':recipe['track']['displayTitle'],'visibility':visibility}),task['input_sha256'],now(),canonical({'phase':'queued','message':'Queued for publication'})))
        self.pool.submit(self._publish,publish_id);return {'id':publish_id}

    def validate_preview(self,gid,recipe):
        row=self.eligible(gid)
        _,source=self.prep.source(gid,artifact_id=recipe['options'].get('master_id'))
        current=self.prep.editorial(gid,recipe['options'].get('master_id'))
        included=[]
        if recipe['options'].get('timed_lyrics'):
            from .track_censorship import get_rules
            included.append('lyric_task_id')
            if get_rules(self.db,gid)!=recipe['options'].get('track_censor_phrases',[]):
                raise ValueError('Track censorship changed. Prepare a fresh preview.')
        if recipe['track'].get('playback_url'):included.extend(('lighting_task_id','feature_artifact_id'))
        if digest(source)!=recipe['source_sha256'] or row['yaml_sha256']!=recipe['yaml_sha256'] or not recipe.get('imported') and any(current[key]!=recipe['editorial'].get(key) for key in included):
            raise ValueError('Audio, YAML or editorial approval changed; prepare a fresh preview')

    def _publish(self,identifier):
        try:
            task=self.db.one('SELECT * FROM processing_tasks WHERE id=?',(identifier,));request=json.loads(task['recipe_json']);pid=request['prepared_id']
            prepared=self.db.one('SELECT * FROM processing_tasks WHERE id=?',(pid,));recipe=json.loads(prepared['recipe_json']);gid=task['generation_id']
            selection = self.eligible(gid)
            settings=self.settings()
            if recipe['destination']!={k:settings[k] for k in recipe['destination']}:raise ValueError('Publishing destination changed; prepare a new preview')
            # Processing uses temporary paths inside this bundle. Let active
            # alignment/renders finish before its verified move, then use the
            # already-prepared public assets rather than race the worker.
            blockers=self.processing_blockers(gid)
            if blockers:
                self.defer_publication(identifier,blockers);return
            self.db.execute("UPDATE processing_tasks SET status='running',started_at=COALESCE(started_at,?),error=NULL WHERE id=?",(now(),identifier))
            if 'showcase' not in recipe:
                self.validate_preview(gid,recipe)
                self.progress(identifier,phase='showcase',message='Verifying and moving completed recording')
                # Clear only disposable, unreferenced mix auditions. Masters,
                # YAML, corrected timing, light cues and artwork move together.
                if not self.db.one("SELECT 1 FROM processing_tasks t JOIN generations g ON g.id=t.generation_id WHERE g.audio_id=(SELECT audio_id FROM generations WHERE id=?) AND t.kind='showcase_move'",(gid,)):
                    self.prep.clean_previews(gid)
                moved=self.showcase.move(gid,pid)
                prepared=self.db.one('SELECT * FROM processing_tasks WHERE id=?',(pid,))
                recipe=json.loads(prepared['recipe_json']);recipe['showcase']=moved
                self.db.execute('UPDATE processing_tasks SET recipe_json=? WHERE id=?',(canonical(recipe),pid))
            elif self.db.one("SELECT 1 FROM processing_tasks WHERE generation_id=? AND kind='showcase_move' AND (status NOT IN ('cancelled','done') OR (status='done' AND json_array_length(json_extract(telemetry_json,'$.cleanup_pending'))>0))",(gid,)):
                moved=self.showcase.move(gid,pid)
                recipe['showcase']=moved
                self.db.execute('UPDATE processing_tasks SET recipe_json=? WHERE id=?',(canonical(recipe),pid))
            else:
                folder=Path(recipe['showcase']['folder'])
                if not folder.resolve().is_relative_to(self.prep.showcase.resolve()) or not folder.is_dir():raise ValueError('Managed Library bundle is unavailable')
            visibility=request.get('visibility') or recipe['options'].get('visibility','public')
            pointer,_=destination(visibility)
            recipe['options']['visibility']=visibility;recipe['track']['visibility']=visibility
            self.db.execute('UPDATE processing_tasks SET recipe_json=? WHERE id=?',(canonical(recipe),pid))
            self.progress(identifier, phase='reading_catalogue', message=f'Reading the {visibility} release catalogue')
            store=self.store();catalogue,etag=read_catalogue(store,visibility)
            # A pointer write can succeed before its local receipt is saved.
            # Recognize that release across rooms before uploading an alias.
            alias_previews = set()
            if selection['status'] != 'published':
                alias_previews = {row['id'] for row in self.db.all("""SELECT t.id FROM processing_tasks t
                    JOIN generations g ON g.id=t.generation_id
                    WHERE g.audio_id=? AND g.id<>? AND t.kind='release_prepare'""", (selection['audio_id'], gid))}
            if any(t.get('release_id') in alias_previews for t in catalogue['tracks']):
                raise ValueError(DUPLICATE_RELEASE)
            present=next((t for t in catalogue['tracks'] if t.get('id')==recipe['track']['id']),None)
            # A new preview can replace its predecessor; an older receipt cannot
            # resurrect itself over a newer preview on either destination.
            other_tracks=[]
            for room in self.library.room_ids():
                if room==visibility:continue
                other,_=read_catalogue(store,room)
                if any(t.get('release_id') in alias_previews for t in other['tracks']):
                    raise ValueError(DUPLICATE_RELEASE)
                other_tracks.extend(t for t in other['tracks'] if t.get('id')==recipe['track']['id'])
            other_track=other_tracks[0] if other_tracks else None
            for current in (present,*other_tracks):
                if current and current.get('release_id') not in {None,pid}:
                    newer=self.db.one('SELECT rowid FROM processing_tasks WHERE id=?',(current['release_id'],))
                    mine=self.db.one('SELECT rowid FROM processing_tasks WHERE id=?',(pid,))
                    if not newer or newer['rowid']>=mine['rowid']:raise ValueError('A newer release replaced this preview; use that release instead')
            history=self.db.one(FIRST_PUBLICATION_SQL,(gid,))
            recorded_at=(history['first_at'],)
            first_release=not present and not other_tracks and not recipe['track'].get('legacy_id') and (selection['status']!='published' or recipe.get('imported'))
            publish_pointer=None
            if not present or present.get('release_id')!=pid or recipe['track']['id'] in catalogue.get('withdrawn',[]):
                self.validate_preview(gid,recipe)
                origin=urlparse(settings['website_url']);origin=origin.scheme+'://'+origin.netloc
                for index,item in enumerate(recipe['files']):
                    self.progress(identifier,phase='uploading',completed=index,total=len(recipe['files']),message=Path(item['path']).name)
                    store.upload(item);store.public_check(settings['public_base']+'/'+item['key'],origin)
                self.eligible(gid)
                stamp=now()
                retain_release_date(recipe['track'],present,*other_tracks,recorded_at=recorded_at,first_publish_at=stamp if first_release else None)
                if recipe['track'].get('poi') is None:
                    for previous in (present,*other_tracks):
                        if previous and previous.get('poi') is not None:
                            recipe['track']['poi']=previous['poi'];break
                catalogue['tracks']=[t for t in catalogue['tracks'] if t.get('id')!=recipe['track']['id']]+[recipe['track']]
                catalogue['withdrawn']=[t for t in catalogue.get('withdrawn',[]) if t!=recipe['track']['id']]
                catalogue['generated_at']=stamp;raw=encoded(catalogue)
                snapshot=pointer.rsplit('/',1)[0]+'/catalogues/'+hashlib.sha256(raw).hexdigest()+'.json'
                try:store.compare_put(snapshot,raw,immutable=True)
                except Exception:
                    saved,_=store.read(snapshot)
                    if saved!=raw:raise
                # One compare-and-swap prevents concurrent publishers losing tracks.
                # An unknown response is reconciled by the next explicit retry.
                publish_pointer=lambda:store.compare_put(pointer,raw,etag=etag)
            else:
                retain_release_date(recipe['track'],present,*other_tracks,recorded_at=recorded_at)
            remove_other(store,recipe['track'],visibility,other_track.get('release_id') if other_track else None,placements=self.library.room_ids())
            self._record_published(identifier,pid,gid,recipe,settings,publish_pointer)
        except Exception as exc:
            self.db.execute("UPDATE processing_tasks SET status='failed',error=?,completed_at=? WHERE id=?",(error_text(exc),now(),identifier))

    def _record_published(self,identifier,pid,gid,recipe,settings,publish_pointer=None):
        visibility=recipe.get('options',{}).get('visibility','public')
        progress={'phase':'published','url':release_url(settings,recipe['track'],visibility),'visibility':visibility,
                  'catalogue_url':settings['public_base']+'/'+destination(visibility)[0]}
        if recipe.get('showcase'):
            progress.update(showcase=recipe['showcase']['folder'],cleanup_pending=recipe['showcase']['cleanup_pending'])
        with self.db.transaction() as c:
            old=c.execute('SELECT status FROM publishing_selection WHERE generation_id=?',(gid,)).fetchone()
            if not old or old[0] not in {'selected','published'}:raise ValueError('Distribution selection changed; publication was not approved')
            if old[0] != 'published' and self.published_alias(c, gid):
                raise ValueError(DUPLICATE_RELEASE)
            if publish_pointer:publish_pointer()
            if recipe['track'].get('release_date'):
                c.execute("UPDATE processing_tasks SET recipe_json=json_set(recipe_json,'$.track.release_date',?) WHERE id=?",(recipe['track']['release_date'],pid))
            from .release_catalogue import share_token
            url=progress['url']
            c.execute("UPDATE publishing_selection SET status='published',published_at=?,external_reference=?,updated_at=? WHERE generation_id=?",(now(),url,now(),gid))
            c.execute("INSERT INTO publishing_history(generation_id,old_status,new_status,external_reference,created_at) VALUES(?,?,'published',?,?)",(gid,old[0] if old else None,url,now()))
            for item in recipe['files']:
                # Keep the one local showcase file as its canonical artifact URI;
                # the already-recorded public key is its verified R2 location.
                if not recipe.get('showcase'):
                    c.execute("UPDATE generation_artifacts SET uri=? WHERE kind='release_asset' AND json_extract(metadata_json,'$.processing_task_id')=? AND sha256=?",('r2://'+settings['bucket']+'/'+item['key'],pid,item['sha256']))
            c.execute("UPDATE processing_tasks SET status='done',completed_at=?,telemetry_json=? WHERE id=?",(now(),canonical(progress),identifier))
        if recipe.get('showcase'):
            # Local Showcase is the completed bundle, not a disposable cache.
            # R2 contains only approved public assets, never its private YAML,
            # stems, reports, review reasons or intermediate working files.
            return
        # Compatibility for historical publication receipts.
        cleanup_pending=[]
        for item in recipe['files']:
            path=Path(item['path'])
            try:
                if path.is_file() and digest(path)==item['sha256']:path.unlink()
            except OSError:cleanup_pending.append(path.name)
        directory=Path(recipe['files'][0]['path']).parent
        try:directory.rmdir()
        except OSError:pass
        if cleanup_pending:self.progress(identifier,phase='published',url=url,cleanup_pending=cleanup_pending)

    def discard(self,pid):
        self.prep.require()
        task=self.db.one("SELECT * FROM processing_tasks WHERE id=? AND kind='release_prepare' AND status IN ('done','failed')",(pid,))
        if not task:raise ValueError('Choose a finished preview')
        if self.db.one("SELECT 1 FROM processing_tasks WHERE kind='release_publish' AND status IN ('queued','running') AND json_extract(recipe_json,'$.prepared_id')=?",(pid,)):
            raise ValueError('Wait for active publication before discarding its preview')
        recipe=json.loads(task['recipe_json'])
        if self.retained_preview(pid,task['generation_id'],recipe):
            raise ValueError('Completed showcase assets are retained; withdraw the website release instead')
        for item in recipe.get('files',[]):
            path=Path(item['path'])
            if path.is_file():
                if digest(path)!=item['sha256']:raise ValueError('Preview file changed; retained it')
                path.unlink()
        if recipe.get('files'):
            try:Path(recipe['files'][0]['path']).parent.rmdir()
            except OSError:pass
        self.db.execute("UPDATE processing_tasks SET status='cancelled' WHERE id=?",(pid,))
        return {'discarded':True}

    def start_withdraw(self,pid):
        self.prep.require()
        prepared=self.db.one("SELECT * FROM processing_tasks WHERE id=? AND kind='release_prepare'",(pid,))
        if not prepared:raise ValueError('Release unavailable')
        recipe=json.loads(prepared['recipe_json']);settings=self.settings();store=self.store()
        if recipe.get('destination')!={k:settings[k] for k in recipe.get('destination',{})}:raise ValueError('Use the original publishing destination to withdraw this release')
        with self.lock:
            if self.db.one("SELECT 1 FROM processing_tasks WHERE generation_id=? AND kind='release_publish' AND status IN ('queued','running')",(prepared['generation_id'],)):
                raise ValueError('Wait for active publication before withdrawing')
            visibility=recipe.get('options',{}).get('visibility','public')
            catalogues=[(v,*read_catalogue(store,v)) for v in self.library.room_ids()]
            for _,catalogue,_ in catalogues:
                target=next((t for t in catalogue['tracks'] if t.get('id')==recipe['track']['id']),None)
                if target and target.get('release_id')!=pid:raise ValueError('A newer release replaced this preview; withdraw that release instead')
            for placement,catalogue,etag in catalogues:
                if placement!=visibility and not any(t.get('id')==recipe['track']['id'] for t in catalogue['tracks']):continue
                catalogue['tracks']=[t for t in catalogue['tracks'] if t.get('id')!=recipe['track']['id']]
                catalogue['withdrawn']=list(dict.fromkeys([*catalogue.get('withdrawn',[]),recipe['track']['id']]))
                # Fence an uncertain write as well as an already-visible entry.
                catalogue['generated_at']=now();catalogue['revision']=uuid.uuid4().hex
                store.compare_put(destination(placement)[0],encoded(catalogue),etag=etag)
            self.review.publishing(prepared['generation_id'],'withdrawn')
            return {'withdrawn':True,'media_retained':True}

    def asset(self,pid,index):
        self.prep.require()
        row=self.db.one("SELECT recipe_json FROM processing_tasks WHERE id=? AND kind='release_prepare' AND status='done'",(pid,))
        if not row:raise KeyError('Release unavailable')
        files=json.loads(row['recipe_json']).get('files',[])
        if not 0<=index<len(files):raise KeyError('Release asset unavailable')
        item=files[index];path=Path(item['path'])
        if not any(path.resolve().is_relative_to(p.resolve()) for p in (self.prep.tracks,self.prep.showcase)) or not path.is_file() or digest(path)!=item['sha256']:raise KeyError('Release asset unavailable')
        return path,item['content_type']
