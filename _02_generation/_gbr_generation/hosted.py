"""Submit validated desktop selections to the same queue used by Cloud Studio."""
from copy import deepcopy

from _gbr_cloud.client import Client
from _gbr_cloud.codec import canonical, sha
from _gbr_cloud.hosted_inputs import DEFAULTS
from _gbr_lyrics import language_value


def writing_source(document,song,variant,title):
    fields=document.values
    return {'song_id':str(song),'variant_id':str(variant),'title':fields.get('title') or title,
            'lyrics':fields.get('lyrics') or '', 'caption':fields.get('caption') or '',
            'cluster':fields.get('cluster') or '',
            'style':fields.get('style') or fields.get('style_primary') or fields.get('genre') or '',
            'language':language_value(fields.get('language'),fields.get('lyrics') or ''),
            'parameters':{key:fields[key] for key in DEFAULTS if key in fields},
            'yaml':document.raw.decode('utf-8')}


class HostedSubmission:
    cursor=0

    def __init__(self,client,identifier,shared_seeds):
        self.client,self.identifier=client,identifier
        self.shared_seeds=shared_seeds
        self.groups=[]
        self.issues=[]

    def begin(self,context,total,skipped):
        if total>500:
            raise ValueError('Submit up to 500 pending hosted takes at a time')
        self.issues.extend({'path':path,'error':'No selected caption matches this track'} for path in skipped)

    def input(self,record,index):
        if not record.ready:
            self.issues.append(record.summary())
            return
        controls={name:record.effective[name] for name in DEFAULTS if name in record.effective}
        if self.shared_seeds:
            for key in ('encoder_seed','sampler_seed'):
                if controls.get(key,'auto')=='auto':
                    controls[key]=str(int(sha((self.identifier+key).encode())[:16],16))
        source=writing_source(record.document,record.item.song_id,record.item.variant_id,record.item.path.stem)
        # Preserve the resolved captions, sampler combinations and the original YAML snapshot.
        source.update({key:record.effective[key] for key in ('caption','cluster','style') if key in record.effective})
        if self.groups and self.groups[-1]['source']==source and self.groups[-1]['parameters']==controls and self.groups[-1]['repetitions']<100:
            self.groups[-1]['repetitions']+=1
        else:
            self.groups.append({'source':source,'parameters':controls,'repetitions':1})

    def finish(self):
        if not self.groups:
            from .planner import BatchRejected
            raise BatchRejected('No valid recipes were available for hosted generation',self.issues)
        ids=[];queued=0
        for index,group in enumerate(self.groups):
            result=self.client.request('/api/cloud-generation/device-batches',{
                **group,'id':sha((self.identifier+'/'+str(index)).encode())[:32],
            })
            ids.append(result['id']);queued+=result['takes']
        return {'id':self.identifier,'batches':ids,'queued':queued,'invalid':len(self.issues),
                'issues':self.issues[:30],'url':self.client.url+'/#generation'}


def submit(service,request):
    if not service.cloud_device.is_file():
        raise ValueError('Pair this desktop with Cloud Studio before submitting hosted generation')
    if request.get('purpose')!='production':
        raise ValueError('Choose production for hosted generation')
    client=Client.load(service.cloud_device)
    health=client.request('/api/cloud/health')
    if not health.get('paired') or not health.get('hosted_generation'):
        raise ValueError('Update Cloud Studio and pair this desktop before submitting hosted generation')
    identifier=request.get('submission_key')
    if not identifier:raise ValueError('Hosted generation needs a stable submission key')
    data={**deepcopy(request),'_plan_seed':identifier,'cloud_review':False,'worker_id':'auto'}
    consumer=HostedSubmission(client,identifier,(data.get('experiments') or {}).get('seed_policy')=='shared')
    return service.preview(data,consumer=consumer,hosted=True)
