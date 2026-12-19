"""Each pod registers a unique restricted identity, then claims music jobs."""
import json
import os
from pathlib import Path
import tempfile
from _gbr_cloud.client import Client, origin
from _gbr_cloud.generation_worker import run

path=Path(os.environ['GBR_DEVICE_PATH'])
url=origin(os.environ['GBR_STUDIO_URL'])
if not path.exists():
    credentials=Client(url).request('/api/cloud/runpod/enrol',{'token':os.environ['GBR_RUNPOD_TOKEN'],'pod_id':os.environ['RUNPOD_POD_ID']})
    fd,tmp=tempfile.mkstemp(prefix='.device-',dir=path.parent)
    try:
        with os.fdopen(fd,'w') as out:json.dump({'url':url,**credentials},out)
        Path(tmp).replace(path)
    finally:Path(tmp).unlink(missing_ok=True)
else:
    if json.loads(path.read_text())['url']!=url:raise ValueError('Existing pod identity belongs to another Studio')
os.environ.pop('GBR_RUNPOD_TOKEN',None)
run(path,Path(os.environ['GBR_CACHE_PATH']),'http://127.0.0.1:8188')
