"""Resolve immutable generation provenance without guessing missing controls."""
import json
from fastapi import HTTPException
from .codec import get_json
from .hosted_inputs import DEFAULTS, parameters
from _gbr_genre_roots import normalize_genres


def obj(value):
    if isinstance(value,dict):return value
    try:
        data=json.loads(value or '{}')
        return data if isinstance(data,dict) else {}
    except (TypeError,ValueError):return {}


async def recording_settings(studio,gid,*,caption_only=False):
    row=await studio.one("""SELECT g.id,coalesce(g.generation_timestamp,g.created_at,t.created_at) generated_at,
        t.song_key,s.title,s.cluster,s.genre,m.rowid AS __rid,m.parsed_json,m.embedded_json,
        m.model,m.dit,m.text_encoder,m.encoder_cfg,m.encoder_seed,m.top_k,m.sampler,m.scheduler,
        m.sampler_cfg,m.sampler_seed,m.sampler_steps,m.generation_duration,m.hardware,
        c.source_json FROM gbr_cloud_review_takes t JOIN generations g ON g.id=t.generation_id
        JOIN songs s ON s.id=g.song_id LEFT JOIN generation_metadata m ON m.generation_id=g.id
        LEFT JOIN gbr_cloud_projects c ON c.generation_id=g.id WHERE g.id=?""",(gid,))
    if not row:raise HTTPException(404,'Recording unavailable')
    row=await studio.hydrate('generation_metadata',row)
    metadata=obj(row['parsed_json']);embedded=obj(row['embedded_json'])
    source_record=obj(obj(row['source_json']).get('recording'))
    linked=await studio.db.all("""SELECT r.rowid __rid,r.*,b.payload_key FROM generation_output_links l
        JOIN generation_runs r ON r.id=l.run_id
        LEFT JOIN gbr_cloud_generation_batches b ON b.id=r.batch_id
        WHERE l.review_generation_id=? AND r.status='succeeded'""",(gid,))
    run=await studio.hydrate('generation_runs',linked[0]) if len(linked)==1 else {}
    warnings=[]
    if len(linked)>1:warnings.append('Multiple generation runs are linked; only recording-specific metadata is used.')
    frozen={}
    if run.get('payload_key'):
        try:frozen=await get_json(studio.bucket,json.loads(run['payload_key']))
        except (ValueError,KeyError,OSError):warnings.append('Frozen source unavailable; using the recording metadata.')
    original={**metadata,**obj(frozen.get('metadata'))}
    # Some imported projects have their only authoring metadata in the source
    # manifest. Never take edited Preparation lyrics as generation provenance.
    if not original.get('caption') or not isinstance(original.get('lyrics'),str):
        manifest=None
        if await studio.one("SELECT 1 FROM gbr_cloud_projects WHERE generation_id=? AND manifest_key<>''",(gid,)):
            _,manifest=await studio.manifest(gid)
        if not manifest:
            from .recording_archive import archived_manifest
            manifest=await archived_manifest(studio,gid)
        source_yaml=obj((manifest or {}).get('yaml'))
        if not source_yaml.get('editable'):
            source_metadata=obj(source_yaml.get('metadata'))
            original={**source_metadata,**original}
            for field in ('caption','lyrics'):
                if (not isinstance(original.get(field),str) or not original[field].strip()) and isinstance(source_metadata.get(field),str):
                    original[field]=source_metadata[field]
    if caption_only:
        caption=original.get('caption')
        return {'caption':caption if isinstance(caption,str) else ''}

    normalize_genres(original)
    effective=obj(run.get('effective_json'))
    attempts=await studio.db.all("""SELECT a.rowid __rid,a.id,a.execution_mode,a.actual_models_json,
        w.gpu_name,w.usable_vram_bytes,w.hardware_json,w.environment_json
        FROM generation_attempts a LEFT JOIN worker_sessions w ON w.id=a.worker_session_id
        WHERE a.run_id=? AND a.status='succeeded' ORDER BY a.completed_at DESC,a.id DESC""",(run.get('id'),)) if run else []
    attempt=next((a for a in attempts if a['id']==metadata.get('gbr_attempt_id')),None)
    if not attempt and len(attempts)==1:attempt=attempts[0]
    attempt=await studio.hydrate('generation_attempts',attempt) if attempt else {}
    models={**obj(embedded.get('models')),**obj(metadata.get('models')),**obj(attempt.get('actual_models_json'))}
    if metadata.get('model_revision') and not models.get('revision'):models['revision']=metadata['model_revision']
    hardware={**obj(row['hardware']),**obj(attempt.get('hardware_json')),**obj(metadata.get('hardware'))}
    gpu=hardware.get('gpu_name') or attempt.get('gpu_name') or (row['hardware'] if not obj(row['hardware']) else None)
    if gpu:hardware['gpu_name']=gpu
    if attempt.get('usable_vram_bytes'):hardware['usable_vram_bytes']=attempt['usable_vram_bytes']
    # Only measured/resolved values, never defaults or output audio duration.
    controls={}
    for key in DEFAULTS:
        column='generation_duration' if key=='duration' and metadata.get('generation_source')=='gbr_hosted_comfyui' else key
        order=[effective.get(key),metadata.get(key),original.get(key),row.get(column)]
        if key in ('dit','text_encoder','vae'):
            order=[models.get(key),row.get(column),*order]
        value=next((v for v in order if v is not None and v!='' and v!='auto'),None)
        if value is None:continue
        try:controls.update(parameters({key:value}))
        except ValueError:warnings.append('Recorded '+key.replace('_',' ')+' is not supported by the current generation controls.')
    missing=[k for k in DEFAULTS if k not in controls]
    # A recorded seed is serialized as text, preserving every bit in the browser.
    if missing:warnings.append('Not recorded or unsupported: '+', '.join(k.replace('_',' ') for k in missing)+'. Review these fields before queuing.')
    cluster=original.get('cluster') or run.get('cluster') or source_record.get('cluster') or row['cluster'] or ''
    style=original.get('style') or run.get('style') or source_record.get('style') or row['genre'] or ''
    variant=str(original.get('variant_id') or run.get('variant_id') or source_record.get('variant_id') or '1')
    caption=original.get('caption') if isinstance(original.get('caption'),str) else ''
    lyrics=original.get('lyrics') if isinstance(original.get('lyrics'),str) else None
    if controls.get('model') and 'minimax' not in controls['model'].casefold():warnings.append('This recording used a different model family; the current Studio workflow supports MiniMax Music 3 only.')
    if not caption.strip():warnings.append('Original caption unavailable; select a caption before queuing.')
    identity=await studio.one('SELECT * FROM gbr_catalogue_recordings WHERE generation_id=?',(gid,)) or {}
    cluster=identity.get('caption_root') or cluster;style=identity.get('caption_style') or style
    variant=identity.get('variant_key') or variant
    selection=obj(frozen.get('caption_selection'))
    if identity.get('caption_id'):selection['id']=identity['caption_id']
    caption_enabled=not (selection.get('id') and await studio.one("SELECT 1 FROM gbr_cloud_input_availability WHERE kind='caption' AND identifier=? AND enabled=0",(selection['id'],)))
    if not caption_enabled:warnings.append('The original caption is disabled for generation; choose another caption.')
    return {'generation_id':gid,'song_key':row['song_key'],'variant_key':variant,'title':identity.get('catalogue_title') or original.get('title') or row['title'],'caption_id':selection.get('id'),'variant_name':identity.get('variant_name'),
            'cluster':cluster,'style':style,'generated_at':row['generated_at'],'caption':caption,'caption_enabled':caption_enabled,'lyrics':lyrics,
            'language':original.get('language'),'censor_ignores':original.get('censor_ignores',[]),
            'parameters':controls,'missing':missing,'models':models,'hardware':hardware,
            'environment':obj(attempt.get('environment_json')),'execution_mode':attempt.get('execution_mode') or metadata.get('generation_source'),
            'warnings':warnings}
