"""D1-native research projection. Only explicitly allowlisted fields leave Studio."""
from collections import defaultdict
import json
import time
import math
import re
from pathlib import PureWindowsPath

from fastapi import APIRouter,HTTPException,Request
from .codec import canonical,sha,MAX_JSON,unpack
from .core import Conflict,now
from .publication import PUBLIC_BASE
from _gbr_generation_lineage import rank_history,public_lineage
from _gbr_preparation.release_catalogue import destination, historical_release_dates, release_day
from _gbr_writing.caption_fields import split_caption
from _gbr_writing.caption_components import terms,SENTENCE

def research_releases(catalogue):
    history=historical_release_dates()
    result=[]
    withdrawn=set(catalogue.get('withdrawn',[]))
    for track in catalogue.get('tracks',[]):
        identifier=track.get('id','')
        if identifier in withdrawn or track.get('visibility','public')!='public':
            continue
        dates=[release_day(v) for v in (track.get('release_date'),history.get(identifier),history.get(track.get('legacy_id')))]
        dates=[v for v in dates if v]
        if not dates:
            continue
        suffix=re.search(r'-([0-9a-f]{16})$',identifier)
        result.append({'title':track.get('displayTitle') or track.get('title') or identifier,
                       'hash':suffix.group(1) if suffix else None,'release_date':min(dates),
                       'artwork_url':track.get('artwork_url')})
    return result


METRICS=('audio_quality','composition','consistency','realism')
PARAMETERS=('model','dit','text_encoder','encoder_cfg','encoder_seed','top_k','sampler','scheduler','sampler_cfg','sampler_seed','sampler_steps')
ANALYSIS_FIELDS=('sample_peak_dbfs','true_peak_dbtp_4x','clipped_samples','rms_dbfs','integrated_lufs','loudness_range_lu','spectral_centroid_hz','spectral_flatness','spectral_flux','stereo_correlation','event_count')
RESOURCE_FIELDS=('stage','baseline_used_bytes','peak_allocated_bytes','peak_reserved_bytes','peak_observed_device_bytes','sampling_interval_ms','coverage')
POINTER='gbr/v2/research.json'
PAGE=200
try:
    from ._research_seed import STYLE_SOURCES,LEGACY_LINKS
except ImportError:
    STYLE_SOURCES={};LEGACY_LINKS=[]


def obj(value):
    if isinstance(value,dict):return value
    try:
        result=json.loads(value or '{}')
        return result if isinstance(result,dict) else {}
    except (ValueError,TypeError):return {}


def caption_source(value):
    # Official provenance requires affirmative evidence. Legacy/unknown is Custom.
    return 'sample' if str(value or '').strip().lower() in ('sample','official','minimax') else 'custom'


def number(v):return type(v) in (int,float) and math.isfinite(v)


def mean(values):
    selected=[v for v in values if number(v)]
    return sum(selected)/len(selected) if selected else None


def maximum(values):return max((v for v in values if number(v)),default=None)


def pricing(spans):
    """Never count inclusive parent prices as well as their children."""
    by_id={s['id']:s for s in spans}
    priced={s['id']:s for s in spans if number(s['estimated_cost']) and s['currency']=='USD'}
    counted=[]
    for span in priced.values():
        parent=span['parent_id'];seen=set()
        while parent in by_id and parent not in seen:
            seen.add(parent)
            if parent in priced and by_id[parent]['includes_children']:break
            parent=by_id[parent]['parent_id']
        else:
            counted.append(span)
    complete=any(s['stage']=='total' and not s['parent_id'] and s['includes_children'] for s in counted)
    known=sum(s['estimated_cost'] for s in counted) if counted else None
    return {'estimated_cost_usd':known if complete else None,'known_cost_usd':known,'pricing_complete':complete,
            'cost_basis':sorted({s['cost_basis'] for s in counted if s['cost_basis']})}


# Single reference rate for the full pod runtime; never sum nested timing spans.
RUNPOD_RATES={
 'rtx 2000 ada':.24,'rtx a4000':.25,'rtx a4500':.25,'rtx a5000':.27,'rtx 4000 ada':.28,
 'rtx 3090':.50,'rtx pro 4000':.57,'a40':.59,'l4':.69,'rtx a6000':.69,'pro 6000 mig 24gb':.69,
 'rtx pro 4500':.72,'rtx pro 4500 se':.72,'l40':.82,'rtx 4090':.89,'l40s':1.09,'rtx 6000 ada':1.09,
 'rtx 5090':1.39,'pro 6000 mig 48gb':1.39,'a100 pcie':2.09,'a100 sxm':2.19,'rtx pro 6000':2.69,
 'rtx pro 6000 wk':2.79,'h100 pcie':2.89,'h100 nvl':3.19,'h200 nvl':3.79,'h100 sxm':4.39,
 'h200 sxm':5.29,'b200':8.99,'b300':9.29,'b300 pc':9.29,'mi300x':2.39,'mi350x':5.49,
}

def pod_hourly(gpu):
    import re
    name=str(gpu or '').lower()
    name=re.sub(r'[^a-z0-9]+',' ',name).strip()
    name=re.sub(r'\b(?:nvidia|geforce|generation|blackwell|amd|tesla)\b',' ',name)
    name=' '.join(name.split()).replace('24 gb','24gb').replace('48 gb','48gb')
    if 'mig' in name and '6000' in name:
        if '24gb' in name or '1g 24gb' in name:return RUNPOD_RATES['pro 6000 mig 24gb']
        if '48gb' in name or '2g 48gb' in name:return RUNPOD_RATES['pro 6000 mig 48gb']
        return None
    name=name.replace('workstation edition','wk').replace('workstation','wk').replace('server edition','').replace('sxm4','sxm').replace('sxm5','sxm')
    for key in sorted(RUNPOD_RATES,key=len,reverse=True):
        if re.search(r'(?<![a-z0-9])'+re.escape(key)+r'(?![a-z0-9])',name):return RUNPOD_RATES[key]
    return None

def pod_cost(gpu,seconds,compute=None):
    rate=pod_hourly(gpu)
    full=rate*seconds/3600 if rate is not None and number(seconds) and seconds>=0 else None
    partial=rate*compute/3600 if rate is not None and number(compute) and compute>=0 else None
    return {'hourly_usd':rate,'estimated_cost_usd':full,'known_cost_usd':full if full is not None else partial,
            'pricing_complete':full is not None,'cost_basis':['GPU hourly rate'] if rate is not None else []}


def bucket(rows,key):
    groups=defaultdict(list)
    for row in rows:groups[row[key]].append(row)
    return groups


async def hydrate_fields(studio,table,rows,fields):
    """Only hydrate selected externalized columns, never original paths/YAML blobs."""
    rows_by_id={row['rid']:row for row in rows if row.get('rid') is not None}
    if rows_by_id:
        refs=await studio.db.all("""SELECT row_id,column_name,reference_json FROM _gbr_payload_refs
            WHERE table_name=? AND row_id IN (SELECT value FROM json_each(?))
              AND column_name IN (SELECT value FROM json_each(?))""",(table,canonical(list(rows_by_id)),canonical(list(fields))))
        for ref in refs:
            value=json.loads(ref['reference_json'])
            rows_by_id[ref['row_id']][ref['column_name']]=unpack(await studio.bucket.read(value['key'],MAX_JSON),value)


def safe_checkpoint(value):
    if not isinstance(value,str):return value
    return PureWindowsPath(value).name if '/' in value or '\\' in value else value


def components(caption):
    if not isinstance(caption,str):return []
    found=set()
    for field,value in split_caption(caption).items():
        for sentence in SENTENCE.split(value):
            for kind,label,uncertain in terms(field,sentence):
                if not uncertain:found.add((kind,label))
    return [kind+': '+label for kind,label in sorted(found)]


async def project(studio,*,private=False,after=None,page_size=PAGE,audio_ids=None):
    """One recording per PCM identity; bulk queries per cursor page, no local SQLite."""
    db=studio.db;output=[];cursor=after or '';hidden_count=0;lineage_rows=[];receipts=[]
    hidden_prefixes=set();hidden_releases=set()
    if studio.public:
        hidden_path,_=destination('hidden')
        hidden_raw,_=await studio.public.read_version(hidden_path,MAX_JSON)
        for track in obj(hidden_raw.decode() if hidden_raw else None).get('tracks',[]):
            identifier=track.get('id','')
            if identifier.startswith('gbr-') and len(identifier.rsplit('-',1)[-1])==16:hidden_prefixes.add(identifier.rsplit('-',1)[-1])
            if track.get('release_id'):hidden_releases.add(track['release_id'])
    from .release_restriction import restricted_audio,mask_research_row
    tables={r['name'] for r in await db.all("SELECT name FROM sqlite_master WHERE type IN ('table','view')")}
    while True:
        if audio_ids is not None:
            audios=await db.all('SELECT id,pcm_sha256,duration FROM audio WHERE id IN (SELECT value FROM json_each(?)) ORDER BY id',(canonical(audio_ids),))
        else:
            audios=await db.all('SELECT id,pcm_sha256,duration FROM audio WHERE id>? ORDER BY id LIMIT ?',(cursor,page_size))
        if not audios:break
        cursor=audios[-1]['id'];ids=canonical([a['id'] for a in audios])
        restricted=await restricted_audio(studio,[a['id'] for a in audios])
        generations=await db.all("""SELECT g.id,g.audio_id,g.song_id,g.generation_timestamp,g.original_filename,g.created_at,
            s.title,s.genre,s.cluster,m.rowid rid,m.parsed_json,m.embedded_json,m.yaml_sha256,m.hardware,
            m.model,m.dit,m.text_encoder,m.encoder_cfg,m.encoder_seed,m.top_k,m.sampler,m.scheduler,m.sampler_cfg,m.sampler_seed,m.sampler_steps,
            p.status publishing_status FROM generations g JOIN songs s ON s.id=g.song_id
            LEFT JOIN generation_metadata m ON m.generation_id=g.id LEFT JOIN publishing_selection p ON p.generation_id=g.id
            WHERE g.audio_id IN (SELECT value FROM json_each(?)) ORDER BY g.created_at,g.id""",(ids,))
        research_results={}
        if 'gbr_cloud_research_results' in tables:
            research_results={r['generation_id']:r for r in await db.all("""SELECT x.generation_id,x.campaign_id,x.ordinal FROM gbr_cloud_research_results x
                JOIN generations g ON g.id=x.generation_id WHERE g.audio_id IN (SELECT value FROM json_each(?))""",(ids,))}
        if not generations:
            if after is not None or audio_ids is not None:break
            continue
        await hydrate_fields(studio,'generation_metadata',generations,('parsed_json','embedded_json'))
        by_audio=bucket(generations,'audio_id');gids=canonical([g['id'] for g in generations])
        identities={}
        if 'gbr_catalogue_recordings' in tables:
            from .identity_sql import joins
            join,identity=joins()
            fields=('song_key','variant_key','caption_id','caption_root','caption_style','catalogue_title','caption_version')
            projection=','.join(identity[k]+' AS '+k for k in fields)
            identities={r['generation_id']:r for r in await db.all(f'''SELECT g.id generation_id,{projection}
                FROM generations g JOIN gbr_cloud_projects c ON c.generation_id=g.id
                LEFT JOIN gbr_cloud_review_takes t ON t.generation_id=g.id
                LEFT JOIN generation_metadata m ON m.generation_id=g.id {join}
                WHERE g.id IN (SELECT value FROM json_each(?))''',(gids,))}
        reviews=await db.all("""SELECT id,generation_id,audio_id,reviewer_id,created_at,assessment_revision,tags_recorded,
            audio_quality,composition,consistency,realism,revision FROM latest_reviewer_reviews
            WHERE audio_id IN (SELECT value FROM json_each(?)) ORDER BY revision,id""",(ids,))
        by_review=bucket(reviews,'audio_id')
        tags=bucket(await db.all("""SELECT t.review_id,t.tag_id,t.polarity FROM review_tags t JOIN latest_reviewer_reviews r ON r.id=t.review_id
            WHERE r.audio_id IN (SELECT value FROM json_each(?))""",(ids,)),'review_id')
        release_rows=await db.all("""SELECT t.rowid rid,t.id,t.generation_id,t.kind,t.recipe_json FROM processing_tasks t
            WHERE t.generation_id IN (SELECT value FROM json_each(?)) AND t.kind IN ('release_prepare','release_publish','showcase_move')
              AND t.status='done' ORDER BY t.rowid""",(gids,))
        await hydrate_fields(studio,'processing_tasks',release_rows,('recipe_json',))
        placements={}
        for release in release_rows:
            recipe=obj(release['recipe_json']);gid=release['generation_id']
            track=obj(recipe.get('track'));legacy=obj(recipe.get('legacy_track'))
            room=track.get('visibility') or recipe.get('published_visibility') or recipe.get('visibility') or obj(recipe.get('release_options')).get('visibility') or obj(recipe.get('options')).get('visibility')
            if release['id'] in hidden_releases:room='hidden'
            if room!='public':placements[gid]=room or 'unknown'
            elif release['kind']=='release_publish' or track.get('id') or release['kind']=='showcase_move':placements[gid]='public'
            if (rid:=track.get('id') or legacy.get('id')) and room=='public':receipts.append({'generation_id':gid,'release_id':rid})
        links=await db.all("""SELECT l.review_generation_id,l.run_id FROM generation_output_links l
            WHERE l.review_generation_id IN (SELECT value FROM json_each(?))""",(gids,))
        by_generation=defaultdict(set)
        for link in links:by_generation[link['review_generation_id']].add(link['run_id'])
        file_links=await db.all("""SELECT DISTINCT f.audio_id,a.run_id FROM generation_artifacts a
            JOIN generation_runs r ON r.id=a.run_id JOIN media_files f ON f.sha256=a.sha256 AND f.size=a.size_bytes
            WHERE f.audio_id IN (SELECT value FROM json_each(?)) AND a.kind='audio' AND r.status='succeeded'
              AND length(a.sha256)=64 AND a.sha256 NOT GLOB '*[^0-9a-f]*'""",(ids,))
        by_file=defaultdict(set)
        for link in file_links:by_file[link['audio_id']].add(link['run_id'])
        run_ids=canonical(sorted({l['run_id'] for l in links+file_links}))
        runs=await db.all("""SELECT rowid rid,id,song_id,variant_id,title,cluster,style,template_id,effective_json,requested_json,completed_at
            FROM generation_runs WHERE id IN (SELECT value FROM json_each(?))""",(run_ids,))
        await hydrate_fields(studio,'generation_runs',runs,('effective_json','requested_json'))
        by_run={r['id']:r for r in runs}
        affinities={r['run_id']:r['score'] for r in await db.all('SELECT run_id,score FROM gbr_cloud_run_affinity WHERE run_id IN (SELECT value FROM json_each(?))',(run_ids,))}
        artifacts=bucket(await db.all("SELECT run_id,metadata_json FROM generation_artifacts WHERE kind='audio' AND run_id IN (SELECT value FROM json_each(?))",(run_ids,)),'run_id')
        attempts=await db.all("""SELECT a.id,a.run_id,a.status,a.execution_mode,a.actual_models_json,a.started_at,a.completed_at,
            w.gpu_name,w.usable_vram_bytes,w.hardware_json,w.environment_json FROM generation_attempts a
            LEFT JOIN worker_sessions w ON w.id=a.worker_session_id WHERE a.run_id IN (SELECT value FROM json_each(?))
            ORDER BY a.started_at,a.id""",(run_ids,))
        attempt_ids=canonical([a['id'] for a in attempts])
        spans=bucket(await db.all('SELECT * FROM generation_timing_spans WHERE attempt_id IN (SELECT value FROM json_each(?))',(attempt_ids,)),'attempt_id')
        resources=bucket(await db.all('SELECT attempt_id,'+','.join(RESOURCE_FIELDS)+' FROM generation_resource_measurements WHERE attempt_id IN (SELECT value FROM json_each(?))',(attempt_ids,)),'attempt_id')
        by_attempt=bucket(attempts,'run_id')
        analysis=await db.all("""SELECT a.audio_id,a.metrics_json,a.rowid rid FROM analyses a WHERE a.audio_id IN (SELECT value FROM json_each(?))
            AND a.rowid=(SELECT b.rowid FROM analyses b WHERE b.audio_id=a.audio_id ORDER BY b.created_at DESC,b.rowid DESC LIMIT 1)""",(ids,))
        await hydrate_fields(studio,'analyses',analysis,('metrics_json',));by_analysis={a['audio_id']:obj(a['metrics_json']) for a in analysis}
        signals=await db.all('SELECT audio_id,metrics_json FROM gbr_cloud_audio_analysis WHERE audio_id IN (SELECT value FROM json_each(?))',(ids,))
        by_analysis.update({a['audio_id']:obj(a['metrics_json']) for a in signals})
        defect_rows=[]
        for table in ('review_defects','gbr_cloud_review_defects'):
            if table in tables:
                defect_rows.extend(await db.all(f"SELECT generation_id,markers_json FROM {table} WHERE completed=1 AND generation_id IN (SELECT value FROM json_each(?))",(gids,)))
        defects=bucket(defect_rows,'generation_id')
        for audio in audios:
            aid=audio['id'];choices=by_audio[aid]
            if not choices:continue
            hidden=aid[:16] in hidden_prefixes or any(g['id'] in placements and placements[g['id']]!='public' for g in choices)
            hidden_count+=int(hidden)
            # Do not publish research-only audio/data to the current public explorer.
            if not private:
                if hidden:continue
                choices=[g for g in choices if g['id'] not in research_results]
                if not choices:continue
            current=by_review[aid] if private else [r for r in by_review[aid] if r['generation_id'] not in research_results]
            preferred=current[-1]['generation_id'] if current else choices[-1]['id']
            g=next((item for item in choices if item['id']==preferred),choices[-1])
            meta=obj(g['parsed_json']);embedded=obj(g['embedded_json'])
            linked=by_generation[g['id']]
            if not linked:linked=set(by_file[aid]).union(*(by_generation[item['id']] for item in choices))
            run=by_run.get(next(iter(linked))) if len(linked)==1 else None
            effective=obj(run['effective_json']) if run else {};requested=obj(run['requested_json']) if run else {}
            execution=obj(requested.get('execution'))
            values={k:effective.get(k,g[k] if g[k] is not None else meta.get(k)) for k in PARAMETERS}
            for k in ('encoder_seed','sampler_seed'):values[k]=str(values[k]) if values[k] is not None else None
            for k in ('model','dit','text_encoder'):values[k]=safe_checkpoint(values[k])
            metrics={k:mean(r[k] for r in current) for k in METRICS}
            history=[]
            for attempt in by_attempt[run['id']] if run else []:
                timing=spans[attempt['id']];resource=resources[attempt['id']]
                hardware=obj(attempt['hardware_json']);software=obj(attempt['environment_json']);models=obj(attempt['actual_models_json'])
                total=next((s['duration_seconds'] for s in timing if s['stage']=='total' and not s['parent_id']),None)
                compute=next((s['duration_seconds'] for s in timing if s['stage']=='comfy_execution'),None)
                history.append({'attempt_id':attempt['id'],'status':attempt['status'],'execution_mode':attempt['execution_mode'],
                    'gpu_name':attempt['gpu_name'] or (obj(meta.get('hardware')).get('gpu_name') if attempt['execution_mode']=='hosted_comfyui' else None),
                    'usable_vram_bytes':attempt['usable_vram_bytes'] or (obj(meta.get('hardware')).get('usable_vram_bytes') if attempt['execution_mode']=='hosted_comfyui' else None),
                    'wall_seconds':total,'compute_seconds':compute,'cpu':hardware.get('cpu'),'ram_total_bytes':hardware.get('ram_total_bytes'),
                    'model_revision':models.get('revision'),'software':{k:software.get(k) for k in ('torch','diffusers','transformers')},
                    'stages':[{k:s[k] for k in ('stage','duration_seconds','includes_children')} for s in timing],
                    'resources':[{k:r[k] for k in RESOURCE_FIELDS} for r in resource],
                    **{k:maximum(r[k] for r in resource) for k in ('peak_allocated_bytes','peak_reserved_bytes','peak_observed_device_bytes')},**pod_cost(attempt['gpu_name'] or obj(meta.get('hardware')).get('gpu_name') or g['hardware'],total,compute)})
            actual=next((a for a in reversed(history) if a['status']=='succeeded'),{})
            cache_status=None
            for artifact in artifacts[(run or {}).get('id')]:
                details=obj(artifact['metadata_json']);encoding=obj(details.get('encoding'))
                if details.get('attempt_id')==actual.get('attempt_id') and encoding.get('status') in ('hit','miss','disabled'):cache_status=encoding['status']
            source=caption_source(STYLE_SOURCES.get((run or {}).get('template_id')) or meta.get('caption_source'))
            row={'id':aid,'audio_hash':audio['pcm_sha256'],'generation_id':g['id'],'generation_ids':[item['id'] for item in choices],
                 'run_id':run['id'] if run else None,'ambiguous_run_link':len(linked)>1,'song_id':(run or {}).get('song_id') or meta.get('song_id') or g['song_id'],
                 'variant_id':(run or {}).get('variant_id') or meta.get('variant_id'),'title':(run or {}).get('title') or meta.get('title') or g['title'],
                 'cluster':(run or {}).get('cluster') or meta.get('cluster') or g['cluster'],
                 'version':(run or {}).get('style') or meta.get('style') or meta.get('style_primary') or g['genre'],
                 'generation_timestamp':g['generation_timestamp'] or (run or {}).get('completed_at') or g['created_at'],
                 'generation_datetime':meta.get('generation_datetime'),'duration':audio['duration'],'audio_file':PureWindowsPath(g['original_filename']).name,
                 'missing_yaml':not bool(g['yaml_sha256']),'published':any(item['publishing_status']=='published' for item in choices),
                 'publishing_status':g['publishing_status'] or 'not_selected','review_model':'four-metric-0-5','review_metrics':metrics,
                 'quality_score':mean(metrics.values()),'review_count':len(current),'current_reviews':[{'review_id':r['id'],
                   'reviewer_key':sha(r['reviewer_id'].encode())[:16],'reviewed_at':r['created_at'],'revision':r['assessment_revision'],
                   'metrics':{k:r[k] for k in METRICS},'tags_recorded':bool(r['tags_recorded']),
                   'tags':[{k:t[k] for k in ('tag_id','polarity')} for t in tags[r['id']]]} for r in current],
                 'caption_source':source,'sample_affinity':affinities.get((run or {}).get('id')),'template_id':(run or {}).get('template_id'),'encoding_cache':execution.get('encoding_cache'),
                 'cache_status':cache_status,'memory_profile':execution.get('memory_profile'),
                 'gpu_name':actual.get('gpu_name') or (g['hardware'] if private else None),'usable_vram_bytes':actual.get('usable_vram_bytes'),
                 'execution_mode':actual.get('execution_mode'),'wall_seconds':actual.get('wall_seconds'),'compute_seconds':actual.get('compute_seconds'),
                 'peak_allocated_bytes':actual.get('peak_allocated_bytes'),'peak_observed_device_bytes':actual.get('peak_observed_device_bytes'),
                 'attempts':history,'audio_analysis':{k:by_analysis.get(aid,{}).get(k) for k in ANALYSIS_FIELDS},**values}
            identity=identities.get(g['id']) or {}
            if identity.get('catalogue_title'):row.update(title=identity['catalogue_title'],song_id=identity['song_key'])
            if identity.get('variant_key'):row['variant_id']=identity['variant_key']
            if identity.get('caption_root'):row.update(cluster=identity['caption_root'],version=identity['caption_style'])
            if identity.get('caption_id') in STYLE_SOURCES:
                row['caption_source']=caption_source(STYLE_SOURCES[identity['caption_id']])
            for field in ('caption','lyrics'):
                value=effective.get(field) or meta.get(field) or embedded.get(field)
                if isinstance(value,str):row[field+'_words']=len(value.split());row[field+'_chars']=len(value)
            assessed=[json.loads(d['markers_json']) for d in defects[g['id']]]
            if assessed:
                row['defect_review']={'passes':len(assessed),'clean_passes':sum(not marks for marks in assessed),
                    'counts':{c:sum(m['category']==c for marks in assessed for m in marks) for c in ('glitch','inconsistency','invented_lyrics','breakdown')}}
            if private:
                research=research_results.get(g['id'])
                row['generation_purpose']='research' if research else 'studio'
                row['campaign_id']=research['campaign_id'] if research else meta.get('campaign_id')
                row['campaign_ordinal']=research['ordinal'] if research else meta.get('campaign_ordinal')
                row['research_generation_ids']=[item['id'] for item in choices if item['id'] in research_results]
                row['components']=components(effective.get('caption') or meta.get('caption') or embedded.get('caption'))
                row['hidden']=hidden
                row['do_not_release']=aid in restricted
            elif aid in restricted:
                output.append(mask_research_row(row,len(output)+1))
                continue
            lineage_rows.append({**{k:row[k] for k in ('generation_id','song_id','variant_id','title','cluster','run_id','generation_timestamp','generation_datetime','audio_file','encoder_seed','sampler_seed')},
                                 'recording_id':aid,'song_key':g['song_id'],'style':row['version'],'indexed_at':g['created_at']})
            output.append(row)
        if after is not None or audio_ids is not None:break
    stamp=now()
    ranks=rank_history(lineage_rows,scope='synced',through=stamp[:10])
    if private:
        for row in output:row['lineage']=ranks.get(row['id'])
    result={'format':'gbr-platform-analytics-v1','generated_at':stamp,'review_model':'four-metric-0-5',
            'recording_scope':'one row per PCM recording; D1 synced ledger','review_scope':'latest reviewer revisions',
            'count':len(output),'review_count':sum(r['review_count'] for r in output),'generations':output,
            'tag_definitions':await db.all('SELECT id,category,label,active FROM review_tag_definitions ORDER BY category_order,sort_order,id')}
    if private:result['hidden_count']=hidden_count
    if after is not None:result['next_cursor']=cursor if audios and len(audios)==page_size else None
    return result,lineage_rows,ranks,receipts


# Private projections are disposable derived records, never used to publish.
# TTL also covers external catalogue changes or legacy imports without triggers.
PROJECTION_TTL=7*24*60*60
PROJECTION_MAX_BYTES=256*1024
PROJECTION_BATCH=40
PROJECTION_ROWS="""SELECT a.id,coalesce(c.seq,0) local_seq,
    coalesce((SELECT seq FROM gbr_research_changes WHERE audio_id='*'),0) global_seq,
    p.local_seq cached_local,p.global_seq cached_global,p.computed_at,
    p.payload_json
    FROM audio a LEFT JOIN gbr_research_changes c ON c.audio_id=a.id
    LEFT JOIN gbr_research_projection p ON p.audio_id=a.id"""


async def cached_private_projection(studio,*,after='',page_size=40,audio_ids=None,force=False,strict=False):
    """Read persisted rows; recompute only missing, changed or expired identities."""
    db=studio.db
    if audio_ids is None:
        rows=await db.all(PROJECTION_ROWS+' WHERE a.id>? ORDER BY a.id LIMIT ?',(after,page_size))
    else:
        rows=await db.all(PROJECTION_ROWS+' WHERE a.id IN (SELECT value FROM json_each(?)) ORDER BY a.id',(canonical(audio_ids),))
    timestamp=int(time.time())
    stale=[r for r in rows if force or r['cached_local']!=r['local_seq'] or r['cached_global']!=r['global_seq']
           or (r['computed_at'] or 0)<timestamp-PROJECTION_TTL]
    fresh={}
    if stale:
        projected,_,_,_=await project(studio,private=True,audio_ids=[r['id'] for r in stale])
        fresh={r['id']:r for r in projected['generations']}
        statements=[]
        for r in stale:
            raw=canonical(fresh.get(r['id']))
            if len(raw.encode())>PROJECTION_MAX_BYTES:
                if strict:raise ValueError('Research projection exceeds cache size limit')
                continue
            # Store the version observed before reading source data. If a change
            # raced the projection, the next request still sees a stale row.
            statements.append(("""INSERT INTO gbr_research_projection(audio_id,local_seq,global_seq,computed_at,payload_json)
                VALUES(?,?,?,?,?) ON CONFLICT(audio_id) DO UPDATE SET
                local_seq=excluded.local_seq,global_seq=excluded.global_seq,
                computed_at=excluded.computed_at,payload_json=excluded.payload_json
                WHERE excluded.local_seq>=gbr_research_projection.local_seq
                AND excluded.global_seq>=gbr_research_projection.global_seq
                AND excluded.computed_at>=gbr_research_projection.computed_at""",
                (r['id'],r['local_seq'],r['global_seq'],timestamp,raw)))
        if statements:
            # Cache writes must never make the underlying research unavailable.
            try:await db.batch(statements)
            except Exception:
                if strict:raise
                import logging
                logging.getLogger(__name__).exception('Research projection cache write failed')
    stale_ids={r['id'] for r in stale}
    output=[]
    for r in rows:
        value=fresh.get(r['id']) if r['id'] in stale_ids else json.loads(r['payload_json'])
        if value is not None:
            value['caption_source']=caption_source(value.get('caption_source'))
            output.append(value)
    return {'format':'gbr-platform-analytics-v1','generated_at':now(),'review_model':'four-metric-0-5',
            'recording_scope':'one row per PCM recording; D1 synced ledger','review_scope':'latest reviewer revisions',
            'count':len(output),'review_count':sum(r['review_count'] for r in output),'generations':output,
            'hidden_count':sum(bool(r.get('hidden')) for r in output),'cache_misses':len(stale),
            'tag_definitions':await db.all('SELECT id,category,label,active FROM review_tag_definitions ORDER BY category_order,sort_order,id'),
            'next_cursor':rows[-1]['id'] if audio_ids is None and len(rows)==page_size else None}


async def refresh_private_projection(studio,limit=PROJECTION_BATCH):
    """Warm a bounded number of dirty or new rows without an open browser."""
    limit=max(1,min(PROJECTION_BATCH,int(limit)))
    rows=await studio.db.all("""SELECT a.id FROM audio a
        LEFT JOIN gbr_research_changes c ON c.audio_id=a.id
        LEFT JOIN gbr_research_projection p ON p.audio_id=a.id
        WHERE p.audio_id IS NULL OR p.local_seq<>coalesce(c.seq,0)
          OR p.global_seq<>coalesce((SELECT seq FROM gbr_research_changes WHERE audio_id='*'),0)
          OR p.computed_at<?
        ORDER BY CASE WHEN c.seq IS NOT NULL AND p.local_seq IS NOT NULL AND c.seq<>p.local_seq THEN 0
                      WHEN p.audio_id IS NULL THEN 1 ELSE 2 END,a.id LIMIT ?""",
        (int(time.time())-PROJECTION_TTL,limit))
    if rows:await cached_private_projection(studio,audio_ids=[r['id'] for r in rows])
    return len(rows)


async def publish(studio,*,allow_smaller=False,only_changed=False):
    from .research_backfill import status
    backfill=await status(studio)
    if not backfill or backfill['state']!='complete':
        raise Conflict('Historical research backfill must finish validation before publication.')
    if not studio.public:raise ValueError('Public research storage is unavailable')
    old,etag=await studio.public.read_version(POINTER,MAX_JSON)
    previous=obj(old.decode() if old else None)
    # A scheduled no-change run must not rescan/hydrate the complete ledger.
    signature=None
    ledger_version=None
    if only_changed:
        ledger_version=(await studio.one('SELECT coalesce(max(seq),0) version FROM gbr_research_changes'))['version']
        # The indexed sequence check avoids repeated table count/PRAGMA scans on
        # idle ticks. Keep the existing hourly full verification for data sources
        # outside the relational change index (including R2 release manifests).
        if previous.get('privacy_policy')==1 and previous.get('ledger_change_version')==ledger_version and time.time()-previous.get('ledger_checked_at',0)<3600:return previous
        tables={r['name'] for r in await studio.db.all("SELECT name FROM sqlite_master WHERE type='table'")}
        tracked=('generations','audio','generation_metadata','reviews','reviewers','bookmarks','publishing_selection','generation_runs','generation_attempts','generation_timing_spans','generation_resource_measurements','generation_artifacts','generation_output_links','analyses','gbr_cloud_audio_analysis','processing_tasks','gbr_cloud_run_affinity','review_history','catalogue_songs','catalogue_variants')
        # rowid catches inserts; selected timestamps catch in-place changes.
        parts=['caption-source-custom-v3-privacy-v1',ledger_version]
        for table in tracked:
            if table not in tables:continue
            columns={r['name'] for r in await studio.db.all('PRAGMA table_info('+table+')')}
            stamps=[c for c in ('updated_at','created_at','completed_at','revision') if c in columns]
            where=" WHERE action<>'public_research_published'" if table=='review_history' else ''
            parts.append(await studio.one("SELECT count(*) n,max(rowid) last"+''.join(',max('+c+') '+c for c in stamps)+' FROM '+table+where))
        signature=sha(canonical(parts).encode())
        if previous.get('ledger_signature')==signature and time.time()-previous.get('ledger_checked_at',0)<3600:return previous
    payload,rows,ranks,receipts=await project(studio)
    if not payload['count']:raise ValueError('No eligible D1 recordings to publish')
    if not allow_smaller and payload['count']<previous.get('recordings',0):
        raise Conflict('D1 research has fewer recordings than the published snapshot. Finish historical reconciliation or explicitly confirm the smaller snapshot.')
    data_hash=sha(canonical({k:v for k,v in payload.items() if k!='generated_at'}).encode())
    if only_changed and previous.get('data_sha256')==data_hash:
        checked={**previous,'privacy_policy':1,'ledger_signature':signature,'ledger_change_version':ledger_version,'ledger_checked_at':time.time()}
        if not await studio.public.compare_put(POINTER,(canonical(checked)+'\n').encode(),etag):
            raise Conflict('Another research snapshot was published. Refresh and retry.')
        return checked
    raw=(canonical(payload)+'\n').encode();digest=sha(raw);key='gbr/v2/research/'+digest+'.json'
    # Map only actual public catalogue entries. A hidden alias never enters rows.
    path,_=destination('public');catalogue,_=await studio.public.read_version(path,MAX_JSON)
    tracks=obj(catalogue.decode() if catalogue else None).get('tracks',[])
    by_gen={gid:r['id'] for r in payload['generations'] for gid in r['generation_ids']}
    resolved=[{'recording_id':by_gen[r['generation_id']],'release_id':r['release_id']} for r in receipts if r['generation_id'] in by_gen]
    masked_count=sum(bool(r.get('do_not_release')) for r in payload['generations'])
    manifest={'format':'gbr-public-research-v1','url':PUBLIC_BASE+'/'+key,'sha256':digest,'recordings':payload['count'],
              'generated_at':payload['generated_at'],'privacy_policy':1,'masked_count':masked_count,'data_sha256':data_hash,'ledger_signature':signature,'ledger_change_version':ledger_version,'ledger_checked_at':time.time(),'generation_lineage':public_lineage(tracks,rows,ranks,legacy_rows=LEGACY_LINKS,receipts=resolved)}
    await studio.public.put(key,raw,'application/json')
    if not await studio.public.compare_put(POINTER,(canonical(manifest)+'\n').encode(),etag):
        raise Conflict('Another research snapshot was published. Refresh and retry.')
    await studio.db.batch([("INSERT INTO review_history(action,details_json,created_at) VALUES('public_research_published',?,?)",(canonical(manifest),now()))])
    if masked_count and masked_count!=previous.get('masked_count'):
        await retire_research_snapshots(studio,manifest,previous)
    return manifest


PLAYGROUND_PARAMETERS=(*PARAMETERS,'vae','duration')
PLAYGROUND_PAGE=100


async def retire_research_snapshots(studio,manifest,previous):
    """Retire only superseded public research exports whose canonical URL is known."""
    old_keys={previous.get('url')}
    old_keys.update(r['url'] for r in await studio.db.all(
        "SELECT DISTINCT json_extract(details_json,'$.url') url FROM review_history WHERE action='public_research_published' AND json_valid(details_json) AND json_extract(details_json,'$.generated_at')<=?",(previous.get('generated_at',''),)))
    current,_=await studio.public.read_version(POINTER,MAX_JSON)
    current_url=obj(current.decode() if current else None).get('url')
    for url in old_keys:
        if isinstance(url,str) and url!=manifest['url'] and re.fullmatch(re.escape(PUBLIC_BASE)+r'/gbr/v2/research/[0-9a-f]{64}\.json',url):
            if current_url!=url:
                await studio.public.delete(url.removeprefix(PUBLIC_BASE+'/'))


async def redact_research_snapshot(studio,song,variant):
    """Immediately mask the currently published export when a variant is locked.

    The scheduled projection still rebuilds the complete dataset. This avoids
    leaving an existing public name exposed until the next scheduled run, and
    avoids a full ledger scan on every Writing save.
    """
    if not studio.public:return
    from .release_restriction import MATCH,mask_research_row
    affected={r['audio_id'] for r in await studio.db.all(f"""SELECT DISTINCT alias.id audio_id
        FROM catalogue_variants v JOIN generations g ON {MATCH}
        JOIN audio a ON a.id=g.audio_id JOIN audio alias ON alias.id=a.id OR (a.pcm_sha256<>'' AND alias.pcm_sha256=a.pcm_sha256)
        WHERE v.song_id=? AND v.variant_id=?""",(song,variant))}
    for _ in range(5):
        raw,etag=await studio.public.read_version(POINTER,MAX_JSON)
        if not raw:return
        previous=obj(raw.decode())
        url=previous.get('url','')
        if not re.fullmatch(re.escape(PUBLIC_BASE)+r'/gbr/v2/research/[0-9a-f]{64}\.json',url):
            raise Conflict('Public research snapshot has an unrecognized location.')
        payload_raw=await studio.public.read(url.removeprefix(PUBLIC_BASE+'/'),MAX_JSON)
        if sha(payload_raw)!=previous.get('sha256'):raise Conflict('Public research snapshot checksum mismatch.')
        payload=obj(payload_raw.decode())
        if not isinstance(payload.get('generations'),list):raise Conflict('Invalid public research snapshot.')
        changed=False
        for i,row in enumerate(payload['generations']):
            if row.get('id') in affected:
                payload['generations'][i]=mask_research_row(row,i+1);changed=True
        if not changed:
            await retire_research_snapshots(studio,previous,previous)
            return
        payload['generated_at']=now()
        encoded=(canonical(payload)+'\n').encode();digest=sha(encoded);key='gbr/v2/research/'+digest+'.json'
        manifest={**previous,'url':PUBLIC_BASE+'/'+key,'sha256':digest,'generated_at':payload['generated_at'],
                  'privacy_policy':1,'masked_count':sum(bool(r.get('do_not_release')) for r in payload['generations']),'ledger_checked_at':0,'data_sha256':sha(canonical({k:v for k,v in payload.items() if k!='generated_at'}).encode())}
        await studio.public.put(key,encoded,'application/json')
        if not await studio.public.compare_put(POINTER,(canonical(manifest)+'\n').encode(),etag):continue
        await studio.db.batch([("INSERT INTO review_history(action,details_json,created_at) VALUES('public_research_published',?,?)",(canonical(manifest),now()))])
        await retire_research_snapshots(studio,manifest,previous)
        return
    raise Conflict('Public research changed repeatedly; retry the privacy update.')


def playground_controls(row,run,attempt):
    meta=obj(row.get('parsed_json'));embedded=obj(row.get('embedded_json'))
    effective=obj(run.get('effective_json'))
    models={**obj(embedded.get('models')),**obj(meta.get('models')),**obj(attempt.get('actual_models_json'))}
    result={}
    for k in PLAYGROUND_PARAMETERS:
        choices=[effective.get(k),meta.get(k),row.get(k)]
        if k in ('dit','text_encoder','vae'):choices.insert(0,models.get(k))
        value=next((v for v in choices if v is not None and v not in ('','auto') and type(v) in (str,int,float)),None)
        if value is not None and k.endswith('_seed'):value=str(value)
        if k in ('dit','text_encoder','vae'):value=safe_checkpoint(value)
        result[k]=value
    return result


# Use exactly the same identity resolution as Library. Only actual playable
# recordings are offered; historical rows remain in the research projection.
from .identity_sql import joins
from .recording_sources import SOURCE_ONLINE

identity_join,identity_fields=joins()
MEDIA_STATE="""CASE WHEN EXISTS(SELECT 1 FROM gbr_cloud_assets ca JOIN gbr_cloud_objects co ON co.sha256=ca.sha256 WHERE ca.id=c.source_asset)
 OR EXISTS(SELECT 1 FROM gbr_recording_archives ar JOIN gbr_cloud_objects co ON co.sha256=ar.object_sha256 WHERE ar.generation_id=g.id)
 OR EXISTS(SELECT 1 FROM gbr_recording_opus op JOIN gbr_cloud_objects co ON co.sha256=op.object_sha256 WHERE op.generation_id=g.id)
 OR EXISTS(SELECT 1 FROM gbr_cloud_projects cp JOIN gbr_cloud_assets ca ON ca.id=cp.source_asset AND ca.sha256=cp.source_sha256 JOIN gbr_cloud_objects co ON co.sha256=ca.sha256 WHERE cp.source_sha256=c.source_sha256 AND cp.source_sha256<>'' AND cp.manifest_key<>'') THEN 'cloud'
 WHEN EXISTS(SELECT 1 FROM gbr_recording_sources z JOIN gbr_source_workers w USING(device_id) JOIN gbr_cloud_devices d ON d.id=z.device_id WHERE z.generation_id=g.id AND w.last_seen>? AND d.revoked=0) THEN 'local'
 ELSE 'unavailable' END"""
PLAYGROUND_IDENTITY=f"""WITH identities AS (
 SELECT g.id,g.audio_id,s.title ledger_title,{identity_fields['song_key']} song_key,
 coalesce({identity_fields['variant_key']},'__unassigned__') variant_key,{MEDIA_STATE} media_state
 FROM generations g JOIN songs s ON s.id=g.song_id
 JOIN gbr_cloud_projects c ON c.generation_id=g.id
 LEFT JOIN gbr_cloud_review_takes t ON t.generation_id=g.id
 LEFT JOIN generation_metadata m ON m.generation_id=g.id
 {identity_join}
)"""

async def playground_catalogue_rows(s):
    return await s.db.all(PLAYGROUND_IDENTITY+""", groups AS (
      SELECT song_key,variant_key,max(ledger_title) ledger_title,count(*) recording_count
      FROM identities WHERE media_state<>'unavailable' GROUP BY song_key,variant_key
    ), choices AS (
      SELECT song_key,variant_key FROM groups
    )
    SELECT k.song_key song_id,k.variant_key variant_id,coalesce(cs.title,g.ledger_title,k.song_key) title,
      CASE WHEN k.variant_key='__unassigned__' THEN 'Unassigned variant'
        ELSE json_extract(CASE WHEN json_valid(cv.metadata_json) THEN cv.metadata_json ELSE '{}' END,'$.version_name') END variant_name,
      coalesce(g.recording_count,0) recording_count
    FROM choices k LEFT JOIN groups g USING(song_key,variant_key)
    LEFT JOIN catalogue_songs cs ON cs.song_id=k.song_key
    LEFT JOIN catalogue_variants cv ON cv.song_id=k.song_key AND cv.variant_id=k.variant_key
    ORDER BY title,variant_id""",(time.time()-SOURCE_ONLINE,))


async def playground_recordings(s,song,variant,cursor):
    from .identity_sql import joins
    sql,fields=joins()
    rows=await s.db.all(PLAYGROUND_IDENTITY+f"""SELECT g.id,g.audio_id,coalesce(g.generation_timestamp,g.created_at) generated_at,
        a.duration audio_duration,m.rowid rid,m.parsed_json,m.embedded_json,m.hardware,m.generation_duration,
        {','.join('m.'+k for k in PARAMETERS)},s.cluster,s.genre,
        {fields['caption_root']} caption_root,{fields['caption_style']} caption_style,
        {fields['caption_id']} caption_id,
        coalesce((SELECT manifest_key FROM gbr_recording_opus WHERE generation_id=g.id),
          (SELECT manifest_key FROM gbr_recording_archives WHERE generation_id=g.id)) archive_manifest,
        i.media_state,
        {fields['caption_version']} caption_version,
        coalesce(nullif(json_extract(CASE WHEN json_valid(c.source_json) THEN c.source_json ELSE '{{}}' END,'$.recording.style'),''),json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{{}}' END,'$.style'),s.genre) recording_style,
        coalesce(json_extract(CASE WHEN json_valid(c.source_json) THEN c.source_json ELSE '{{}}' END,'$.recording.cluster'),s.cluster) recording_root
        FROM identities i JOIN generations g ON g.id=i.id
        JOIN audio a ON a.id=g.audio_id JOIN songs s ON s.id=g.song_id
        LEFT JOIN gbr_cloud_review_takes t ON t.generation_id=g.id
        LEFT JOIN generation_metadata m ON m.generation_id=g.id
        LEFT JOIN gbr_cloud_projects c ON c.generation_id=g.id
        {sql}
        WHERE i.song_key=? AND i.variant_key=? AND i.id>? AND i.media_state<>'unavailable'
        ORDER BY i.id LIMIT ?""",(time.time()-SOURCE_ONLINE,song,variant,cursor,PLAYGROUND_PAGE))
    if not rows:
        if not cursor and not await s.one('SELECT 1 FROM catalogue_variants WHERE song_id=? AND variant_id=?',(song,variant)):
            raise HTTPException(404,'Choose an existing song and variant')
        return {'recordings':[],'next_cursor':None}
    await hydrate_fields(s,'generation_metadata',rows,('parsed_json','embedded_json'))
    gids=canonical([r['id'] for r in rows]);aids=canonical(list({r['audio_id'] for r in rows}))
    linked=bucket(await s.db.all("""SELECT l.review_generation_id,r.id,r.rowid rid,r.effective_json
        FROM generation_output_links l JOIN generation_runs r ON r.id=l.run_id
        WHERE l.review_generation_id IN (SELECT value FROM json_each(?)) AND r.status='succeeded'""",(gids,)),'review_generation_id')
    runs=[v[0] for v in linked.values() if len(v)==1]
    await hydrate_fields(s,'generation_runs',runs,('effective_json',))
    run_ids=canonical(list({r['id'] for r in runs}))
    attempts=await s.db.all("""SELECT a.id,a.run_id,a.rowid rid,a.actual_models_json,a.started_at,a.completed_at,w.gpu_name,
        a.execution_mode
        FROM generation_attempts a LEFT JOIN worker_sessions w ON w.id=a.worker_session_id
        WHERE a.run_id IN (SELECT value FROM json_each(?)) AND a.status='succeeded'""",(run_ids,))
    await hydrate_fields(s,'generation_attempts',attempts,('actual_models_json',))
    by_run=bucket(attempts,'run_id')
    timing=bucket(await s.db.all("""SELECT attempt_id,stage,duration_seconds FROM generation_timing_spans
        WHERE attempt_id IN (SELECT value FROM json_each(?)) AND
        ((stage='total' AND parent_id IS NULL) OR stage='comfy_execution')""",
        (canonical([a['id'] for a in attempts]),)),'attempt_id')
    reviews={r['audio_id']:r for r in await s.db.all("""SELECT audio_id,count(*) review_count,
        avg(audio_quality) audio_quality,avg(composition) composition,avg(consistency) consistency,avg(realism) realism
        FROM latest_reviewer_reviews WHERE audio_id IN (SELECT value FROM json_each(?)) GROUP BY audio_id""",(aids,))}
    result=[]
    for row in rows:
        matches=linked[row['id']];run=matches[0] if len(matches)==1 else {}
        choices=by_run[run.get('id')];meta=obj(row['parsed_json'])
        if not meta.get('lyrics') and not meta.get('caption') and row['archive_manifest']:
            # Locally migrated archives may have only a catalogue stub in D1.
            # Recover recorded parameters from the immutable source manifest.
            try:
                from .codec import get_json
                manifest=await get_json(s.bucket,json.loads(row['archive_manifest']))
                if manifest and not manifest.get('yaml',{}).get('editable'):
                    meta={**obj(manifest['yaml'].get('metadata')),**meta}
                    row['parsed_json']=canonical(meta)
            except (KeyError,ValueError,OSError):pass
        attempt=next((a for a in choices if a['id']==meta.get('gbr_attempt_id')),None) or (choices[0] if len(choices)==1 else {})
        review=reviews.get(row['audio_id'],{})
        hardware=obj(row['hardware'])
        measured=timing[attempt.get('id')]
        elapsed=next((v['duration_seconds'] for v in measured if v['stage']=='total' and number(v['duration_seconds'])),None)
        basis='Measured total' if elapsed is not None else None
        if elapsed is None:
            elapsed=next((v['duration_seconds'] for v in measured if v['stage']=='comfy_execution' and number(v['duration_seconds'])),None)
            if elapsed is not None:basis='Comfy execution'
        if elapsed is None and attempt.get('started_at') and attempt.get('completed_at'):
            from datetime import datetime
            try:
                elapsed=(datetime.fromisoformat(attempt['completed_at'].replace('Z','+00:00'))-datetime.fromisoformat(attempt['started_at'].replace('Z','+00:00'))).total_seconds()
                if elapsed>=0:basis='Attempt elapsed (includes overhead)'
                else:elapsed=None
            except (TypeError,ValueError):pass
        if elapsed is None and meta.get('generation_source')!='gbr_hosted_comfyui' and attempt.get('execution_mode')!='hosted_comfyui':
            # Legacy indexer stores recorded generation elapsed seconds here.
            # Hosted metadata uses the same column for requested audio duration.
            legacy=next((v for v in (meta.get('generation_seconds'),meta.get('elapsed_seconds'),row['generation_duration']) if number(v) and v>0),None)
            if legacy is not None:elapsed,basis=legacy,'Legacy recorded duration'
        result.append({'id':row['id'],'generated_at':row['generated_at'],'duration':row['audio_duration'],
            'media_state':row['media_state'],'generation_seconds':elapsed,'timing_basis':basis,
            'root':row['caption_root'] or row['recording_root'],'caption':row['caption_style'] or row['recording_style'],'caption_id':row['caption_id'],'caption_variant':row['caption_version'],
            'parameters':playground_controls(row,run,attempt),
            'gpu':attempt.get('gpu_name') or obj(meta.get('hardware')).get('gpu_name') or hardware.get('gpu_name') or (row['hardware'] if not hardware else None),
            'review_count':review.get('review_count',0),'ratings':{k:review.get(k) for k in METRICS},
            'rating':mean(review.get(k) for k in METRICS),'ambiguous_run':len(matches)>1})
    return {'recordings':result,'next_cursor':rows[-1]['id'] if len(rows)==PLAYGROUND_PAGE else None}


async def playground_analysis(s,gid):
    signal=await s.one('''SELECT x.* FROM generations g JOIN gbr_cloud_audio_analysis x ON x.audio_id=g.audio_id WHERE g.id=?''',(gid,))
    if signal:
        metrics=obj(signal['metrics_json'])
        return {'metrics':{k:metrics[k] for k in ANALYSIS_FIELDS if number(metrics.get(k))},
                'events':json.loads(signal['events_json']),'signature':obj(signal['signature_json']),
                'provenance':{k:signal[k] for k in ('source_sha256','version','codec')}}
    row=await s.one("""SELECT a.rowid rid,a.id,a.metrics_json FROM generations g
        JOIN analyses a ON a.audio_id=g.audio_id WHERE g.id=? ORDER BY a.created_at DESC,a.rowid DESC LIMIT 1""",(gid,))
    if not row:return {'metrics':{},'events':[]}
    await hydrate_fields(s,'analyses',[row],('metrics_json',))
    metrics=obj(row['metrics_json'])
    events=await s.db.all("""SELECT type,start,end,severity,confidence FROM audio_events WHERE analysis_id=?
        ORDER BY severity DESC,start LIMIT 200""",(row['id'],))
    return {'metrics':{k:metrics[k] for k in ANALYSIS_FIELDS if number(metrics.get(k))},'events':events}



def lyric_arrivals(words,duration,lyrics_sha256):
    """Measured starts on the original generation, not the edited release timeline."""
    import re
    result=[]
    for word in words:
        identifier=word.get('id','')
        if not re.fullmatch(r'w[0-9]+',identifier):continue
        start=word.get('start')
        measured=not word.get('omitted') and (word.get('confirmed') or not word.get('estimated')) and number(start) and 0<=start<duration
        result.append({'id':identifier,'source_text':word.get('source_text') or word.get('text'),'line':word.get('line'),
            'section':word.get('section'),'start':start if measured else None,
            'relative':start/duration*100 if measured else None,
            'confirmed':bool(word.get('confirmed')) if measured else False})
    return {'lyrics_sha256':lyrics_sha256,'duration':duration,'words':result}


async def playground_lyrics(s,gid):
    try:project=await s.project(gid)
    except KeyError:return {'words':[],'status':'No source project'}
    words=project['project']['words'];duration=project['source_duration'];digest=project.get('lyrics_sha256')
    result=lyric_arrivals(words,duration,digest)
    if not any(w['start'] is not None for w in result['words']):
        # Read an existing alignment only; never start GPU jobs from a research view.
        try:
            aligned=await s.alignment(gid)
            result=lyric_arrivals(aligned['words'],duration,digest)
        except (KeyError,ValueError):pass
    result['status']='Measured timings' if any(w['start'] is not None for w in result['words']) else 'No measured alignment'
    return result

def router(studio,body):
    routes=APIRouter(prefix='/api/research')
    @routes.get('/playground/catalogue')
    async def playground_catalogue(request:Request):
        if not request.state.staff:raise HTTPException(403,'Studio staff sign-in required')
        rows=await playground_catalogue_rows(studio(request))
        return {'variants':rows}
    @routes.get('/playground/recordings')
    async def playground_takes(request:Request,song:str,variant:str,cursor:str=''):
        if not request.state.staff:raise HTTPException(403,'Studio staff sign-in required')
        return await playground_recordings(studio(request),song,variant,cursor)
    @routes.get('/playground/analysis/{gid}')
    async def playground_metrics(request:Request,gid:str):
        if not request.state.staff:raise HTTPException(403,'Studio staff sign-in required')
        return await playground_analysis(studio(request),gid)
    @routes.get('/playground/lyrics/{gid}')
    async def playground_lyric_timing(request:Request,gid:str):
        if not request.state.staff:raise HTTPException(403,'Studio staff sign-in required')
        return await playground_lyrics(studio(request),gid)
    @routes.get('/backfill')
    async def backfill_status(request:Request):
        if not request.state.staff:raise HTTPException(403,'Studio staff sign-in required')
        from .research_backfill import status
        return await status(studio(request)) or {'state':'pending'}
    @routes.post('/backfill')
    async def backfill_control(request:Request):
        if not request.state.owner:raise HTTPException(403,'Owner sign-in required')
        from .research_backfill import control
        value=await body(request,1024)
        return await control(studio(request),value.get('action'))
    @routes.get('/changes')
    async def changes(request:Request,after:int=0):
        if not request.state.staff:raise HTTPException(403,'Studio staff sign-in required')
        if after<0:raise ValueError('Invalid research change cursor')
        s=studio(request)
        events=await s.db.all('SELECT seq,audio_id FROM gbr_research_changes WHERE seq>? ORDER BY seq LIMIT 40',(after,))
        version=events[-1]['seq'] if events else after
        ids=[e['audio_id'] for e in events]
        if '*' in ids:return {'reset':True,'version':version}
        if not ids:return {'version':version,'ids':[],'generations':[],'more':False}
        payload=await cached_private_projection(s,audio_ids=ids)
        return {'version':version,'ids':ids,'generations':payload['generations'],'more':len(events)==40}
    @routes.get('')
    async def research(request:Request,cursor:str|None=None,limit:int=40):
        if not request.state.staff:raise HTTPException(403,'Studio staff sign-in required')
        s=studio(request)
        # Capture before the first page so any changes during the initial load
        # are replayed on the next incremental refresh.
        version=await s.one('SELECT coalesce(max(seq),0) version FROM gbr_research_changes') if not cursor else None
        payload=await cached_private_projection(s,after=cursor or '',page_size=max(5,min(80,limit)))
        if version is not None:payload['change_version']=version['version']
        if cursor in (None,''):
            payload['inventory']=await s.one("""SELECT
                (SELECT count(*) FROM generations) generations,
                (SELECT count(*) FROM audio) audio_identities,
                (SELECT count(DISTINCT generation_id) FROM gbr_cloud_projects c WHERE c.source_asset<>'' OR EXISTS(SELECT 1 FROM gbr_recording_archives a WHERE a.generation_id=c.generation_id) OR EXISTS(SELECT 1 FROM gbr_recording_opus o WHERE o.generation_id=c.generation_id)) cloud_recordings,
                (SELECT count(DISTINCT generation_id) FROM gbr_recording_sources) registered_local_recordings,
                (SELECT count(*) FROM media_files) indexed_file_records,
                (SELECT count(*) FROM generations g WHERE NOT EXISTS(SELECT 1 FROM gbr_cloud_projects c WHERE c.generation_id=g.id AND c.source_asset<>'') AND NOT EXISTS(SELECT 1 FROM gbr_recording_archives a WHERE a.generation_id=g.id) AND NOT EXISTS(SELECT 1 FROM gbr_recording_opus o WHERE o.generation_id=g.id) AND NOT EXISTS(SELECT 1 FROM gbr_recording_sources r WHERE r.generation_id=g.id)) no_direct_media_registration""")
            payload['runs']=await s.db.all('SELECT status,count(*) count FROM generation_runs GROUP BY status')
            raw,_=await s.public.read_version(POINTER,MAX_JSON) if s.public else (None,None)
            snapshot=obj(raw.decode() if raw else None)
            # Only real public catalogue dates and artwork. Never infer a release from generation time.
            payload['releases']=[]
            if s.public:
                path,_=destination('public')
                catalogue,_=await s.public.read_version(path,MAX_JSON)
                payload['releases']=research_releases(obj(catalogue.decode() if catalogue else None))
            payload['published_snapshot']={k:snapshot.get(k) for k in ('recordings','generated_at','url')} if snapshot else None
        return payload
    @routes.post('/publish')
    async def publish_snapshot(request:Request):
        if not request.state.owner:raise HTTPException(403,'Owner sign-in required')
        value=await body(request,1024)
        return await publish(studio(request),allow_smaller=value.get('allow_smaller') is True)
    return routes

