"""Bounded, language-specific forced alignment around human timing anchors."""
from copy import deepcopy
import gc
import math
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from _gbr_alignment import normalized,ordered_matches,ordered_timings,position_missing,lane


def aligned_tokens(expected,found,language):
    if language not in {'ja','zh'}:
        recognized=[normalized(w.get('word','')) for w in found]
        for a,b in ordered_matches(expected,recognized):yield a,found[b]
        return
    # WhisperX emits individual characters for Japanese/Chinese. GBR retains
    # the supplied token, so aggregate those character times back into it.
    transcript='';owners=[]
    for index,word in enumerate(found):
        text=normalized(word.get('word',''));transcript+=text;owners.extend([index]*len(text))
    wanted=''.join(expected);matched={}
    matched.update(ordered_matches(wanted,transcript))
    at=0
    for index,text in enumerate(expected):
        positions=[matched.get(i) for i in range(at,at+len(text))];at+=len(text)
        if not positions or any(i is None for i in positions):continue
        if positions!=list(range(positions[0],positions[0]+len(positions))):continue
        items=[found[i] for i in dict.fromkeys(owners[p] for p in positions)]
        timed=[w for w in items if w.get('start') is not None and w.get('end') is not None]
        if len(timed)!=len(items):continue
        scores=[float(w['score']) for w in timed if w.get('score') is not None]
        yield index,{'start':min(w['start'] for w in timed),'end':max(w['end'] for w in timed),
                     'score':sum(scores)/len(scores) if scores else None}


def estimated_positions(words,duration,reset_between_anchors=False):
    result=deepcopy(words)
    if reset_between_anchors:
        for backing in (False,True):
            active=[w for w in result if not w.get('omitted') and lane(w)==backing]
            anchors=[i for i,w in enumerate(active) if w.get('confirmed') and w.get('start') is not None]
            for left,right in zip(anchors,anchors[1:]):
                for word in active[left+1:right]:word.update(start=None,end=None)
    clean,_=ordered_timings(result,duration)
    return position_missing(clean,duration)


def vocal_gaps(speech,duration):
    """Conservative vocal-energy gaps; these are not inferred song sections."""
    if speech is None:return []
    import numpy as np
    samples=np.asarray(speech).reshape(-1)
    frame=640  # WhisperX loads mono audio at 16 kHz (40 ms).
    count=len(samples)//frame
    if not count:return []
    rms=np.sqrt(np.mean(samples[:count*frame].reshape(count,frame)**2,axis=1))
    reference=float(np.percentile(rms,90))
    if not math.isfinite(reference) or reference<1e-6:return []
    quiet=rms<reference*.08
    gaps=[];start=None
    for index,flag in enumerate([*quiet,False]):
        if flag and start is None:start=index
        if not flag and start is not None:
            if index-start>=7:gaps.append((start*.04,min(duration,index*.04)))
            start=None
    return gaps


def refinement_windows(words,duration,default='en',only_missing=False,window_seconds=24,gaps=()):
    placed=estimated_positions(words,duration,reset_between_anchors=False);groups=[]
    def anchor(word):
        return word.get('confirmed') or (only_missing and not word.get('estimated') and word.get('start') is not None
            and (word.get('language') or default).split('-')[0]==default and word.get('alignment_anchor',True) and (word.get('confidence') or 0)>=.5)
    for backing in (False,True):
        limit=min(window_seconds,12) if backing else window_seconds
        current=[]
        for index,word in enumerate(placed):
            if lane(word)!=backing:continue
            if word.get('omitted') or anchor(word) or word.get('start') is None or word.get('end') is None:
                if current:groups.append(current);current=[]
                continue
            language=(word.get('language') or default).split('-')[0]
            if current:
                first=placed[current[0]]
                # Align several supplied lines together rather than independent,
                # overlapping searches for common words from each individual line.
                previous=placed[current[-1]]
                # A real vocal pause between adjacent anchored words is a better
                # boundary than a fixed word count. Don't trust interpolated times.
                acoustic_boundary=(len(current)>=2 and not previous.get('estimated') and not word.get('estimated')
                    and previous.get('start') is not None and word.get('start') is not None
                    and any(previous['end']-.12<=a and b<=word['start']+.12 for a,b in gaps))
                if acoustic_boundary or language!=(first.get('language') or default).split('-')[0] or len(current)>=24 or word['end']-first['start']>limit:
                    groups.append(current);current=[]
            current.append(index)
        if current:groups.append(current)
    result=[]
    for indexes in groups:
        first,last=indexes[0],indexes[-1];backing=lane(placed[first])
        previous=next((w for w in reversed(placed[:first]) if lane(w)==backing and not w.get('omitted') and w.get('end') is not None),None)
        following=next((w for w in placed[last+1:] if lane(w)==backing and not w.get('omitted') and w.get('start') is not None),None)
        left=max((previous['end']+placed[first]['start'])/2 if previous else 0,placed[first]['start']-.35)
        right=min((placed[last]['end']+following['start'])/2 if following else duration,placed[last]['end']+.35)
        if right-left<.02:continue
        result.append({'indexes':indexes,'language':(placed[first].get('language') or default).split('-')[0],'backing':backing,
                       'start':left,'end':right,'text':' '.join(placed[i]['text'] for i in indexes)})
    return result


def refine(words,speech,duration,whisperx,torch,device,notify,default='en',only_missing=False,window_seconds=24):
    result=deepcopy(words);windows=refinement_windows(words,duration,default,only_missing,window_seconds,vocal_gaps(speech,duration));warnings=[];improved=0
    languages=list(dict.fromkeys(window['language'] for window in windows))
    for language in languages:
        notify('refinement_model','Loading '+language+' alignment model',language=language)
        try:model,metadata=whisperx.load_align_model(language_code=language,device=device)
        except ValueError as error:
            warnings.append(language+': '+str(error));continue
        try:
            targets=[window for window in windows if window['language']==language]
            for index,window in enumerate(targets):
                notify('refinement','Aligning supplied '+language+' lyrics · '+str(index+1)+' / '+str(len(targets)),
                       language=language,completed_windows=index,total_windows=len(targets))
                aligned=whisperx.align([{'text':window['text'],'start':window['start'],'end':window['end']}],
                    model,metadata,speech,device,return_char_alignments=True)
                found=aligned.get('word_segments',[])
                from _gbr_syllables import measured_parts
                characters=[c for segment in aligned.get('segments',[]) for c in segment.get('chars',[]) or []]
                expected=[normalized(words[i]['text']) for i in window['indexes']]
                for position,value in aligned_tokens(expected,found,language):
                    identifier=window['indexes'][position];start,end=value.get('start'),value.get('end');score=value.get('score')
                    if score is not None and (not math.isfinite(float(score)) or float(score)<.15):continue
                    if start is None or end is None:continue
                    if not all(math.isfinite(float(t)) for t in (start,end)):continue
                    start=max(window['start'],float(start));end=min(window['end'],float(end))
                    if end<=start:continue
                    result[identifier].update(start=start,end=end,confidence=min(1,float(score)) if score is not None else None,estimated=False)
                    parts=measured_parts(result[identifier],characters)
                    if parts:result[identifier]['parts']=parts
                    improved+=1
        finally:
            del model;gc.collect()
            if device=='cuda':torch.cuda.empty_cache()
    result,order=ordered_timings(result,duration)
    if order['rejected_timings']:warnings.append(str(order['rejected_timings'])+' conflicting automatic timings discarded; words remain estimates in source order')
    improved=sum(not w.get('confirmed') and w.get('start') is not None and not w.get('estimated') and w!=words[i] for i,w in enumerate(result))
    return result,{'refined_words':improved,'fixed_anchors':sum(bool(w.get('confirmed')) for w in words),
                  'languages':languages,'warnings':warnings,'windows':len(windows),
                  'window_seconds':window_seconds,'backing_window_seconds':min(window_seconds,12),
                  'backing_windows':sum(w['backing'] for w in windows)}
