"""Resource advice for user-owned processors. Never provisions cloud compute."""
import math

MIB=1024**2
GIB=1024**3
RELEASE_TEMPO_VERSION=2
KINDS={'mix_preview','mix_master','visuals','lyric_alignment','release_prepare','video_render','video_preview','video_export','video_clip','video_import','image_generate'}


def current_release_tempo(project,recipe):
    return not project.get('tempo') or recipe.get('tempo_render_version') == RELEASE_TEMPO_VERSION


def pickup(value):
    if value not in {'automatic','manual'}:
        raise ValueError('Choose automatic or manual pickup')
    return value


def job_priority(value):
    if type(value) is not int or value not in (-1, 0, 1, 2):
        raise ValueError('Choose Low, Normal, High or Urgent priority')
    return value


def requirements(kind,project,source):
    if kind not in KINDS:raise ValueError('Unsupported processing operation')
    seconds=float(source['duration'])
    rate=int(source.get('sample_rate') or 48000)
    channels=int(source.get('channels') or 2)
    if not math.isfinite(seconds) or not 0<seconds<=7200 or not 8000<=rate<=384000 or channels not in (1,2):
        raise ValueError('Unsupported audio dimensions')
    sections=project.get('segments',[])
    rendered=sum(s.get('duration',0) if s.get('kind')=='gap' else max(0,s.get('end',0)-s.get('start',0)) for s in sections) or seconds
    convolutions=sum(e.get('preset') in {'live_room','concert_hall','slapback'} and not e.get('bypassed')
                     for e in project.get('mix',{}).get('effects',[]))
    effects=sum(bool(s.get('effects')) for s in sections)
    pcm=math.ceil(max(seconds,rendered)*rate*channels*4)
    # Streaming buffers, the interpreter and convolution state; not a full-song RAM buffer.
    memory=(384+64*convolutions)*MIB
    tempo=kind in {'mix_preview','mix_master'} and bool(project.get('tempo'))
    copies=4+2*effects+2*bool(project.get('stem_task_id'))+4*tempo
    scratch=max(512*MIB,math.ceil((pcm*copies+int(source.get('size') or 0))*1.5))
    capability='image_generate' if kind=='image_generate' else 'lyric_alignment' if kind=='lyric_alignment' else 'video_generate' if kind=='video_clip' else 'video_render' if kind.startswith('video_') else 'audio_render'
    if capability=='lyric_alignment':memory=max(memory,8*GIB)
    if capability=='image_generate':memory=max(memory,4*GIB)
    if capability=='video_render':memory=max(memory,2*GIB)
    work_weight={'video_generate':16,'image_generate':4,'lyric_alignment':8,'video_render':4}.get(capability,1)
    return {'capability':capability,'memory_bytes':memory,'scratch_bytes':scratch,
            'recommended_memory_bytes':max(2*GIB,math.ceil(memory*1.5)),
            'duration':rendered,'gpu_required':capability in ('video_generate','image_generate'),'estimate':True,
            'work_units':rendered*(work_weight+convolutions+effects+tempo),
            **({'release_tempo':True,'tempo_render_version':RELEASE_TEMPO_VERSION} if tempo else {})}


def assess(device,required):
    reasons=[];warnings=[]
    if required.get('target_device_id') and required['target_device_id']!=device.get('id'):reasons.append('This request is assigned to a different machine')
    if required['capability'] not in device.get('capabilities',[]):
        reasons.append('This machine does not have the required processing tools')
    if required.get('image_models') and not set(required['image_models']).intersection(device.get('image_models',[])):
        reasons.append('Requested image checkpoint is not installed')
    if required.get('release_tempo') and ('release_tempo' not in device.get('capabilities',[])
        or device.get('tempo_render_version',0)<required.get('tempo_render_version',0)):
        reasons.append('Update this worker to render release speed effects')
    if (required.get('gpu_required') or required['capability']=='video_generate') and not device.get('gpu'):
        reasons.append('This job requires a detected GPU')
    for field,needed,label in [('memory_available_bytes',required['memory_bytes'],'available memory'),
                               ('scratch_available_bytes',required['scratch_bytes'],'temporary disk space')]:
        available=device.get(field)
        if available is None:warnings.append('Could not measure '+label)
        elif available<needed:reasons.append('Insufficient '+label+' for this project')
    memory=device.get('memory_available_bytes')
    if memory is not None and memory<required['recommended_memory_bytes'] and not reasons:
        warnings.append('Available memory is low; close other applications or defer this render')
    speed=device.get('audio_realtime_factor')
    estimate=None
    if isinstance(speed,(int,float)) and not isinstance(speed,bool) and math.isfinite(speed) and speed>0:
        estimate=math.ceil(required['duration']/speed)
        if speed<1:warnings.append('This machine renders audio slower than playback')
    if device.get('on_battery'):warnings.append('This machine is running on battery')
    return {'eligible':not reasons,'low_power':bool(warnings),'reasons':reasons,'warnings':warnings,
            'estimated_seconds':estimate,'requirements':required}


def compute_factor(device, capability='audio_render'):
    """Order like-for-like workers using measured encode speed and reported capacity."""
    speed=device.get('audio_realtime_factor') or 0
    cores=device.get('cpu_cores') or 0
    ram=(device.get('ram_total_bytes') or 0)/GIB
    if capability=='lyric_alignment':
        return (((device.get('gpu') or {}).get('vram_bytes') or 0)/GIB*4 if device.get('tools',{}).get('GPU alignment') else 0)+cores+ram/16
    if capability in ('video_generate','image_generate'):
        return ((device.get('gpu') or {}).get('vram_bytes') or 0)/GIB*4+cores/4+speed/8
    if capability=='audio_render' and speed:
        return speed*4+cores/8+ram/64
    return cores+speed/2+ram/16


def assign_requests(devices,rows,stamp):
    """Plan distinct assignments so a fast device is reserved for the heaviest waiting job."""
    def priority(row):
        required=row['requirements']
        # Long-waiting requests regain FIFO order even during a steady run of heavy jobs.
        if 'queue_rank' in row:return (-required.get('priority',0),row['queue_rank'])
        aged=stamp-row['queued_at']>=120
        work=required.get('work_units') or required.get('duration') or 0
        return (-required.get('priority',0),not aged,0 if aged else -int(required['capability']=='video_generate'),0 if aged else -work,row['queued_at'])

    available={device['id']:device for device in devices}
    assigned={}
    for row in sorted(rows,key=priority):
        required=row['requirements'];candidates=[]
        for device in available.values():
            advice=assess(device,required)
            if advice['eligible'] and (not advice['low_power'] or row['allow_low_power']):
                candidates.append((device,advice))
        if not candidates:continue
        device,advice=min(candidates,key=lambda pair:(pair[0].get('fallback_only',False),pair[1]['low_power'],
            pair[0]['id']==row.get('interrupted_worker'),-compute_factor(pair[0],required['capability']),
            pair[0].get('last_seen',0),pair[0]['id']))
        assigned[device['id']]=(row,advice)
        del available[device['id']]
        if not available:break
    return assigned
