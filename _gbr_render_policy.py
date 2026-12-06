"""Resource advice for user-owned processors. Never provisions cloud compute."""
import math

MIB=1024**2
GIB=1024**3
KINDS={'mix_preview','mix_master','visuals','lyric_alignment','release_prepare','video_render','video_preview','video_export','video_clip','video_import'}


def pickup(value):
    if value not in {'automatic','manual'}:
        raise ValueError('Choose automatic or manual pickup')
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
    scratch=max(512*MIB,math.ceil((pcm*(4+2*effects+2*bool(project.get('stem_task_id')))+int(source.get('size') or 0))*1.5))
    capability='lyric_alignment' if kind=='lyric_alignment' else 'video_generate' if kind=='video_clip' else 'video_render' if kind.startswith('video_') else 'audio_render'
    if capability=='lyric_alignment':memory=max(memory,8*GIB)
    if capability=='video_render':memory=max(memory,2*GIB)
    return {'capability':capability,'memory_bytes':memory,'scratch_bytes':scratch,
            'recommended_memory_bytes':max(2*GIB,math.ceil(memory*1.5)),
            'duration':rendered,'gpu_required':False,'estimate':True}


def assess(device,required):
    reasons=[];warnings=[]
    if required.get('target_device_id') and required['target_device_id']!=device.get('id'):reasons.append('This request is assigned to a different machine')
    if required['capability'] not in device.get('capabilities',[]):
        reasons.append('This machine does not have the required processing tools')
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
