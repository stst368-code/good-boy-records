"""Each pod registers a unique restricted identity, then claims compatible Studio jobs."""
import json
import os
from pathlib import Path
import tempfile
import threading
import logging
from _gbr_cloud import worker
from _gbr_cloud.generation_worker import worker_modules
from _gbr_cloud.client import Client, origin
from _gbr_cloud.generation_worker import run

path=Path(os.environ['GBR_DEVICE_PATH'])
url=origin(os.environ['GBR_STUDIO_URL'])
if not path.exists():
    credentials=Client(url).request('/api/cloud/runpod/enrol',{'token':(os.environ.get('GBR_STUDIO_TOKEN') or os.environ['GBR_RUNPOD_TOKEN']),'pod_id':os.environ['RUNPOD_POD_ID']})
    fd,tmp=tempfile.mkstemp(prefix='.device-',dir=path.parent)
    try:
        with os.fdopen(fd,'w') as out:json.dump({'url':url,**credentials},out)
        Path(tmp).replace(path)
    finally:Path(tmp).unlink(missing_ok=True)
else:
    if json.loads(path.read_text())['url']!=url:raise ValueError('Existing pod identity belongs to another Studio')
os.environ.pop('GBR_RUNPOD_TOKEN',None)
os.environ.pop('GBR_STUDIO_TOKEN',None)
worker_modules()
cache=Path(os.environ['GBR_CACHE_PATH'])
stop=threading.Event()
def processing():
    while not stop.is_set():
        try:
            worker.run(path,cache/'processing',alignment=True,allow_archive=False,gpu_alignment=True,
                       comfy='http://127.0.0.1:8188',stop=stop,once=True)
        except (OSError,ValueError,RuntimeError) as exc:
            logging.warning('Processing worker: %s',exc)
        stop.wait(8)
thread=threading.Thread(target=processing,daemon=True)
thread.start()
try:run(path,cache,'http://127.0.0.1:8188',stop=stop)
finally:stop.set();thread.join(timeout=10)
