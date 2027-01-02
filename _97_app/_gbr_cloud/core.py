"""Cloud project operations; no FFmpeg, subprocess, model loading or compute rental."""
import base64
from copy import deepcopy
from datetime import datetime,timezone
import hashlib
import json
import math
import secrets
import time
import uuid

from .codec import canonical,sha,pack,unpack,put_json,get_json,MAX_JSON
from _gbr_genre_roots import hydrated_genres, normalize_genres
from _gbr_render_policy import RELEASE_TEMPO_VERSION,current_release_tempo,assess,assign_requests,job_priority,requirements,pickup,KINDS
from _gbr_preparation.project_model import validate,duration
from _gbr_preparation.mastering import preset_catalogue


def now():return datetime.now(timezone.utc).isoformat(timespec='milliseconds')


class Conflict(ValueError):pass


class CloudStudio:
    def __init__(self,db,bucket,public=None):self.db,self.bucket,self.public=db,bucket,public

    async def one(self,sql,args=()):
        rows=await self.db.all(sql,args)
        return rows[0] if rows else None

    async def hydrate(self,table,row):
        if row is None:return None
        row=dict(row);rid=row.pop('__rid',None)
        if rid is None:return row
        refs=await self.db.all('SELECT column_name,reference_json FROM _gbr_payload_refs WHERE table_name=? AND row_id=?',(table,rid))
        for item in refs:
            column=item['column_name']
            if column in row:
                ref=json.loads(item['reference_json'])
                decoded=unpack(await self.bucket.read(ref['key'],MAX_JSON),ref)
                row[column]=hydrated_genres(column,decoded)
        return row

    async def task(self,identifier):
        row=await self.one('SELECT rowid __rid,* FROM processing_tasks WHERE id=?',(identifier,))
        row=await self.hydrate('processing_tasks',row)
        if row:
            row['recipe']=json.loads(row.pop('recipe_json'))
            row['telemetry']=json.loads(row.pop('telemetry_json') or '{}')
            row['artifacts']=await self.db.all('SELECT a.id,a.kind,a.sha256,o.size_bytes size,1 available FROM gbr_cloud_assets a JOIN gbr_cloud_objects o ON o.sha256=a.sha256 WHERE json_extract(a.metadata_json,\'$.processing_task_id\')=?',(identifier,))
        return row

    async def manifest(self,gid):
        row=await self.one('SELECT * FROM gbr_cloud_projects WHERE generation_id=?',(gid,))
        if not row or not row['manifest_key']:raise KeyError('Recording has not finished uploading from its source machine')
        return row,normalize_genres(await get_json(self.bucket,json.loads(row['manifest_key'])))

    async def update_manifest(self,gid,head,document,extra=()):
        ref=await put_json(self.bucket,document)
        try:
            await self.db.batch([('INSERT INTO gbr_cloud_guards SELECT CASE WHEN EXISTS(SELECT 1 FROM gbr_cloud_projects WHERE generation_id=? AND manifest_key=?) AND NOT EXISTS(SELECT 1 FROM processing_tasks t JOIN gbr_cloud_dispatch d ON d.task_id=t.id WHERE t.generation_id=? AND d.publishing=1 AND d.lease_until>?) THEN 1 ELSE 0 END',(gid,head['manifest_key'],gid,time.time())),
                *extra,('UPDATE gbr_cloud_projects SET manifest_key=?,updated_at=? WHERE generation_id=?',(canonical(ref),now(),gid)),('DELETE FROM gbr_cloud_guards',())])
        except Exception as exc:
            if 'CHECK constraint' in str(exc):raise Conflict('Recording metadata changed elsewhere; reload before saving') from exc
            raise

    async def sidecar(self,task_id,kind):
        asset=await self.one('SELECT o.key FROM gbr_cloud_assets a JOIN gbr_cloud_objects o ON o.sha256=a.sha256 WHERE json_extract(a.metadata_json,\'$.processing_task_id\')=? AND a.kind=?',(task_id,kind))
        if not asset:raise KeyError('Processing sidecar is unavailable')
        return json.loads(await self.bucket.read(asset['key'],MAX_JSON))

    async def alignment(self,gid,language=None,identifier=None):
        from _gbr_alignment import alignment_result
        current=await self.project(gid)
        rows=await self.db.all("SELECT id FROM processing_tasks WHERE generation_id=? AND kind='lyric_alignment' AND status='done' AND input_sha256=? AND COALESCE(json_extract(recipe_json,'$.stems_only'),0)=0 ORDER BY rowid DESC LIMIT 25",(gid,current['source_sha256']))
        for row_index,row in enumerate(rows):
            if identifier and row['id']!=identifier:continue
            task=await self.task(row['id'])
            if task['recipe'].get('stems_only'):continue
            if language and task['recipe'].get('language')!=language:continue
            try:data=await self.sidecar(row['id'],'lyric_alignment')
            except KeyError:continue
            if data.get('source_sha256')!=current['source_sha256']:continue
            expected=task['recipe'].get('song_project',{}).get('words') or task['recipe'].get('words') or current['project']['words']
            data=alignment_result(data,expected,current['source_duration'])
            # Refinement runs only forced alignment, not transcription. Preserve
            # the original recognition evidence with explicit provenance.
            if not data.get('recognition'):
                for earlier in rows[row_index+1:]:
                    old_task=await self.task(earlier['id'])
                    if old_task['recipe'].get('language')!=task['recipe'].get('language'):continue
                    try:old=await self.sidecar(earlier['id'],'lyric_alignment')
                    except KeyError:continue
                    if old.get('source_sha256')!=current['source_sha256'] or not old.get('recognition'):continue
                    data={**data,'recognition':old['recognition'],'unmatched_recognition':old.get('unmatched_recognition',[]),
                          'recognition_source_task_id':earlier['id']}
                    break
            return {**data,'duration':current['source_duration'],'lyric_task_id':row['id'],'lyrics_sha256':current['lyrics_sha256'],
                'alignment_warnings':data.get('refinement',{}).get('warnings',[])}
        raise ValueError('No completed alignment is available for this audio and language. Check Activity.')

    async def alignment_review(self,gid,revision=None):
        from _gbr_alignment_study import export_review
        song=await self.project(gid,revision)
        identifier=song['project'].get('alignment_task_id') or song['lyric_task_id']
        if not identifier:raise ValueError('Load an automatic alignment and save a version before exporting the comparison')
        automatic=await self.alignment(gid,identifier=identifier)
        task=await self.task(identifier)
        snapshot=task['recipe'].get('alignment_yaml')
        return {**export_review(song,automatic,snapshot),'yaml_frozen_at_alignment':snapshot is not None}

    async def track_censor_rules(self, gid, edit=None):
        from _gbr_preparation.track_censorship import SONG_ID, READ_RULES, rule_prefix, rule_bounds, phrases, edit_rule, confirm_edit
        prefix=rule_prefix(await self.one(SONG_ID,(gid,)))
        if edit is not None:
            term, statement=edit_rule(prefix,edit)
            await self.db.batch([statement])
        rules=phrases(await self.db.all(READ_RULES,rule_bounds(prefix)))
        return confirm_edit(edit,term,rules) if edit is not None else rules

    async def project(self,gid,revision=None):
        head,manifest=await self.manifest(gid)
        identifier=revision or head['head_id']
        if identifier:
            task=await self.task(identifier)
            if not task or task['generation_id']!=gid or task['kind']!='song_project':raise KeyError('Project version not found')
            recipe=task['recipe'];document=recipe['project']
        else:
            recipe=manifest['song'];document=recipe['project']
        versions=await self.db.all("SELECT id,created_at,json_extract(recipe_json,'$.label') label FROM processing_tasks WHERE generation_id=? AND kind='song_project' AND status='done' ORDER BY rowid DESC LIMIT 100",(gid,))
        return {'revision_id':identifier,'source_sha256':head['source_sha256'],'source_duration':json.loads(head['source_json'])['duration'],
                'source_artifact_id':recipe.get('input_artifact_id'),'lyrics_sha256':recipe.get('lyrics_sha256'),
                'lyric_task_id':recipe.get('lyric_task_id'),'project':document,'timeline_audio_edits':True,'release_tempo_supported':True,'release_tempo_version':RELEASE_TEMPO_VERSION,
                'artwork_layers_supported':True,'alignment_study_supported':True,
                'duration':duration(document),'versions':versions}

    async def encoded_recipe(self,value):
        raw=canonical(value)
        if len(raw.encode())<=16000:return raw,None
        ref=await put_json(self.bucket,value)
        summary={k:value[k] for k in ['version','label','song_project_id','input_artifact_id','lyrics_sha256','language','start','seconds','source_duration','parent_revision_id','mix','stems_only','zone_id','import_asset_id','target_device_id','published_visibility','tempo_render_version'] if k in value}
        return canonical({**summary,'payload':ref}),ref

    def ref_statements(self,identifier,ref):
        if not ref:return []
        return [('INSERT INTO _gbr_payload_refs(table_name,row_id,column_name,reference_json) SELECT \'processing_tasks\',rowid,\'recipe_json\',? FROM processing_tasks WHERE id=?',(canonical(ref),identifier))]

    async def save_project(self,gid,body,*,scoped=False):
        head,manifest=await self.manifest(gid);current=await self.project(gid)
        if body.get('parent_revision_id')!=current['revision_id']:raise Conflict('This song was saved elsewhere. Reload its latest version before saving')
        if body.get('source_sha256')!=head['source_sha256'] or body.get('input_artifact_id')!=current['source_artifact_id']:
            raise Conflict('The working audio changed. Reload this recording')
        clean=validate(body.get('project'),current['source_duration'],current['project']['words'])
        alignment=clean.get('alignment_task_id')
        if alignment and not await self.one("SELECT 1 FROM processing_tasks WHERE id=? AND generation_id=? AND input_sha256=? AND kind='lyric_alignment' AND status='done' AND coalesce(json_extract(recipe_json,'$.stems_only'),0)=0",(alignment,gid,head['source_sha256'])):
            raise ValueError('Choose a completed alignment of this recording')
        art=clean.get('artwork_id')
        if art and not await self.one("SELECT 1 FROM gbr_cloud_assets WHERE id=? AND generation_id=? AND kind IN ('album_artwork','cover_artwork')",(art,gid)):
            raise ValueError('Choose artwork belonging to this recording')
        for role,identifier in clean.get('artwork_layers',{}).items():
            if not await self.one("SELECT 1 FROM gbr_cloud_assets WHERE id=? AND generation_id=? AND kind='artwork_layer' AND json_extract(metadata_json,'$.layer_role')=?",(identifier,gid,role)):
                raise ValueError('Choose a matching background, middle or foreground layer belonging to this recording')
        clips={}
        sound_ids={sound['clip_id'] for sound in clean['sounds']}
        if scoped and sound_ids-{sound['clip_id'] for sound in current['project']['sounds']}:
            raise ValueError('Choose sounds already attached to this recording')
        for identifier in sound_ids:
            clip=await self.one("SELECT * FROM gbr_cloud_assets WHERE id=? AND kind='sound_clip'",(identifier,))
            if not clip:raise ValueError('Sound clip is unavailable')
            clips[identifier]=clip['sha256'];meta=json.loads(clip['metadata_json'])
            if any(s['trim']+s['duration']>meta['duration']+.001 for s in clean['sounds'] if s['clip_id']==identifier):raise ValueError('Sound trim exceeds the imported clip')
        if clean.get('stem_task_id'):
            stem=await self.task(clean['stem_task_id'])
            if not stem or stem['generation_id']!=gid or stem['input_sha256']!=head['source_sha256'] or not {'stem_vocals','stem_accompaniment'}<={a['kind'] for a in stem['artifacts']}:
                raise ValueError('Separated stems are unavailable for this audio')
        if canonical(clean)==canonical(current['project']) and current['revision_id']:return current
        identifier=uuid.uuid4().hex;created=now()
        recipe={'version':1,'project':clean,'source_duration':current['source_duration'],
                'input_artifact_id':current['source_artifact_id'],'parent_revision_id':current['revision_id'],
                'lyrics_sha256':current['lyrics_sha256'],'lyric_task_id':current['lyric_task_id'],
                'clip_hashes':clips,'label':str(body.get('label') or 'Song edit')[:160]}
        encoded,ref=await self.encoded_recipe(recipe)
        # The CHECK guard is inside D1's atomic batch: a competing save rolls back everything.
        sql=[('INSERT INTO gbr_cloud_guards SELECT CASE WHEN EXISTS(SELECT 1 FROM gbr_cloud_projects WHERE generation_id=? AND head_id IS ?) AND NOT EXISTS(SELECT 1 FROM processing_tasks t JOIN gbr_cloud_dispatch d ON d.task_id=t.id WHERE t.generation_id=? AND d.publishing=1 AND d.lease_until>?) THEN 1 ELSE 0 END',(gid,current['revision_id'],gid,time.time())),
             ("INSERT INTO processing_tasks(id,generation_id,kind,status,fingerprint,recipe_json,input_sha256,created_at,completed_at) VALUES(?,?,'song_project','done',?,?,?,?,?)",(identifier,gid,identifier,encoded,head['source_sha256'],created,created)),
             *self.ref_statements(identifier,ref),
             ('UPDATE gbr_cloud_projects SET head_id=?,updated_at=? WHERE generation_id=?',(identifier,created,gid)),
             ('DELETE FROM gbr_cloud_guards',())]
        try:await self.db.batch(sql)
        except Exception as exc:
            if 'CHECK constraint' in str(exc):raise Conflict('This song was saved elsewhere. Reload its latest version before saving') from exc
            raise
        result=await self.project(gid)
        try:result['reused_master_id']=await self.reuse_audio(gid,identifier)
        except (KeyError,ValueError):result['reused_master_id']=None
        return result

    async def reuse_audio(self,gid,revision):
        from _gbr_preparation.project_annotations import audio_key,annotations
        saved=await self.task(revision);recipe=saved['recipe'];project=recipe['project']
        signature=audio_key(project,saved['input_sha256'],recipe.get('clip_hashes',{}))
        candidates=await self.db.all("SELECT id FROM processing_tasks WHERE generation_id=? AND kind='mix_master' AND status='done' AND input_sha256=? AND COALESCE(json_extract(recipe_json,'$.stems_only'),0)=0 ORDER BY rowid DESC LIMIT 25",(gid,saved['input_sha256']))
        for candidate in candidates:
            task=await self.task(candidate['id']);old=task['recipe']
            if not old.get('song_project') or not current_release_tempo(project,old):continue
            hashes=old.get('clip_hashes') or {key:value['sha256'] for key,value in old.get('clips',{}).items()}
            if signature!=audio_key(old['song_project'],saved['input_sha256'],hashes):continue
            master=next((a for a in task['artifacts'] if a['kind']=='master_candidate'),None)
            if not master:continue
            try:features=await self.sidecar(task['id'],'project_visuals')
            except KeyError:continue
            if features.get('source_sha256')!=master['sha256']:continue
            lyrics,lights=annotations(project,master['sha256'],revision,features,duration(project))
            identifier=uuid.uuid4().hex;stamp=now()
            outputs=[('master_candidate',master['sha256'])]
            for kind,value in [('project_lyrics',lyrics),('project_lighting',lights),('project_visuals',features)]:
                raw=canonical(value).encode();digest=sha(raw);key='gbr/studio/objects/'+digest[:2]+'/'+digest
                await self.bucket.put(key,raw,'application/json');await self.register_object(digest,key,len(raw),'application/json');outputs.append((kind,digest))
            frozen={**old,'song_project':project,'song_project_id':revision,'clip_hashes':recipe.get('clip_hashes',{}),'reused_master_id':master['id']}
            encoded,ref=await self.encoded_recipe(frozen)
            sql=[("INSERT INTO processing_tasks(id,generation_id,kind,status,fingerprint,recipe_json,input_sha256,created_at,completed_at,telemetry_json) VALUES(?,?,'mix_master','done',?,?,?,?,?,?)",(identifier,gid,identifier,encoded,saved['input_sha256'],stamp,stamp,canonical({'phase':'complete','message':'Existing audio reused; lyric and light annotations updated','audio_reused':True}))),
                *self.ref_statements(identifier,ref),('INSERT INTO gbr_cloud_dispatch(task_id,revision_id,pickup,request_json) VALUES(?,?,\'manual\',\'{}\')',(identifier,revision))]
            for index,(kind,digest) in enumerate(outputs):
                obj=await self.one('SELECT * FROM gbr_cloud_objects WHERE sha256=?',(digest,));aid=identifier+'-'+str(index)
                meta=canonical({'processing_task_id':identifier,'source_generation_id':gid})
                sql.extend([('INSERT INTO gbr_cloud_assets VALUES(?,?,?,?,?)',(aid,gid,kind,digest,meta)),
                    ('INSERT INTO generation_artifacts VALUES(?,NULL,?,?,?,?,NULL,?)',(aid,kind,digest,'r2://gbr-studio-data/'+obj['key'],obj['size_bytes'],meta))])
            await self.db.batch(sql)
            return identifier+'-0'
        return None

    async def projects(self,focused=None,published=False,flagged_only=True,*,member=None,reviewer=None,bookmark_filter='any',focused_only=False,paged=False,search='',order='az',age=0,page_cursor='',limit=60):
        from .review_ledger import FULL_RATING_SQL
        from .identity_sql import joins
        from .library_page import recording_day, modified_date
        generation_day=recording_day("g","identity_meta")
        modified=modified_date(generation_day,"c.updated_at","p.updated_at",
            "(SELECT max(updated_at) FROM gbr_cloud_take_reviews rr WHERE rr.generation_id=g.id)",
            "(SELECT max(created_at) FROM reviews rr WHERE rr.audio_id=g.audio_id)")
        identity_join,identity=joins(take='identity_take',m='identity_meta')
        query=f'''SELECT g.id generation_id,g.audio_id,s.title,{identity['catalogue_title']} catalogue_title,{identity['variant_key']} variant_key,{identity['variant_name']} variant_name,coalesce(json_extract(CASE WHEN json_valid(identity_variant.metadata_json) THEN identity_variant.metadata_json ELSE '{{}}' END,'$.do_not_release'),0) do_not_release,{identity['caption_root']} caption_root,{identity['caption_style']} caption_style,
            EXISTS(SELECT 1 FROM gbr_recording_opus x WHERE x.generation_id=g.id AND c.source_asset='') compressed_archive,
            (SELECT json_group_array(display_name) FROM gbr_catalogue_bookmarks b WHERE b.generation_id=g.id AND (? IS NULL OR b.reviewer=?)) bookmark_reviewers,
            EXISTS(SELECT 1 FROM gbr_catalogue_bookmarks b WHERE b.generation_id=g.id AND b.reviewer=?) mine_bookmark,a.duration,strftime('%Y-%m-%dT%H:%M:%fZ',{generation_day}) generation_timestamp,g.created_at,{modified} modified_at,coalesce(p.status,'not_selected') status,EXISTS(SELECT 1 FROM gbr_cloud_pending_publish pp WHERE pp.generation_id=g.id) publish_pending,c.updated_at,c.source_json,c.manifest_key
            ,(SELECT a.id FROM gbr_cloud_assets a WHERE a.generation_id=g.id AND a.kind IN ('cover_artwork','album_artwork') ORDER BY a.rowid DESC LIMIT 1) cover_asset_id
            ,(SELECT json_extract(t.recipe_json,'$.track.artwork_url') FROM processing_tasks t WHERE t.generation_id=g.id AND t.kind='release_prepare' AND t.status='done' ORDER BY t.rowid DESC LIMIT 1) published_artwork_url
            ,(SELECT json_extract(t.recipe_json,'$.display_name') FROM processing_tasks t WHERE t.generation_id=g.id AND t.kind='recording_metadata' AND t.status='done' ORDER BY t.rowid DESC LIMIT 1) display_name
            ,(SELECT t.id FROM processing_tasks t WHERE t.generation_id=g.id AND t.kind='release_prepare' AND t.status='done' ORDER BY t.completed_at DESC,t.rowid DESC LIMIT 1) published_task_id
            ,(SELECT coalesce(json_extract(t.recipe_json,'$.release_options.visibility'),json_extract(t.recipe_json,'$.published_visibility'),json_extract(t.recipe_json,'$.track.visibility'),json_extract(t.recipe_json,'$.options.visibility')) FROM processing_tasks t WHERE t.generation_id=g.id AND t.kind='release_prepare' AND t.status='done' ORDER BY t.completed_at DESC,t.rowid DESC LIMIT 1) published_visibility
            FROM generations g JOIN songs s ON s.id=g.song_id
            JOIN audio a ON a.id=g.audio_id LEFT JOIN publishing_selection p ON p.generation_id=g.id
            LEFT JOIN gbr_cloud_projects c ON c.generation_id=g.id LEFT JOIN gbr_cloud_review_takes identity_take ON identity_take.generation_id=g.id LEFT JOIN generation_metadata identity_meta ON identity_meta.generation_id=g.id {identity_join}
            WHERE NOT EXISTS(SELECT 1 FROM gbr_cloud_research_results research WHERE research.generation_id=g.id)
              AND (p.status IN ('selected','published') OR (coalesce(p.status,'not_selected')='not_selected' AND EXISTS(SELECT 1 FROM gbr_cloud_pending_publish pp WHERE pp.generation_id=g.id)) OR (?=0 AND
                (json_extract(c.source_json,'$.recording.bookmarked')=1 OR EXISTS(SELECT 1 FROM gbr_catalogue_bookmarks b WHERE b.generation_id=g.id AND (? IS NULL OR b.reviewer=?)) OR (g.id=? AND c.manifest_key<>''))
                AND (c.head_id IS NOT NULL OR {FULL_RATING_SQL} OR NOT EXISTS(
                    SELECT 1 FROM gbr_cloud_review_takes take WHERE take.generation_id=g.id))))
              AND (? IS NULL OR EXISTS(SELECT 1 FROM gbr_cloud_review_takes t JOIN gbr_cloud_member_tracks m ON m.song_key=t.song_key
                    WHERE t.generation_id=g.id AND t.shared=1 AND m.username=?))
            '''
        args=(member,member,reviewer,flagged_only,member,member,focused,member,member)
        if focused_only:
            if not focused:raise ValueError('Choose a focused recording')
            query+=' AND g.id=?';args+= (focused,)
        next_cursor=None
        if paged:
            from .release_catalogue import paged_query
            if focused_only:raise ValueError('Choose focused detail or catalogue paging')
            query,args,limit=paged_query(query,args,published,bookmark_filter,search,order,age,page_cursor,limit)
            rows=await self.db.all(query,args)
            if len(rows)>limit:
                from .release_catalogue import cursor_for
                rows=rows[:limit];next_cursor=cursor_for(order,rows[-1])
            for r in rows:
                for key in ('sort_value','effective_title','event_day','modified_day'):r.pop(key,None)
        else:rows=await self.db.all(query+' ORDER BY c.updated_at DESC,g.id',args)
        result=[]
        detailed=focused if any(r['generation_id']==focused for r in rows) else next((r['generation_id'] for r in rows if (r['status']=='published')==published),None)
        for row in rows:
            if published and row['status']!='published':continue
            if not published and row['status']=='published':continue
            raw=row.pop('source_json');info=json.loads(raw) if raw else {};summary=info.get('recording') or {}
            ready=bool(row.pop('manifest_key')) and not row['compressed_archive']
            value={**row,**summary,'status':row['status'],'publish_pending':bool(row['publish_pending']),'generation_timestamp':row['generation_timestamp'],'modified_at':row['modified_at'],'ready':ready,'completed':row['status']=='published','tasks':[], 'masters':[],'artworks':[]}
            if not ready:
                value['yaml_error']='Compressed reference: use Remix to regenerate the FLAC' if row['compressed_archive'] else 'Waiting for the source computer to upload this recording and its preparation files'
                value['promotion']={'status':'waiting for source upload'}
            value['bookmark_reviewers']=json.loads(row['bookmark_reviewers'])
            value['bookmarked']=bool(value.get('bookmarked') or value['bookmark_reviewers'])
            if bookmark_filter=='mine' and not row['mine_bookmark']:continue
            if bookmark_filter=='all' and not value['bookmarked']:continue
            if row.get('catalogue_title'):value['title']=row['catalogue_title']
            elif row.get('display_name'):value['title']=row['display_name']
            if row.get('variant_key'):value['variant_id']=row['variant_key']
            if row.get('caption_root'):value.update(cluster=row['caption_root'],style=row['caption_style'])
            if ready and not paged and detailed==row['generation_id']:
                if published and row['published_task_id'] and not row['published_visibility']:
                    release=await self.task(row['published_task_id'])
                    value['published_visibility']=release['recipe'].get('release_options',{}).get('visibility')
                _,manifest=await self.manifest(row['generation_id'])
                tasks=await self.db.all("SELECT t.* FROM processing_tasks t JOIN gbr_cloud_dispatch d ON d.task_id=t.id WHERE t.generation_id=? ORDER BY t.rowid DESC LIMIT 50",(row['generation_id'],))
                assets=await self.db.all('SELECT * FROM gbr_cloud_assets WHERE generation_id=?',(row['generation_id'],))
                value['tasks']=deepcopy(manifest.get('task_summaries',[]))
                for task in tasks:
                    task['recipe']=json.loads(task.pop('recipe_json'));task['telemetry']=json.loads(task.pop('telemetry_json'))
                    task['artifacts']=[{'id':a['id'],'kind':a['kind'],'sha256':a['sha256'],'available':True} for a in assets if json.loads(a['metadata_json']).get('processing_task_id')==task['id']]
                    value['tasks']=[t for t in value['tasks'] if t['id']!=task['id']]+[task]
                for task in value['tasks']:
                    task.setdefault('telemetry',{});task.setdefault('recipe',{});task.setdefault('artifacts',[])
                value['tasks'].sort(key=lambda t:t.get('created_at',''),reverse=True)
                value['masters']=[{'id':a['id'],'created_at':row['updated_at']} for a in assets if a['kind']=='master_candidate']
                value['artworks']=[{'id':a['id'],'created_at':row['updated_at']} for a in assets if a['kind'] in {'cover_artwork','album_artwork'}]
            result.append(value)
        return {'enabled':True,'projects':result,'ffmpeg':True,'cloud':True,'reference_root':'','worker_root':'',**({'next_cursor':next_cursor} if paged else {})}

    async def select_recording(self,gid,value):
        if await self.one('SELECT 1 FROM gbr_cloud_research_results WHERE generation_id=?',(gid,)):
            raise ValueError('Research recordings cannot enter distribution')
        # Source selection remains a private publication flag until a release job succeeds.
        if not await self.one('SELECT 1 FROM gbr_cloud_projects WHERE generation_id=?',(gid,)):
            raise KeyError('Recording is unavailable')
        status=value.get('status')
        if status not in ('selected','not_selected'):raise ValueError('Choose selected or not selected')
        expected=value.get('expected_status')
        if expected is not None and expected not in ('selected','not_selected'):raise ValueError('Invalid expected publishing status')
        if status=='selected':
            current=await self.one('SELECT status FROM publishing_selection WHERE generation_id=?',(gid,))
            if not current or current['status'] not in ('selected','published'):
                from .review_ledger import require_full_rating
                await require_full_rating(self,gid)
        compare_stamp='expected_updated_at' in value;stamp=now()
        result=await self.one("""INSERT INTO publishing_selection(generation_id,status,selected_at,updated_at)
            SELECT ?,?,CASE WHEN ?='selected' THEN ? END,?
            WHERE (? IS NULL OR coalesce((SELECT status FROM publishing_selection WHERE generation_id=?),'not_selected')=?)
              AND (?=0 OR (SELECT updated_at FROM publishing_selection WHERE generation_id=?) IS ?)
            ON CONFLICT(generation_id) DO UPDATE SET status=excluded.status,updated_at=excluded.updated_at,
              selected_at=coalesce(publishing_selection.selected_at,excluded.selected_at)
            WHERE publishing_selection.status NOT IN ('published',excluded.status)
            RETURNING status""",(gid,status,status,stamp,stamp,expected,gid,expected,compare_stamp,gid,value.get('expected_updated_at')))
        if not result and (expected is not None or compare_stamp):
            result=await self.one('SELECT status FROM publishing_selection WHERE generation_id=?',(gid,))
            if not result or result['status']!=status:raise Conflict('Publishing status changed elsewhere. Refresh the recording before retrying.')
        return {'updated':True}

    async def enqueue(self,gid,kind,body,*,expected_revision=None):
        if await self.one('SELECT 1 FROM gbr_cloud_research_results WHERE generation_id=?',(gid,)):
            raise ValueError('Research recordings use the dedicated research workflow')
        if await self.one("SELECT 1 FROM gbr_recording_opus x JOIN gbr_cloud_projects c USING(generation_id) WHERE x.generation_id=? AND c.source_asset=''",(gid,)):
            raise Conflict('This recording is a compressed reference. Regenerate or restore the original FLAC before processing.')
        head,manifest=await self.manifest(gid);project=await self.project(gid)
        revision=body.get('song_project_id') or project['revision_id']
        if revision!=project['revision_id'] or (expected_revision is not None and revision!=expected_revision):
            raise Conflict('Save and render the latest project version')
        if kind not in KINDS:raise ValueError('Unknown processing operation')
        if kind=='release_prepare' and body.get('release_options'):
            from .release_restriction import require_release_allowed
            await require_release_allowed(self,gid,body['release_options'].get('metadata'))
        mode=pickup(body.get('pickup','automatic'))
        # A fixed saved revision is required; later edits never alter this request.
        if revision is None:raise ValueError('Save a project version before requesting processing')
        if kind=='mix_preview':
            from _gbr_preparation.project_model import number
            number(body.get('start',0),0,project['duration'],'preview start')
            number(body.get('seconds',30),1,60,'preview length')
        if kind=='lyric_alignment':
            from _gbr_alignment_study import window_seconds
            body={**body,'language':project['project']['language'],
                  'alignment_window_seconds':window_seconds(body.get('alignment_window_seconds',24)),
                  'alignment_yaml':manifest.get('yaml',{}).get('yaml')}
            if 'stems_only' in body:
                if not isinstance(body['stems_only'],bool):raise ValueError('Invalid separation mode')
                if body['stems_only']:body.update(refine=False,vocals_only=False)
        required=requirements(kind,project['project'],json.loads(head['source_json']))
        from .worker_parameters import load
        default=(await load(self))['jobs'][required['capability']]
        required['priority']=job_priority(body['priority']) if 'priority' in body else default['priority']
        if kind in ('video_clip','image_generate'):
            body={**body,'model_catalogue':default['models']}
        if kind=='image_generate':
            from .worker_parameters import validate_image
            body['image']=validate_image(body.get('image',{}),default['models'])
            required['image_models']=body['image']['models']

        if kind=='mix_preview':
            required['work_units']*=min(1,body.get('seconds',30)/required['duration'])
        if kind=='lyric_alignment' and body.get('stems_only'):
            required['work_units']*=.5
        if body.get('target_device_id'):required['target_device_id']=body['target_device_id']
        recipe={'version':1,**body,'song_project_id':revision,'song_project':project['project'],
                'mix':project['project']['mix'],'source_duration':project['source_duration'],
                'lyrics_sha256':project['lyrics_sha256'],'input_artifact_id':project['source_artifact_id']}
        if required.get('tempo_render_version'):
            recipe['tempo_render_version']=required['tempo_render_version']
        saved=await self.task(revision)
        recipe['clip_hashes']=saved['recipe'].get('clip_hashes',{})
        identifier=uuid.uuid4().hex;created=now();encoded,ref=await self.encoded_recipe(recipe)
        identity=[gid,kind,revision,{k:v for k,v in body.items() if k not in {'pickup','allow_low_power','force','priority'}}]
        if recipe.get('tempo_render_version'):identity.append(recipe['tempo_render_version'])
        fingerprint=sha(canonical(identity).encode())
        existing=await self.one("SELECT id,status FROM processing_tasks WHERE generation_id=? AND fingerprint=? AND status IN ('waiting','queued','running')",(gid,fingerprint))
        if existing:return existing
        sql=[("INSERT INTO gbr_cloud_guards SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM processing_tasks WHERE generation_id=? AND fingerprint=? AND status IN ('waiting','queued','running')) THEN 1 ELSE 0 END",(gid,fingerprint)),
             ("INSERT INTO processing_tasks(id,generation_id,kind,status,fingerprint,recipe_json,input_sha256,created_at,telemetry_json) VALUES(?,?,?,'waiting',?,?,?,?,?)",
              (identifier,gid,kind,fingerprint,encoded,head['source_sha256'],created,canonical({'phase':'waiting_worker','message':'Waiting for a suitable connected machine' if mode=='automatic' else 'Deferred — manual start required'}))),
             *self.ref_statements(identifier,ref),
             ('INSERT INTO gbr_cloud_dispatch(task_id,revision_id,pickup,allow_low_power,request_json) VALUES(?,?,?,?,?)',
              (identifier,revision,mode,int(body.get('allow_low_power') is True),canonical(required))),('DELETE FROM gbr_cloud_guards',())]
        try:await self.db.batch(sql)
        except Exception as exc:
            if 'CHECK constraint' not in str(exc):raise
            existing=await self.one("SELECT id,status FROM processing_tasks WHERE generation_id=? AND fingerprint=? AND status IN ('waiting','queued','running')",(gid,fingerprint))
            if not existing:raise Conflict('Processing request changed; retry') from exc
            return existing
        return {'id':identifier,'status':'waiting','pickup':mode,'requirements':required}

    async def devices(self):
        stamp=time.time()
        rows=await self.db.all("""SELECT d.id,d.name,d.capabilities_json,d.last_seen,
            g.last_seen generation_seen,g.workflow_sha256 music_workflow,g.gpu generation_gpu,
            s.last_seen source_seen,inv.reported_at inventory_seen,inv.inventory_json,EXISTS(SELECT 1 FROM gbr_cloud_runpod_devices rp WHERE rp.device_id=d.id) dedicated_runpod,agent.settings_json agent_settings_json,p.enabled policy_enabled,p.capabilities_json policy_capabilities,EXISTS(SELECT 1 FROM gbr_cloud_generation_queue q JOIN generation_runs r ON r.id=q.run_id
                WHERE q.worker_id=d.id AND q.lease_until>? AND r.status='running') generation_busy
            FROM gbr_cloud_devices d LEFT JOIN gbr_cloud_generation_workers g ON d.id=g.device_id
            LEFT JOIN gbr_source_workers s ON d.id=s.device_id LEFT JOIN gbr_cloud_worker_inventory inv ON inv.device_id=d.id LEFT JOIN gbr_cloud_worker_policy p ON p.device_id=d.id LEFT JOIN gbr_cloud_agent_settings agent ON agent.device_id=d.id WHERE d.revoked=0""",(stamp,))
        for row in rows:
            row.update(json.loads(row.pop('capabilities_json')))
            row['agent_settings']=json.loads(row.pop('agent_settings_json')) if row.get('agent_settings_json') else None
            row.pop('agent_settings_json',None)
            row['inventory']=json.loads(row.pop('inventory_json') or '{}')
            row['inventory_age']=round(stamp-row['inventory_seen']) if row['inventory_seen'] else None
            row['processing_online']=stamp-row['last_seen']<30
            row['online']=row['processing_online'] or stamp-(row['generation_seen'] or 0)<60 or stamp-(row['source_seen'] or 0)<30 or stamp-(row['inventory_seen'] or 0)<90
            row['busy']=bool(row.get('busy') and row['processing_online'] or row['generation_busy'] or (row['inventory_age'] is not None and row['inventory_age']<90 and row['inventory'].get('status')=='busy'))
            capabilities=row.setdefault('capabilities',[])
            if row['music_workflow'] and stamp-(row['generation_seen'] or 0)<60 and not (row['inventory_age'] is not None and row['inventory_age']<90 and row['inventory'].get('status') in ('unavailable','incompatible','unchecked')):
                capabilities.extend(('music_generation','test_bench'))
            if row['source_seen']:capabilities.append('recording_source')
            row['generation_online']=stamp-(row['generation_seen'] or 0)<60
            if not row['generation_online']:row['generation_gpu']=None
            if not row['processing_online']:row.pop('gpu',None)
            row['reported_capabilities']=list(capabilities)
            row['enabled']=row.pop('policy_enabled')!=0
            policy=row.pop('policy_capabilities')
            row['allowed_capabilities']=json.loads(policy) if policy is not None else None
            if row['allowed_capabilities'] is not None:
                # Release tempo is a modifier, not a separate task class.
                capabilities[:]=[c for c in capabilities if c in row['allowed_capabilities']
                    or c=='release_tempo' and 'audio_render' in row['allowed_capabilities']]
            if not row['enabled']:capabilities.clear()
        return rows

    async def worker_policy(self,identifier,body):
        if set(body)!={'enabled','capabilities'} or type(body['enabled']) is not bool:
            raise ValueError('Choose enabled status and allowed capabilities')
        caps=body['capabilities']
        supported={'music_generation','test_bench','audio_render','lyric_alignment','video_render','video_generate','image_generate','recording_source'}
        if caps is not None and (not isinstance(caps,list) or any(not isinstance(c,str) or c not in supported for c in caps)):
            raise ValueError('Invalid allowed capabilities')
        if not await self.one('SELECT 1 FROM gbr_cloud_devices WHERE id=? AND revoked=0',(identifier,)):
            raise KeyError('Paired worker not found')
        await self.db.batch([('INSERT INTO gbr_cloud_worker_policy VALUES(?,?,?) ON CONFLICT(device_id) DO UPDATE SET enabled=excluded.enabled,capabilities_json=excluded.capabilities_json',
            (identifier,int(body['enabled']),canonical(sorted(set(caps))) if caps is not None else None))])
        return {'id':identifier,**body}

    async def heartbeat(self,identifier,body):
        allowed={'capabilities','memory_available_bytes','scratch_available_bytes','audio_realtime_factor',
                 'on_battery','busy','cpu_name','cpu_cores','ram_total_bytes','gpu','fallback_only','tempo_render_version','tools','running_apps','agent_mode','image_models'}
        values={k:v for k,v in body.items() if k in allowed}
        if not isinstance(values.get('capabilities'),list) or any(v not in {'audio_render','release_tempo','lyric_alignment','video_render','video_generate','image_generate'} for v in values['capabilities']):raise ValueError('Invalid worker capabilities')
        for name in ['memory_available_bytes','scratch_available_bytes','cpu_cores','ram_total_bytes']:
            if name in values and (type(values[name]) is not int or not 0<=values[name]<=2**55):raise ValueError('Invalid worker resources')
        if 'tempo_render_version' in values and (type(values['tempo_render_version']) is not int or not 1<=values['tempo_render_version']<=100):
            raise ValueError('Invalid release speed renderer version')
        if values.get('cpu_cores',0)>4096:raise ValueError('Invalid CPU core count')
        if 'cpu_name' in values:
            if not isinstance(values['cpu_name'],str):raise ValueError('Invalid CPU name')
            values['cpu_name']=values['cpu_name'][:160]
        speed=values.get('audio_realtime_factor')
        if speed is not None and (type(speed) not in (int,float) or not 0<speed<=10000):raise ValueError('Invalid audio benchmark')
        for key in ('on_battery','busy','fallback_only'):
            if key in values and type(values[key]) is not bool:raise ValueError('Invalid worker status')
        if 'agent_mode' in values and values['agent_mode']!='standalone':raise ValueError('Invalid agent mode')
        gpu=values.get('gpu')
        if gpu is not None:
            if not isinstance(gpu,dict) or not isinstance(gpu.get('name'),str) or not gpu['name'].strip():raise ValueError('Invalid GPU report')
            if type(gpu.get('vram_bytes')) is not int or not 0<gpu['vram_bytes']<=2**50:raise ValueError('Invalid GPU memory')
            values['gpu']={'name':gpu['name'][:160],'vram_bytes':gpu['vram_bytes']}
        if 'running_apps' in values and (not isinstance(values['running_apps'],list) or any(v not in ('FFmpeg','Demucs','WhisperX','ComfyUI') for v in values['running_apps'])):raise ValueError('Invalid running application report')
        if 'tools' in values:
            if not isinstance(values['tools'],dict) or len(canonical(values['tools']))>4000 or any(type(v) is not bool for v in values['tools'].values()):raise ValueError('Invalid processing tool report')
        if 'image_models' in values and (not isinstance(values['image_models'],list) or len(values['image_models'])>60 or any(not isinstance(x,str) or len(x)>240 for x in values['image_models'])):raise ValueError('Invalid image models')
        values['capabilities']=sorted(set(values['capabilities']))
        await self.db.batch([('UPDATE gbr_cloud_devices SET capabilities_json=?,last_seen=? WHERE id=? AND revoked=0',(canonical(values),time.time(),identifier))])
        return {'accepted':True}

    async def recover(self):
        stamp=time.time()
        # Return abandoned work to waiting first, then cancel obsolete
        # revisions in the same transaction. A lost worker may otherwise
        # immediately hand an old timeline back to a different worker.
        await self.db.batch([
            ("UPDATE gbr_cloud_worker_runs SET finished_at=?,status='interrupted' WHERE finished_at IS NULL AND attempt_id IN (SELECT lease_sha256 FROM gbr_cloud_dispatch WHERE coalesce(lease_until,0)<=?)",(stamp,stamp)),
            ("UPDATE processing_tasks SET status='waiting',started_at=NULL,telemetry_json=? WHERE status='running' AND id IN (SELECT task_id FROM gbr_cloud_dispatch WHERE coalesce(lease_until,0)<=?)",
             (canonical({'phase':'waiting_worker','message':'Previous machine disconnected; waiting for a suitable machine'}),stamp)),
            ('UPDATE gbr_cloud_dispatch SET worker_id=NULL,lease_sha256=NULL,lease_until=NULL,publishing=0 WHERE (worker_id IS NOT NULL OR lease_sha256 IS NOT NULL OR publishing=1) AND coalesce(lease_until,0)<=?',(stamp,)),
            ("UPDATE processing_tasks SET status='cancelled',completed_at=?,error='A newer timeline version was saved; request a render of the current version' WHERE status='waiting' AND id IN (SELECT d.task_id FROM gbr_cloud_dispatch d JOIN processing_tasks t ON t.id=d.task_id JOIN gbr_cloud_projects p ON p.generation_id=t.generation_id WHERE d.revision_id IS NOT p.head_id)",(now(),))])


    async def claim(self,device_id):
        await self.recover()
        stamp=time.time()
        busy={row['worker_id'] for row in await self.db.all('SELECT worker_id FROM gbr_cloud_dispatch WHERE lease_until>?',(stamp,))}
        available=[device for device in await self.devices() if device['processing_online'] and not device.get('busy') and device['id'] not in busy and device.get('capabilities')]
        device=next((device for device in available if device['id']==device_id),None)
        if device is None:return {'task':None}
        supported=sorted({capability for worker in available for capability in worker['capabilities']})
        candidates=await self.db.all("""SELECT t.id,t.kind,d.request_json,d.allow_low_power,
             (SELECT position FROM gbr_cloud_job_slots WHERE queue='processing' AND job=t.id) shuffled,
             (SELECT r.worker_id FROM gbr_cloud_worker_runs r WHERE r.task_id=t.id AND r.status='interrupted' ORDER BY r.started_at DESC LIMIT 1) interrupted_worker,
             coalesce((julianday(t.created_at)-2440587.5)*86400,?) queued_at FROM processing_tasks t
             JOIN gbr_cloud_dispatch d ON d.task_id=t.id
             WHERE t.status='waiting' AND d.pickup='automatic' AND d.worker_id IS NULL
             AND json_extract(d.request_json,'$.capability') IN ("""+','.join('?' for _ in supported)+""")
             AND json_extract(d.request_json,'$.memory_bytes')<=? AND json_extract(d.request_json,'$.scratch_bytes')<=?
             AND (json_extract(d.request_json,'$.target_device_id') IS NULL OR json_extract(d.request_json,'$.target_device_id') IN (SELECT value FROM json_each(?)))
             ORDER BY coalesce(json_extract(d.request_json,'$.priority'),0) DESC,coalesce((SELECT position FROM gbr_cloud_job_slots WHERE queue='processing' AND job=t.id),t.rowid) LIMIT 200""",
             (stamp,*supported,max(w.get('memory_available_bytes',2**50) for w in available),
              max(w.get('scratch_available_bytes',2**50) for w in available),canonical([w['id'] for w in available])))
        for row in candidates:row['requirements']=json.loads(row['request_json'])
        shuffled={row['requirements'].get('priority',0) for row in candidates if row.get('shuffled')}
        for rank,row in enumerate(candidates):
            if row['requirements'].get('priority',0) in shuffled:row['queue_rank']=rank
        assignment=assign_requests(available,candidates,stamp).get(device_id)
        if not assignment:return {'task':None}
        row,advice=assignment
        token=secrets.token_urlsafe(32);attempt=sha(token.encode())
        hardware={key:device[key] for key in ('cpu_name','cpu_cores','ram_total_bytes','gpu') if key in device}
        hardware_id=sha(canonical(hardware).encode()) if hardware else 'unknown'
        report=canonical({**hardware,'audio_realtime_factor':device.get('audio_realtime_factor')})
        try:
            await self.db.batch([
                ("""INSERT INTO gbr_cloud_guards SELECT CASE WHEN EXISTS(SELECT 1 FROM processing_tasks t JOIN gbr_cloud_dispatch d ON d.task_id=t.id
                  WHERE t.id=? AND t.status='waiting' AND d.pickup='automatic' AND d.allow_low_power=? AND d.request_json=? AND d.worker_id IS NULL
                  AND EXISTS(SELECT 1 FROM gbr_cloud_projects p WHERE p.generation_id=t.generation_id AND p.head_id IS d.revision_id))
                  AND NOT EXISTS(SELECT 1 FROM gbr_cloud_dispatch WHERE worker_id=? AND lease_until>?)
                  AND NOT EXISTS(SELECT 1 FROM gbr_cloud_generation_queue WHERE worker_id=? AND lease_until>?)
                  AND EXISTS(SELECT 1 FROM gbr_cloud_devices WHERE id=? AND revoked=0 AND last_seen>?
                      AND NOT coalesce(json_extract(capabilities_json,'$.busy'),0))
                  AND NOT EXISTS(SELECT 1 FROM gbr_cloud_worker_policy p WHERE p.device_id=? AND
                    (p.enabled=0 OR (p.capabilities_json IS NOT NULL AND NOT EXISTS(
                     SELECT 1 FROM json_each(p.capabilities_json) WHERE value=?)))) THEN 1 ELSE 0 END""",
                 (row['id'],row['allow_low_power'],row['request_json'],device_id,stamp,device_id,stamp,device_id,stamp-30,device_id,row['requirements']['capability'])),
                ("UPDATE processing_tasks SET status='running',started_at=?,telemetry_json=?,error=NULL WHERE id=?",(now(),canonical({'phase':'transferring','message':'Downloading inputs on '+device['name'],'estimated_seconds':advice.get('estimated_seconds')}),row['id'])),
                ('UPDATE gbr_cloud_dispatch SET worker_id=?,lease_sha256=?,lease_until=? WHERE task_id=?',(device_id,attempt,stamp+120,row['id'])),
                ("INSERT INTO gbr_cloud_worker_runs VALUES(?,?,?,?,?,?,?,?,?,NULL,'running',NULL)",
                 (attempt,row['id'],device_id,hardware_id,report,row['kind'],row['request_json'],row['queued_at'],stamp)),
                ('DELETE FROM gbr_cloud_guards',())])
        except Exception as exc:
            if 'CHECK constraint' in str(exc):return {'task':None}
            raise
        task=await self.task(row['id']);head,manifest=await self.manifest(task['generation_id'])
        task.update(lease=token,worker_id=device_id,source=json.loads(head['source_json']),source_asset=head['source_asset'],manifest=manifest,
                    requirements=row['requirements'])
        task['assets']=await self.db.all("SELECT a.*,o.size_bytes size,o.mime FROM gbr_cloud_assets a JOIN gbr_cloud_objects o ON o.sha256=a.sha256 WHERE generation_id=? OR kind='sound_clip'",(task['generation_id'],))
        return {'task':task}

    async def worker_queue(self):
        await self.recover()
        devices=await self.devices()
        rows=await self.db.all('''SELECT t.id,t.kind,t.status,t.created_at,t.started_at,t.telemetry_json,s.title,
            d.pickup,d.worker_id,d.allow_low_power,d.request_json FROM gbr_cloud_dispatch d
            JOIN processing_tasks t ON t.id=d.task_id JOIN generations g ON g.id=t.generation_id
            JOIN songs s ON s.id=g.song_id WHERE t.status IN ('waiting','queued','running')
            ORDER BY t.status<>'running',coalesce(json_extract(d.request_json,'$.priority'),0) DESC,coalesce((SELECT position FROM gbr_cloud_job_slots WHERE queue='processing' AND job=t.id),t.rowid)''')
        history=await self.db.all("""SELECT worker_id,kind,count(*) samples,
            avg((finished_at-started_at)/json_extract(requirements_json,'$.duration')) factor
            FROM gbr_cloud_worker_runs WHERE status='done' AND finished_at>started_at
            AND json_extract(requirements_json,'$.duration')>0 GROUP BY worker_id,kind""")
        estimates={(r['worker_id'],r['kind']):r for r in history}
        for row in rows:
            required=json.loads(row.pop('request_json'))
            row.update(priority=required.get('priority',0),target_worker_id=required.pop('target_device_id',None),
                       progress=json.loads(row.pop('telemetry_json') or '{}'), options=[],
                       cancellable=True)
            row['detail']=row['progress'].get('message') or row['progress'].get('phase')
            if row['status']=='running':
                timing=estimates.get((row['worker_id'],row['kind']))
                if timing and timing['factor']:
                    row['progress']['estimated_seconds']=round(timing['factor']*required['duration'])
                    row['progress']['eta_samples']=timing['samples']
                elif required['capability']!='audio_render':
                    # An audio encode benchmark is not an alignment/video ETA.
                    row['progress'].pop('estimated_seconds',None)
            if row['status']=='waiting':
                reasons=[]
                for device in devices:
                    verdict=assess(device,{k:v for k,v in required.items() if k!='target_device_id'})
                    if verdict['eligible'] and device['processing_online']:
                        row['options'].append({'id':device['id'],'warnings':verdict['warnings']})
                    elif device['processing_online'] and required['capability'] in device.get('reported_capabilities',[]):
                        reasons.extend(verdict['reasons'])
                if row['pickup']=='automatic':
                    if row['target_worker_id'] and not any(o['id']==row['target_worker_id'] for o in row['options']):
                        row['detail']='Assigned worker unavailable or excluded. Choose Automatic or another worker.'
                    elif not row['options']:
                        row['detail']='; '.join(dict.fromkeys(reasons)) or 'No live enabled worker reports '+required['capability'].replace('_',' ')+'.'
                    elif all(o['warnings'] for o in row['options']) and not row['allow_low_power']:
                        row['detail']='Eligible workers require low-power override or more resources.'
        from .hosted_generation import queue_rows,recent_queue_outcomes,RECENT_GENERATION_OUTCOMES
        return {'workers':devices,'jobs':[*rows,*await queue_rows(self,devices)],
                'history':await recent_queue_outcomes(self),'history_limit':RECENT_GENERATION_OUTCOMES}

    async def reorder(self,body):
        ids=body.get('ids') if isinstance(body,dict) else None
        if not isinstance(ids,list) or any(not isinstance(i,str) or not i for i in ids):
            raise ValueError('Choose queued jobs')
        keys=canonical(list(dict.fromkeys(ids)))
        stamp=time.time()
        eligible="run_id IN (SELECT id FROM generation_runs WHERE status IN ('queued','running')) AND (lease_until IS NULL OR lease_until<=?)"
        waiting="task_id IN (SELECT id FROM processing_tasks WHERE status='waiting') AND worker_id IS NULL"
        if body.get('action')=='priority' and ids:
            priority=job_priority(body.get('priority'))
            await self.db.batch([
                (f"UPDATE gbr_cloud_generation_queue SET priority=? WHERE {eligible} AND run_id IN (SELECT value FROM json_each(?))",(priority,stamp,keys)),
                (f"UPDATE gbr_cloud_dispatch SET request_json=json_set(request_json,'$.priority',?) WHERE {waiting} AND task_id IN (SELECT value FROM json_each(?))",(priority,keys))])
        elif body.get('action')=='shuffle' and (len(set(ids))>=2 or (not ids and body.get('all') is True)):
            # Cycle the existing slots in a random order. Even two jobs always swap.
            # Immutable batch ordinals, worker targets and attempt history stay intact.
            def shuffle(queue,source,args):
                return (f"""WITH pool AS MATERIALIZED (
                    SELECT id,priority,coalesce(s.position,base) pos,coalesce(s.subposition,seq) sub
                    FROM ({source}) a LEFT JOIN gbr_cloud_job_slots s ON s.queue='{queue}' AND s.job=a.id
                    WHERE ? OR id IN (SELECT value FROM json_each(?))
                ), shuffled AS MATERIALIZED (
                    SELECT id,coalesce(lag(pos) OVER w,last_value(pos) OVER w) x,
                        coalesce(lag(sub) OVER w,last_value(sub) OVER w) y,count(*) OVER w n
                    FROM pool WINDOW w AS (PARTITION BY priority ORDER BY random()
                        ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING)
                ) INSERT OR REPLACE INTO gbr_cloud_job_slots SELECT '{queue}',id,x,y FROM shuffled WHERE n>1""",
                    (*args,int(not ids),keys))
            await self.db.batch([
                shuffle('music',f"""SELECT q.run_id id,q.priority,b.created base,q.ordinal seq FROM gbr_cloud_generation_queue q
                    JOIN gbr_cloud_generation_batches b ON b.id=q.batch_id WHERE {eligible}""",(stamp,)),
                shuffle('processing',f"""SELECT d.task_id id,coalesce(json_extract(d.request_json,'$.priority'),0) priority,
                    t.rowid base,0 seq FROM gbr_cloud_dispatch d JOIN processing_tasks t ON t.id=d.task_id WHERE {waiting}""",())])
        else:raise ValueError('Select two jobs to shuffle or at least one to set priority')
        return {'ok':True}

    async def schedule(self,identifier,body):
        if not isinstance(body,dict) or not body or set(body)-{'worker_id','priority','allow_low_power'}:
            raise ValueError('Choose a worker or set a priority')
        row=await self.one('''SELECT d.*,t.status FROM gbr_cloud_dispatch d
                              JOIN processing_tasks t ON t.id=d.task_id WHERE t.id=?''',(identifier,))
        if not row:
            from .hosted_generation import schedule_run
            return await schedule_run(self,identifier,body)
        if row['status']!='waiting' or row['worker_id']:raise Conflict('Only waiting jobs can be assigned or reprioritised')
        required=json.loads(row['request_json']); mode=row['pickup']; allow=row['allow_low_power']
        if 'priority' in body:required['priority']=job_priority(body['priority'])
        message='Deferred — manual start required' if mode=='manual' else 'Waiting for a suitable connected machine'
        if 'worker_id' in body:
            mode='automatic';required.pop('target_device_id',None)
            allow=int(body.get('allow_low_power') is True);message='Waiting for a suitable connected machine'
            if body['worker_id'] is not None:
                device=next((d for d in await self.devices() if d['id']==body['worker_id']),None)
                if device is None:raise ValueError('Choose an existing paired worker')
                advice=assess(device,required)
                if not advice['eligible']:raise ValueError('. '.join(advice['reasons']))
                if advice['low_power'] and not allow:raise ValueError('. '.join(advice['warnings'])+'. Allow low-power pickup for this job to proceed.')
                required['target_device_id']=device['id'];message='Waiting for '+device['name']
        elif required.get('target_device_id'):
            device=await self.one('SELECT name FROM gbr_cloud_devices WHERE id=? AND revoked=0',(required['target_device_id'],))
            if device:message='Waiting for '+device['name']
        try:
            await self.db.batch([
                ("""INSERT INTO gbr_cloud_guards SELECT CASE WHEN EXISTS(SELECT 1 FROM gbr_cloud_dispatch d
                 JOIN processing_tasks t ON t.id=d.task_id WHERE d.task_id=? AND t.status='waiting'
                 AND d.worker_id IS NULL AND d.request_json=? AND d.pickup=? AND d.allow_low_power=?) THEN 1 ELSE 0 END""",
                 (identifier,row['request_json'],row['pickup'],row['allow_low_power'])),
                ('UPDATE gbr_cloud_dispatch SET request_json=?,pickup=?,allow_low_power=? WHERE task_id=?',
                 (canonical(required),mode,allow,identifier)),
                ('UPDATE processing_tasks SET telemetry_json=? WHERE id=?',
                 (canonical({'phase':'waiting_worker','message':message}),identifier)),
                ('DELETE FROM gbr_cloud_guards',())])
        except Exception as exc:
            if 'CHECK constraint' in str(exc):raise Conflict('This job changed. Refresh its status and try again.') from exc
            raise
        return {'id':identifier,'priority':required.get('priority',0),'target_worker_id':required.get('target_device_id')}

    async def worker_timings(self):
        return await self.db.all("""SELECT r.worker_id,d.name,r.hardware_id,r.kind,count(*) runs,
            sum(r.status='done') completed,round(avg(r.started_at-r.queued_at),2) mean_queue_seconds,
            round(avg(CASE WHEN r.status='done' THEN r.finished_at-r.started_at END),2) mean_elapsed_seconds,
            round(avg(r.compute_seconds),2) mean_compute_seconds
            FROM gbr_cloud_worker_runs r JOIN gbr_cloud_devices d ON d.id=r.worker_id
            WHERE r.finished_at IS NOT NULL GROUP BY r.worker_id,r.hardware_id,r.kind ORDER BY d.name,r.kind""")

    async def worker_attempts(self):
        rows=await self.db.all("""SELECT r.task_id,r.worker_id,d.name,r.hardware_id,r.hardware_json,r.kind,r.requirements_json,
            r.queued_at,r.started_at,r.finished_at,r.status,r.compute_seconds FROM gbr_cloud_worker_runs r
            JOIN gbr_cloud_devices d ON d.id=r.worker_id WHERE r.finished_at IS NOT NULL ORDER BY r.started_at DESC LIMIT 2000""")
        for row in rows:
            row['hardware']=json.loads(row.pop('hardware_json'))
            row['requirements']=json.loads(row.pop('requirements_json'))
        return rows

    async def lease(self,identifier,device_id,token):
        row=await self.one('SELECT d.*,t.status,t.generation_id,t.kind,t.input_sha256 FROM gbr_cloud_dispatch d JOIN processing_tasks t ON t.id=d.task_id JOIN gbr_cloud_devices w ON w.id=d.worker_id AND w.revoked=0 WHERE d.task_id=?',(identifier,))
        if not row or row['status']!='running' or row['worker_id']!=device_id or (row['lease_until'] or 0)<time.time() or not secrets.compare_digest(row['lease_sha256'] or '',sha(token.encode())):
            raise Conflict('This worker lease is no longer active')
        return row

    async def progress(self,identifier,device,token,values):
        active=await self.lease(identifier,device,token)
        clean={**json.loads(active.get('progress_json') or '{}'),**{k:v for k,v in values.items() if k in {'phase','message','fraction','elapsed_seconds','estimated_seconds'}}}
        if len(canonical(clean))>4000:raise ValueError('Progress update is too large')
        await self.db.batch([('INSERT INTO gbr_cloud_guards SELECT CASE WHEN EXISTS(SELECT 1 FROM gbr_cloud_dispatch d JOIN processing_tasks t ON t.id=d.task_id WHERE d.task_id=? AND d.worker_id=? AND d.lease_sha256=? AND d.lease_until>? AND t.status=\'running\') THEN 1 ELSE 0 END',(identifier,device,sha(token.encode()),time.time())),
            ('UPDATE gbr_cloud_dispatch SET lease_until=?,progress_json=? WHERE task_id=?',(time.time()+120,canonical(clean),identifier)),
            ('UPDATE processing_tasks SET telemetry_json=? WHERE id=?',(canonical(clean),identifier)),('DELETE FROM gbr_cloud_guards',())])
        return {'accepted':True}

    async def dispatch_action(self,identifier,action,body):
        if action=='cancel' and not await self.one('SELECT 1 FROM gbr_cloud_dispatch WHERE task_id=?',(identifier,)):
            from .hosted_generation import cancel_runs
            return await cancel_runs(self,identifier)
        task=await self.task(identifier)
        if not task or not await self.one('SELECT 1 FROM gbr_cloud_dispatch WHERE task_id=?',(identifier,)):raise KeyError('Cloud processing request not found')
        if await self.one('SELECT 1 FROM gbr_cloud_dispatch WHERE task_id=? AND publishing=1 AND lease_until>?',(identifier,time.time())):raise Conflict('The website catalogue is being updated; wait for publication to finish')
        if action=='cancel':
            await self.db.batch([("UPDATE processing_tasks SET status='cancelled',completed_at=? WHERE id=? AND status IN ('waiting','queued','running')",(now(),identifier)),
                                 ("UPDATE gbr_cloud_worker_runs SET status='cancelled',finished_at=? WHERE task_id=? AND finished_at IS NULL",(time.time(),identifier)),
                                 ('UPDATE gbr_cloud_dispatch SET worker_id=NULL,lease_sha256=NULL,lease_until=NULL WHERE task_id=?',(identifier,))])
        elif action in {'start','defer','retry'}:
            if task['status']=='running':raise Conflict('Cancel the running request before changing pickup')
            if task['status']=='done':raise Conflict('Completed results are immutable; submit a new processing request')
            mode=pickup(body.get('pickup','automatic' if action!='defer' else 'manual'))
            await self.db.batch([("UPDATE processing_tasks SET status='waiting',completed_at=NULL,error=NULL,telemetry_json=? WHERE id=?",(canonical({'phase':'waiting_worker','message':'Waiting for a connected machine' if mode=='automatic' else 'Deferred — manual start required'}),identifier)),
                                 ('UPDATE gbr_cloud_dispatch SET pickup=?,allow_low_power=?,worker_id=NULL,lease_sha256=NULL,lease_until=NULL WHERE task_id=?',(mode,int(body.get('allow_low_power') is True),identifier))])
        else:raise ValueError('Unknown processing action')
        return {'id':identifier}

    async def register_object(self,digest,key,size,mime):
        if await self.one('SELECT 1 FROM gbr_archive_retired WHERE key=?',(key,)):raise Conflict('Retired object key; retry upload')
        existing=await self.one('SELECT key,size_bytes FROM gbr_cloud_objects WHERE sha256=?',(digest,))
        if existing and existing['size_bytes']!=size:raise Conflict('Immutable object size differs')
        if existing and await self.bucket.object_size(existing['key'])!=size:
            # Only a checksum-verified replacement can repair a stale storage pointer.
            if await self.bucket.object_size(key)!=size:raise Conflict('Uploaded object is unavailable')
            await self.db.batch([('UPDATE gbr_cloud_objects SET key=?,verified_at=? WHERE sha256=? AND key=? AND size_bytes=?',(key,now(),digest,existing['key'],size))])
        else:
            await self.db.batch([('INSERT OR IGNORE INTO gbr_cloud_objects VALUES(?,?,?,?,?)',(digest,key,size,mime,now()))])
        saved=await self.one('SELECT key,size_bytes FROM gbr_cloud_objects WHERE sha256=?',(digest,))
        if not saved or await self.bucket.object_size(saved['key'])!=size:raise Conflict('Uploaded object is unavailable')
        return {'sha256':digest,'key':saved['key'],'size':size}

    async def ingest(self,body,*,bookmark=False,select=True,gate=None,finish=()):
        gid=body['recording']['generation_id']
        existing=await self.one('SELECT * FROM gbr_cloud_projects WHERE generation_id=?',(gid,))
        # Source machines can refresh uploaded assets, but cannot overwrite remotely saved work.
        if existing and existing['head_id']!=body.get('expected_head_id'):
            raise Conflict('This project has newer cloud edits. Download them before uploading local changes')
        statements=[]
        records=body.get('records',[])
        if not isinstance(records,list) or len(records)>1000:raise ValueError('Recording transfer has too many related records')
        if bookmark and any(record['table']=='publishing_selection' for record in records):
            raise ValueError('Bookmark sync accepts private drafts only')
        allowed={r['name'] for r in await self.db.all("""SELECT name FROM sqlite_schema WHERE type='table'
            AND name NOT LIKE 'sqlite_%' AND name NOT LIKE 'gbr_cloud_%' AND name NOT LIKE 'gbr_desktop_%'
            AND name NOT LIKE 'gbr_pending_review%' AND name NOT LIKE 'gbr_source_%' AND name NOT LIKE 'gbr_recording_%' AND name NOT LIKE 'gbr_archive_%' AND name NOT LIKE 'gbr_catalogue_%' AND name NOT LIKE 'gbr_lyric_migration_%' AND name<>'_gbr_payload_refs'""")}
        pending_refs=[]
        for record in records:
            table=record['table']
            if table not in allowed:raise ValueError('Unknown source table')
            columns={r['name'] for r in await self.db.all('PRAGMA table_info("'+table+'")')}
            values=record['values']
            if not isinstance(values,dict) or set(values)-columns:raise ValueError('Unknown source column')
            if table in ('catalogue_songs','catalogue_variants'):
                from .lyric_migration import retired_projection
                if await retired_projection(self,table,values):continue
            primary=[r['name'] for r in await self.db.all('PRAGMA table_info("'+table+'")') if r['pk']]
            replace_stub=False
            if primary:
                columns_to_read='metadata_status' if table=='generation_metadata' else '1'
                existing_row=await self.one('SELECT '+columns_to_read+' FROM "'+table+'" WHERE '+' AND '.join('"'+k+'" IS ?' for k in primary),
                                            [values[k] for k in primary])
                replace_stub=bool(table=='generation_metadata' and existing_row and
                                  existing_row['metadata_status']=='catalogued' and values.get('metadata_status')!='catalogued')
                if existing_row and not replace_stub:continue
            fields=list(values);parameters=[];references={}
            for field in fields:
                value=values[field]
                if isinstance(value,dict):
                    if set(value)!={'bytes_base64'}:raise ValueError('Invalid binary column')
                    value=base64.b64decode(value['bytes_base64'],validate=True)
                raw=value if isinstance(value,bytes) else value.encode() if isinstance(value,str) else None
                if raw is not None and len(raw)>16000:
                    ref,compressed=pack(raw,'bytes' if isinstance(value,bytes) else 'text')
                    await self.bucket.put(ref['key'],compressed,'application/gzip')
                    references[field]=ref
                    value=canonical({'payload':ref}) if isinstance(value,str) else b''
                parameters.append(value)
            quoted=lambda value:'"'+value.replace('"','""')+'"'
            update=(" ON CONFLICT(generation_id) DO UPDATE SET "+','.join(quoted(f)+'=excluded.'+quoted(f) for f in fields if f!='generation_id')+
                    " WHERE generation_metadata.metadata_status='catalogued'") if replace_stub else ''
            statements.append(('INSERT OR IGNORE INTO '+quoted(table)+'('+','.join(map(quoted,fields))+') VALUES('+','.join('?' for _ in fields)+')'+update,parameters))
            if references:
                primary=[r['name'] for r in await self.db.all('PRAGMA table_info('+quoted(table)+')') if r['pk']]
                if not primary:raise ValueError('Source record needs a stable primary key')
                where=' AND '.join(quoted(k)+' IS ?' for k in primary)
                # Do not replace an existing imported payload reference with a stale source value.
                for column,ref in references.items():
                    statements.append(('INSERT OR IGNORE INTO _gbr_payload_refs SELECT ?,rowid,?,? FROM '+quoted(table)+' WHERE '+where,
                                       (table,column,canonical(ref),*[values[k] for k in primary])))
        # Related source records are ordered parent-first by the sending app.
        async def checked_batch(batch):
            if gate is None:
                await self.db.batch(batch)
                return
            query,args=gate
            await self.db.batch([('INSERT INTO gbr_cloud_guards SELECT CASE WHEN EXISTS('+query+') THEN 1 ELSE 0 END',args),
                                 *batch,('DELETE FROM gbr_cloud_guards',())])
        for offset in range(0,len(statements),60):await checked_batch(statements[offset:offset+60])
        source=body['source']
        if existing and existing['source_sha256']!=source['sha256']:raise Conflict('A recording cannot replace its original working audio')
        obj=await self.one('SELECT * FROM gbr_cloud_objects WHERE sha256=?',(source['sha256'],))
        if not obj or obj['size_bytes']!=source['size']:raise ValueError('Source upload has not verified')
        assets=body.get('assets',[])
        for asset in assets:
            uploaded=await self.one('SELECT * FROM gbr_cloud_objects WHERE sha256=?',(asset['sha256'],))
            if not uploaded or uploaded['size_bytes']!=asset['size']:raise ValueError('An asset upload has not verified')
        song=body['song'];clean=validate(song['project'],source['duration'],song['project']['words'])
        song={**song,'project':clean}
        manifest={k:v for k,v in body.items() if k not in {'records','assets','expected_head_id','audio_analysis'}}
        manifest['song']=song
        recording=dict(manifest['recording'])
        if bookmark:recording['bookmarked']=True
        previous_summary=json.loads(existing['source_json']).get('recording',{}) if existing else {}
        if previous_summary.get('released_audio'):
            recording['released_audio']=True
        if previous_summary.get('song_key') and await self.one("""SELECT 1 FROM review_history h
            JOIN gbr_cloud_review_takes t ON t.generation_id=h.generation_id
            WHERE h.generation_id=? AND h.action IN ('cloud_review_identity_corrected','cloud_review_alias_grouped')
              AND json_extract(h.details_json,'$.new_song_key')=t.song_key AND t.song_key=? LIMIT 1""",
            (gid,previous_summary['song_key'])):
            for field in ('song_key','title','cluster','style'):
                if field in previous_summary:recording[field]=previous_summary[field]
        if existing and existing['manifest_key']:
            previous=await get_json(self.bucket,json.loads(existing['manifest_key']))
            if previous['recording'].get('bookmarked'):recording['bookmarked']=True
            overrides=previous.get('cloud_overrides',{})
            for field in ('yaml','identity'):
                if overrides.get(field) and field in previous:manifest[field]=previous[field]
            for field in ('title','style','cluster'):
                if field in overrides.get('recording_fields',[]) and field in previous_summary:
                    recording[field]=previous_summary[field]
            if overrides:manifest['cloud_overrides']=overrides
            supplied={task['id'] for task in manifest.get('task_summaries',[])}
            manifest['task_summaries']=[*manifest.get('task_summaries',[]),*[task for task in previous.get('task_summaries',[]) if task['id'] not in supplied]]
        manifest['recording']=recording
        normalize_genres(manifest)
        ref=await put_json(self.bucket,manifest)
        head=body.get('initial_revision_id')
        if head and not await self.one("SELECT 1 FROM processing_tasks WHERE id=? AND generation_id=? AND kind='song_project'",(head,gid)):head=None
        source_id='cloud-source-'+gid
        statements=[]
        for asset in [*assets,{'id':source_id,'kind':'source_audio','sha256':source['sha256'],'metadata':{}}]:
            metadata=canonical(asset.get('metadata') or {})
            previous=await self.one('SELECT sha256 FROM gbr_cloud_assets WHERE id=?',(asset['id'],))
            if previous and previous['sha256']!=asset['sha256']:raise Conflict('Immutable artifact identity changed')
            statements.append(('INSERT INTO gbr_cloud_assets VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET metadata_json=excluded.metadata_json',
                               (asset['id'],None if asset['kind']=='sound_clip' else gid,asset['kind'],asset['sha256'],metadata)))
        for offset in range(0,len(statements),60):await checked_batch(statements[offset:offset+60])
        signal=[]
        if body.get('audio_analysis') is not None:
            from .signal_analysis import statement
            signal.append(statement(gid,body['audio_analysis'],source))
        stamp=now()
        if not finish:
            from .lyric_migration import resolve_legacy
            meta=body.get('yaml',{}).get('metadata',{})
            alias=await resolve_legacy(self,meta.get('song_id'),meta.get('variant_id'),meta.get('lyrics'))
            if alias:
                finish=[
                    ('INSERT INTO gbr_catalogue_recording_parents VALUES(?,?) ON CONFLICT(generation_id) DO NOTHING',(gid,alias[0])),
                    ('INSERT INTO gbr_catalogue_recording_assignments(generation_id,variant_key) VALUES(?,?) ON CONFLICT(generation_id) DO NOTHING',(gid,alias[1])),
                ]
        statements=[('INSERT INTO gbr_cloud_guards SELECT CASE WHEN (NOT EXISTS(SELECT 1 FROM gbr_cloud_projects WHERE generation_id=?) OR EXISTS(SELECT 1 FROM gbr_cloud_projects WHERE generation_id=? AND head_id IS ? AND manifest_key=?)) AND NOT EXISTS(SELECT 1 FROM processing_tasks t JOIN gbr_cloud_dispatch d ON d.task_id=t.id WHERE t.generation_id=? AND d.publishing=1 AND d.lease_until>?) THEN 1 ELSE 0 END',(gid,gid,body.get('expected_head_id'),existing['manifest_key'] if existing else None,gid,time.time())),
                    ('INSERT INTO gbr_cloud_projects VALUES(?,?,?,?,?,?,?) ON CONFLICT(generation_id) DO UPDATE SET manifest_key=excluded.manifest_key,source_asset=excluded.source_asset,source_json=excluded.source_json,head_id=excluded.head_id,updated_at=excluded.updated_at',
                     (gid,source['sha256'],source_id,canonical({**source,'recording':recording}),head,canonical(ref),stamp)),
                    *signal,*finish]
        if not existing and not bookmark and select:statements.insert(1,("UPDATE publishing_selection SET status='selected',updated_at=? WHERE generation_id=? AND status!='published'",(stamp,gid)))
        if gate is None:statements.append(('DELETE FROM gbr_cloud_guards',()))
        try:await checked_batch(statements)
        except Exception as exc:
            if 'CHECK constraint' in str(exc):raise Conflict('Cloud metadata changed during sync; reload its latest version before retrying') from exc
            raise
        return {'generation_id':gid,'ready':True,'revision_id':head}

    async def processing(self,*,member=None):
        await self.recover()
        rows=await self.db.all('''SELECT t.id,t.generation_id,t.kind,t.status,t.created_at,t.started_at,t.completed_at,t.error,t.telemetry_json,
            d.pickup,d.worker_id,coalesce(identity.catalogue_title,s.title) title,
            CASE WHEN t.kind='mix_master' AND t.status='done' AND c.head_id=d.revision_id AND
                (p.status='selected' OR (coalesce(p.status,'not_selected')='not_selected' AND json_extract(c.source_json,'$.recording.bookmarked')=1))
            THEN (SELECT a.id FROM gbr_cloud_assets a WHERE a.generation_id=t.generation_id AND a.kind='master_candidate'
                  AND json_extract(a.metadata_json,'$.processing_task_id')=t.id LIMIT 1) END master_id
            FROM processing_tasks t JOIN gbr_cloud_dispatch d ON d.task_id=t.id
            JOIN generations g ON g.id=t.generation_id JOIN songs s ON s.id=g.song_id
            LEFT JOIN gbr_cloud_projects c ON c.generation_id=t.generation_id
            LEFT JOIN gbr_catalogue_recordings identity ON identity.generation_id=t.generation_id
            LEFT JOIN publishing_selection p ON p.generation_id=t.generation_id
            WHERE (? IS NULL OR EXISTS(SELECT 1 FROM gbr_cloud_review_takes take JOIN gbr_cloud_member_tracks m ON m.song_key=take.song_key
                   WHERE take.generation_id=t.generation_id AND take.shared=1 AND m.username=?))
            ORDER BY t.rowid DESC LIMIT 100''',(member,member))
        for row in rows:
            row['telemetry']=json.loads(row.pop('telemetry_json') or '{}')
            row['telemetry']['message']=row['telemetry'].get('message') or ('Waiting for a suitable connected machine' if row['pickup']=='automatic' else 'Deferred — manual start required')
            row['progress']=row['telemetry'];row['retry']=row['status'] in {'failed','interrupted'}
        running=sum(r['status']=='running' for r in rows);waiting=sum(r['status']=='waiting' for r in rows)
        devices=[] if member else await self.devices()
        return {'tasks':rows,'items':rows,'running':running,'waiting':waiting,'pending':waiting,'failed':sum(r['status']=='failed' for r in rows),
                'workers':[{**d,'device':', '.join(d.get('capabilities',[])),'available':not d.get('busy')} for d in devices if d['online']],
                'worker_configured':True,'paired':True,'cloud':True,'groups':[],'issues':sum(r['status']=='failed' for r in rows)}

    async def complete(self,identifier,device,token,body):
        lease=await self.lease(identifier,device,token);task=await self.task(identifier)
        head,_=await self.manifest(task['generation_id'])
        if lease['revision_id']!=head['head_id']:
            await self.db.batch([("UPDATE processing_tasks SET status='cancelled',completed_at=?,error=? WHERE id=?",(now(),'A newer project version was saved; this result was retained without becoming the current master',identifier)),
                ("UPDATE gbr_cloud_worker_runs SET status='superseded',finished_at=? WHERE attempt_id=?",(time.time(),sha(token.encode()))),
                ('UPDATE gbr_cloud_dispatch SET lease_until=NULL,lease_sha256=NULL,worker_id=NULL WHERE task_id=?',(identifier,))])
            raise Conflict('A newer project version superseded this render')
        assets=body.get('assets',[])
        if not isinstance(assets,list) or not 1<=len(assets)<=20:raise ValueError('Invalid processing outputs')
        expected={'mix_master':{'master_candidate'},'mix_preview':{'preview_audio'},'visuals':{'visual_features'},
                  'lyric_alignment':{'lyric_alignment'},'release_prepare':{'release_asset'},'video_render':{'video_render'},
                  'image_generate':{'cover_artwork'},'video_clip':{'video_clip'},'video_import':{'video_clip'},'video_preview':{'video_preview'},'video_export':{'video_export'}}[task['kind']]
        if task['kind']=='lyric_alignment' and task['recipe'].get('stems_only'):expected|={'stem_vocals','stem_accompaniment'}
        if not expected<={a['kind'] for a in assets}:raise ValueError('Missing required processing output')
        allowed=expected|{'project_lyrics','project_visuals','project_lighting','stem_vocals','stem_accompaniment'}
        statements=[]
        for index,asset in enumerate(assets):
            if asset['kind'] not in allowed:raise ValueError('Unexpected processing output')
            obj=await self.one('SELECT * FROM gbr_cloud_objects WHERE sha256=?',(asset['sha256'],))
            if not obj or obj['size_bytes']!=asset['size']:raise ValueError('Output upload has not verified')
            if asset['kind']=='cover_artwork' and task['kind']=='image_generate':
                from .images import dimensions
                if obj['size_bytes']>14*1024**2 or obj['mime']!='image/png':raise ValueError('Generated cover must be a PNG up to 14 MiB')
                width,height=dimensions(await self.bucket.read(obj['key'],14*1024**2))
                asset={**asset,'metadata':{**asset.get('metadata',{}),'width':width,'height':height}}
            if asset['kind']=='video_clip':
                info=asset.get('metadata',{}).get('video',{})
                from _gbr_preparation.project_model import number
                number(info.get('duration'),.001,120,'video duration');width=number(info.get('width'),1,4096,'video width');height=number(info.get('height'),1,4096,'video height')
                if width*height>4096**2:raise ValueError('Video exceeds the resolution limit')
            if asset['kind']=='lyric_alignment':
                from _gbr_alignment import alignment_result
                data=json.loads(await self.bucket.read(obj['key'],MAX_JSON))
                if data.get('source_sha256')!=task['input_sha256']:raise ValueError('Alignment belongs to different audio')
                if task['recipe'].get('stems_only'):
                    if not data.get('stems_only'):raise ValueError('Update the processing worker for Demucs-only separation')
                    clean=data
                else:clean=alignment_result(data,task['recipe']['song_project']['words'],task['recipe']['source_duration'])
                if canonical(clean['words'])!=canonical(data['words']):
                    raw=canonical(clean).encode();digest=sha(raw);key='gbr/studio/objects/'+digest[:2]+'/'+digest
                    await self.bucket.put(key,raw,'application/json');await self.register_object(digest,key,len(raw),'application/json')
                    asset={**asset,'sha256':digest,'size':len(raw)};obj={**obj,'key':key}
            aid=identifier+'-'+str(index);meta=canonical({**asset.get('metadata',{}),'processing_task_id':identifier,'source_generation_id':task['generation_id']})
            statements.extend([('INSERT INTO gbr_cloud_assets VALUES(?,?,?,?,?)',(aid,task['generation_id'],asset['kind'],asset['sha256'],meta)),
                               ('INSERT OR IGNORE INTO generation_artifacts VALUES(?,NULL,?,?,?,?,NULL,?)',(aid,asset['kind'],asset['sha256'],'r2://gbr-studio-data/'+obj['key'],asset['size'],meta))])
        # Verify the lease and saved head again within the result transaction.
        statements.insert(0,('INSERT INTO gbr_cloud_guards SELECT CASE WHEN EXISTS(SELECT 1 FROM gbr_cloud_dispatch d JOIN processing_tasks t ON t.id=d.task_id JOIN gbr_cloud_projects p ON p.generation_id=t.generation_id WHERE d.task_id=? AND d.worker_id=? AND d.lease_sha256=? AND d.lease_until>? AND t.status=\'running\' AND d.revision_id IS p.head_id) THEN 1 ELSE 0 END',
                             (identifier,device,sha(token.encode()),time.time())))
        if task['kind']=='release_prepare':
            if self.public is None:raise ValueError('Public bucket binding is missing')
            await self.db.batch([statements[0],('UPDATE gbr_cloud_dispatch SET publishing=1,lease_until=? WHERE task_id=?',(time.time()+120,identifier)),('DELETE FROM gbr_cloud_guards',())])
            try:
                await self.progress(identifier,device,token,{'phase':'publishing','message':'Copying approved release assets and updating the website catalogue'})
                from .publication import publish
                track=await publish(self,self.public,task,assets,device,token)
                recipe={**task['recipe'],'track':track,'published_visibility':track['visibility']};encoded,ref=await self.encoded_recipe(recipe)
                statements.extend([('UPDATE processing_tasks SET recipe_json=? WHERE id=?',(encoded,identifier)),
                    ("DELETE FROM _gbr_payload_refs WHERE table_name='processing_tasks' AND row_id=(SELECT rowid FROM processing_tasks WHERE id=?) AND column_name='recipe_json'",(identifier,)),
                    *self.ref_statements(identifier,ref),
                    ("UPDATE publishing_selection SET status='published',updated_at=? WHERE generation_id=?",(now(),task['generation_id']))])
            except Exception as exc:
                await self.db.batch([("UPDATE processing_tasks SET status='failed',completed_at=?,error=? WHERE id=?",(now(),str(exc)[:2000],identifier)),
                    ("UPDATE gbr_cloud_worker_runs SET status='failed',finished_at=? WHERE attempt_id=?",(time.time(),sha(token.encode()))),
                    ('UPDATE gbr_cloud_dispatch SET publishing=0,lease_until=NULL,lease_sha256=NULL WHERE task_id=?',(identifier,))])
                raise
        measured=body.get('measurements',{})
        if not isinstance(measured,dict) or len(canonical(measured))>16000:raise ValueError('Processing measurements exceed their size limit')
        elapsed=measured.get('compute_seconds')
        if type(elapsed) not in (int,float) or not math.isfinite(elapsed) or not 0<=elapsed<=86400:elapsed=None
        statements.extend([("UPDATE processing_tasks SET status='done',completed_at=?,telemetry_json=?,error=NULL WHERE id=?",(now(),canonical({'phase':'complete','fraction':1,'message':'Processing complete','measurements':measured}),identifier)),
                           ("UPDATE gbr_cloud_worker_runs SET status='done',finished_at=?,compute_seconds=? WHERE attempt_id=?",(time.time(),elapsed,sha(token.encode()))),
                           ('UPDATE gbr_cloud_dispatch SET lease_until=NULL,lease_sha256=NULL,publishing=0 WHERE task_id=?',(identifier,)),('DELETE FROM gbr_cloud_guards',())])
        await self.db.batch(statements)
        return {'accepted':True,'id':identifier}

    async def fail(self,identifier,device,token,message):
        await self.lease(identifier,device,token)
        await self.db.batch([('INSERT INTO gbr_cloud_guards SELECT CASE WHEN EXISTS(SELECT 1 FROM gbr_cloud_dispatch d JOIN processing_tasks t ON t.id=d.task_id WHERE d.task_id=? AND d.worker_id=? AND d.lease_sha256=? AND d.lease_until>? AND d.publishing=0 AND t.status=\'running\') THEN 1 ELSE 0 END',(identifier,device,sha(token.encode()),time.time())),
                             ("UPDATE processing_tasks SET status='failed',completed_at=?,error=? WHERE id=?",(now(),str(message)[:3000],identifier)),
                             ("UPDATE gbr_cloud_worker_runs SET status='failed',finished_at=? WHERE attempt_id=?",(time.time(),sha(token.encode()))),
                             ('UPDATE gbr_cloud_dispatch SET lease_until=NULL,lease_sha256=NULL WHERE task_id=?',(identifier,)),('DELETE FROM gbr_cloud_guards',())])
        return {'accepted':True}

