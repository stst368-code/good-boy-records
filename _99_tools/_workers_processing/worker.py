"""CPU preparation worker. GPU alignment/image environments remain independent."""
import json
import math
import os
from pathlib import Path
import shutil
import re
import subprocess
import sys
import time

# Shared lyric presentation rules are also used by rendered master sidecars.
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from _gbr_render_progress import report


def render_process(command,request,duration,progress_start=.45,progress_end=.85):
    """Report encoded audio time. A healthy slow processor is allowed to finish."""
    folder=Path(request['output']).parent
    with (folder/'ffmpeg-render.log').open('w+b') as errors:
        process=subprocess.Popen(command[:-1]+['-progress','pipe:1','-nostats',command[-1]],stdout=subprocess.PIPE,stderr=errors)
        try:
            for raw in iter(process.stdout.readline,b''):
                key,_,value=raw.decode('utf-8',errors='replace').strip().partition('=')
                if key=='out_time_us':
                    try:report(request,'effects','Applying effects and encoding audio',progress_start+(progress_end-progress_start)*min(1,int(value)/1e6/max(.01,duration)))
                    except ValueError:pass
            process.wait()
            if process.returncode:
                errors.seek(0);raise RuntimeError(errors.read()[-5000:].decode('utf-8',errors='replace'))
        finally:
            if process.poll() is None:process.terminate();process.wait()
            process.stdout.close()


def limiter_filters(ffmpeg, limit_db, sample_rate):
    """Query the installed build; older alimiter needs explicit lookahead compensation."""
    help_result = subprocess.run([ffmpeg, '-hide_banner', '-h', 'filter=alimiter'],
                                 capture_output=True, text=True, check=True, encoding="utf-8", errors="replace")
    options = help_result.stdout + help_result.stderr
    limiter = f'alimiter=limit={10**(limit_db/20)}:level=0:attack=5'
    if re.search(r'^\s+latency\s', options, re.M):
        return [f'aformat=sample_rates={sample_rate}', limiter + ':latency=1'], 'native'
    # alimiter's ring buffer delays by floor(rate * attack_ms / 1000) - 1.
    # Flush the tail before trimming that exact number of samples. Compensation
    # precedes fades/preview trimming so lyric and lighting timestamps stay fixed.
    delay = max(0, int(sample_rate * 5 / 1000) - 1)
    return [f'aformat=sample_rates={sample_rate}', f'apad=pad_len={delay}', limiter,
            f'atrim=start_sample={delay}', 'asetpts=PTS-STARTPTS'], 'explicit_samples'


def afir_gain_option(ffmpeg):
    options = subprocess.run([ffmpeg, '-hide_banner', '-h', 'filter=afir'], capture_output=True,
                             text=True, check=True, encoding='utf-8', errors='replace').stdout
    return 'irnorm=-1' if 'irnorm' in options else 'gtype=none'


def loudness(ffmpeg, output):
    """Measure the rendered file, never infer LUFS from RMS or the limiter."""
    result = subprocess.run([ffmpeg, '-nostdin', '-hide_banner', '-i', str(output),
                             '-af', 'ebur128=peak=true', '-f', 'null', '-'],
                            capture_output=True, text=True, timeout=120, encoding='utf-8', errors='replace')
    summary = result.stderr.rsplit('Summary:', 1)[-1] if result.returncode == 0 else ''
    measured = {}
    for key, pattern in [('integrated_lufs', r'\bI:\s+(-?\d+(?:\.\d+)?) LUFS'),
                         ('true_peak_dbfs', r'True peak:\s+Peak:\s+(-?\d+(?:\.\d+)?) dBFS')]:
        match = re.search(pattern, summary)
        if match: measured[key] = float(match[1])
    return measured


def render(request):
    import numpy as np
    import soundfile as sf
    ffmpeg=shutil.which('ffmpeg')
    if not ffmpeg:raise RuntimeError('FFmpeg is required for previews and master candidates')
    version=subprocess.run([ffmpeg,'-version'],capture_output=True,text=True,check=True, encoding="utf-8", errors="replace").stdout.splitlines()[0]
    recipe=request['recipe'];mix=recipe['mix'];duration=float(request['duration'])
    report(request,'preparing','Preparing the saved arrangement',0)
    original_request=request
    tempo=None
    if recipe.get('song_project'):
        sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'_04_preparation'))
        from _gbr_preparation.project_audio import assemble
        from _gbr_preparation.project_model import duration as project_duration
        arranged=assemble(request)
        request={**request,'source':str(arranged),'duration':project_duration(recipe['song_project']),'stems':None}
        duration=request['duration']
        tempo=recipe['song_project'].get('tempo')
    stems = request.get('stems')
    audio = sf.info(stems['vocals'] if stems else request['source'])
    effects = [effect for effect in mix.get('effects', []) if effect['strength'] and not effect.get('bypassed')]
    output=Path(request['output']).with_suffix('.wav' if request['kind']=='mix_preview' else '.flac')
    filters=[]
    if mix['gain_db']:filters.append(f"volume={mix['gain_db']}dB")
    if mix['bass_db']:filters.append(f"bass=g={mix['bass_db']}")
    if mix['mid_db']:filters.append(f"equalizer=f=1000:t=q:w=1:g={mix['mid_db']}")
    if mix['treble_db']:filters.append(f"treble=g={mix['treble_db']}")
    command=[ffmpeg,'-hide_banner','-v','error','-nostdin','-n','-i',request['source']]
    input_label='0:a';prefix=''
    if stems:
        command+=['-i',stems['vocals'],'-i',stems['accompaniment']]
        prefix=f"[1:a]volume={mix['vocal_db']}dB[v];[2:a]volume={mix['accompaniment_db']}dB[m];[v][m]amix=inputs=2:normalize=0[stem_mix];";input_label='stem_mix'
    next_input = 3 if stems else 1
    graph=prefix+'['+input_label+']'+','.join(filters or ['anull'])+'[tone];'
    source = 'tone'
    afir_gain = None
    if mix['reverb']:
        rate=44100
        t=np.arange(int(rate*mix['room_seconds']))/rate
        impulse=np.random.default_rng(0).standard_normal(len(t))*np.exp(-6.9*t/mix['room_seconds'])*mix['reverb']/math.sqrt(rate*.1)
        impulse[:min(len(t),int(.02*rate))]=0
        impulse[0]=1
        ir=output.parent/'room-ir.wav';sf.write(ir,impulse,rate,subtype='FLOAT')
        command+=['-i',str(ir)]
        afir_gain = afir_gain_option(ffmpeg)
        graph+=f'[tone][{next_input}:a]afir=dry=1:wet=1:irgain=1:irfmt=mono:{afir_gain}[room];'
        next_input += 1
        source='room'
    if effects:
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / '_04_preparation'))
        from _gbr_preparation.mastering import PRESETS, effect_graph

        if afir_gain is None and any('room' in PRESETS[effect['preset']] for effect in effects):
            afir_gain = afir_gain_option(ffmpeg)
        source, filters, impulses = effect_graph(effects, source, audio, output.parent, next_input, afir_gain)
        graph += ';'.join(filters) + ';'
        for impulse in impulses:
            command += ['-i', str(impulse)]
    before_tempo=lambda time:time
    full_duration=duration
    audition_start=recipe.get('start',0)
    audition_end=min(full_duration,audition_start+recipe.get('seconds',full_duration))
    if tempo:
        from _gbr_preparation.project_tempo import TempoMap
        from _gbr_preparation.tempo_audio import resample_audio

        clock=TempoMap(tempo)
        before_tempo=clock.output
        render_length=round(before_tempo(min(full_duration,audio.duration))*audio.samplerate)
        wet=output.parent/'before-tempo.wav'
        stretched=output.parent/'release-tempo.wav'
        graph+=f'[{source}]atrim=end_sample={audio.frames}[wet]'
        render_process(command+['-filter_complex',graph,'-map','[wet]','-c:a','pcm_f32le','-rf64','auto',str(wet)],
                       request,audio.duration,.2,.44)
        resample_audio(wet,stretched,tempo,frames=render_length,
                      progress=lambda done:report(request,'tempo','Changing release speed',.44+done*.22))
        command=[ffmpeg,'-hide_banner','-v','error','-nostdin','-n','-i',str(stretched)]
        graph='';source='0:a'
        duration=before_tempo(full_duration)
    final=[];limiter_compensation=None
    if mix['limiter_db'] is not None:
        limiter,limiter_compensation=limiter_filters(ffmpeg,mix['limiter_db'],audio.samplerate)
        final.extend(limiter)
    if mix['fade_in']:
        final.append(f"afade=t=in:st=0:d={before_tempo(min(full_duration,mix['fade_in']))}")
    if mix['fade_out']:
        start=before_tempo(max(0,full_duration-mix['fade_out']))
        final.append(f"afade=t=out:st={start}:d={duration-start}")
    if request['kind']=='mix_preview':
        if tempo:
            first=round(before_tempo(audition_start)*audio.samplerate)
            last=round(before_tempo(audition_end)*audio.samplerate)
            final.append(f'atrim=start_sample={first}:end_sample={last}')
        else:
            final.append(f"atrim=start={recipe['start']}:duration={recipe['seconds']}")
        final.append('asetpts=PTS-STARTPTS')
    else:
        frames=round(duration*audio.samplerate) if tempo or stems else audio.frames
        final.append(f'atrim=end_sample={frames}')
    graph+=f'[{source}]'+','.join(final)+'[out]'
    command+=['-filter_complex',graph,'-map','[out]','-map_metadata','-1','-c:a',
              'pcm_s24le' if request['kind']=='mix_preview' else 'flac']
    if request['kind']=='mix_master':command+=['-sample_fmt','s32','-bits_per_raw_sample','24']
    command+=[str(output)]
    bypass=request['kind']=='mix_master' and not recipe.get('song_project') and not stems and not effects and not any(mix[key] for key in ['gain_db','bass_db','mid_db','treble_db','reverb','fade_in','fade_out']) and mix['limiter_db'] is None
    if bypass:
        # Keep bit depth/container bytes for a true bypass. This temporary hard
        # link is removed with the task directory after the source is reused.
        try:os.link(request['source'],output)
        except OSError:shutil.copyfile(request['source'],output)
    else:
        render_seconds=before_tempo(audition_end)-before_tempo(audition_start) if request['kind']=='mix_preview' else duration
        render_process(command,request,render_seconds,.66 if tempo else .45)
    report(request,'verifying','Checking rendered audio and measuring loudness',.9)
    info=sf.info(output)
    peak=0.;squares=0.;samples=0
    for block in sf.blocks(output,blocksize=65536,dtype='float64',always_2d=True):
        if not np.isfinite(block).all():raise ValueError('Rendered audio contains invalid samples')
        peak=max(peak,float(np.max(np.abs(block))));squares+=float(np.sum(block**2));samples+=block.size
    result={'output':str(output),'artifact_kind':'preview_audio' if request['kind']=='mix_preview' else 'master_candidate',
            'software':{'ffmpeg':version if not bypass else None,'processing_engine':'bypass' if bypass else 'ffmpeg','limiter_compensation':limiter_compensation,'numpy':np.__version__,'soundfile':sf.__version__},
            'measurements':{'duration':info.duration,'sample_rate':info.samplerate,'channels':info.channels,'subtype':info.subtype,
                'sample_peak_dbfs':20*math.log10(peak) if peak>0 else None,
                'rms_dbfs':10*math.log10(squares/samples) if squares>0 and samples else None,
                'limiter_kind':'sample_peak' if mix['limiter_db'] is not None else None,
                **loudness(ffmpeg,output)}}
    if recipe.get('song_project') and request['kind']=='mix_master':
        from _gbr_preparation.project_audio import sidecars,checksum
        features=visuals({**request,'source':str(output),'source_sha256':checksum(output),
                          'output':str(output.parent/'song-features')})
        result['additional_outputs']=sidecars(original_request,output,features)
    report(request,'complete','Render complete',1)
    return result


def visuals(request):
    import numpy as np
    import soundfile as sf
    info=sf.info(request['source']);step=max(1,info.samplerate//10)
    rows=[]
    for index,block in enumerate(sf.blocks(request['source'],blocksize=step,dtype='float32',always_2d=True)):
        spectrum=(np.abs(np.fft.rfft(block*np.hanning(len(block))[:,None],axis=0))**2).mean(axis=1)
        frequencies=np.fft.rfftfreq(len(block),1/info.samplerate);total=float(spectrum.sum())
        rows.append({'t':round(index*step/info.samplerate,4),'rms':float(np.sqrt(np.mean(block.astype('float64')**2))),
                     'bass':float(spectrum[frequencies<250].sum()/total) if total else 0,
                     'brightness':float(spectrum[frequencies>3000].sum()/total) if total else 0})
    max_rms=max((r['rms'] for r in rows),default=0)
    for row in rows:row['energy']=row.pop('rms')/max_rms if max_rms else 0
    output=Path(request['output']).with_suffix('.json')
    events=[]
    previous=0.;last=-10.
    for row in rows:
        if row['energy']>.65 and row['energy']-previous>.12 and row['t']-last>.45:
            events.append({'time':row['t'],'strength':row['energy'],'duration':.8});last=row['t']
        previous=row['energy']
    output.write_text(json.dumps({'format':'gbr-playback-v1','fps':10,'duration':info.duration,
        'source_sha256':request['source_sha256'],'feature_algorithm':'channel-rms-power-v2','frames':rows,'dance':{'events':events,'algorithm':'rms-rise-v1'},'limitations':['Energy/frequency measurements, not beat detection or musical-quality scoring.']},allow_nan=False),encoding='utf-8')
    return {'output':str(output),'artifact_kind':'visual_features',
            'software':{'numpy':np.__version__,'soundfile':sf.__version__},'measurements':{'frames':len(rows)}}


def main():
    if sys.argv[1:]==['--doctor']:
        import importlib.util
        modules={name:importlib.util.find_spec(name) is not None for name in ['numpy','soundfile','demucs','whisperx']}
        print(json.dumps({'ffmpeg':shutil.which('ffmpeg'),'modules':modules,
            'ready_adapters':(['mix_preview','mix_master','visuals'] if all(modules[n] for n in ['numpy','soundfile']) and shutil.which('ffmpeg') else [])+(['lyric_alignment'] if modules['demucs'] and modules['whisperx'] and shutil.which('ffmpeg') else []),
            'pending_adapters':(['lyric_alignment'] if not (modules['demucs'] and modules['whisperx']) else [])+['image_diffusion']}))
        return
    request=json.loads(sys.stdin.buffer.read().decode('utf-8'))
    if request['kind'] in {'mix_preview','mix_master'}:result=render(request)
    elif request['kind']=='visuals':result=visuals(request)
    else:raise ValueError('Unsupported preparation worker operation')
    print(json.dumps(result,allow_nan=False))


if __name__=='__main__':
    main()
