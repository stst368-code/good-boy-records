"""Paired-machine migration driver. The plan remains private and local."""
import json
import time
from .client import CloudError
from .codec import canonical,sha

def run(client,path,apply=False,status=False):
    entries=json.loads(path.read_text(encoding='utf-8'))['entries']
    plan=sha(canonical(sorted(entries,key=lambda e:e['source']['input_id'])).encode())
    prefix='/api/cloud/lyric-migration'
    if not apply and not status:
        for i in range(0,len(entries),4):
            for attempt in range(3):
                try:
                    client.request(prefix+'/stage',{'plan':plan,'entries':entries[i:i+4]})
                    break
                except (CloudError,OSError) as exc:
                    if attempt==2 or isinstance(exc,CloudError) and exc.status not in (408,429,500,502,503,504):raise
                    time.sleep(2+attempt*3)
            print(f'Verified {min(i+4,len(entries))}/{len(entries)}',flush=True)
    preview=client.request(prefix+'/preview',{'plan':plan})
    print(json.dumps(preview,indent=2))
    if preview.get('issues'):return 1
    if apply:
        result=client.request(prefix+'/apply',{'plan':plan})
        print(json.dumps(result,indent=2))
        return int(bool(result.get('publication_warning')))
    return 0
