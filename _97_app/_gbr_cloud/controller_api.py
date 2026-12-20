"""Durable D1 requests and disposable private R2 buffers for the desktop controller."""
import asyncio
import json
import re
import time
import uuid

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response, StreamingResponse

from .codec import canonical
from .core import Conflict, now


COMMANDS = frozenset({'generate', 'review_next', 'review_open', 'review_save', 'review_skip', 'review_heartbeat',
                      'start_comfy', 'restart_comfy', 'configure_comfy', 'capture_list', 'capture_details', 'capture_import', 'capture_mark',
                      'capture_process', 'capture_review', 'capture_upload', 'capture_audio',
                      'worker_queue', 'generation_schedule', 'local_processing_schedule', 'generation_cancel'})
CHUNK_SIZE = 1024 * 1024
ONLINE_WINDOW = 20
SOURCE_KIND = 'recording_source'
SOURCE_RANGE = "json_extract(media_json,'$.kind') = 'recording_source'"
DESKTOP_RANGE = "json_extract(media_json,'$.kind') <> 'recording_source'"


def command_response(row, *, include_result=True):
    return {'id': row['id'], 'action': row['action'], 'state': row['state'], 'error': row['error'],
            'result': json.loads(row['result_json']) if include_result and row['result_json'] else None}


async def queue_command(studio,user,identifier,action,payload):
    if not isinstance(identifier,str) or not re.fullmatch(r'[0-9a-f]{32}',identifier) or not isinstance(payload,dict):
        raise ValueError('Invalid desktop command')
    raw=canonical(payload);stamp=time.time()
    await studio.db.batch([('''INSERT OR IGNORE INTO gbr_desktop_commands(id,username,action,payload_json,created,updated)
        SELECT ?,?,?,?,?,? WHERE (SELECT count(*) FROM gbr_desktop_commands WHERE username=? AND state IN ('waiting','running'))<30''',
        (identifier,user,action,raw,stamp,stamp,user))])
    row=await studio.one('SELECT * FROM gbr_desktop_commands WHERE id=?',(identifier,))
    if not row:raise HTTPException(429,'Your desktop queue already has 30 pending requests')
    if (row['username'],row['action'],row['payload_json'])!=(user,action,raw):raise Conflict('Desktop command identifier is already in use')
    return command_response(row)


def range_bounds(header, size):
    if not header:
        return 0, size - 1
    match = re.fullmatch(r'bytes=(\d{0,16})-(\d{0,16})', header)
    if not match or not any(match.groups()):
        raise ValueError('Unsupported byte range')
    first, last = match.groups()
    start = int(first) if first else max(0, size - int(last))
    end = min(size - 1, int(last)) if first and last else size - 1
    if start > end or start >= size:
        raise ValueError('Byte range outside recording')
    return start, end


def claim_range(device, lease, stamp, *, source=False):
    condition=SOURCE_RANGE if source else DESKTOP_RANGE
    return (f"""UPDATE gbr_desktop_ranges SET state='running',lease=? WHERE id=(
        SELECT id FROM gbr_desktop_ranges WHERE device_id=? AND state='waiting' AND expires>?
        AND {condition} ORDER BY expires LIMIT 1)""",(lease,device,stamp))


async def cleanup_ranges(studio, stamp):
    stale=await studio.db.all('SELECT id FROM gbr_desktop_ranges WHERE expires<? LIMIT 20',(stamp-30,))
    for row in stale:
        await studio.bucket.delete('desktop-stream/'+row['id'])
    if stale:
        await studio.db.batch([('DELETE FROM gbr_desktop_ranges WHERE id=?',(row['id'],)) for row in stale])


async def complete_range(studio, device, identifier, request, *, source=False):
    kind=SOURCE_RANGE if source else DESKTOP_RANGE
    condition=f"id=? AND device_id=? AND lease=? AND state='running' AND expires>? AND {kind}"
    identity=(identifier,device,request.headers.get('x-gbr-lease',''))
    row=await studio.one('SELECT byte_count FROM gbr_desktop_ranges WHERE '+condition,(*identity,time.time()))
    if not row:raise HTTPException(410,'Playback request ended')
    raw=bytearray()
    async for block in request.stream():
        if len(raw)+len(block)>row['byte_count']:raise HTTPException(413,'Playback buffer is too large')
        raw.extend(block)
    if len(raw)!=row['byte_count']:raise ValueError('Playback buffer length changed')
    key='desktop-stream/'+identifier
    await studio.bucket.put(key,raw,'application/octet-stream')
    result=await studio.one("UPDATE gbr_desktop_ranges SET state='ready' WHERE "+condition+" RETURNING id",(*identity,time.time()))
    if not result:
        await studio.bucket.delete(key)
        raise HTTPException(410,'Playback request ended')
    return {'accepted':True}


async def fail_range(studio, device, identifier, request, *, source=False):
    kind=SOURCE_RANGE if source else DESKTOP_RANGE
    await studio.db.batch([(f"UPDATE gbr_desktop_ranges SET state='failed' WHERE id=? AND device_id=? AND lease=? AND state='running' AND {kind}",
                           (identifier,device,request.headers.get('x-gbr-lease','')))])
    return {'accepted':True}


async def stream_recording(studio, device, media, request):
    size=media['size'];header=request.headers.get('range')
    try:start,end=range_bounds(header,size)
    except ValueError:return Response(status_code=416,headers={'Content-Range':f'bytes */{size}'})
    if header:end=min(end,start+3*CHUNK_SIZE-1)
    headers={'Accept-Ranges':'bytes','Content-Length':str(end-start+1),'Content-Type':media['mime'],'Cache-Control':'private, no-store'}
    if header:headers['Content-Range']=f'bytes {start}-{end}/{size}'
    status=206 if header else 200
    if request.method=='HEAD':return Response(status_code=status,headers=headers)

    async def read_chunk(offset):
        identifier=uuid.uuid4().hex;key='desktop-stream/'+identifier
        amount=min(CHUNK_SIZE,end-offset+1);deadline=time.time()+14
        await studio.db.batch([('''INSERT INTO gbr_desktop_ranges(id,device_id,media_json,byte_start,byte_count,expires)
                                   VALUES(?,?,?,?,?,?)''',(identifier,device,canonical(media),offset,amount,deadline))])
        try:
            while time.time()<deadline:
                row=await studio.one('SELECT state FROM gbr_desktop_ranges WHERE id=?',(identifier,))
                if not row or row['state']=='failed':break
                if row['state']=='ready':return await studio.bucket.read(key,amount)
                await asyncio.sleep(.35)
            raise HTTPException(503,'The source worker did not return this part of the recording')
        finally:
            await studio.db.batch([('DELETE FROM gbr_desktop_ranges WHERE id=?',(identifier,))])
            await studio.bucket.delete(key)

    first=await read_chunk(start)

    async def chunks():
        yield first
        offset=start+len(first)
        while offset<=end:
            chunk=await read_chunk(offset)
            yield chunk
            offset+=len(chunk)

    return StreamingResponse(chunks(),status_code=status,headers=headers)


def router(studio, body):
    routes = APIRouter(prefix='/api/controller')

    def account(request):
        if not request.state.staff:
            raise HTTPException(403, 'This account cannot control desktop Studio')
        return request.state.user

    async def controller(request):
        device_id = request.state.device
        if not device_id:
            raise HTTPException(403, 'A paired desktop is required')
        active = await studio(request).one('SELECT device_id FROM gbr_desktop_host WHERE slot=1')
        if not active or active['device_id'] != device_id:
            raise HTTPException(403, 'This machine is not the current desktop controller')
        return device_id

    @routes.get('/status')
    async def status(request: Request):
        user=account(request); s=studio(request)
        host=await s.one('''SELECT h.* FROM gbr_desktop_host h JOIN gbr_cloud_devices d ON d.id=h.device_id
                           WHERE h.slot=1 AND d.revoked=0''')
        rows=await s.db.all("SELECT id,action,state,error FROM gbr_desktop_commands WHERE username=? AND action<>'review_heartbeat' ORDER BY created DESC LIMIT 20", (user,))
        snapshot=json.loads(host['snapshot_json']) if host else {}
        if host:
            catalogue=await s.one('SELECT inputs_json,updated_at FROM gbr_desktop_catalogue WHERE device_id=?',(host['device_id'],))
            if catalogue:snapshot.update(inputs=json.loads(catalogue['inputs_json']),catalogue_updated_at=catalogue['updated_at'])
        return {'online':bool(host and host['last_seen'] > time.time()-ONLINE_WINDOW),
                'snapshot':snapshot,'commands':[command_response(row,include_result=False) for row in rows]}

    @routes.post('/catalogue')
    async def save_catalogue(request:Request):
        device=await controller(request);s=studio(request)
        value=await body(request,768*1024)
        inputs=value.get('inputs') if isinstance(value,dict) else None
        if not isinstance(inputs,list) or len(inputs)>5000:raise ValueError('Invalid writing catalogue')
        clean=[];seen=set()
        for entry in inputs:
            file=entry.get('file') if isinstance(entry,dict) else None
            if not isinstance(file,str) or not file or len(file)>2000 or file in seen:
                raise ValueError('Each writing source needs a unique filename')
            row={key:entry.get(key) for key in ('file','title','version','song_key')}
            if not isinstance(row['song_key'],str) or not re.fullmatch(r'[1-9][0-9]{0,15}',row['song_key']):
                raise ValueError('Each writing source needs a master song ID')
            if any(not isinstance(row[key],str) or len(row[key])>500 for key in ('title','version')):
                raise ValueError('Invalid writing track title or variant')
            if 'variant_id' in entry:
                if not isinstance(entry['variant_id'],str) or not re.fullmatch(r'[1-9][0-9]{0,15}',entry['variant_id']):
                    raise ValueError('Each writing source needs a valid variant ID')
                row['variant_id']=entry['variant_id']
            if 'credits' in entry:
                credit=entry['credits'];artists=credit.get('artists') if isinstance(credit,dict) else None
                if not isinstance(artists,list) or len(artists)>32 or any(not isinstance(name,str) or not 1<=len(name)<=120 for name in [credit.get('label'),*artists]):
                    raise ValueError('Invalid writing credits')
                row['credits']={'label':credit['label'],'artists':artists}
            seen.add(file);clean.append(row)
        raw=canonical(clean)
        if len(raw.encode())>700*1024:raise ValueError('The writing catalogue exceeds the sync size limit')
        updated=now()
        await s.db.batch([('''INSERT INTO gbr_desktop_catalogue VALUES(?,?,?) ON CONFLICT(device_id)
            DO UPDATE SET inputs_json=excluded.inputs_json,updated_at=excluded.updated_at''',(device,raw,updated))])
        return {'count':len(clean),'updated_at':updated}

    @routes.post('/commands')
    async def enqueue(request: Request):
        user=account(request); s=studio(request); value=await body(request,64*1024)
        identifier,action,payload=value.get('id'),value.get('action'),value.get('payload',{})
        if not isinstance(action,str) or action not in COMMANDS:
            raise ValueError('Invalid desktop command')
        return await queue_command(s,user,identifier,action,payload)

    @routes.get('/commands/{identifier}')
    async def command(identifier:str,request:Request):
        row=await studio(request).one('SELECT * FROM gbr_desktop_commands WHERE id=? AND username=?',(identifier,account(request)))
        if not row:raise KeyError('Desktop request not found')
        return command_response(row)

    @routes.post('/poll')
    async def poll(request:Request):
        device_id=request.state.device
        if not device_id:raise HTTPException(403,'Pair this desktop first')
        s=studio(request); value=await body(request,512*1024); stamp=time.time()
        snapshot=value.get('snapshot')
        raw=canonical(snapshot) if isinstance(snapshot,dict) else '{}'
        if len(raw.encode())>96*1024:raise ValueError('Desktop status snapshot is too large')
        await s.db.batch([('''INSERT INTO gbr_desktop_host VALUES(1,?,?,?) ON CONFLICT(slot) DO UPDATE SET
            device_id=excluded.device_id,last_seen=excluded.last_seen,
            snapshot_json=CASE WHEN ? THEN excluded.snapshot_json ELSE gbr_desktop_host.snapshot_json END
            WHERE (gbr_desktop_host.device_id=excluded.device_id AND (? OR gbr_desktop_host.last_seen<?)) OR EXISTS(
                SELECT 1 FROM gbr_cloud_devices WHERE id=gbr_desktop_host.device_id AND revoked=1)''',
            (device_id,stamp,raw,isinstance(snapshot,dict),isinstance(snapshot,dict),stamp-5))])
        await controller(request)
        lease=uuid.uuid4().hex
        statements=[]
        if value.get('command_ready') is True:
            # A permission or scope change takes effect before any queued requests start.
            statements.append(('''UPDATE gbr_desktop_commands AS c SET state='failed',error='Studio access changed',updated=?
                WHERE (state='waiting' OR (state='running' AND lease_until<?)) AND username<>'simon'
                  AND NOT EXISTS(SELECT 1 FROM gbr_cloud_member_profiles p WHERE p.username=c.username AND p.enabled=1
                    AND ((c.action<>'generate_review' AND p.role='studio') OR
                        (c.action='generate_review' AND p.revision=json_extract(c.payload_json,'$.member_revision')
                         AND (p.role='studio' OR (EXISTS(SELECT 1 FROM json_each(p.permissions_json) WHERE value='generate')
                            AND EXISTS(SELECT 1 FROM gbr_cloud_member_tracks t WHERE t.username=p.username
                                AND t.song_key=json_extract(c.payload_json,'$.song_key')))))))''',(stamp,stamp)))
            statements.append(('''UPDATE gbr_desktop_commands SET state='running',device_id=?,lease=?,lease_until=?,updated=?
                WHERE id=(SELECT id FROM gbr_desktop_commands WHERE state='waiting' OR
                    (state='running' AND lease_until<?) ORDER BY created LIMIT 1)''',(device_id,lease,stamp+300,stamp,stamp)))
        if value.get('stream_ready') is True:
            statements.append(claim_range(device_id,lease,stamp))
        if statements:await s.db.batch(statements)
        commands=await s.db.all('SELECT id,username,action,payload_json,lease FROM gbr_desktop_commands WHERE lease=?',(lease,))
        streams=await s.db.all('SELECT id,media_json,byte_start,byte_count,lease FROM gbr_desktop_ranges WHERE lease=?',(lease,))
        if value.get('cleanup') is True:
            await cleanup_ranges(s,stamp)
        return {'commands':commands,'streams':streams}

    @routes.post('/commands/{identifier}/result')
    async def complete_command(identifier:str,request:Request):
        device_id=await controller(request); s=studio(request); value=await body(request,128*1024)
        lease=request.headers.get('x-gbr-lease','')
        row=await s.one('SELECT * FROM gbr_desktop_commands WHERE id=? AND device_id=? AND lease=?',(identifier,device_id,lease))
        if not row:raise Conflict('Desktop request lease no longer belongs to this machine')
        if row['state']=='running':
            result=value.get('result');error=value.get('error')
            if error is not None and not isinstance(error,str):raise ValueError('Invalid desktop error')
            raw=canonical(result) if result is not None else None
            if raw is not None and len(raw.encode())>96*1024:raise ValueError('Desktop result is too large')
            await s.db.batch([("UPDATE gbr_desktop_commands SET state=?,result_json=?,error=?,updated=? WHERE id=? AND lease=? AND state='running'",
                               ('failed' if error else 'done',raw,error[:1000] if error else None,time.time(),identifier,lease))])
        return {'accepted':True}

    @routes.put('/ranges/{identifier}')
    async def receive_range(identifier:str,request:Request):
        return await complete_range(studio(request),await controller(request),identifier,request)

    @routes.post('/ranges/{identifier}/failed')
    async def reject_range(identifier:str,request:Request):
        return await fail_range(studio(request),await controller(request),identifier,request)

    @routes.api_route('/audio/{identifier}',methods=['GET','HEAD'])
    async def audio(identifier:str,request:Request):
        s=studio(request)
        command=await s.one("SELECT * FROM gbr_desktop_commands WHERE id=? AND username=? AND state='done'",(identifier,account(request)))
        media=json.loads(command['result_json'] or '{}').get('media') if command else None
        if not media:raise KeyError('Open a desktop recording to play its audio')
        host=await s.one('SELECT * FROM gbr_desktop_host WHERE slot=1')
        if not host or host['device_id']!=command['device_id'] or host['last_seen']<time.time()-ONLINE_WINDOW:
            raise HTTPException(503,'Desktop unavailable')
        return await stream_recording(s,host['device_id'],media,request)

    return routes
