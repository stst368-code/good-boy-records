"""Optional isolated Demucs/WhisperX worker; imports GPU libraries only on execution."""
from collections import Counter
import gc
import importlib.metadata
import json
import math
from numbers import Real
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import uuid


ASR_MODEL='Systran/faster-whisper-large-v3'


def processing_device(torch,requested=None):
    requested=requested or os.environ.get('GBR_PROCESSING_DEVICE','auto')
    if requested=='cpu' or not torch.cuda.is_available():return 'cpu'
    try:
        if requested=='auto' and hasattr(torch.cuda,'mem_get_info') and torch.cuda.mem_get_info()[0]<2500*1024**2:
            print('GPU memory is occupied; using CPU for preparation.',file=sys.stderr)
            return 'cpu'
        # is_available alone is true even when a CUDA wheel omitted this GPU's
        # architecture (for example Pascal with cu128). Probe an actual kernel.
        (torch.zeros(1,device='cuda')+1).item()
        return 'cuda'
    except RuntimeError as error:
        if requested=='cuda':raise RuntimeError('This CUDA build cannot run on the GPU. For a GTX 1060 install processing with --cuda cu126, or select CPU.') from error
        print('GPU is not supported by this CUDA build; using CPU for processing.',file=sys.stderr)
        return 'cpu'


def asr_compute(torch,device,ctranslate2):
    supported=ctranslate2.get_supported_compute_types(device)
    if device=='cpu':preferred=['int8','int8_float32','float32']
    else:
        major,minor=torch.cuda.get_device_capability()
        small=torch.cuda.get_device_properties(0).total_memory<=8*1024**3
        preferred=['int8_float32','float32'] if major<7 else ['int8_float16','float16','float32'] if small else ['float16','int8_float16','float32']
    return next((value for value in preferred if value in supported),'auto')


def report(request,phase,message,**values):
    if not request.get('progress_file'):return
    data=request.setdefault('_progress',{})
    data.update(phase=phase,message=message,stage_started_at=time.time(),**values)
    path=Path(request['progress_file']);temporary=path.with_suffix('.tmp')
    try:
        temporary.write_text(json.dumps(data,ensure_ascii=False,allow_nan=False),encoding='utf-8')
        for attempt in range(3):
            try:temporary.replace(path);break
            except PermissionError:time.sleep(.02)
    except OSError:pass  # A status-file lock must never fail a model run.


def prepare_model_cache(language):
    """Finish Windows symlink probes before Hub download threads can race them."""
    if sys.platform!='win32':return
    from huggingface_hub import constants
    from huggingface_hub.file_download import are_symlinks_supported,repo_folder_name
    from whisperx.alignment import DEFAULT_ALIGN_MODELS_HF,DEFAULT_ALIGN_MODELS_TORCH

    # WhisperX 3.8.6 requires Hub <1.0. Its first probe publishes a provisional
    # True, letting another download attempt an unprivileged Windows symlink.
    # Probe each actual repository directory serially so Hub's own move/copy
    # fallback is selected before snapshot_download starts its thread pool.
    repositories=[ASR_MODEL]
    if language not in DEFAULT_ALIGN_MODELS_TORCH and language in DEFAULT_ALIGN_MODELS_HF:
        repositories.append(DEFAULT_ALIGN_MODELS_HF[language])
    for repository in dict.fromkeys(repositories):
        folder=Path(constants.HF_HUB_CACHE)/repo_folder_name(repo_id=repository,repo_type='model')
        are_symlinks_supported(folder)


def recover_silero_cache(torch):
    """Let Torch Hub redownload an incomplete Silero checkout on the next load."""
    hub = Path(torch.hub.get_dir())
    for branch in ('master', 'main'):
        cache = hub / f'snakers4_silero-vad_{branch}'
        if not cache.is_dir() or (cache / 'hubconf.py').is_file():
            continue
        if cache.is_symlink():
            raise RuntimeError(f'Silero cache is incomplete at {cache}. Repair the cache directory and retry.')
        backup = cache.with_name(f'{cache.name}.incomplete-{uuid.uuid4().hex[:8]}')
        try:
            cache.rename(backup)
        except FileNotFoundError:
            continue
        except OSError as error:
            raise RuntimeError(f'Silero cache repair could not move {cache}. Check folder access and retry.') from error
        print(f'Preserved incomplete Silero cache at {backup}. Torch Hub will download a fresh copy.', file=sys.stderr)


def match_words(expected, recognised, duration=None):
    from bisect import bisect_left,bisect_right
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
    from _gbr_alignment import normalized,ordered_matches,ordered_timings,lane,timed,backing_context
    duration=duration if duration is not None else max([w.get('end',0) or 0 for w in recognised+expected if type(w.get('end')) in (int,float) and math.isfinite(w['end'])]+[1])
    result=[dict(w) for w in expected];used=set()
    # A fresh run must not retain guessed positions from the current timeline.
    for w in result:
        if not w.get('confirmed') and not w.get('omitted'):w.update(start=None,end=None,estimated=True,confidence=None,alignment_anchor=False)
    result,_=ordered_timings(result,duration)
    observed=sorted([(i,w) for i,w in enumerate(recognised) if timed(w,duration)],key=lambda item:(item[1]['start'],item[1]['end']))
    # Recognition calls the token "word"; timing validation only needs its clock.
    for backing in (False,True):
        context=backing_context(result,duration) if backing else {}
        indices=[i for i,w in enumerate(result) if not w.get('omitted') and lane(w)==backing]
        anchors=[p for p,i in enumerate(indices) if result[i].get('confirmed')]
        for left,right in zip([-1,*anchors],[*anchors,len(indices)]):
            indexes=indices[left+1:right];lo=result[indices[left]]['end'] if left>=0 else 0;hi=result[indices[right]]['start'] if right<len(indices) else duration
            found=[(i,w) for i,w in observed if w['start']>=lo and w['end']<=hi and (not backing or i not in used)]
            a=[normalized(result[i]['text']) for i in indexes];b=[normalized(w.get('word','')) for _,w in found]
            starts=[w['start'] for _,w in found]
            bounds=[(bisect_left(starts,left),bisect_right(starts,right)) for left,right in (context.get(i,(lo,hi)) for i in indexes)] if backing else None
            pairs=list(ordered_matches(a,b,bounds));counts_a=Counter(a);counts_b=Counter(b)
            credible=set();run=[]
            for pair in pairs:
                # A sung repeat/ad-lib can sit between two correct source words.
                # Keep a phrase anchor when its recognised tokens are close in time,
                # even if up to two extra tokens intervene.
                if run and (pair[0]!=run[-1][0]+1 or not 1<=pair[1]-run[-1][1]<=3
                            or found[pair[1]][1]['start']-found[run[-1][1]][1]['end']>2):
                    if len(run)>=3:credible.update(run)
                    run=[]
                run.append(pair)
            if len(run)>=3:credible.update(run)
            for ai,bi in pairs:
                index=indexes[ai];original,word=found[bi];score=word.get('score');used.add(original)
                anchor=(ai,bi) in credible or len(a[ai])>=4 and counts_a[a[ai]]==counts_b[a[ai]]==1
                score=float(score) if isinstance(score,Real) and not isinstance(score,bool) and math.isfinite(score) and 0<=score<=1 else None
                result[index].update(start=float(word['start']),end=float(word['end']),estimated=not anchor,confidence=score,alignment_anchor=anchor)
    result,_=ordered_timings(result,duration)
    return result,[word for index,word in enumerate(recognised) if index not in used]


def run(request):
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
    stems_only=request['recipe'].get('stems_only') is True
    report(request,'imports','Loading Demucs' if stems_only else 'Loading WhisperX and Demucs')
    import torch
    if sys.platform=='win32':
        import os
        dll_search=os.add_dll_directory(str(Path(torch.__file__).parent/'lib'))
    if not stems_only:import whisperx
    from demucs.apply import apply_model
    from demucs.audio import AudioFile
    from demucs.pretrained import get_model
    import soundfile as sf
    languages=[value.strip().split('-')[0] for value in request['recipe']['language'].split(',')]
    language=languages[0]
    if not stems_only:
        for code in languages:prepare_model_cache(code)
        recover_silero_cache(torch)
    device=request.get('_device') or processing_device(torch);out=Path(request['output']).parent
    artifacts=[]
    if request.get('vocal_source') and not stems_only:
        report(request,'vocals','Reusing the verified separated vocal stem')
        speech=whisperx.load_audio(request['vocal_source'])
    else:
        report(request,'separation_model','Loading / downloading Demucs model',device=device)
        model=get_model('htdemucs');model.to(device);model.eval()
        report(request,'separation','Separating vocals and accompaniment')
        audio=AudioFile(request['source']).read(streams=0,samplerate=model.samplerate,channels=model.audio_channels)
        reference=audio.mean(0);mean=reference.mean();std=reference.std()
        with torch.inference_mode():stems=apply_model(model,((audio-mean)/(std+1e-8))[None].to(device),device=device,shifts=0,split=True,overlap=.25)[0].cpu()*(std+1e-8)+mean
        vocals=stems[model.sources.index('vocals')]
        outputs=[('vocals',vocals)]
        if not request['recipe'].get('vocals_only'):
            outputs.append(('accompaniment',stems.sum(0)-vocals))
        for name,wave in outputs:
            path=out/(name+'.wav');sf.write(path,wave.T.numpy(),model.samplerate,subtype='FLOAT');artifacts.append({'output':str(path),'artifact_kind':'stem_'+name})
        del model,stems,audio,outputs,wave,vocals;gc.collect()
        if device=='cuda':torch.cuda.empty_cache()
        if not stems_only:speech=whisperx.load_audio(str(out/'vocals.wav'))
    if stems_only:
        # The familiar worker/task protocol carries a receipt, not invented
        # lyric timings. Both stems are real outputs and Studio excludes this
        # receipt from alignment loading.
        data={'format':'gbr-lyrics-v1','source_sha256':request['source_sha256'],
              'language':request['recipe']['language'],'words':request['recipe']['words'],
              'stems_only':True,'approved':False,'method':'Demucs separation only; lyric timings unchanged'}
        path=out/'lyrics.json';path.write_text(json.dumps(data,ensure_ascii=False,allow_nan=False),encoding='utf-8')
        return {'output':str(path),'artifact_kind':'lyric_alignment','additional_outputs':artifacts,
                'software':{name:importlib.metadata.version(name) for name in ['torch','demucs']},
                'hardware':{'gpu_name':torch.cuda.get_device_name() if device=='cuda' else None},
                'measurements':{'device':device,'stems_only':True}}
    from copy import deepcopy
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    from alignment_refinement import refine
    words=deepcopy(request['recipe']['words']);unmatched=[];recognition=[]
    window_seconds=request['recipe'].get('alignment_window_seconds',24)
    if not request['recipe'].get('refine'):
        for word in words:
            if not word.get('confirmed') and not word.get('omitted'):word.update(start=None,end=None,confidence=None,estimated=True,alignment_anchor=False)
        import ctranslate2
        compute=asr_compute(torch,device,ctranslate2);asr_language=language if len(languages)==1 else None
        report(request,'asr_model','Loading / downloading Whisper large-v3 · '+compute,device=device)
        asr=whisperx.load_model(ASR_MODEL,device,compute_type=compute,language=asr_language,vad_method='silero')
        report(request,'transcription','Transcribing the separated vocals')
        batch=1 if device=='cpu' or torch.cuda.get_device_properties(0).total_memory<=8*1024**3 else 4
        transcript=asr.transcribe(speech,batch_size=batch,language=asr_language)
        del asr;gc.collect()
        if device=='cuda':torch.cuda.empty_cache()
        report(request,'alignment_model','Loading / downloading '+language+' alignment model')
        try:
            aligner,metadata=whisperx.load_align_model(language_code=language,device=device)
            report(request,'alignment','Aligning recognised words to the audio')
            aligned=whisperx.align(transcript['segments'],aligner,metadata,speech,device,return_char_alignments=True)
            recognition=[{key:w[key] for key in ('word','start','end','score') if key in w} for w in aligned.get('word_segments',[])]
            words,unmatched=match_words(words,recognition,request['duration'])
            from _gbr_syllables import measured_parts
            characters=[c for segment in aligned.get('segments',[]) for c in segment.get('chars',[]) or []]
            for word in words:
                if not word.get('estimated'):
                    parts=measured_parts(word,characters)
                    if parts:word['parts']=parts
            del aligner;gc.collect()
            if device=='cuda':torch.cuda.empty_cache()
        except ValueError as error:
            print('Initial alignment model unavailable: '+str(error),file=sys.stderr)
    coarse=deepcopy(words)
    words,refinement=refine(words,speech,request['duration'],whisperx,torch,device,
                           lambda phase,message,**values:report(request,phase,message,**values),language,
                           only_missing=not request['recipe'].get('refine'),window_seconds=window_seconds)
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
    from _gbr_alignment import prepare_alignment
    words,order=prepare_alignment(words,request['duration']);refinement.update(order)
    from _gbr_syllables import apply_syllables
    words=[apply_syllables(word) for word in words]
    matched=sum(w.get('start') is not None and not w.get('estimated') for w in words if not w.get('omitted'))
    if words and not matched:raise RuntimeError('WhisperX matched 0 of '+str(len(words))+' supplied words. Check the language and worker log; the visible word positions remain estimates.')
    data={'format':'gbr-lyrics-v1','source_sha256':request['source_sha256'],'language':request['recipe']['language'],'words':words,
          'unmatched_recognition':unmatched,'recognition':recognition,'coarse_words':coarse,'alignment_version':4,
          'method':'WhisperX with source-ordered vocal lanes, local CTC character timing and lexical syllables',
          'refinement':refinement,
          'approved':False}
    path=out/'lyrics.json';path.write_text(json.dumps(data,ensure_ascii=False,allow_nan=False),encoding='utf-8')
    return {'output':str(path),'artifact_kind':'lyric_alignment','additional_outputs':artifacts,
        'software':{name:importlib.metadata.version(name) for name in ['torch','demucs','whisperx']},
        'hardware':{'gpu_name':torch.cuda.get_device_name() if device=='cuda' else None,'usable_vram_bytes':torch.cuda.get_device_properties(0).total_memory if device=='cuda' else None,'gpu_uuid':str(getattr(torch.cuda.get_device_properties(0),'uuid','')) or None if device=='cuda' else None},
        'measurements':{'device':device,'matched_words':matched,'total_words':len(words),**refinement}}


if __name__=='__main__':
    request=json.loads(sys.stdin.buffer.read().decode('utf-8'))
    report(request,'starting','Loading PyTorch and checking the local processing device')
    import torch
    from contextlib import nullcontext
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'_workers_infdit'))
    from _gbr_worker.hardware import discover,gpu_lock
    request['_device']=processing_device(torch,request.get('_device'))
    hardware=discover(torch,torch.device('cuda:0')) if request['_device']=='cuda' else {}
    report(request,'device','Waiting to acquire the local processing device',device='cuda' if hardware else 'cpu',gpu_name=hardware.get('gpu_name'),vram_bytes=hardware.get('usable_vram_bytes'))
    lock=gpu_lock(hardware['gpu_uuid'] or hardware['address']) if hardware else nullcontext()
    from contextlib import redirect_stdout
    from _gbr_worker.telemetry import Journal
    with lock,redirect_stdout(sys.stderr):
        journal=Journal(Path(request['output']).parent/'resources.ndjson',torch=torch if hardware else None,device=torch.device('cuda:0') if hardware else None,hardware=hardware,interval_ms=100)
        try:
            with journal.span('separate_and_align',gpu=bool(hardware)):result=run(request)
        finally:journal.close()
        records=[json.loads(line) for line in (Path(request['output']).parent/'resources.ndjson').read_text(encoding="utf-8").splitlines()]
        measured=next(row for row in reversed(records) if row['event']=='stage_end')
        result['measurements']['resources']=measured['resource']
        if hardware:result['hardware']=hardware
    print(json.dumps(result,ensure_ascii=False,allow_nan=False))
