"""Video edits use the same saved project model and paired-machine processing queue."""
from copy import deepcopy
import json
from _gbr_render_policy import current_release_tempo
import uuid
from .codec import canonical,MAX_JSON
from .core import Conflict,now
from .images import dimensions
from _gbr_preparation.video_model import validate,FONTS,cycle_seconds,placements
from _gbr_preparation.project_model import projected_words


class Video:
    def __init__(self,studio):self.s=studio

    async def latest(self,gid):
        row=await self.s.one("SELECT id FROM processing_tasks WHERE generation_id=? AND kind='video_project' AND status='done' ORDER BY rowid DESC LIMIT 1",(gid,))
        return await self.s.task(row['id']) if row else None

    async def context(self,gid,audio_id=None,artwork_id=None):
        current=await self.s.project(gid);project=current['project']
        if not project['approved'] or any(w.get('estimated') for w in project['words'] if not w.get('omitted')):raise ValueError('Check and approve lyric timings before creating video')
        asset=await self.s.one("SELECT a.* FROM gbr_cloud_assets a WHERE id=? AND generation_id=? AND kind='master_candidate'",(audio_id,gid))
        if not asset:raise ValueError('Render and select the latest song master before creating video')
        task=await self.s.task(json.loads(asset['metadata_json']).get('processing_task_id'))
        if not task or task['status']!='done' or task['recipe'].get('song_project_id')!=current['revision_id'] or not current_release_tempo(current['project'],task['recipe']):raise ValueError('Select a master of the latest saved timeline')
        art=await self.s.one("SELECT a.*,o.key FROM gbr_cloud_assets a JOIN gbr_cloud_objects o ON o.sha256=a.sha256 WHERE id=? AND generation_id=? AND kind IN ('cover_artwork','album_artwork')",(artwork_id,gid))
        if not art:raise ValueError('Attach and select album artwork before creating video')
        meta=json.loads(art['metadata_json']);width,height=meta.get('width'),meta.get('height')
        if not width or not height:width,height=dimensions(await self.s.bucket.read(art['key'],14*1024**2))
        words=projected_words(project);duration=current['duration']
        if project.get('tempo'):
            words=(await self.s.sidecar(task['id'],'project_lyrics'))['words']
            duration=(await self.s.sidecar(task['id'],'project_lighting'))['duration']
        from .codec import sha
        return {'input_artifact_id':audio_id,'source_sha256':asset['sha256'],'artwork_id':artwork_id,'artwork_sha256':art['sha256'],
            'artwork_width':width,'artwork_height':height,'duration':duration,'words':words,
            'lyrics_sha256':sha(canonical(words).encode()),'song_project_id':current['revision_id'],'lyric_task_id':current['lyric_task_id']}

    async def jobs(self,gid):
        rows=await self.s.db.all("SELECT id,kind,status,created_at,started_at,completed_at,error,telemetry_json,recipe_json FROM processing_tasks WHERE generation_id=? AND kind IN ('video_clip','video_import','video_render','video_preview','video_export') ORDER BY rowid DESC LIMIT 100",(gid,))
        assets=await self.s.db.all('SELECT * FROM gbr_cloud_assets WHERE generation_id=?',(gid,))
        for row in rows:
            recipe=json.loads(row.pop('recipe_json'));row['zone_id']=recipe.get('zone_id')
            row['telemetry']=json.loads(row.pop('telemetry_json'));row['telemetry']['progress']=row['telemetry'].get('fraction')
            row['artifacts']=[{'id':a['id'],'kind':a['kind']} for a in assets if json.loads(a['metadata_json']).get('processing_task_id')==row['id']]
            if row['kind']=='video_import':row['kind']='video_clip'
            clip=next((a for a in assets if json.loads(a['metadata_json']).get('processing_task_id')==row['id'] and a['kind']=='video_clip'),None)
            if clip:row['telemetry']['video_duration']=json.loads(clip['metadata_json'])['video']['duration']
        return rows

    async def get(self,gid,audio_id=None,artwork_id=None):
        latest=await self.latest(gid);recipe=latest['recipe'] if latest else {};context=None;reason=None
        try:context=await self.context(gid,audio_id or recipe.get('input_artifact_id'),artwork_id or recipe.get('artwork_id'))
        except (ValueError,KeyError) as error:reason=str(error)
        devices=await self.s.devices()
        return {'eligible':not reason,'reason':reason,'context':context,'revision_id':latest['id'] if latest else None,
            'project':recipe.get('project') or validate({},1254,1254,context['duration'] if context else 1),
            'jobs':await self.jobs(gid),'options':{'fonts':FONTS,'ffmpeg':True,'cloud':True,'workers':[{'id':d['id'],'name':d['name']} for d in devices if d['online'] and 'video_generate' in d.get('capabilities',[])]},
            'stale':bool(context and latest and any(context[k]!=recipe.get(k) for k in ('source_sha256','artwork_sha256','lyrics_sha256'))),
            'versions':await self.s.db.all("SELECT id,created_at FROM processing_tasks WHERE generation_id=? AND kind='video_project' AND status='done' ORDER BY rowid DESC LIMIT 50",(gid,))}

    async def save(self,gid,body,internal=False):
        latest=await self.latest(gid);parent=latest['id'] if latest else None
        if body.get('parent_revision_id')!=parent:raise Conflict('Video changed elsewhere; reload before saving')
        context=await self.context(gid,body.get('input_artifact_id'),body.get('artwork_id'))
        project=validate(body.get('project'),context['artwork_width'],context['artwork_height'],context['duration'])
        previous={z['id']:z for z in latest['recipe']['project']['zones']} if latest else {}
        for zone in project['zones']:
            old=previous.get(zone['id'],{})
            if not internal and (zone['clip_task_id']!=old.get('clip_task_id') or zone['review']!=old.get('review','pending')):raise ValueError('Use clip import and review controls')
            if zone['clip_task_id']:
                task=await self.s.task(zone['clip_task_id'])
                if not task or task['generation_id']!=gid or task['kind'] not in {'video_clip','video_import'}:raise ValueError('Choose this recording’s clip')
                frozen=task['recipe'].get('video',task['recipe'])
                saved_zone=frozen.get('zone',{})
                if frozen.get('artwork_sha256')!=context['artwork_sha256'] or any(zone[k]!=saved_zone.get(k) for k in ('x','y','w','h','prompt','seconds','seed')):zone.update(clip_task_id=None,review='pending')
        frozen={**context,'project':project,'parent_revision_id':parent}
        if latest and all(canonical(frozen.get(k))==canonical(latest['recipe'].get(k)) for k in frozen if k!='parent_revision_id'):return await self.get(gid,context['input_artifact_id'],context['artwork_id'])
        identifier=uuid.uuid4().hex;stamp=now();encoded,ref=await self.s.encoded_recipe(frozen)
        try:
            await self.s.db.batch([("INSERT INTO gbr_cloud_guards SELECT CASE WHEN (SELECT id FROM processing_tasks WHERE generation_id=? AND kind='video_project' AND status='done' ORDER BY rowid DESC LIMIT 1) IS ? THEN 1 ELSE 0 END",(gid,parent)),
                ("INSERT INTO processing_tasks(id,generation_id,kind,status,fingerprint,recipe_json,input_sha256,created_at,completed_at) VALUES(?,?,'video_project','done',?,?,?,?,?)",(identifier,gid,identifier,encoded,context['source_sha256'],stamp,stamp)),*self.s.ref_statements(identifier,ref),('DELETE FROM gbr_cloud_guards',())])
        except Exception as exc:
            if 'CHECK constraint' in str(exc):raise Conflict('Video changed elsewhere; reload before saving') from exc
            raise
        return await self.get(gid,context['input_artifact_id'],context['artwork_id'])

    async def store(self,gid,latest,project):
        return await self.save(gid,{**latest['recipe'],'parent_revision_id':latest['id'],'project':project},True)

    async def queue_clip(self,gid,zone_id,body,imported=None):
        latest=await self.latest(gid)
        if not latest:raise ValueError('Save crop zones first')
        recipe=latest['recipe'];zone=next((z for z in recipe['project']['zones'] if z['id']==zone_id),None)
        if not zone:raise ValueError('Choose an existing crop zone')
        await self.context(gid,recipe['input_artifact_id'],recipe['artwork_id'])
        frozen={k:v for k,v in recipe.items() if k!='project'};frozen['zone']=deepcopy(zone)
        kind='video_import' if imported else 'video_clip'
        extra={'import_asset_id':imported} if imported else {'target_device_id':body.get('worker_id')}
        result=await self.s.enqueue(gid,kind,{'video':frozen,'zone_id':zone_id,**extra,'pickup':body.get('pickup','automatic'),'allow_low_power':body.get('allow_low_power') is True})
        project=deepcopy(recipe['project']);target=next(z for z in project['zones'] if z['id']==zone_id);target.update(clip_task_id=result['id'],review='pending')
        return await self.store(gid,latest,project)

    async def review(self,gid,zid,approved):
        latest=await self.latest(gid)
        if not latest:raise ValueError('Save crop zones first')
        project=deepcopy(latest['recipe']['project']);zone=next((z for z in project['zones'] if z['id']==zid),None)
        if not zone:raise ValueError('Choose a zone')
        task=await self.s.task(zone.get('clip_task_id'))
        if not task or task['status']!='done':raise ValueError('Wait for the clip to finish before reviewing')
        zone['review']='approved' if approved else 'rejected'
        return await self.store(gid,latest,project)

    async def render(self,gid,body):
        latest=await self.latest(gid)
        if not latest:raise ValueError('Save the video project first')
        recipe=deepcopy(latest['recipe']);project=recipe['project']
        await self.context(gid,recipe['input_artifact_id'],recipe['artwork_id'])
        recipe['clips']={}
        for zone in project['zones']:
            if zone['review']!='approved' or not zone['clip_task_id']:raise ValueError('Approve every crop zone before rendering')
            task=await self.s.task(zone['clip_task_id'])
            asset=next((a for a in task['artifacts'] if a['kind']=='video_clip'),None) if task and task['status']=='done' else None
            if not asset:raise ValueError('An approved clip is unavailable')
            row=await self.s.one('SELECT metadata_json FROM gbr_cloud_assets WHERE id=?',(asset['id'],))
            recipe['clips'][zone['id']]={**json.loads(row['metadata_json'])['video'],'artifact_id':asset['id'],'sha256':asset['sha256']}
        placements(project,{k:v['duration'] for k,v in recipe['clips'].items()},recipe['duration'])
        preview=body.get('preview') is True;zid=body.get('zone_id')
        if zid and zid not in recipe['clips']:raise ValueError('Choose an approved crop to export')
        if preview:
            from _gbr_preparation.video_model import number
            recipe.update(start=number(body.get('start',0),0,recipe['duration'],'preview start'),seconds=number(body.get('seconds',10),1,30,'preview duration'))
        if zid:recipe['zone_id']=zid
        recipe['video_revision_id']=latest['id']
        return await self.s.enqueue(gid,'video_export' if zid else 'video_preview' if preview else 'video_render',{'video':recipe,'pickup':body.get('pickup','automatic'),'allow_low_power':body.get('allow_low_power') is True})
