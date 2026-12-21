"""Cloud-owned job defaults and checkpoint catalogue; no machine credentials."""
import json
import math
from copy import deepcopy
from .codec import canonical,put_json,get_json
from _gbr_render_policy import job_priority

KEY='worker_parameters'
LABELS={'music_generation':'Music generation','image_generate':'Image generation','video_generate':'Video generation',
        'lyric_alignment':'Lyric alignment / stems','audio_render':'Audio rendering / release',
        'video_render':'Video rendering / import','archive_optimisation':'Archive compression'}
ROLES={'music_generation':{'dit','text_encoder','vae'},'image_generate':{'checkpoint'},
       'video_generate':{'dit_high','dit_low','lora_high','lora_low','text_encoder','vae'},
       'lyric_alignment':{'separation','asr','alignment'},'audio_render':set(),'video_render':set(),'archive_optimisation':set()}


def row(role,filename,aliases=(),size_gb=None):
    return {'role':role,'filename':filename,'aliases':list(aliases),'size_gb':size_gb}


DEFAULTS={kind:{'priority':0,'models':[]} for kind in LABELS}
DEFAULTS['music_generation']['max_submission']=500
# Test Bench/Lab jobs jump ahead of ordinary queued Studio jobs by default.
DEFAULTS['music_generation']['lab_priority']=1
DEFAULTS['music_generation']['models']=[
    row('dit','minimax_music3_dit_fp32.safetensors',['fp32','float32'],9.828),
    row('dit','minimax_music3_dit_fp16.safetensors',['fp16','float16']),
    row('dit','minimax_music3_dit_bf16.safetensors',['bf16','bfloat16']),
    row('dit','minimax_music3_dit_int8_convrot.safetensors',['int8','int8_convrot']),
    row('text_encoder','minimax_music3_text_encoder_bf16.safetensors',['bf16','bfloat16'],18.472),
    row('text_encoder','minimax_music3_text_encoder_fp8_e4m3fn.safetensors',['fp8']),
    row('text_encoder','minimax_music3_text_encoder_pruned_int8_convrot.safetensors',['pruned_int8','int8']),
    row('vae','minimax_music3_dav.safetensors',['dav'],.217)]
DEFAULTS['video_generate']['models']=[
    row('dit_high','wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors',['high noise']),
    row('dit_low','wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors',['low noise']),
    row('lora_high','wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors',['lightx2v high']),
    row('lora_low','wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors',['lightx2v low']),
    row('text_encoder','umt5_xxl_fp8_e4m3fn_scaled.safetensors',['umt5 fp8']),
    row('vae','wan_2.1_vae.safetensors',['wan vae'])]
DEFAULTS['lyric_alignment']['models']=[row('separation','htdemucs',['Demucs']),row('asr','Systran/faster-whisper-large-v3',['large-v3','WhisperX'])]
# Alignment model records describe the current runtime, not arbitrary Python/package downloads.
EDITABLE_MODELS={'music_generation','image_generate','video_generate'}


def validate(value):
    if not isinstance(value,dict) or set(value)!=set(LABELS):raise ValueError('Provide all job types')
    result={}
    for kind,entry in value.items():
        if not isinstance(entry,dict) or not {'priority','models'}<=set(entry) or set(entry)-({'priority','models','max_submission','lab_priority'} if kind=='music_generation' else {'priority','models'}):raise ValueError('Invalid worker parameters')
        priority=job_priority(entry['priority']);models=entry['models']
        if not isinstance(models,list) or len(models)>60:raise ValueError('Use up to 60 models per job type')
        if kind not in EDITABLE_MODELS and models!=DEFAULTS[kind]['models']:raise ValueError('This job uses its built-in processing runtime')
        clean=[];seen=set()
        for model in models:
            if not isinstance(model,dict) or set(model)!={'role','filename','aliases','size_gb'}:raise ValueError('Invalid model row')
            role=model['role'];filename=model['filename'];aliases=model['aliases'];size=model['size_gb']
            if role not in ROLES[kind] or not isinstance(filename,str) or not 1<=len(filename.strip())<=240 or '\\' in filename or filename.startswith('/') or '..' in filename.split('/'):
                raise ValueError('Enter a model role and a relative filename')
            if not isinstance(aliases,list) or len(aliases)>12 or any(not isinstance(a,str) or not 1<=len(a.strip())<=240 for a in aliases):
                raise ValueError('Invalid model aliases')
            if size is not None and (type(size) not in (int,float) or not math.isfinite(size) or not 0<size<=1000):raise ValueError('Model size must be in GB')
            identity=(role,filename.strip().casefold())
            if identity in seen:raise ValueError('Duplicate model filename for role')
            seen.add(identity);clean.append(row(role,filename.strip(),dict.fromkeys(a.strip() for a in aliases),size))
        result[kind]={'priority':priority,'models':clean}
        if kind=='music_generation':
            limit=entry.get('max_submission',500)
            if type(limit) is not int or not 1<=limit<=10000:raise ValueError('Music submission limit must be 1–10000')
            result[kind]['max_submission']=limit
            result[kind]['lab_priority']=job_priority(entry.get('lab_priority',DEFAULTS[kind]['lab_priority']))
    if len(canonical(result))>48000:raise ValueError('Worker parameter catalogue exceeds 48 KB')
    return result


async def load(studio):
    saved=await studio.one('SELECT revision,value_key FROM gbr_cloud_settings WHERE key=?',(KEY,))
    return {'revision':saved['revision'],'jobs':validate(await get_json(studio.bucket,json.loads(saved['value_key'])))} if saved else {'revision':0,'jobs':deepcopy(DEFAULTS)}


async def save(studio,value):
    if not isinstance(value,dict) or set(value)!={'revision','jobs'} or type(value['revision']) is not int:raise ValueError('Load current worker parameters first')
    jobs=validate(value['jobs']);revision=value['revision'];ref=await put_json(studio.bucket,jobs)
    try:
        await studio.db.batch([('INSERT INTO gbr_cloud_guards SELECT CASE WHEN COALESCE((SELECT revision FROM gbr_cloud_settings WHERE key=?),0)=? THEN 1 ELSE 0 END',(KEY,revision)),
            ('INSERT INTO gbr_cloud_settings VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET revision=excluded.revision,value_key=excluded.value_key',(KEY,revision+1,canonical(ref))),
            ('DELETE FROM gbr_cloud_guards',())])
    except Exception as error:
        if 'CHECK constraint' in str(error):
            from .core import Conflict
            raise Conflict('Worker parameters changed elsewhere; reload before saving') from error
        raise
    return {'revision':revision+1,'jobs':jobs}


def validate_image(body,rows):
    prompt=body.get('prompt','');negative=body.get('negative','')
    if not isinstance(prompt,str) or not prompt.strip() or len(prompt)>4000 or not isinstance(negative,str) or len(negative)>4000:raise ValueError('Enter an image prompt of up to 4000 characters')
    model=body.get('model')
    candidates=[r['filename'] for r in rows if r['role']=='checkpoint' and (not model or model in [r['filename'],*r['aliases']])]
    if not candidates or model and len(set(candidates))!=1:raise ValueError('Configure and select a compatible image checkpoint in Worker Parameters')
    width=body.get('width',1024);height=body.get('height',1024);steps=body.get('steps',25);cfg=body.get('cfg',7)
    if any(type(v) is not int or not 256<=v<=1536 or v%64 for v in (width,height)) or type(steps) is not int or not 1<=steps<=60 or type(cfg) not in (int,float) or not 1<=cfg<=15:raise ValueError('Invalid image dimensions, steps or CFG')
    import secrets
    seed=body.get('seed')
    if seed is None or seed=='auto':seed=secrets.randbits(64)
    if not str(seed).isdigit() or not 0<=int(seed)<2**64:raise ValueError('Invalid image seed')
    return dict(prompt=prompt,negative=negative,width=width,height=height,steps=steps,cfg=cfg,seed=str(seed),models=candidates)
