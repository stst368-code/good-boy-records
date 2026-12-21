"""Verified original-audio measurements. No DSP dependencies in Cloudflare."""
import base64
import json
import math
import re
import time
import uuid

from .codec import canonical
from .core import now, Conflict

VERSION='gbr-signal-1.2.0/cloud-1'
FIELDS=('sample_peak_dbfs','true_peak_dbtp_4x','clipped_samples','rms_dbfs','integrated_lufs',
        'loudness_range_lu','spectral_centroid_hz','spectral_flatness','spectral_flux','stereo_correlation','event_count')
STRIDE=25 # RMS (-100 to +0 dBFS), 12 frequency bands, 12 pitch classes
HEX=re.compile('[a-f0-9]{64}')
MAX_SECONDS=3600
BATCH=8


def numeric(value):
    return type(value) in (int,float) and math.isfinite(value)


def checksum(value):
    return isinstance(value,str) and bool(HEX.fullmatch(value))


def clean(value,source):
    """Validate bounded wire data and tie it to the immutable original file."""
    if not isinstance(value,dict) or value.get('version')!=VERSION or value.get('codec')!='flac':
        raise ValueError('Expected current original FLAC signal analysis')
    if not checksum(value.get('source_sha256')) or value['source_sha256']!=source['sha256']:
        raise Conflict('Analysis belongs to another original audio file')
    duration=value.get('duration')
    if not numeric(duration) or not 0<duration<=MAX_SECONDS or abs(duration-source['duration'])>max(.05,source['duration']*.001):
        raise ValueError('Analysis duration differs from the recording')
    for key in ('sample_rate','channels'):
        if type(value.get(key)) is not int or value[key]!=source[key]:
            raise ValueError('Analysis audio format differs from the recording')
    metrics=value.get('metrics')
    if not isinstance(metrics,dict) or set(metrics)!=set(FIELDS):
        raise ValueError('Incomplete audio analysis')
    for key,v in metrics.items():
        if v is None and key in ('integrated_lufs','loudness_range_lu','stereo_correlation'):continue
        if not numeric(v):raise ValueError('Invalid audio metric: '+key)
        if key in ('clipped_samples','event_count') and (type(v) is not int or v<0):raise ValueError('Invalid audio count')
    signature=value.get('signature')
    if not isinstance(signature,dict) or signature.get('step')!=1 or signature.get('stride')!=STRIDE:
        raise ValueError('Invalid comparison signature')
    encoded=signature.get('data')
    count=math.ceil(duration)
    if not isinstance(encoded,str) or len(encoded)!=4*math.ceil(count*STRIDE/3):
        raise ValueError('Invalid comparison signature length')
    if len(base64.b64decode(encoded,validate=True))!=count*STRIDE:raise ValueError('Invalid comparison signature bytes')
    events=value.get('events')
    if not isinstance(events,list) or len(events)>200:raise ValueError('Invalid audio events')
    for event in events:
        if not isinstance(event,dict) or set(event)!= {'type','start','end','severity','confidence'} or not isinstance(event['type'],str) or len(event['type'])>80:
            raise ValueError('Invalid audio event')
        if not all(numeric(event[k]) for k in ('start','end','severity','confidence')) or not 0<=event['start']<=event['end']<=duration+.05 or not 0<=event['severity']<=1 or not 0<=event['confidence']<=1:
            raise ValueError('Invalid audio event range')
    return {'version':VERSION,'codec':'flac','source_sha256':source['sha256'],'duration':duration,
            'sample_rate':value['sample_rate'],'channels':value['channels'],'metrics':metrics,'signature':signature,'events':events}


def statement(gid,analysis,source):
    a=clean(analysis,source)
    # One current record per PCM identity. Re-encoding an identical PCM source
    # does not produce another statistical observation. New algorithm versions
    # can replace previous measurements; old desktop analysis is never erased.
    return ("""INSERT INTO gbr_cloud_audio_analysis(audio_id,source_sha256,version,codec,metrics_json,signature_json,events_json,updated_at)
        SELECT g.audio_id,?,?,?,?,?,?,? FROM generations g JOIN gbr_cloud_projects c ON c.generation_id=g.id
        WHERE g.id=? AND c.source_sha256=?
        ON CONFLICT(audio_id) DO UPDATE SET source_sha256=excluded.source_sha256,version=excluded.version,
        codec=excluded.codec,metrics_json=excluded.metrics_json,signature_json=excluded.signature_json,
        events_json=excluded.events_json,updated_at=excluded.updated_at
        WHERE gbr_cloud_audio_analysis.version<>excluded.version""",
        (a['source_sha256'],VERSION,a['codec'],canonical(a['metrics']),canonical(a['signature']),canonical(a['events']),now(),gid,a['source_sha256']))


async def originals(s,items):
    if not isinstance(items,list) or not 1<=len(items)<=BATCH:raise ValueError('Send one to eight recording identities')
    for item in items:
        if not isinstance(item,dict) or not isinstance(item.get('generation_id'),str) or len(item['generation_id'])>128 or not checksum(item.get('source_sha256')) or not checksum(item.get('pcm_sha256')):
            raise ValueError('Invalid original recording identity')
    gids=canonical([i['generation_id'] for i in items])
    rows=await s.db.all("""SELECT g.id generation_id,g.audio_id,a.pcm_sha256,a.duration,a.sample_rate,a.channels,c.source_sha256,
        x.version analysis_version FROM generations g JOIN audio a ON a.id=g.audio_id
        JOIN gbr_cloud_projects c ON c.generation_id=g.id LEFT JOIN gbr_cloud_audio_analysis x ON x.audio_id=g.audio_id
        WHERE g.id IN (SELECT value FROM json_each(?))""",(gids,))
    by_id={r['generation_id']:r for r in rows}
    # A local alias may have a different generation ID after reconciliation.
    # Only recover absent IDs via an exact PCM AND exact original-file match.
    absent=[i for i in items if i['generation_id'] not in by_id]
    aliases={}
    if absent:
        matches=await s.db.all("""SELECT json_extract(i.value,'$.generation_id') local_id,g.id generation_id,
            g.audio_id,a.pcm_sha256,a.duration,a.sample_rate,a.channels,c.source_sha256,x.version analysis_version
            FROM json_each(?) i JOIN audio a ON a.pcm_sha256=json_extract(i.value,'$.pcm_sha256')
            JOIN generations g ON g.audio_id=a.id JOIN gbr_cloud_projects c ON c.generation_id=g.id
                AND c.source_sha256=json_extract(i.value,'$.source_sha256')
            LEFT JOIN gbr_cloud_audio_analysis x ON x.audio_id=a.id
            GROUP BY local_id""",(canonical(absent),))
        aliases={r['local_id']:r for r in matches}
    results=[]
    for item in items:
        row=by_id.get(item['generation_id']) or aliases.get(item['generation_id'])
        match=row and row['source_sha256']==item['source_sha256'] and row['pcm_sha256']==item['pcm_sha256']
        results.append({'generation_id':item['generation_id'],'status':'missing' if not row else 'conflict' if not match else 'complete' if row['analysis_version']==VERSION else 'needed',
                        'matched_generation_id':row['generation_id'] if match else None,
                        'source':{'sha256':row['source_sha256'],'duration':row['duration'],'sample_rate':row['sample_rate'],'channels':row['channels']} if match else None})
    return results


async def import_results(s,items):
    statuses=await originals(s,items)
    statements=[]
    for item,status in zip(items,statuses):
        if status['status']=='needed':
            statements.append(statement(status['matched_generation_id'],item.get('analysis'),status['source']))
    if statements:
        await s.db.batch(statements)
        statuses=await originals(s,items)
    return statuses


def router(studio,body):
    from fastapi import APIRouter,Request
    from fastapi.responses import StreamingResponse
    from .recording_sources import paired
    routes=APIRouter(prefix='/api/audio-analysis')
    @routes.post('/status')
    async def status(request:Request):
        paired(request);return {'items':await originals(studio(request),(await body(request,16*1024)).get('items'))}
    @routes.post('/import')
    async def submit(request:Request):
        paired(request);return {'items':await import_results(studio(request),(await body(request,8*1024**2)).get('items'))}
    @routes.post('/claim')
    async def pickup(request:Request):
        return {'task':await claim(studio(request),paired(request))}
    @routes.get('/jobs/{gid}/source')
    async def source(gid:str,request:Request):
        s=studio(request);await locked(s,gid,paired(request),request.headers.get('x-gbr-lease'))
        obj=await cloud_source(s,gid)
        if not obj:raise Conflict('Original FLAC no longer available')
        return StreamingResponse(s.bucket.chunks(obj['key'],0,obj['size']),media_type='audio/flac',headers={'Content-Length':str(obj['size'])})
    @routes.post('/jobs/{gid}/complete')
    async def finish(gid:str,request:Request):
        return await complete(studio(request),gid,paired(request),await body(request,4*1024**2))
    @routes.post('/jobs/{gid}/fail')
    async def fail(gid:str,request:Request):
        s=studio(request);device=paired(request);value=await body(request,8192)
        row=await locked(s,gid,device,value.get('lease'))
        await s.db.batch([("UPDATE gbr_cloud_audio_analysis_jobs SET state='failed',retry_at=?,error=?,lease=NULL,lease_until=NULL WHERE audio_id=? AND lease=? AND worker_id=?",
                           (time.time()+3600,str(value.get('error','Analysis failed'))[:500],row['audio_id'],value['lease'],device))])
        return {'failed':True}
    return routes


# Cloud-only originals (or a generation from an older worker) receive a
# bounded background queue. Dorne-local recordings are deliberately left to
# the read-only local backfill instead of downloading them from R2.
SOURCE_SQL=""" FROM gbr_cloud_projects c JOIN generations g ON g.id=c.generation_id
 JOIN audio a ON a.id=g.audio_id JOIN gbr_cloud_objects o ON o.sha256=c.source_sha256
 WHERE o.mime IN ('audio/flac','audio/x-flac')"""
async def schedule(s):
    stamp=time.time()
    await s.db.batch([
        ("""UPDATE gbr_cloud_audio_analysis_jobs SET state='done',lease=NULL,lease_until=NULL,error=NULL
            WHERE state<>'done' AND audio_id IN (SELECT audio_id FROM gbr_cloud_audio_analysis WHERE version=?)""",(VERSION,)),
        ("""UPDATE gbr_cloud_audio_analysis_jobs SET state='queued',worker_id=NULL,lease=NULL,lease_until=NULL
            WHERE state='running' AND lease_until<?""",(stamp,)),
        ("""INSERT OR IGNORE INTO gbr_cloud_audio_analysis_jobs(audio_id,generation_id)
            SELECT g.audio_id,g.id"""+SOURCE_SQL+"""
            AND NOT EXISTS(SELECT 1 FROM gbr_cloud_audio_analysis x WHERE x.audio_id=g.audio_id AND x.version=?)
            AND NOT EXISTS(SELECT 1 FROM gbr_cloud_audio_analysis_jobs j WHERE j.audio_id=g.audio_id)
            AND NOT EXISTS(SELECT 1 FROM gbr_recording_sources r WHERE r.generation_id=g.id AND r.sha256=c.source_sha256)
            GROUP BY g.audio_id LIMIT 32""",(VERSION,)),
    ])


async def cloud_source(s,gid):
    return await s.one("""SELECT g.id generation_id,g.audio_id,a.pcm_sha256,a.duration,a.sample_rate,a.channels,
        c.source_sha256 sha256,o.size_bytes size,o.key"""+SOURCE_SQL+" AND g.id=?",(gid,))


async def claim(s,device):
    policy=await s.one("""SELECT coalesce(p.enabled,1) enabled,p.capabilities_json FROM gbr_cloud_devices d
        LEFT JOIN gbr_cloud_worker_policy p ON p.device_id=d.id WHERE d.id=? AND d.revoked=0""",(device,))
    if not policy or not policy['enabled'] or policy['capabilities_json'] is not None and 'audio_render' not in json.loads(policy['capabilities_json']):return None
    stamp=time.time()
    row=await s.one("""SELECT j.generation_id,j.audio_id FROM gbr_cloud_audio_analysis_jobs j
        WHERE j.state IN ('queued','failed') AND j.retry_at<=?
        AND NOT EXISTS(SELECT 1 FROM gbr_cloud_audio_analysis x WHERE x.audio_id=j.audio_id AND x.version=?)
        ORDER BY j.retry_at,j.rowid LIMIT 1""",(stamp,VERSION))
    if not row:return None
    source=await cloud_source(s,row['generation_id'])
    if not source:
        await s.db.batch([("UPDATE gbr_cloud_audio_analysis_jobs SET state='failed',retry_at=?,error='Original FLAC not available' WHERE audio_id=? AND state IN ('queued','failed')",(stamp+86400,row['audio_id']))])
        return None
    lease=uuid.uuid4().hex
    await s.db.batch([("""UPDATE gbr_cloud_audio_analysis_jobs SET state='running',worker_id=?,lease=?,lease_until=?
        WHERE audio_id=? AND state IN ('queued','failed') AND retry_at<=?""",(device,lease,stamp+3600,row['audio_id'],stamp))])
    held=await s.one('SELECT lease FROM gbr_cloud_audio_analysis_jobs WHERE audio_id=?',(row['audio_id'],))
    if held and held['lease']==lease:return {**{k:v for k,v in source.items() if k!='key'},'lease':lease}
    return None


async def locked(s,gid,device,lease):
    row=await s.one("""SELECT audio_id FROM gbr_cloud_audio_analysis_jobs WHERE generation_id=?
        AND state='running' AND worker_id=? AND lease=? AND lease_until>?""",(gid,device,lease,time.time()))
    if not row:raise Conflict('Analysis lease expired or replaced')
    return row


async def complete(s,gid,device,value):
    row=await locked(s,gid,device,value.get('lease'))
    source=await cloud_source(s,gid)
    if not source:raise Conflict('Original FLAC no longer available')
    await s.db.batch([
        statement(gid,value.get('analysis'),source),
        ("UPDATE gbr_cloud_audio_analysis_jobs SET state='done',lease=NULL,lease_until=NULL,error=NULL WHERE audio_id=? AND lease=? AND worker_id=?",(row['audio_id'],value['lease'],device))
    ])
    return {'complete':True}
