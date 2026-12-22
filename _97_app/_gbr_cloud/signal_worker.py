"""CPU signal analysis shared by Dorne, hosted generation and archive workers."""
from contextlib import closing
import base64
import importlib.util
import json
import math
from pathlib import Path
import sqlite3
import time
from tempfile import TemporaryDirectory

from .signal_analysis import VERSION,FIELDS,STRIDE,BATCH,MAX_SECONDS,clean
from .client import CloudError,digest

ENDPOINT='/api/audio-analysis/'


def dependencies():
    missing=[m for m in ('numpy','scipy','soundfile','pyloudnorm','PIL') if importlib.util.find_spec(m) is None]
    if missing:raise ValueError('Missing analysis dependencies: '+', '.join(missing)+'. Install with: python -m pip install numpy scipy soundfile pyloudnorm Pillow')


def analyse(path,checksum):
    import sys
    root=Path(__file__).resolve().parents[2]
    review=str(root/'_03_review/_generation_review')
    if review not in sys.path:sys.path.insert(0,review)
    dependencies()
    import numpy as np
    import soundfile as sf
    from _review.analysis import measure
    info=sf.info(path)
    if info.format!='FLAC':raise ValueError('Signal analysis requires an original FLAC')
    if not 0<info.duration<=MAX_SECONDS:raise ValueError('Unsupported original duration for signal analysis')
    # Existing analyzer is the reference implementation; no preview PNG/JSON
    # needs to be written or uploaded for the cloud.
    with TemporaryDirectory(prefix='gbr-signal-') as folder:
        metrics,events,preview=measure(path,Path(folder),preview_files=False)
    data=bytearray()
    features=preview['features']
    for second in range(math.ceil(info.duration)):
        frame=features[min(len(features)-1,round(second*2))]
        rms=max(0,min(100,round(frame['rms_db']+100)))
        bands=np.asarray(frame['spectrum_bands']).reshape(12,6).sum(axis=1)
        chroma=np.asarray(frame['chroma'])
        # square root retains quieter bands without inflating total energy;
        # quantisation keeps a six-minute signature around 12 KiB.
        data.extend([rms,*np.round(np.sqrt(np.clip(bands,0,1))*255).astype('uint8').tolist(),
                     *np.round(np.sqrt(np.clip(chroma,0,1))*255).astype('uint8').tolist()])
    # Structural detectors may emit ranges or scores outside wire bounds.
    bounded=[]
    for event in events:
        start,end,severity,confidence=(float(event[k]) for k in ('start','end','severity','confidence'))
        if not all(math.isfinite(v) for v in (start,end,severity,confidence)):
            continue
        start=max(0.,min(info.duration,start))
        end=max(0.,min(info.duration,end))
        if end<=start:continue
        bounded.append({'type':event['type'],'start':start,'end':end,
                        'severity':max(0.,min(1.,severity)),
                        'confidence':max(0.,min(1.,confidence))})
    event_keys=('type','start','end','severity','confidence')
    return {'version':VERSION,'codec':'flac','source_sha256':checksum,'duration':info.duration,
            'sample_rate':info.samplerate,'channels':info.channels,
            'metrics':{k:metrics[k] for k in FIELDS},
            'signature':{'step':1,'stride':STRIDE,'data':base64.b64encode(data).decode('ascii')},
            'events':[{k:e[k] for k in event_keys} for e in sorted(bounded,key=lambda e:(-e['severity'],e['start']))[:200]]}


def request_retry(client,action,items):
    for attempt in range(6):
        try:return client.request(ENDPOINT+action,{'items':items})['items']
        except (CloudError,OSError) as error:
            if attempt==5 or isinstance(error,CloudError) and error.status not in (408,429,500,502,503,504):raise
            time.sleep(min(60,3*2**attempt))


def backfill(database,client,*,limit=None):
    """Read the same originals as migration. D1 acknowledgements are checkpoints."""
    from .archive_worker import ReadOnlyCatalogue
    from .local_media import inventory,source_entry
    dependencies()
    result={'seen':0,'uploaded':0,'already_complete':0,'missing_local_flac':0,'not_in_cloud':0,'conflicts':0,'errors':[]}
    seen=set();batch=[]
    def flush():
        if not batch:return
        statuses=request_retry(client,'status',[x[0] for x in batch])
        pending=[]
        for (item,path,initial),status in zip(batch,statuses):
            gid=item['generation_id']
            if status['status']=='complete':result['already_complete']+=1;continue
            if status['status']=='missing':result['not_in_cloud']+=1;continue
            if status['status']=='conflict':result['conflicts']+=1;result['errors'].append({'generation_id':gid,'error':'Cloud original identity differs; not modified'});continue
            try:
                if digest(path)!=item['source_sha256']:raise ValueError('Original checksum changed')
                analysis=clean(analyse(path,item['source_sha256']),status['source'])
                stat=path.stat()
                if (stat.st_size,stat.st_mtime_ns)!=initial:raise ValueError('Original changed during analysis')
                pending.append({**item,'analysis':analysis})
            except (OSError,ValueError,RuntimeError) as error:
                result['errors'].append({'generation_id':gid,'error':str(error)})
                print(f'Analysis failed {gid}: {error}',flush=True)
            if len(pending)>=4:save(pending)
        save(pending);batch.clear()
        print(f"Checked {result['seen']} originals · {result['uploaded']} imported · {result['already_complete']} already analysed · {result['not_in_cloud']} not in D1 · {len(result['errors'])} errors",flush=True)
    def save(items):
        if not items:return
        for status in request_retry(client,'import',items):
            if status['status']=='complete':
                result['uploaded']+=1;print('Analysed '+status['generation_id'],flush=True)
            else:result['errors'].append({'generation_id':status['generation_id'],'error':'D1 did not confirm analysis: '+status['status']})
        items.clear()
    path=Path(database).resolve(strict=True)
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as conn:
        conn.row_factory=sqlite3.Row;conn.execute('PRAGMA query_only=ON')
        db=ReadOnlyCatalogue(conn)
        for row,location in inventory(db,flac_only=True):
            if row['audio_id'] in seen:continue
            # Group by PCM after choosing an available FLAC; do not count
            # aliases as separate analyses.
            if not location:
                seen.add(row['audio_id']);result['missing_local_flac']+=1;continue
            if limit is not None and result['seen']>=limit:break
            seen.add(row['audio_id']);result['seen']+=1
            file,registered=location
            try:
                source=source_entry(row,file,registered)
                batch.append(({'generation_id':row['generation_id'],'source_sha256':source['sha256'],'pcm_sha256':row['pcm_sha256']},
                              file,(source['size'],int(source['mtime_ns']))))
            except (OSError,ValueError,RuntimeError) as error:result['errors'].append({'generation_id':row['generation_id'],'error':str(error)})
            if len(batch)>=BATCH:flush()
        flush()
    return result


def run_once(client,cache):
    """Process one leased R2 original without modifying the cloud source."""
    import hashlib
    from urllib.request import Request,build_opener
    from .client import NoRedirect,request_headers
    dependencies()
    job=client.request(ENDPOINT+'claim',{}).get('task')
    if not job:return False
    url=ENDPOINT+'jobs/'+job['generation_id']
    cache=Path(cache);cache.mkdir(parents=True,exist_ok=True)
    try:
        with TemporaryDirectory(prefix='signal-',dir=cache) as folder:
            path=Path(folder)/'source.flac'
            request=Request(client.url+url+'/source',headers=request_headers({'Authorization':'Bearer '+client.token,'X-GBR-Lease':job['lease']}))
            checked=hashlib.sha256();size=0
            with build_opener(NoRedirect()).open(request,timeout=90) as response,path.open('wb') as out:
                while block:=response.read(1024**2):
                    size+=len(block)
                    if size>job['size']:raise ValueError('Signal source too large')
                    checked.update(block);out.write(block)
            if size!=job['size'] or checked.hexdigest()!=job['sha256']:raise ValueError('Signal source checksum differs')
            result=analyse(path,job['sha256'])
            if not client.request(url+'/complete',{'lease':job['lease'],'analysis':result}).get('complete'):raise ValueError('Cloud did not confirm signal analysis')
        return True
    except Exception as error:
        try:client.request(url+'/fail',{'lease':job['lease'],'error':str(error)})
        except Exception:pass
        raise
