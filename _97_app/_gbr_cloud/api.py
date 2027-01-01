"""Hosted Preparation using the existing timeline and shared Python validators."""
import base64
from contextlib import contextmanager
import hashlib
import json
import logging
import mimetypes
import secrets
import time
import uuid
import zlib
from urllib.parse import urlsplit

from fastapi import FastAPI,HTTPException,Request
from fastapi.responses import JSONResponse,Response,StreamingResponse

from .access import account,allowed,public_account,scoped_access,username
from .auth import session,session_claims,session_matches,password_ok
from .codec import canonical,sha,put_json,get_json,MAX_JSON
from .core import CloudStudio,Conflict,now
from _gbr_preparation.mastering import preset_catalogue

COOKIE='gbr_cloud_session'
PUBLIC_ASSETS={'/api/censorship/matcher.js','/api/preparation/lyric-assets/lyric-presentation.js','/api/preparation/lyric-assets/lyric-view.css','/api/preparation/lyric-assets/lighting.js'}


def create_app(db=None,bucket=None,*,secret=None,password=None,assets=None,public=None):
    app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)

    def bindings(request):
        if db is not None:return db,bucket,secret,password
        from .runtime import Database,Objects
        env=request.scope['env']
        # Authentication and endpoint queries share a counter on this request,
        # not a process-global counter shared by concurrent staff.
        if not hasattr(request.state,'gbr_bindings'):
            request.state.gbr_bindings=(Database(env.DB),Objects(env.PRIVATE),str(getattr(env,'SESSION_SECRET','')),str(getattr(env,'OWNER_PASSWORD_HASH','')))
        return request.state.gbr_bindings

    def studio(request):
        database,objects,_,_=bindings(request)
        if db is not None:return CloudStudio(database,objects,public)
        from .runtime import Objects
        return CloudStudio(database,objects,Objects(request.scope['env'].PUBLIC))

    async def body(request,limit=MAX_JSON):
        raw=bytearray()
        async for block in request.stream():
            if len(raw)+len(block)>limit:raise HTTPException(413,'Request exceeds its size limit')
            raw.extend(block)
        return json.loads(raw or b'{}')

    async def sync_body(request):
        content_type=request.headers.get('content-type','').split(';',1)[0].strip().lower()
        if content_type!='application/vnd.gbr.sync+gzip':
            return await body(request)
        compressed=bytearray()
        async for block in request.stream():
            if len(compressed)+len(block)>MAX_JSON:
                raise HTTPException(413,'Compressed recording history exceeds the sync upload limit')
            compressed.extend(block)
        decoder=zlib.decompressobj(31)
        try:
            raw=decoder.decompress(compressed,3*MAX_JSON+1)
        except zlib.error as error:
            raise ValueError('Invalid compressed recording history') from error
        if len(raw)>3*MAX_JSON:
            raise HTTPException(413,'Recording history exceeds the bounded sync payload limit')
        if not decoder.eof or decoder.unused_data:
            raise ValueError('Invalid compressed recording history')
        return json.loads(raw)

    @app.middleware('http')
    async def authenticate(request,call_next):
        path=request.url.path
        if not path.startswith('/api/') or path in PUBLIC_ASSETS:
            response=await call_next(request)
            response.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com data:; img-src 'self' data: blob: https://pub-a5c11159f6144ae885f7795a5bf7086a.r2.dev; media-src 'self' blob: https://pub-a5c11159f6144ae885f7795a5bf7086a.r2.dev; connect-src 'self'; frame-ancestors 'none'; object-src 'none'"
            response.headers['X-Content-Type-Options']='nosniff'
            response.headers['X-Frame-Options']='DENY'
            response.headers['Referrer-Policy']='same-origin'
            response.headers['Cache-Control']='no-cache'
            return response
        database,objects,key,encoded=bindings(request)
        if not key or not encoded:return JSONResponse({'detail':'Studio sign-in has not been configured'},status_code=503)
        public=path in {'/api/cloud/health','/api/cloud/login','/api/cloud/enrol','/api/cloud/runpod/enrol','/api/cloud/setup-account'}
        request.state.device=None
        request.state.profile=None
        s=CloudStudio(database,objects)
        token=request.headers.get('authorization','')
        if token.startswith('Bearer '):
            row=await s.one('SELECT id FROM gbr_cloud_devices WHERE token_sha256=? AND revoked=0',(sha(token[7:].encode()),))
            if row:
                request.state.device=row['id']
                dedicated=await s.one('SELECT 1 FROM gbr_cloud_runpod_devices WHERE device_id=?',(row['id'],))
                if dedicated:
                    import re
                    permitted=(path in ('/api/cloud-generation/claim','/api/cloud-generation/inventory') and request.method=='POST'
                        or re.fullmatch(r'/api/cloud-generation/jobs/[a-f0-9]+/(progress|complete|fail)',path) and request.method=='POST'
                        or re.fullmatch(r'/api/cloud/objects/[a-f0-9]{64}',path) and request.method in ('GET','PUT')
                        or path=='/api/audio-analysis/claim' and request.method=='POST'
                        or re.fullmatch(r'/api/audio-analysis/jobs/[A-Za-z0-9_.-]+/(source|complete|fail)',path) and (request.method=='GET' if path.endswith('/source') else request.method=='POST')
                        or path=='/api/cloud/worker-parameters' and request.method=='GET'
                        or path in ('/api/cloud/heartbeat','/api/cloud/claim') and request.method=='POST'
                        or re.fullmatch(r'/api/cloud/tasks/[a-zA-Z0-9_-]+/(progress|complete|fail)',path) and request.method=='POST'
                        or re.fullmatch(r'/api/preparation/artifacts/[a-zA-Z0-9_-]+',path) and request.method=='GET'
                        or path=='/api/cloud/uploads' and request.method=='POST'
                        or re.fullmatch(r'/api/cloud/uploads/[a-f0-9]+/(?:[0-9]+|complete)',path) and request.method in ('PUT','POST'))
                    if not permitted:return JSONResponse({'detail':'Dedicated RunPod worker credential'},status_code=403)

        cookie=request.cookies.get(COOKIE,'')
        claims=session_claims(cookie,key) if cookie else None
        if claims:
            profile=await account(s,claims.get('username','simon'),encoded)
            if profile and profile['enabled'] and session_matches(claims,profile['password_hash'],profile['revision']):
                request.state.profile=profile
        profile=request.state.profile
        request.state.user=profile['username'] if profile else None
        request.state.owner=bool(profile and profile['role']=='owner')
        request.state.staff=bool(profile and profile['role'] in ('owner','studio'))
        request.state.scoped=bool(profile and profile['role']=='scoped' and not request.state.device)
        if not public and not profile and not request.state.device:
            return JSONResponse({'detail':'Sign in required'},status_code=401)
        if request.method not in {'GET','HEAD','OPTIONS'} and not request.state.device:
            origin=request.headers.get('origin')
            expected=str(request.url).split('/api/',1)[0]
            if origin!=expected and not (path in {'/api/cloud/enrol','/api/cloud/runpod/enrol'} and origin is None):return JSONResponse({'detail':'Same-origin request required'},status_code=403)
        # A processor key cannot change authentication or approve new processors.
        if path.startswith('/api/cloud/admin/') and not request.state.owner:
            return JSONResponse({'detail':'Owner sign-in required'},status_code=403)
        if request.state.scoped and not public:
            try:await scoped_access(s,request)
            except HTTPException as error:return JSONResponse({'detail':error.detail},status_code=error.status_code)
        response=await call_next(request)
        response.headers['Cache-Control']='private, no-store'
        response.headers['X-Content-Type-Options']='nosniff'
        if request.state.staff:
            response.headers['X-GBR-Offline']='1'
            if hasattr(database,'server_timing'):
                response.headers['Server-Timing']=database.server_timing()
        return response

    @app.exception_handler(Conflict)
    async def conflict(request,error):return JSONResponse({'detail':str(error)},status_code=409)
    @app.exception_handler(ValueError)
    async def invalid(request,error):return JSONResponse({'detail':str(error)},status_code=400)
    @app.exception_handler(KeyError)
    async def missing(request,error):return JSONResponse({'detail':str(error).strip("'")},status_code=404)

    @app.exception_handler(Exception)
    async def unexpected(request,error):
        reference=uuid.uuid4().hex[:12]
        logging.getLogger(__name__).error("Studio error %s %s %s",reference,request.method,request.url.path,exc_info=error)
        if 'overloaded' in str(error).lower() or 'too many resources consumed' in str(error).lower():
            return JSONResponse({'detail':f'Studio request temporarily limited; retry in 1 second [{reference}]'},status_code=503,headers={'Retry-After':'1'})
        return JSONResponse({'detail':f'Studio request failed (500): {request.url.path} [{reference}]'},status_code=500)

    @app.get('/api/cloud/health')
    async def health(request:Request):
        s=studio(request)
        await s.one('SELECT generation_id FROM gbr_cloud_projects LIMIT 1')
        await s.one('SELECT table_name FROM _gbr_payload_refs LIMIT 1')
        return {'service':'gbr-cloud-studio','rendering':'paired-devices-only','version':1,'paired':bool(request.state.device),
                'cloud_review':bool(await s.one("SELECT 1 FROM sqlite_schema WHERE name='gbr_cloud_review_takes'")),
                'hosted_generation':bool(await s.one("SELECT 1 FROM sqlite_schema WHERE name='gbr_cloud_generation_queue'"))}

    @app.post('/api/cloud/admin/stories/publish')
    async def publish_story_inputs(request:Request):
        from .publication import backfill_story_inputs
        return await backfill_story_inputs(studio(request))

    from .sync_repair import router as sync_repair_router
    app.include_router(sync_repair_router(studio,body))
    from .controller_api import router as controller_router
    app.include_router(controller_router(studio,body))
    from .members import issue_invite,router as member_router,setup
    app.include_router(member_router(studio,body))
    from .history import router as history_router
    app.include_router(history_router(studio,body))
    from .roster import router as roster_router
    app.include_router(roster_router(studio,body))

    @app.post('/api/cloud/login')
    async def login(request:Request):
        database,_,key,encoded=bindings(request)
        identifier=sha(request.headers.get('cf-connecting-ip',request.client.host if request.client else 'unknown').encode())
        window=int(time.time()//300)
        await database.batch([('INSERT INTO gbr_cloud_login_limits VALUES(?,?,1) ON CONFLICT(id) DO UPDATE SET attempts=CASE WHEN window=excluded.window THEN attempts+1 ELSE 1 END,window=excluded.window',(identifier,window))])
        limit=await studio(request).one('SELECT attempts FROM gbr_cloud_login_limits WHERE id=?',(identifier,))
        if limit['attempts']>10:raise HTTPException(429,'Too many attempts; wait five minutes')
        value=await body(request)
        supplied=value.get('password','')
        name=username(value.get('username','simon'))
        profile=await account(studio(request),name,encoded)
        # Use the same derivation path for unknown names so login also avoids a timing-based account list.
        password_hash=profile['password_hash'] if profile and profile['password_hash'] else encoded
        valid=isinstance(supplied,str) and len(supplied)<=512 and await password_ok(supplied,password_hash)
        if not valid or not profile or not profile['enabled'] or not profile['password_hash']:
            raise HTTPException(401,'Incorrect Studio username or password')
        response=JSONResponse(public_account(profile))
        response.set_cookie(COOKIE,session(key,password_hash,name,profile['revision']),max_age=14*86400,secure=True,httponly=True,samesite='strict',path='/')
        return response

    @app.get('/api/cloud/session')
    async def current_session(request:Request):
        return {**(public_account(request.state.profile) if request.state.profile else {'signed_in':False,'username':None}),
                'device':request.state.device}

    @app.post('/api/cloud/admin/invite-alex')
    async def invite_alex(request:Request):
        s=studio(request)
        if await s.one("SELECT 1 FROM gbr_cloud_accounts WHERE username='alex'"):
            raise Conflict('Alex already has a Studio sign-in')
        return await issue_invite(s,'alex',900)

    @app.post('/api/cloud/setup-account')
    async def setup_account(request:Request):
        return await setup(studio(request),await body(request,4096))

    @app.post('/api/cloud/logout')
    async def logout():
        response=JSONResponse({'signed_in':False});response.delete_cookie(COOKIE,path='/');return response

    @app.post('/api/cloud/admin/pair')
    async def pair(request:Request):
        code=str(secrets.randbelow(900000)+100000)
        await studio(request).db.batch([('DELETE FROM gbr_cloud_pairs WHERE expires<? OR used=1',(time.time(),)),
                                       ('INSERT INTO gbr_cloud_pairs VALUES(?,?,0)',(sha(code.encode()),time.time()+600))])
        return {'code':code,'expires_in':600}

    @app.post('/api/cloud/enrol')
    async def enrol(request:Request):
        s=studio(request);value=await body(request)
        code=str(value.get('code',''));name=str(value.get('name') or 'Preparation machine').strip()[:100]
        # Enrolment keys contain six decimal digits; attempts are counted durably by source IP.
        if len(code)!=6 or not code.isdecimal():raise HTTPException(403,'Invalid or expired pairing code')
        ip=sha(('pair:'+request.headers.get('cf-connecting-ip',request.client.host if request.client else 'unknown')).encode())
        await s.db.batch([('INSERT INTO gbr_cloud_login_limits VALUES(?,?,1) ON CONFLICT(id) DO UPDATE SET attempts=CASE WHEN window=excluded.window THEN attempts+1 ELSE 1 END,window=excluded.window',(ip,int(time.time()//300)))])
        attempts=await s.one('SELECT attempts FROM gbr_cloud_login_limits WHERE id=?',(ip,))
        if attempts['attempts']>10:raise HTTPException(429,'Too many pairing attempts; wait five minutes')
        identifier=uuid.uuid4().hex;token=secrets.token_urlsafe(32);stamp=time.time()
        try:
            await s.db.batch([('INSERT INTO gbr_cloud_guards SELECT CASE WHEN EXISTS(SELECT 1 FROM gbr_cloud_pairs WHERE code_sha256=? AND used=0 AND expires>?) THEN 1 ELSE 0 END',(sha(code.encode()),stamp)),
                              ('UPDATE gbr_cloud_pairs SET used=1 WHERE code_sha256=?',(sha(code.encode()),)),
                              ('INSERT INTO gbr_cloud_devices(id,name,token_sha256) VALUES(?,?,?)',(identifier,name,sha(token.encode()))),('DELETE FROM gbr_cloud_guards',())])
        except Exception as exc:
            if 'CHECK constraint' in str(exc):raise HTTPException(403,'Invalid or expired pairing code') from exc
            raise
        return {'id':identifier,'token':token,'name':name}

    @app.post('/api/cloud/admin/runpod-token')
    async def runpod_token(request:Request):
        s=studio(request);value=await body(request)
        if value.get('revoke') is True:
            await s.db.batch([('DELETE FROM gbr_cloud_runpod_enrolment',())]);return {'revoked':True}
        token=secrets.token_urlsafe(48)
        await s.db.batch([('INSERT INTO gbr_cloud_runpod_enrolment VALUES(1,?) ON CONFLICT(singleton) DO UPDATE SET token_sha256=excluded.token_sha256',(sha(token.encode()),))])
        return {'token':token}

    @app.post('/api/cloud/runpod/enrol')
    async def runpod_enrol(request:Request):
        import re,hmac
        s=studio(request);value=await body(request,4096);pod=value.get('pod_id','');key=value.get('token','')
        if not isinstance(pod,str) or not re.fullmatch('[A-Za-z0-9_-]{1,80}',pod) or not isinstance(key,str) or len(key)>128:
            raise HTTPException(403,'Invalid pod enrolment')
        stored=await s.one('SELECT token_sha256 FROM gbr_cloud_runpod_enrolment WHERE singleton=1')
        if not stored or not hmac.compare_digest(stored['token_sha256'],sha(key.encode())):raise HTTPException(403,'Invalid pod enrolment')
        identifier=uuid.uuid4().hex;token=secrets.token_urlsafe(32);name='RunPod-'+pod
        # A restarted pod reuses its saved credentials. A new enrolment revokes
        # any older identity for that pod only; other running pods are unaffected.
        await s.db.batch([('UPDATE gbr_cloud_devices SET revoked=1 WHERE id IN (SELECT device_id FROM gbr_cloud_runpod_devices WHERE pod_id=?)',(pod,)),
                          ('INSERT INTO gbr_cloud_devices(id,name,token_sha256) VALUES(?,?,?)',(identifier,name,sha(token.encode()))),
                          ('INSERT INTO gbr_cloud_runpod_devices VALUES(?,?)',(identifier,pod))])
        return {'id':identifier,'token':token,'name':name}

    @app.get('/api/cloud/devices')
    async def devices(request:Request):return {'devices':await studio(request).devices()}

    @app.get('/api/cloud/worker-queue')
    async def worker_queue(request:Request):return await studio(request).worker_queue()

    @app.post('/api/cloud/devices/{identifier}/policy')
    async def worker_policy(identifier:str,request:Request):
        if not request.state.staff:raise HTTPException(403,'Studio staff sign-in required')
        return await studio(request).worker_policy(identifier,await body(request))

    @app.get('/api/cloud/agent-settings')
    async def agent_settings(request:Request):
        from .agent_settings import settings
        if not request.state.device:raise HTTPException(403,'Paired worker required')
        return await settings(studio(request),request.state.device)

    @app.post('/api/cloud/devices/{identifier}/agent-settings')
    async def update_agent_settings(identifier:str,request:Request):
        from .agent_settings import validate,settings
        if not request.state.staff:raise HTTPException(403,'Studio staff sign-in required')
        s=studio(request)
        if not await s.one('SELECT 1 FROM gbr_cloud_devices WHERE id=? AND revoked=0',(identifier,)):raise KeyError('Worker not found')
        if await s.one('SELECT 1 FROM gbr_cloud_runpod_devices WHERE device_id=?',(identifier,)):raise ValueError('Dedicated RunPod settings belong to the pod template')
        value=await body(request,4096)
        clean=validate(value)
        await s.db.batch([('INSERT INTO gbr_cloud_agent_settings VALUES(?,?,1) ON CONFLICT(device_id) DO UPDATE SET settings_json=excluded.settings_json,revision=revision+1',(identifier,canonical(clean)))])
        return await settings(s,identifier)

    @app.get('/api/cloud/worker-timings')
    async def worker_timings(request:Request):
        s=studio(request)
        return {'timings':await s.worker_timings(),'recent_attempts':await s.worker_attempts()}

    @app.post('/api/cloud/admin/devices/{identifier}/revoke')
    async def revoke(identifier:str,request:Request):
        await studio(request).db.batch([('UPDATE gbr_cloud_devices SET revoked=1 WHERE id=?',(identifier,))]);return {'revoked':True}

    @app.get('/api/cloud/objects/{digest}')
    async def object_info(digest:str,request:Request):
        s=studio(request);row=await s.one('SELECT sha256,key,size_bytes size,mime FROM gbr_cloud_objects WHERE sha256=?',(digest,))
        if not row or await s.bucket.object_size(row['key'])!=row['size']:return {}
        row.pop('key');return row

    @app.put('/api/cloud/objects/{digest}')
    async def upload(digest:str,request:Request):
        import re
        if not re.fullmatch('[a-f0-9]{64}',digest):raise ValueError('Invalid object checksum')
        if not request.state.device:raise HTTPException(403,'A paired machine is required for bulk transfers')
        s=studio(request);size=int(request.headers.get('content-length','0'))
        if not 0<size<=8*1024**2:raise ValueError('Use multipart uploads for objects larger than 8 MiB')
        existing=await s.one('SELECT * FROM gbr_cloud_objects WHERE sha256=?',(digest,))
        if existing:
            if existing['size_bytes']!=size:raise Conflict('Immutable object size differs')
            if await s.bucket.object_size(existing['key'])==size:
                return {'sha256':digest,'size':size,'reused':True}
        key='gbr/studio/objects/'+digest[:2]+'/'+digest
        if await s.one('SELECT 1 FROM gbr_archive_retired WHERE key=?',(key,)):key='gbr/studio/objects/'+digest[:2]+'/'+digest+'-'+uuid.uuid4().hex
        mime=request.headers.get('content-type','application/octet-stream')
        await s.bucket.write_stream(key,request.stream(),size,digest,mime)
        return await s.register_object(digest,key,size,mime)

    @app.post('/api/cloud/sync')
    async def sync(request:Request):
        if not request.state.device:raise HTTPException(403,'Sync from a paired machine')
        return await studio(request).ingest(await sync_body(request))
    @app.post('/api/cloud/bookmarks/sync')
    async def sync_bookmark(request:Request):
        if not request.state.device:raise HTTPException(403,'Sync from a paired machine')
        return await studio(request).ingest(await sync_body(request),bookmark=True)
    @app.get('/api/cloud/sync-state')
    async def sync_state(request:Request):
        return {'bookmark_sync':True,'packed_sync':True,'projects':await studio(request).db.all(
            '''SELECT c.generation_id,c.head_id,c.updated_at,p.status,p.updated_at selection_updated_at,p.selected_at,p.published_at
               FROM gbr_cloud_projects c LEFT JOIN publishing_selection p ON p.generation_id=c.generation_id
               WHERE c.manifest_key<>'' OR p.status IN ('selected','published')''')}
    @app.post('/api/cloud/selection/{gid}')
    async def select_recording(gid:str,request:Request):
        return await studio(request).select_recording(gid,await body(request))

    @app.post('/api/cloud/uploads')
    async def begin_upload(request:Request):
        import re
        s=studio(request);value=await body(request)
        digest=value.get('sha256') or '';size=value.get('size');owner='owner' if request.state.staff else request.state.device
        if (digest and not re.fullmatch('[a-f0-9]{64}',digest)) or type(size) is not int or not 0<size<=(2*1024**3 if request.state.device else 128*1024**2):raise ValueError('Invalid multipart upload')
        # Stage privately until verified; a bad retry must never overwrite an
        # already registered source with the same declared checksum.
        identifier=uuid.uuid4().hex;key='gbr/studio/uploads/'+identifier
        mime=str(value.get('mime') or 'application/octet-stream')[:100]
        upload=await s.bucket.begin_upload(key,mime,digest)
        await s.db.batch([('INSERT INTO gbr_cloud_uploads(id,device_id,sha256,size_bytes,mime,key,upload_id,created) VALUES(?,?,?,?,?,?,?,?)',
                           (identifier,owner,digest,size,mime,key,upload,time.time()))])
        return {'id':identifier}

    @app.put('/api/cloud/uploads/{identifier}/{part}')
    async def upload_part(identifier:str,part:int,request:Request):
        s=studio(request);row=await s.one('SELECT * FROM gbr_cloud_uploads WHERE id=? AND device_id=?',(identifier,'owner' if request.state.staff else request.state.device))
        if not row or row['created']<time.time()-86400:raise KeyError('Multipart upload expired')
        if not 1<=part<=256:raise ValueError('Invalid upload part')
        raw=bytearray()
        async for block in request.stream():
            if len(raw)+len(block)>8*1024**2:raise HTTPException(413,'Upload parts must be at most 8 MiB')
            raw.extend(block)
        saved=await s.bucket.upload_part(row['key'],row['upload_id'],part,bytes(raw))
        parts=[p for p in json.loads(row['parts_json']) if p['partNumber']!=part]+[saved]
        await s.db.batch([('UPDATE gbr_cloud_uploads SET parts_json=? WHERE id=?',(canonical(sorted(parts,key=lambda p:p['partNumber'])),identifier))])
        return {'part':part}

    @app.post('/api/cloud/uploads/{identifier}/complete')
    async def end_upload(identifier:str,request:Request):
        s=studio(request);row=await s.one('SELECT * FROM gbr_cloud_uploads WHERE id=? AND device_id=?',(identifier,'owner' if request.state.staff else request.state.device))
        if not row:raise KeyError('Multipart upload not found')
        parts=json.loads(row['parts_json'])
        if [p['partNumber'] for p in parts]!=list(range(1,len(parts)+1)):raise ValueError('Multipart upload has missing parts')
        await s.bucket.complete_upload(row['key'],row['upload_id'],parts)
        received=0;check=hashlib.sha256()
        async for block in s.bucket.chunks(row['key'],0,row['size_bytes']):received+=len(block);check.update(block)
        if received!=row['size_bytes'] or row['sha256'] and check.hexdigest()!=row['sha256']:raise ValueError('Multipart object failed verification')
        result=await s.register_object(check.hexdigest(),row['key'],received,row['mime'])
        await s.db.batch([('DELETE FROM gbr_cloud_uploads WHERE id=?',(identifier,))])
        return result

    @app.get('/api/cloud/worker-parameters')
    async def worker_parameters(request:Request):
        if not (request.state.staff or request.state.device):raise HTTPException(403,'Studio staff or paired worker required')
        from .worker_parameters import load,LABELS,ROLES,EDITABLE_MODELS
        value=await load(studio(request))
        return {**value,'labels':LABELS,'roles':{k:sorted(v) for k,v in ROLES.items()},'editable_models':sorted(EDITABLE_MODELS)}

    @app.post('/api/cloud/admin/worker-parameters')
    async def update_worker_parameters(request:Request):
        from .worker_parameters import save
        return await save(studio(request),await body(request,65536))

    @app.post('/api/cloud/heartbeat')
    async def heartbeat(request:Request):
        if not request.state.device:raise HTTPException(403,'Use a paired machine')
        s=studio(request);value=await body(request)
        if await s.one('SELECT 1 FROM gbr_cloud_runpod_devices WHERE device_id=?',(request.state.device,)):
            value['capabilities']=[cap for cap in value.get('capabilities',[]) if cap in {'lyric_alignment','audio_render','release_tempo','video_render','video_generate','image_generate'}]
        return await s.heartbeat(request.state.device,value)

    @app.post('/api/cloud/claim')
    async def claim(request:Request):
        if not request.state.device:raise HTTPException(403,'Use a paired machine')
        return await studio(request).claim(request.state.device)

    @app.post('/api/cloud/tasks/{identifier}/{action}')
    async def task_update(identifier:str,action:str,request:Request):
        s=studio(request);value=await body(request)
        if identifier=='bulk' and action=='reorder':
            if not request.state.staff:raise HTTPException(403,'Studio staff sign-in required')
            return await s.reorder(value)
        if action=='schedule':
            if not request.state.staff:raise HTTPException(403,'Studio staff sign-in required')
            return await s.schedule(identifier,value)
        if action=='cancel' and not (request.state.staff or request.state.scoped):raise HTTPException(403,'Studio sign-in required')
        if action in {'progress','complete','fail'}:
            if not request.state.device:raise HTTPException(403,'Use a paired machine')
            if action=='progress':return await s.progress(identifier,request.state.device,value['lease'],value.get('progress',{}))
            if action=='complete':return await s.complete(identifier,request.state.device,value['lease'],value)
            return await s.fail(identifier,request.state.device,value['lease'],value.get('error','Processing failed'))
        return await s.dispatch_action(identifier,action,value)

    @app.get('/api/preparation/projects')
    async def projects(request:Request,focused:str|None=None,published:bool=False,flagged_only:bool=True,bookmark_filter:str='any',focused_only:bool=False,paged:bool=False,search:str='',order:str='az',age:int=0,page_cursor:str='',limit:int=60):
        return await studio(request).projects(focused,published,flagged_only,
            member=request.state.user if request.state.scoped else None,reviewer=(request.state.profile or {}).get('username'),bookmark_filter=bookmark_filter,focused_only=focused_only,paged=paged,search=search,order=order,age=age,page_cursor=page_cursor,limit=limit)
    @app.post('/api/preparation/sync')
    async def refresh(request:Request):return await projects(request)
    @app.get('/api/preparation/effects')
    async def effects():return preset_catalogue()
    @app.get('/api/releases/library/settings')
    async def library_settings(request:Request):
        s=studio(request)
        current=await s.hydrate('platform_settings',await s.one("SELECT rowid __rid,* FROM platform_settings WHERE key='library'"))
        settings=json.loads(current['value_json']) if current else {'revision':0,'sensitivity':1,'default_room':'public','include_flac':True,'timed_lyrics':True,
            'rooms':[{'id':'public','name':'Main player','enabled':True},{'id':'easter','name':'Easter eggs','enabled':True},{'id':'hidden','name':'Secret room','enabled':True}]}
        return {'settings':settings,'covers':[],'genres':[]}
    @app.get('/api/releases/website-catalogue')
    async def website_releases(request:Request):
        if not request.state.staff:raise HTTPException(403,'Studio curator required')
        from .release_catalogue import website_catalogue
        settings=(await library_settings(request))['settings']
        return await website_catalogue(studio(request),[r['id'] for r in settings.get('rooms',[]) if r.get('enabled')])
    @app.get('/api/censorship')
    async def dictionary(request:Request):
        from .dictionary import load
        instance,_=await load(studio(request));return instance.get()
    @app.get('/api/censorship/runtime')
    async def dictionary_runtime(request:Request):
        from .dictionary import load
        from _gbr_preparation.censorship import runtime
        instance,_=await load(studio(request));return runtime(instance.get())
    @app.get('/api/censorship/export/{kind}')
    async def export_dictionary(kind:str,request:Request):
        from .dictionary import load
        instance,_=await load(studio(request));raw,mime=instance.export(kind)
        return Response(raw,media_type=mime,headers={'Content-Disposition':'attachment; filename="gbr-censorship.'+kind+'"'})
    @app.post('/api/censorship/import-preview')
    async def import_dictionary(request:Request):
        from .dictionary import load
        instance,_=await load(studio(request));return instance.import_preview(await body(request))
    @app.post('/api/censorship/publish')
    async def publish_dictionary(request:Request):
        from .dictionary import load
        from _gbr_preparation.censorship import runtime
        s=studio(request);value=await body(request);instance,_=await load(s);data=instance.get()
        if value.get('revision')!=data['revision']:raise Conflict('Dictionary changed; reload before publishing')
        raw=canonical(runtime(data)).encode();digest=sha(raw);key='gbr/v2/censorship/'+digest+'.json'
        await s.public.put(key,raw,'application/json')
        pointer='gbr/v2/censorship.json';_,etag=await s.public.read_version(pointer,MAX_JSON)
        latest,_=await load(s)
        if latest.get()['revision']!=data['revision']:raise Conflict('Dictionary changed during publication; publish its newest version')
        if not await s.public.compare_put(pointer,canonical({'version':3,'revision':data['revision'],'sha256':digest,'key':key}).encode(),etag):raise Conflict('Dictionary publication changed elsewhere; reload')
        return {'revision':data['revision'],'published':True}
    @app.post('/api/censorship')
    async def update_dictionary(request:Request):
        from .dictionary import mutate
        return await mutate(studio(request),await body(request))
    @app.post('/api/censorship/preview')
    async def dictionary_preview(request:Request):
        from .dictionary import load
        instance,_=await load(studio(request));return instance.preview(await body(request))
    @app.post('/api/censorship/analyse')
    async def dictionary_analyse(request:Request):
        from .dictionary import load
        instance,_=await load(studio(request));value=await body(request)
        return {'words':instance.matcher().annotate(value['words']),'revision':instance.get()['revision']}

    @app.get('/api/cloud/projects/{gid}/assets')
    async def project_assets(gid:str,request:Request):
        s=studio(request);await s.manifest(gid)
        return {'assets':await s.db.all('SELECT a.id,a.kind,a.sha256,o.size_bytes size,o.mime FROM gbr_cloud_assets a JOIN gbr_cloud_objects o ON o.sha256=a.sha256 WHERE generation_id=? OR kind=\'sound_clip\'',(gid,))}
    @app.get('/api/preparation/references')
    async def references():return {'references':[]}
    @app.get('/api/preparation/processing')
    @app.get('/api/releases/activity')
    async def processing(request:Request):return await studio(request).processing(member=request.state.user if request.state.scoped else None)
    @app.post('/api/preparation/processing/resume')
    async def resume(request:Request):return await processing(request)
    @app.post('/api/preparation/tasks/{identifier}/retry')
    @app.post('/api/releases/activity/{identifier}/retry')
    async def retry(identifier:str,request:Request):return await studio(request).dispatch_action(identifier,'retry',{})
    @app.get('/api/preparation/projects/{gid}/song-project')
    async def project(gid:str,request:Request,revision:str|None=None,artifact:str|None=None):return await studio(request).project(gid,revision)
    @app.post('/api/preparation/projects/{gid}/song-project')
    async def save(gid:str,request:Request):return await studio(request).save_project(gid,await body(request),scoped=request.state.scoped)
    @app.get('/api/preparation/projects/{gid}/track-censorship')
    async def track_censorship(gid: str, request: Request):
        return {'phrases':await studio(request).track_censor_rules(gid)}
    @app.post('/api/preparation/projects/{gid}/track-censorship')
    async def change_track_censorship(gid: str, request: Request):
        edit=await body(request,limit=4096)
        if not isinstance(edit,dict):raise ValueError('Invalid track censorship rule')
        return {'phrases':await studio(request).track_censor_rules(gid,edit)}
    @app.post('/api/preparation/projects/{gid}/jobs')
    async def submit(gid:str,request:Request):
        value=await body(request);kind=value.pop('kind')
        if kind not in {'mix_master','mix_preview','visuals','lyric_alignment'}:raise ValueError('Use the dedicated release or video controls')
        return await studio(request).enqueue(gid,kind,value)

    @app.post('/api/releases/library/recordings/{gid}/withdraw')
    async def withdraw(gid:str,request:Request):
        from .publication import withdraw_recording
        if not request.state.staff:raise HTTPException(403,'Only Studio staff can retire releases')
        return await withdraw_recording(studio(request),gid)

    @app.post('/api/releases/library/recordings/{gid}/poi')
    async def publish_poi(gid:str,request:Request):
        from .publication import save_poi
        profile=request.state.profile
        if not profile or not allowed(profile,'edit_published'):raise HTTPException(403,'This account cannot edit publications')
        value=await body(request)
        return await save_poi(studio(request),gid,value.get('poi'),value.get('visibility','public'))

    @app.post('/api/releases/projects/{gid}/finish')
    @app.post('/api/releases/library/recordings/{gid}/prepare')
    async def finish(gid:str,request:Request):
        from .publication import options
        s=studio(request);value=await body(request);checked=await options(s,gid,value)
        revision=checked.pop('song_project_id')
        return await s.enqueue(gid,'release_prepare',{'release_options':checked,'pickup':value.get('pickup','automatic'),
            'allow_low_power':value.get('allow_low_power') is True},expected_revision=revision)
    @app.get('/api/preparation/projects/{gid}/render-advice')
    async def render_advice(gid:str,request:Request,kind:str='mix_master'):
        from _gbr_render_policy import requirements,assess
        s=studio(request);head,_=await s.manifest(gid);project=await s.project(gid)
        required=requirements(kind,project['project'],json.loads(head['source_json']))
        return {'requirements':required,'devices':[{**d,'assessment':assess(d,required)} for d in await s.devices()]}
    @app.get('/api/preparation/projects/{gid}/waveform')
    async def waveform(gid:str,request:Request,artifact:str|None=None):return (await studio(request).manifest(gid))[1]['waveform']
    @app.get('/api/preparation/projects/{gid}/yaml')
    async def yaml(gid:str,request:Request):return {**(await studio(request).manifest(gid))[1]['yaml'],'cloud':True}
    @app.get('/api/preparation/projects/{gid}/release-metadata')
    async def release_metadata(gid:str,request:Request):
        from .publication import release_listing
        s=studio(request);_,manifest=await s.manifest(gid)
        listing,_,_,_=await release_listing(s,gid,manifest['yaml']['metadata'],manifest['recording'])
        return listing

    async def identity_choices(s,manifest):
        choices=manifest.get('identity') or {}
        if choices.get('songs'):
            return choices
        # Source-worker staging can create a Preparation project without a
        # snapshot of Writing. Use the registered desktop catalogue in that case.
        row=await s.one("""SELECT c.inputs_json FROM gbr_desktop_host h
            JOIN gbr_desktop_catalogue c USING(device_id)
            JOIN gbr_cloud_devices d ON d.id=h.device_id WHERE h.slot=1 AND d.revoked=0""")
        entries=json.loads(row['inputs_json']) if row else []
        songs={entry['song_key']:entry['title'] for entry in entries if entry.get('variant_id','1')=='1'}
        variants=[{'song_id':entry['song_key'],'id':entry['variant_id'],'title':entry.get('version') or entry['title']}
                  for entry in entries if entry['song_key'] in songs and entry.get('variant_id','1')!='1']
        document=manifest['yaml']
        fields=document.get('metadata') or {}
        return {**choices,'songs':[{'id':sid,'title':title} for sid,title in songs.items()],
                'variants':variants,'song_id':str(fields.get('song_id') or '') or None,
                'variant_id':str(fields.get('variant_id') or '') or None,'sha256':document.get('sha256')}

    @app.get('/api/preparation/projects/{gid}/identity')
    async def identity(gid:str,request:Request):
        s=studio(request)
        _,manifest=await s.manifest(gid)
        return await identity_choices(s,manifest)

    @app.post('/api/preparation/projects/{gid}/identity')
    async def save_identity(gid:str,request:Request):
        import re
        s=studio(request);head,manifest=await s.manifest(gid);value=await body(request)
        choices=await identity_choices(s,manifest)
        if value.get('expected_sha256')!=manifest['yaml'].get('sha256'):raise Conflict('YAML metadata changed; reload before saving')
        sid,vid=str(value.get('song_id')),str(value.get('variant_id'))
        if sid not in {r['id'] for r in choices.get('songs',[])}:raise ValueError('Choose a registered master song')
        valid={'1'}|{r['id'] for r in choices.get('variants',[]) if r['song_id']==sid}
        if sid==choices.get('song_id') and choices.get('variant_id'):valid.add(choices['variant_id'])
        if vid not in valid:raise ValueError('Choose a registered variant')
        document=manifest['yaml'];raw=document.get('yaml') or ''
        for key,text in [('song_id',sid),('variant_id',vid)]:
            raw,count=re.subn(r'(?m)^'+key+r':[^\r\n]*(?:\r?\n|$)',key+': '+text+'\n',raw,count=1)
            if not count:raw=key+': '+text+'\n'+raw
        document.update(yaml=raw,sha256=sha(raw.encode()),metadata={**document['metadata'],'song_id':int(sid),'variant_id':int(vid)})
        choices.update(song_id=sid,variant_id=vid,sha256=document['sha256'])
        manifest['identity']=choices
        manifest.setdefault('cloud_overrides',{}).update(yaml=True,identity=True)
        await s.update_manifest(gid,head,manifest)
        return {**document,'cloud':True}

    @app.post('/api/preparation/projects/{gid}/artwork')
    async def artwork_brief(gid:str,request:Request):
        from _gbr_preparation.artwork import brief
        s=studio(request);head,manifest=await s.manifest(gid);value=await body(request)
        recipe=brief(manifest['yaml']['metadata'],**value);identifier=uuid.uuid4().hex;stamp=now()
        await s.db.batch([("INSERT INTO processing_tasks(id,generation_id,kind,status,fingerprint,recipe_json,input_sha256,created_at,completed_at) VALUES(?,?,'artwork_brief','done',?,?,?,?,?)",(identifier,gid,identifier,canonical(recipe),head['source_sha256'],stamp,stamp))])
        manifest.setdefault('task_summaries',[]).insert(0,{'id':identifier,'kind':'artwork_brief','status':'done','recipe':recipe,'created_at':stamp,'artifacts':[]})
        await s.update_manifest(gid,head,manifest);return recipe

    @app.get('/api/preparation/projects/{gid}/editorial')
    async def editorial(gid:str,request:Request,artifact:str|None=None,alignment_only:bool=False,language:str|None=None,task:str|None=None):
        s=studio(request);_,manifest=await s.manifest(gid);project=await s.project(gid)
        if alignment_only:return await s.alignment(gid,language,task)
        if artifact:
            asset=await s.one('SELECT * FROM gbr_cloud_assets WHERE id=? AND generation_id=?',(artifact,gid))
            if not asset:raise KeyError('Working audio does not belong to this recording')
            meta=json.loads(asset['metadata_json'])
            try:
                lyrics=await s.sidecar(meta['processing_task_id'],'project_lyrics')
                return {**manifest['editorial'],**lyrics,'duration':project['duration'],'lyric_task_id':meta['processing_task_id'],'lyrics_sha256':project['lyrics_sha256']}
            except (KeyError,ValueError):pass
        return {**manifest['editorial'],'words':project['project']['words'],'approved':project['project']['approved'],
                'source_sha256':project['source_sha256'],'song_project_id':project['revision_id']}

    @app.get('/api/preparation/projects/{gid}/alignment-review')
    async def alignment_review(gid:str,request:Request):return await studio(request).alignment_review(gid)

    @app.post('/api/preparation/projects/{gid}/syllables')
    async def syllables(gid:str,request:Request):
        from _gbr_syllables import apply_syllables
        value=await body(request)
        words=value.get('words')
        if not isinstance(words,list) or len(words)>12000:raise ValueError('Invalid lyrics')
        result={}
        for word in words:
            if not isinstance(word,dict) or not isinstance(word.get('id'),str) or not isinstance(word.get('text'),str):raise ValueError('Invalid lyric word')
            updated=apply_syllables(word,explicit=True)
            if not word.get('parts') and updated.get('parts'):result[word['id']]=updated['parts']
        return {'parts':result}

    @app.post('/api/preparation/projects/{gid}/alignment-preview')
    async def alignment_preview(gid:str,request:Request):
        from _gbr_alignment import merge_alignment
        from _gbr_preparation.editorial import validate_lyrics
        value=await body(request);result=await studio(request).alignment(gid,value.get('language'),value.get('task_id'))
        if value.get('source_sha256')!=result['source_sha256']:raise Conflict('Alignment belongs to different audio')
        current=validate_lyrics({'words':value.get('words')},result['words'],result['duration'])
        words,order=merge_alignment(current,result['words'],result['duration'])
        warnings=list(result.get('alignment_warnings',[]))
        if order['rejected_timings']:warnings.append(str(order['rejected_timings'])+' conflicting timings retained as source-ordered estimates')
        if order['unresolved_words']:
            message=f"{order['unresolved_words']} words left unplaced: no plausible timing window"
            if message not in warnings:warnings.append(message)
        return {**result,'words':words,'approved':False,'alignment_warnings':warnings,'timed_words':sum(w.get('start') is not None and not w.get('estimated') and not w.get('omitted') for w in words)}

    async def media(request,identifier):
        s=studio(request)
        asset=await s.one('SELECT a.*,o.key,o.mime,o.size_bytes FROM gbr_cloud_assets a JOIN gbr_cloud_objects o ON o.sha256=a.sha256 WHERE a.id=?',(identifier,))
        if not asset:raise KeyError('Asset has not finished uploading')
        device=request.state.device
        if device and await s.one('SELECT 1 FROM gbr_cloud_runpod_devices WHERE device_id=?',(device,)):
            active=await s.one("""SELECT t.id,t.generation_id FROM gbr_cloud_dispatch d JOIN processing_tasks t ON t.id=d.task_id
                WHERE d.worker_id=? AND d.lease_until>? AND t.status='running' AND t.kind IN ('lyric_alignment','mix_master','mix_preview','visuals','release_prepare','video_render','video_preview','video_export','video_import','video_clip','image_generate')
                """,(device,time.time()))
            permitted=bool(active and active['generation_id']==asset['generation_id'])
            if active and asset['kind']=='sound_clip' and not permitted:
                task=await s.task(active['id']);permitted=any(x['clip_id']==identifier for x in task['recipe']['song_project']['sounds'])
            if not permitted:
                raise HTTPException(403,'This pod has no active processing lease for this recording')
        start=0;end=asset['size_bytes']-1;status=200
        header=request.headers.get('range')
        if header:
            import re
            match=re.fullmatch(r'bytes=(\d*)-(\d*)',header)
            if not match:raise HTTPException(416,'Unsupported byte range')
            left,right=match.groups()
            if not left and right:start=max(0,asset['size_bytes']-int(right))
            elif left:
                start=int(left);end=min(end,int(right)) if right else end
            else:raise HTTPException(416,'Invalid byte range')
            if start>end or start>=asset['size_bytes']:raise HTTPException(416,'Range exceeds asset')
            status=206
        headers={'Accept-Ranges':'bytes','Content-Length':str(end-start+1),'ETag':'"'+asset['sha256']+'"'}
        if status==206:headers['Content-Range']=f"bytes {start}-{end}/{asset['size_bytes']}"
        if request.method=='HEAD':return Response(status_code=status,media_type=asset['mime'],headers=headers)
        return StreamingResponse(s.bucket.chunks(asset['key'],start,end-start+1),status_code=status,media_type=asset['mime'],headers=headers)

    from .collaboration import router as collaboration_router
    app.include_router(collaboration_router(studio,body,media))
    from .track_downloads import cloud_routes
    app.include_router(cloud_routes(studio))
    from .recording_sources import router as source_router
    app.include_router(source_router(studio,body))
    from .recording_archive import router as archive_router
    app.include_router(archive_router(studio,body))
    from .archive_optimization import router as optimisation_router
    app.include_router(optimisation_router(studio,body))
    from .hosted_generation import router as generation_router
    app.include_router(generation_router(studio,body))
    try:
        from _gbr_writing.caption_recipe import Recipe
    except ModuleNotFoundError:
        # The local launcher imports the desktop writing package from its own directory.
        import sys
        from pathlib import Path
        sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'_01_writing'))
    from .hosted_writing import router as writing_router,import_desktop
    app.include_router(writing_router(studio,body))
    from .signal_analysis import router as signal_router
    app.include_router(signal_router(studio,body))
    from .research import router as research_router
    app.include_router(research_router(studio,body))
    @app.post('/api/writing/desktop-seed')
    async def seed_desktop_captions(request:Request):
        s=studio(request)
        active=await s.one('SELECT device_id FROM gbr_desktop_host WHERE slot=1')
        if not active or not request.state.device or active['device_id']!=request.state.device:
            raise HTTPException(403,'Only the paired desktop controller can import caption history')
        return await import_desktop(s,await body(request,1024**2))
    from .identity_repair import router as identity_repair_router
    app.include_router(identity_repair_router(studio,body))
    from .lyric_migration import router as lyric_migration_router
    app.include_router(lyric_migration_router(studio,body))
    from .ledger_reconcile import router as ledger_router
    app.include_router(ledger_router(studio,body))

    @app.api_route('/api/preparation/audio/{gid}',methods=['GET','HEAD'])
    async def audio(gid:str,request:Request,artifact:str|None=None):
        head,_=await studio(request).manifest(gid)
        if artifact:
            asset=await studio(request).one('SELECT 1 FROM gbr_cloud_assets WHERE id=? AND generation_id=?',(artifact,gid))
            if not asset:raise KeyError('Working audio does not belong to this recording')
        if not artifact and not head['source_asset']:
            from .recording_archive import archived_audio
            archived=await archived_audio(studio(request),gid,request)
            if archived is not None:return archived
        return await media(request,artifact or head['source_asset'])
    @app.get('/api/preparation/artifacts/{identifier}')
    async def artifact(identifier:str,request:Request):return await media(request,identifier)
    @app.get('/api/preparation/sounds/{identifier}/audio')
    async def sound_audio(identifier:str,request:Request):return await media(request,identifier)
    @app.get('/api/preparation/sounds')
    async def sounds(request:Request):
        if request.state.scoped:return {'sounds':[]}
        rows=await studio(request).db.all("SELECT id,metadata_json FROM gbr_cloud_assets WHERE kind='sound_clip' ORDER BY rowid")
        return {'sounds':[{'id':r['id'],**json.loads(r['metadata_json'])} for r in rows]}

    @app.post('/api/preparation/projects/{gid}/artwork/import')
    async def import_art(gid:str,request:Request):
        s=studio(request);await s.manifest(gid)
        value=await body(request,20*1024**2)
        raw=base64.b64decode(value.get('content',''),validate=True)
        if not 0<len(raw)<=14*1024**2:raise ValueError('Import an image up to 14 MiB')
        mime='image/png' if raw.startswith(b'\x89PNG\r\n\x1a\n') else 'image/jpeg' if raw.startswith(b'\xff\xd8\xff') else 'image/webp' if raw[:4]==b'RIFF' and raw[8:12]==b'WEBP' else None
        if not mime:raise ValueError('Import a PNG, JPEG or WebP image')
        role=value.get('layer')
        if role is not None and (role not in ('background','middle','foreground') or mime not in ('image/png','image/webp')):
            raise ValueError('Use PNG or WebP for a background, middle or foreground artwork layer')
        from .images import dimensions
        width,height=dimensions(raw)
        digest=sha(raw);key='gbr/studio/objects/'+digest[:2]+'/'+digest;identifier=uuid.uuid4().hex
        await s.bucket.put(key,raw,mime);await s.register_object(digest,key,len(raw),mime)
        meta=canonical({'source_generation_id':gid,'width':width,'height':height,**({'layer_role':role} if role else {})})
        kind='artwork_layer' if role else 'cover_artwork'
        await s.db.batch([('INSERT INTO gbr_cloud_assets VALUES(?,?,?,?,?)',(identifier,gid,kind,digest,meta)),
                          ('INSERT INTO generation_artifacts VALUES(?,NULL,?,?,?,?,NULL,?)',(identifier,kind,digest,'r2://gbr-studio-data/'+key,len(raw),meta))])
        return {'id':identifier}

    @app.post('/api/preparation/sounds/import')
    async def import_sound(request:Request,name:str='Imported sound',category:str='Imported'):
        import io
        import mutagen
        s=studio(request);size=int(request.headers.get('content-length','0'))
        if not 0<size<=32*1024**2:raise ValueError('Import an audio clip up to 32 MiB')
        key='gbr/studio/uploads/'+uuid.uuid4().hex
        digest=await s.bucket.write_stream(key,request.stream(),size,None,'application/octet-stream')
        raw=await s.bucket.read(key,32*1024**2)
        parsed=mutagen.File(io.BytesIO(raw))
        if not parsed or not 0<parsed.info.length<=120:raise ValueError('Import an audio clip between 0 and 120 seconds')
        mime=parsed.mime[0] if parsed.mime else 'audio/wav'
        await s.register_object(digest,key,size,mime)
        identifier='sound-'+digest
        meta={'name':name.strip()[:160] or 'Imported sound','category':category.strip()[:80] or 'Imported','duration':parsed.info.length,
              'sample_rate':getattr(parsed.info,'sample_rate',48000),'channels':getattr(parsed.info,'channels',2),'imported_at':now(),'peaks':[],'builtin':False}
        await s.db.batch([('INSERT OR IGNORE INTO gbr_cloud_assets VALUES(?,NULL,?,?,?)',(identifier,'sound_clip',digest,canonical(meta)))])
        return {'id':identifier,**meta}

    @app.post('/api/preparation/sounds/{identifier}/details')
    async def sound_details(identifier:str,request:Request):
        s=studio(request);value=await body(request);row=await s.one("SELECT metadata_json FROM gbr_cloud_assets WHERE id=? AND kind='sound_clip'",(identifier,))
        if not row:raise KeyError('Sound clip not found')
        meta={**json.loads(row['metadata_json']),'name':str(value.get('name',''))[:160],'category':str(value.get('category','Imported'))[:80]}
        await s.db.batch([('UPDATE gbr_cloud_assets SET metadata_json=? WHERE id=?',(canonical(meta),identifier))]);return {'id':identifier,**meta}

    @app.post('/api/preparation/projects/{gid}/cleanup-previews')
    async def cleanup_previews(gid:str,request:Request):
        await studio(request).manifest(gid)
        return {'removed':0,'in_use':0,'message':'Cloud previews are immutable; no source files were removed'}

    def video(request):
        from .video import Video
        return Video(studio(request))

    @app.get('/api/preparation/projects/{gid}/video')
    async def get_video(gid:str,request:Request,artifact:str|None=None,artwork:str|None=None):return await video(request).get(gid,artifact,artwork)
    @app.post('/api/preparation/projects/{gid}/video')
    async def save_video(gid:str,request:Request):return await video(request).save(gid,await body(request))
    @app.get('/api/preparation/projects/{gid}/video/status')
    async def video_status(gid:str,request:Request):return {'jobs':await video(request).jobs(gid)}
    @app.post('/api/preparation/projects/{gid}/image/generate')
    async def generate_image(gid:str,request:Request):
        if not request.state.staff:raise HTTPException(403,'Studio staff required')
        value=await body(request)
        return await studio(request).enqueue(gid,'image_generate',{'image':value,'target_device_id':value.get('worker_id')})

    @app.post('/api/preparation/projects/{gid}/video/generate')
    async def generate_video(gid:str,request:Request):
        value=await body(request);v=video(request);worker=value.get('worker_id')
        if value.get('prompt_reviewed') is not True:raise ValueError('Review the crop prompt first')
        if worker and not any(d['id']==worker and 'video_generate' in d.get('capabilities',[]) for d in await v.s.devices()):raise ValueError('Pair a machine configured with its existing ComfyUI address')
        ids=value.get('zone_ids',[])
        if not isinstance(ids,list) or not 1<=len(ids)<=200:raise ValueError('Choose up to 200 zones')
        result=None
        for zid in ids:result=await v.queue_clip(gid,zid,value)
        return result
    @app.post('/api/preparation/projects/{gid}/video/zones/{zid}/review')
    async def review_video(gid:str,zid:str,request:Request):
        value=await body(request)
        if type(value.get('approved')) is not bool:raise ValueError('Choose approve or reject')
        return await video(request).review(gid,zid,value['approved'])
    @app.post('/api/preparation/projects/{gid}/video/zones/{zid}/import')
    async def import_video(gid:str,zid:str,request:Request):
        value=await body(request);s=studio(request);obj=await s.one('SELECT * FROM gbr_cloud_objects WHERE sha256=?',(value.get('sha256'),))
        if not obj or not 0<obj['size_bytes']<=128*1024**2:raise ValueError('Upload a video up to 128 MiB first')
        identifier=uuid.uuid4().hex
        await s.db.batch([('INSERT INTO gbr_cloud_assets VALUES(?,?,?,?,?)',(identifier,gid,'video_input',obj['sha256'],'{}'))])
        return await video(request).queue_clip(gid,zid,value,identifier)
    @app.post('/api/preparation/projects/{gid}/video/render')
    async def render_video(gid:str,request:Request):return await video(request).render(gid,await body(request))
    @app.post('/api/preparation/projects/{gid}/video/resume')
    async def resume_video(gid:str,request:Request):return await video(request).get(gid)
    @app.post('/api/preparation/projects/{gid}/video/tasks/{identifier}/cancel')
    async def cancel_video(gid:str,identifier:str,request:Request):
        task=await studio(request).task(identifier)
        if not task or task['generation_id']!=gid or not task['kind'].startswith('video_'):raise KeyError('Video request does not belong to this recording')
        return await studio(request).dispatch_action(identifier,'cancel',{})
    @app.get('/api/preparation/projects/{gid}/video/download/{identifier}')
    async def download_video(gid:str,identifier:str,request:Request):
        asset=await studio(request).one("SELECT 1 FROM gbr_cloud_assets WHERE id=? AND generation_id=? AND kind IN ('video_clip','video_render','video_preview','video_export')",(identifier,gid))
        if not asset:raise KeyError('Video file is unavailable')
        return await media(request,identifier)
    @app.get('/api/preparation/projects/{gid}/video/manifest')
    async def video_manifest(gid:str,request:Request):
        latest=await video(request).latest(gid)
        if not latest:raise KeyError('Save the video project first')
        return Response(canonical(latest['recipe']),media_type='application/json',headers={'Content-Disposition':'attachment; filename="gbr-video-project.json"'})

    @app.get('/api/releases/projects/{gid}/display-name')
    async def name(gid:str,request:Request):
        _,manifest=await studio(request).manifest(gid);recording=manifest['recording']
        row=await studio(request).one("SELECT id,recipe_json FROM processing_tasks WHERE generation_id=? AND kind='recording_metadata' AND status='done' ORDER BY rowid DESC LIMIT 1",(gid,))
        return {'id':row['id'] if row else None,'display_name':json.loads(row['recipe_json']).get('display_name','') if row else '',
                'parent_title':recording.get('parent_title') or recording['title'],'song_id':recording.get('song_id'),'variant_id':recording.get('variant_id')}

    @app.post('/api/releases/projects/{gid}/display-name')
    async def save_name(gid:str,request:Request):
        s=studio(request);value=await body(request);current=await name(gid,request)
        if value.get('parent_id')!=current['id']:raise Conflict('Name changed elsewhere; reload before saving')
        display=str(value.get('display_name','')).strip()
        if len(display)>200:raise ValueError('Use a display name up to 200 characters')
        head,_=await s.manifest(gid);identifier=uuid.uuid4().hex;stamp=now()
        await s.db.batch([("INSERT INTO gbr_cloud_guards SELECT CASE WHEN (SELECT id FROM processing_tasks WHERE generation_id=? AND kind='recording_metadata' AND status='done' ORDER BY rowid DESC LIMIT 1) IS ? THEN 1 ELSE 0 END",(gid,current['id'])),
                          ("INSERT INTO processing_tasks(id,generation_id,kind,status,fingerprint,recipe_json,input_sha256,created_at,completed_at) VALUES(?,?,'recording_metadata','done',?,?,?,?,?)",(identifier,gid,identifier,canonical({'display_name':display}),head['source_sha256'],stamp,stamp)),('DELETE FROM gbr_cloud_guards',())])
        return await name(gid,request)

    @app.get('/{path:path}')
    async def frontend(path:str,request:Request):
        mapping={
            'api/censorship/matcher.js':'shared/vocal-censor.js',
            'api/preparation/lyric-assets/lyric-presentation.js':'shared/lyric-presentation.js',
            'api/preparation/lyric-assets/lyric-view.css':'shared/lyric-view.css','api/preparation/lyric-assets/lighting.js':'shared/lighting.js'}
        if path.startswith('api/') and path not in mapping:raise HTTPException(404,'Unknown Studio endpoint')
        if assets is not None:return await assets(mapping.get(path,path or 'index.html'))
        env=request.scope['env']
        target=mapping.get(path,path or 'index.html')
        response=await env.ASSETS.fetch('https://assets.local/'+target)
        content=await response.bytes()
        return Response(content=bytes(content),status_code=response.status,media_type=mimetypes.guess_type(target)[0])

    return app
