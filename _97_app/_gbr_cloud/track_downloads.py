"""Authenticated recording files and streaming ZIP downloads."""
import json
import mimetypes
import re
from urllib.parse import quote
from zipfile import ZIP_STORED, ZipFile

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse


def attachment(name):
    fallback=re.sub(r'[^a-zA-Z0-9._-]','-',name)
    return f'attachment; filename="{fallback}"; filename*=UTF-8\'\''+quote(name,safe='')


def filename(title,role,mime,provided=None):
    from pathlib import PurePath

    base=re.sub(r'[^\w.-]+','-',title).strip('.-')[:75] or 'take'
    suffix=PurePath(provided or '').suffix
    if not re.fullmatch(r'\.[a-zA-Z0-9]{1,12}',suffix):
        suffix={'application/yaml':'.yaml','audio/flac':'.flac','audio/mpeg':'.mp3','image/jpeg':'.jpg'}.get(mime) or mimetypes.guess_extension(mime) or '.bin'
    return base+'-'+re.sub(r'[^a-zA-Z0-9_-]','-',role)[:80]+suffix


async def raw_blocks(raw):
    yield raw


class ZipBuffer:
    def __init__(self):
        self.parts=[]

    def write(self,data):
        self.parts.append(bytes(data))
        return len(data)

    def flush(self):
        pass

    def drain(self):
        parts,self.parts=self.parts,[]
        return parts


async def bundle(items):
    output=ZipBuffer()
    names=set()
    with ZipFile(output,'w',compression=ZIP_STORED) as archive:
        for asset in items:
            name=asset['name'];index=2
            while name.casefold() in names:
                base,ext=asset['name'].rsplit('.',1);name=f'{base}-{index}.{ext}';index+=1
            names.add(name.casefold())
            with archive.open(name,'w',force_zip64=True) as member:
                async for data in await asset['open']():
                    member.write(data)
                    for block in output.drain():yield block
            for block in output.drain():yield block
    for block in output.drain():yield block


def routes(inventory):
    router=APIRouter(prefix='/api/collaboration/takes/{gid}/downloads')

    @router.get('')
    async def listing(gid:str,request:Request):
        return {'assets':[{key:value for key,value in asset.items() if key!='open'} for asset in await inventory(gid,request)]}

    @router.get('/file/{identifier}')
    async def file(gid:str,identifier:str,request:Request):
        asset=next((asset for asset in await inventory(gid,request) if asset['id']==identifier),None)
        if not asset or not asset['available']:raise HTTPException(404,'This file is unavailable')
        headers={'Content-Disposition':attachment(asset['name'])}
        if asset['size'] is not None:headers['Content-Length']=str(asset['size'])
        return StreamingResponse(await asset['open'](),media_type=asset['mime'],headers=headers)

    @router.get('/zip')
    async def archive(gid:str,request:Request):
        ids=set(request.query_params.getlist('file'))
        if not 2<=len(ids)<=500:raise ValueError('Choose two or more files for a ZIP')
        items=[asset for asset in await inventory(gid,request) if asset['id'] in ids and asset['available']]
        if len(items)!=len(ids):raise HTTPException(409,'A selected file is unavailable. Reopen the download list.')
        name=filename(items[0]['title'],'assets','application/zip')
        return StreamingResponse(bundle(items),media_type='application/zip',headers={'Content-Disposition':attachment(name)})

    return router


def asset(identifier,title,role,mime,size,opener,name=None):
    return {'id':identifier,'title':title,'kind':role,'mime':mime,'size':size,'available':opener is not None,
            'name':filename(title,role,mime,name),'open':opener}


def desktop_routes(prep,authorise,publisher):
    import asyncio
    from pathlib import Path

    async def file_blocks(path):
        with path.open('rb') as stream:
            while block:=await asyncio.to_thread(stream.read,1024*256):
                yield block

    async def inventory(gid,request):
        if not authorise(request):raise HTTPException(403,'Sign in to Studio to download files')
        row=prep.db.one("""SELECT g.audio_id,g.original_filename,s.title,m.raw_yaml,m.raw_yaml_bytes,m.yaml_archive_path
           FROM generations g JOIN songs s ON g.song_id=s.id
           LEFT JOIN generation_metadata m ON m.generation_id=g.id WHERE g.id=?""",(gid,))
        if not row:raise KeyError('Take is unavailable')
        title=row['title'];items=[]
        def add_path(identifier,kind,path,name,size=None):
            async def open_file():return file_blocks(path)
            mime=mimetypes.guess_type(name)[0] or 'application/octet-stream'
            items.append(asset(identifier,title,kind,mime,path.stat().st_size if path else size,open_file if path else None,name))
        add_path('original','original',prep.review.archiver.available(row['audio_id']),row['original_filename'])
        raw=row.get('raw_yaml_bytes')
        if raw is None and row['raw_yaml'] is not None:raw=row['raw_yaml'].encode()
        if raw is not None:
            async def open_yaml():return raw_blocks(raw)
            items.append(asset('yaml',title,'generation-config','application/yaml',len(raw),open_yaml))
        if not prep.enabled:return items
        for linked in prep.db.all("""SELECT a.id,a.kind,a.uri,a.size_bytes FROM generation_artifacts a
              LEFT JOIN processing_tasks t ON t.id=json_extract(a.metadata_json,'$.processing_task_id')
              WHERE t.generation_id=? OR json_extract(a.metadata_json,'$.source_generation_id')=?
                 OR EXISTS(SELECT 1 FROM generation_output_links l
                     WHERE l.review_generation_id=? AND l.run_id=a.run_id)
              ORDER BY a.kind,a.id LIMIT 498""",(gid,gid,gid)):
            try:path=prep.artifact(linked['id'])
            except FileNotFoundError:path=None
            uri=linked['uri']
            if not path and uri.startswith('r2://'):
                bucket,_,key=uri[5:].partition('/')
                settings=publisher.settings()
                if bucket==settings.get('bucket') and key.startswith('gbr/v2/objects/'):
                    async def remote_blocks(bucket_name=bucket,object_key=key):
                        store=publisher.store()
                        result=await asyncio.to_thread(store.client.get_object,Bucket=bucket_name,Key=object_key)
                        with result['Body'] as stream:
                            while block:=await asyncio.to_thread(stream.read,1024*256):yield block
                    async def open_r2(read=remote_blocks):return read()
                    name=Path(key).name
                    mime=mimetypes.guess_type(name)[0] or 'application/octet-stream'
                    items.append(asset(linked['id'],title,linked['kind'],mime,linked['size_bytes'],open_r2,name))
                    continue
            add_path(linked['id'],linked['kind'],path,Path(uri).name,linked['size_bytes'])
        return items

    return routes(inventory)


def cloud_routes(studio):
    from .access import may_listen,may_prepare,allowed,shared_take
    from .codec import canonical
    from .recording_archive import archived_audio
    from .recording_sources import local_audio,SOURCE_ONLINE
    from .controller_api import SOURCE_KIND,stream_recording
    import time

    async def inventory(gid,request):
        s=studio(request);profile=request.state.profile
        if not profile or not may_listen(profile):raise HTTPException(403,'This account cannot listen to takes')
        full=profile['role'] in ('owner','studio')
        if not full:
            take=await shared_take(s,profile,gid)
            full=may_prepare(profile,take) or allowed(profile,'publish')
        head=await s.one("""SELECT c.*,g.original_filename,s.title FROM gbr_cloud_projects c
            JOIN generations g ON g.id=c.generation_id JOIN songs s ON s.id=g.song_id WHERE c.generation_id=?""",(gid,))
        if not head:raise KeyError('Take is unavailable')
        original=json.loads(head['source_json'])
        title=original.get('recording',{}).get('title') or head['title']
        mime=mimetypes.guess_type(head['original_filename'])[0] or 'audio/flac'
        items=[]
        rows=await s.db.all("""SELECT a.id,a.kind,o.key,o.mime,o.size_bytes FROM gbr_cloud_assets a
            JOIN gbr_cloud_objects o ON o.sha256=a.sha256
            WHERE a.generation_id=? AND (? OR a.id=?) ORDER BY a.kind,a.id LIMIT 495""",(gid,full,head['source_asset']))
        for row in rows:
            async def open_r2(item=row):return s.bucket.chunks(item['key'],0,item['size_bytes'])
            is_original=row['id']==head['source_asset']
            items.append(asset(row['id'],title,'original' if is_original else row['kind'],row['mime'],row['size_bytes'],open_r2))
        if not any(item['kind']=='original' for item in items):
            from .archive_optimization import opus_entry
            compressed=await opus_entry(s,gid)
            if compressed:
                async def open_opus():return s.bucket.chunks(compressed['key'],0,compressed['size_bytes'])
                items.append(asset('original',title,'original','audio/ogg',compressed['size_bytes'],open_opus,'reference.opus'))
        if not any(item['kind']=='original' for item in items):
            # The review player may be using an identical R2 source linked to
            # another take. Downloads must resolve the same verified bytes.
            from .collaboration import review_source_copies
            copies=await review_source_copies(s,gid,1)
            copy=await s.one('SELECT o.key,o.mime,o.size_bytes FROM gbr_cloud_assets a JOIN gbr_cloud_objects o ON o.sha256=a.sha256 WHERE a.id=?',(copies[0]['source_asset'],)) if copies else None
            if copy:
                async def open_copy():return s.bucket.chunks(copy['key'],0,copy['size_bytes'])
                items.append(asset('original',title,'original',copy['mime'],copy['size_bytes'],open_copy))
        if not any(item['kind']=='original' for item in items):
            archived=await s.one('SELECT 1 FROM gbr_recording_archives WHERE generation_id=?',(gid,))
            available=archived or await s.one("""SELECT 1 FROM gbr_recording_sources r JOIN gbr_source_workers w USING(device_id)
                 JOIN gbr_cloud_devices d ON d.id=r.device_id WHERE r.generation_id=? AND w.last_seen>? AND d.revoked=0""",
                 (gid,time.time()-SOURCE_ONLINE))
            async def open_original():
                scope={**request.scope,'headers':[(key,value) for key,value in request.scope['headers'] if key!=b'range']}
                full_request=Request(scope)
                response=await (archived_audio(s,gid,full_request) if archived else local_audio(s,gid,full_request))
                return response.body_iterator
            items.append(asset('original',title,'original',mime,(original.get('source') or {}).get('size') or original.get('size'),open_original if available else None,head['original_filename']))
        if full:
            files=await s.db.all("""SELECT f.device_id, f.files_json, w.last_seen>? AND d.revoked=0 AS online
                FROM gbr_recording_files f JOIN gbr_cloud_devices d ON d.id=f.device_id
                JOIN gbr_recording_sources r ON r.device_id=f.device_id AND r.generation_id=f.generation_id
                LEFT JOIN gbr_source_workers w ON w.device_id=f.device_id
                WHERE f.generation_id=? ORDER BY online DESC""",(time.time()-SOURCE_ONLINE,gid))
            seen={item['id'] for item in items}
            for replica in files:
                for item in json.loads(replica['files_json']):
                    if item['id'] in seen:continue
                    seen.add(item['id'])
                    async def open_link(link=item,host=replica['device_id']):
                        scope={**request.scope,'headers':[(k,v) for k,v in request.scope['headers'] if k!=b'range']}
                        response=await stream_recording(s,host,{'kind':SOURCE_KIND,'generation_id':gid,'asset_id':link['id'],
                            **{key:link[key] for key in ('size','mime','mtime_ns')}},Request(scope))
                        return response.body_iterator
                    items.append(asset(item['id'],title,item['kind'],item['mime'],item['size'],
                                       open_link if replica['online'] else None,item['name']))
        if full:
            receipt=await s.one("SELECT rowid __rid,* FROM processing_tasks WHERE generation_id=? AND kind='release_prepare' AND status='done' ORDER BY completed_at DESC,rowid DESC LIMIT 1",(gid,))
            if receipt:
                receipt=await s.hydrate('processing_tasks',receipt)
                track=json.loads(receipt['recipe_json']).get('track') or {}
                sources=(track.get('audio') or {}).get('sources') or {}
                for ext,kind in [('mp3','audio/mpeg'),('flac','audio/flac')]:
                    # Only serve verified content-addressed release objects, never arbitrary URLs.
                    url=sources.get(ext) or ''
                    match=re.search(r'/gbr/v2/objects/[0-9a-f]{2}/([0-9a-f]{64})\.'+ext+r'$',url)
                    if not match:continue
                    obj=await s.one('SELECT key,size_bytes,mime FROM gbr_cloud_objects WHERE sha256=?',(match.group(1),))
                    if obj:
                        async def open_release(item=obj):return s.bucket.chunks(item['key'],0,item['size_bytes'])
                        items.append(asset('release-'+ext,title,'published-'+ext,kind,obj['size_bytes'],open_release))
        if full and head['manifest_key']:
            _,manifest=await s.manifest(gid)
            if yaml:=manifest.get('yaml',{}).get('original_yaml') or manifest.get('yaml',{}).get('yaml'):
                async def open_yaml():return raw_blocks(yaml.encode())
                items.append(asset('yaml',title,'generation-config','application/yaml',len(yaml.encode()),open_yaml))
            if project:=manifest.get('song',{}).get('project'):
                raw=(canonical(project)+'\n').encode()
                async def open_project():return raw_blocks(raw)
                items.append(asset('project',title,'song-project','application/json',len(raw),open_project))
        return items

    return routes(inventory)
