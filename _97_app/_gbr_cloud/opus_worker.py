"""CPU-only archive conversion. Never rewrites an original local file."""
import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import Request,build_opener
from .client import NoRedirect,request_headers


def duration(path):
    executable=shutil.which('ffprobe')
    if not executable:raise ValueError('FFprobe must be installed and on PATH')
    result=subprocess.run([executable,'-v','error','-show_entries','format=duration','-of','json',str(path)],
                          capture_output=True,text=True,check=True,timeout=60)
    return float(json.loads(result.stdout)['format']['duration'])


def encode_opus(source,target,expected_duration):
    executable=shutil.which('ffmpeg')
    if not executable:raise ValueError('FFmpeg with libopus must be installed and on PATH')
    target=Path(target)
    try:
        subprocess.run([executable,'-nostdin','-hide_banner','-loglevel','error','-y','-i',str(source),'-map','0:a:0',
                        '-map_metadata','-1','-c:a','libopus','-b:a','160k','-vbr','on','-ac','2','-f','ogg',str(target)],
                       check=True,timeout=1800,capture_output=True)
        actual=duration(target)
        if abs(actual-expected_duration)>max(.25,expected_duration*.002):raise ValueError('Encoded duration differs from the source')
        if target.stat().st_size>=Path(source).stat().st_size:raise ValueError('Opus is not smaller than original')
        subprocess.run([executable,'-nostdin','-v','error','-xerror','-i',str(target),'-f','null','-'],
                       check=True,timeout=1800,capture_output=True)
        return actual
    except (subprocess.SubprocessError,OSError) as error:
        raise ValueError('FFmpeg archive conversion failed: '+str(error)) from error


def run_once(client,cache):
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):return False
    job=client.request('/api/archive-optimisation/claim',{})['task']
    if not job:return False
    url='/api/archive-optimisation/'+job['generation_id']
    cache=Path(cache);cache.mkdir(parents=True,exist_ok=True)
    try:
        with TemporaryDirectory(prefix='opus-',dir=cache) as temporary:
            source=Path(temporary)/'original.flac';target=Path(temporary)/'reference.opus'
            request=Request(client.url+url+'/source',headers=request_headers({'Authorization':'Bearer '+client.token,'X-GBR-Lease':job['lease']}))
            checker=hashlib.sha256();received=0
            with build_opener(NoRedirect()).open(request,timeout=90) as response,source.open('wb') as output:
                while block:=response.read(1024**2):
                    received+=len(block)
                    if received>job['size']:raise ValueError('Downloaded source exceeds declared size')
                    checker.update(block);output.write(block)
            if received!=job['size'] or checker.hexdigest()!=job['sha256']:raise ValueError('Downloaded original failed verification')
            analysis=None
            if job.get('analysis_needed'):
                from .signal_worker import analyse
                analysis=analyse(source,job['sha256'])
            actual=encode_opus(source,target,job['duration'])
            uploaded=client.upload(target)
            client.request(url+'/complete',{'lease':job['lease'],'original_sha256':job['sha256'],
                                             'object_sha256':uploaded['sha256'],'duration':actual,'audio_analysis':analysis})
        return True
    except Exception as error:
        try:client.request(url+'/fail',{'lease':job['lease'],'error':str(error)})
        except Exception:pass
        raise
