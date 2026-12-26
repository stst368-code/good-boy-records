"""Lossless, independently addressable originals in private R2."""
import hashlib
import json
import zlib

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response, StreamingResponse

from .codec import canonical, get_json, put_json
from .controller_api import range_bounds
from .core import Conflict, now
from .recording_sources import HEX256, paired
from .source_manifest import MAX_GZIP_SOURCE, metadata_records

BLOCK = 1024 * 1024


async def entry(studio,gid):
    return await studio.one("""SELECT a.*,o.key,o.size_bytes FROM gbr_recording_archives a
        JOIN gbr_cloud_objects o ON o.sha256=a.object_sha256 WHERE a.generation_id=?""",(gid,))


async def archived_manifest(studio,gid):
    from .archive_optimization import opus_entry
    row=await opus_entry(studio,gid) or await entry(studio,gid)
    return await get_json(studio.bucket,json.loads(row['manifest_key'])) if row else None


async def original_chunks(bucket,row):
    """Decode bounded blocks while checking that exactly one gzip member was stored."""
    if row['encoding']=='original':
        async for block in bucket.chunks(row['key'],0,row['original_size']):
            yield block
        return
    decoder=zlib.decompressobj(31)
    received=0
    try:
        async for data in bucket.chunks(row['key'],0,row['size_bytes']):
            if decoder.eof:raise ValueError('Archive contains trailing bytes')
            while data:
                block=decoder.decompress(data,min(BLOCK,row['original_size']-received+1))
                received+=len(block)
                if received>row['original_size'] or decoder.unused_data:
                    raise ValueError('Archive exceeds the original recording length')
                if block:yield block
                data=decoder.unconsumed_tail
    except zlib.error as error:
        raise ValueError('Invalid lossless recording archive') from error
    if not decoder.eof or received!=row['original_size']:
        raise ValueError('Archive is missing original recording bytes')


async def archived_audio(studio,gid,request):
    from .archive_optimization import opus_entry
    compressed=await opus_entry(studio,gid)
    if compressed and await studio.bucket.object_size(compressed['key'])!=compressed['size_bytes']:compressed=None
    row=compressed or await entry(studio,gid)
    if not row or await studio.bucket.object_size(row['key'])!=row['size_bytes']:return None
    size=row['size_bytes'] if compressed else row['original_size'];header=request.headers.get('range')
    try:start,end=range_bounds(header,size)
    except ValueError:return Response(status_code=416,headers={'Content-Range':f'bytes */{size}'})
    length=end-start+1;status=206 if header else 200
    headers={'Accept-Ranges':'bytes','Content-Length':str(length),'ETag':'"'+(row['object_sha256'] if compressed else row['original_sha256'])+'"'}
    if header:headers['Content-Range']=f'bytes {start}-{end}/{size}'
    if request.method=='HEAD':return Response(status_code=status,media_type=row['mime'],headers=headers)

    async def expanded_range():
        offset=0
        async for block in original_chunks(studio.bucket,row):
            stop=offset+len(block)
            if stop>start:
                yield block[max(0,start-offset):min(len(block),end-offset+1)]
            if stop>end:break
            offset=stop

    chunks=studio.bucket.chunks(row['key'],start,length) if compressed or row['encoding']=='original' else expanded_range()
    return StreamingResponse(chunks,status_code=status,media_type=row['mime'],headers=headers)


async def restore_project(studio,gid):
    row=await entry(studio,gid)
    if not row:return False
    value=await get_json(studio.bucket,json.loads(row['manifest_key']))
    signature=row['original_sha256']
    if not await studio.one('SELECT 1 FROM gbr_cloud_objects WHERE sha256=?',(signature,)):
        key='gbr/studio/objects/'+signature[:2]+'/'+signature
        await studio.bucket.write_stream(key,original_chunks(studio.bucket,row),row['original_size'],signature,row['mime'])
        await studio.register_object(signature,key,row['original_size'],row['mime'])
    try:
        await studio.ingest(value,select=False)
    except Conflict:
        if not await studio.one("SELECT 1 FROM gbr_cloud_projects WHERE generation_id=? AND source_sha256=? AND manifest_key<>''",(gid,signature)):
            raise
    return True


async def protected(studio,gid):
    return await studio.one("""SELECT 1 FROM generations g LEFT JOIN publishing_selection p ON p.generation_id=g.id
        LEFT JOIN gbr_cloud_projects c ON c.generation_id=g.id WHERE g.id=? AND (
        p.status IN ('selected','published') OR json_extract(c.source_json,'$.recording.bookmarked')=1
        OR EXISTS(SELECT 1 FROM bookmarks b WHERE b.generation_id=g.id)
        OR EXISTS(SELECT 1 FROM gbr_cloud_review_queue q WHERE q.generation_id=g.id AND q.bookmarked=1)
        OR EXISTS(SELECT 1 FROM gbr_cloud_label_flags f WHERE f.generation_id=g.id AND f.resolved_at IS NULL))""",(gid,))


def router(studio,body):
    routes=APIRouter(prefix='/api/local-media/archive')

    @routes.get('/audit/cloud')
    async def cloud_audit(request:Request,after:str='',limit:int=20):
        paired(request);s=studio(request)
        if not 1<=limit<=20:raise ValueError('Audit page size must be 1–20')
        rows=await s.db.all('''SELECT g.id generation_id,g.audio_id,c.source_sha256,
            EXISTS(SELECT 1 FROM gbr_recording_sources r WHERE r.generation_id=g.id) local_registered
            FROM generations g LEFT JOIN gbr_cloud_projects c ON c.generation_id=g.id
            WHERE g.id>? ORDER BY g.id LIMIT ?''',(after,limit))
        checked={}
        for row in rows:
            gid=row['generation_id'];digest=row['source_sha256']
            candidates=await s.db.all('''SELECT 'original' kind,o.key,o.size_bytes FROM gbr_cloud_projects c
                JOIN gbr_cloud_assets a ON a.id=c.source_asset JOIN gbr_cloud_objects o ON o.sha256=a.sha256
                WHERE c.generation_id=? AND a.sha256=c.source_sha256
                UNION ALL SELECT 'opus',o.key,o.size_bytes FROM gbr_recording_opus x
                JOIN gbr_cloud_objects o ON o.sha256=x.object_sha256 WHERE x.generation_id=?
                UNION ALL SELECT 'archive',o.key,o.size_bytes FROM gbr_recording_archives x
                JOIN gbr_cloud_objects o ON o.sha256=x.object_sha256 WHERE x.generation_id=?
                UNION ALL SELECT 'exact_copy',o.key,o.size_bytes FROM gbr_cloud_projects c
                JOIN gbr_cloud_assets a ON a.id=c.source_asset JOIN gbr_cloud_objects o ON o.sha256=a.sha256
                WHERE c.source_sha256=? AND a.sha256=c.source_sha256 AND c.manifest_key<>'' AND c.generation_id<>?
                ''',(gid,gid,gid,digest,gid))
            valid=[];stale=[]
            for candidate in candidates:
                key=candidate['key']
                if key not in checked:checked[key]=await s.bucket.object_size(key)
                (valid if checked[key]==candidate['size_bytes'] else stale).append(candidate['kind'])
            row.update(cloud_available=bool(valid),verified_sources=sorted(set(valid)),stale_sources=sorted(set(stale)))
        return {'rows':rows,'next_after':rows[-1]['generation_id'] if len(rows)==limit else None}

    @routes.get('/{gid}')
    async def status(gid:str,request:Request):
        host=paired(request);s=studio(request)
        source=await s.one('SELECT sha256 FROM gbr_recording_sources WHERE generation_id=? AND device_id=?',(gid,host))
        if not source:raise HTTPException(404,'Register the original recording first')
        from .archive_optimization import opus_entry
        row=await opus_entry(s,gid) or await entry(s,gid)
        ready=await s.one("""SELECT o.key,o.size_bytes FROM gbr_cloud_projects c JOIN gbr_cloud_assets a ON a.id=c.source_asset
            JOIN gbr_cloud_objects o ON o.sha256=a.sha256 WHERE c.generation_id=? AND c.manifest_key<>'' AND a.sha256=c.source_sha256""",(gid,))
        valid=bool(row and await s.bucket.object_size(row['key'])==row['size_bytes'])
        return {'cloud_ready':bool(ready and await s.bucket.object_size(ready['key'])==ready['size_bytes']),'archived':valid,'stale_archive':bool(row and not valid),'protected':bool(await protected(s,gid)),
                'original_sha256':row['original_sha256'] if row else source['sha256'],
                'stored_bytes':row['size_bytes'] if row else None}

    @routes.post('/{gid}')
    async def archive(gid:str,request:Request):
        s=studio(request);host=paired(request);value=await body(request)
        source=await s.one("""SELECT r.*,c.source_json,c.source_sha256 FROM gbr_recording_sources r
            JOIN gbr_cloud_projects c USING(generation_id) WHERE r.generation_id=? AND r.device_id=?""",(gid,host))
        if not source:raise HTTPException(404,'Register the original recording first')
        raw_digest=source['sha256'];raw_size=source['size_bytes']
        object_digest=value.get('object_sha256')
        encoding=value.get('encoding')
        if not isinstance(object_digest,str) or not HEX256.fullmatch(object_digest) or encoding not in ('original','gzip'):
            raise ValueError('Invalid archive object')
        from .archive_optimization import opus_entry
        if existing:=await opus_entry(s,gid) or await entry(s,gid):
            if existing['original_sha256']!=raw_digest:raise Conflict('The archived original has a different checksum')
            return {'archived':True,'original_sha256':raw_digest,'stored_bytes':existing['size_bytes']}
        if await protected(s,gid):raise Conflict('This take is bookmarked or flagged for the label or publication')
        obj=await s.one('SELECT key,size_bytes FROM gbr_cloud_objects WHERE sha256=?',(object_digest,))
        if not obj:raise ValueError('Archive upload has not verified')
        if encoding=='original' and (object_digest!=raw_digest or obj['size_bytes']!=raw_size):
            raise ValueError('Archive object differs from the original audio')
        if encoding=='gzip':
            if not obj['size_bytes']<raw_size<=MAX_GZIP_SOURCE:
                raise ValueError('Use the original object when lossless encoding does not reduce its size')
            verifier=hashlib.sha256()
            async for block in original_chunks(s.bucket,{**obj,'encoding':encoding,'original_size':raw_size}):
                verifier.update(block)
            if verifier.hexdigest()!=raw_digest:raise ValueError('Lossless archive failed original checksum verification')
        head=json.loads(source['source_json']);source_info={k:v for k,v in head.items() if k!='recording'}
        project=value.get('manifest')
        if not isinstance(project,dict) or project.get('source')!=source_info or source['source_sha256']!=raw_digest:
            raise Conflict('Archive metadata does not match the registered original')
        ref=await put_json(s.bucket,{**project,'recording':head['recording'],'assets':[],
                                   'records':metadata_records(gid,project.get('yaml'))})
        await s.db.batch([('INSERT OR IGNORE INTO gbr_recording_archives VALUES(?,?,?,?,?,?,?,?)',
                           (gid,raw_digest,raw_size,source['mime'],object_digest,encoding,canonical(ref),now()))])
        saved=await entry(s,gid)
        return {'archived':True,'original_sha256':saved['original_sha256'],'stored_bytes':saved['size_bytes']}

    return routes
