"""Source-bound light cues and lyric annotations; source YAML is never rewritten."""
import math
import re


def number(value, low, high, name):
    if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or not low<=value<=high:
        raise ValueError('Invalid '+name)
    return float(value)


def lyric_words(lyrics, language='en'):
    from _gbr_lyrics import MARKER,language_codes
    words=[];section='';line=0;current=language_codes(language,lyrics)[0];backing_depth=0
    for text in str(lyrics or '').splitlines():
        if re.fullmatch(r'\s*\[[^\]]+\]\s*',text):section=text.strip()[1:-1];continue
        position=0
        for marker in [*MARKER.finditer(text),None]:
            chunk=text[position:marker.start() if marker else len(text)]
            for token in chunk.split():
                backing=backing_depth>0 or '(' in token
                backing_depth=max(0,backing_depth+token.count('(')-token.count(')'))
                words.append({'id':f'w{len(words):05d}','text':token,'source_text':token,'section':section,'line':line,
                              'break_before':bool(words and (words[-1]['line']!=line or words[-1]['section']!=section)),
                              'backing':backing,
                              'language':current,'start':None,'end':None,'confidence':None,'confirmed':False,'omitted':False})
            if marker:current=marker[1].lower();position=marker.end()
        line+=1
    from _gbr_vocals import annotate
    return annotate(words)


def position_lyrics(words,duration):
    """Place missing timings between their neighbours, without changing anchors.

    These are editable estimates, not recognition results or confirmations.
    Reading an old sidecar never rewrites it; estimates persist on explicit save.
    """
    result=[{**word,'estimated':word.get('estimated',False)} for word in words]
    active=[word for word in result if not word.get('omitted')]
    if duration<=0:return result
    index=0
    while index<len(active):
        if active[index].get('start') is not None and active[index].get('end') is not None:
            index+=1;continue
        first=index
        while index<len(active) and (active[index].get('start') is None or active[index].get('end') is None):index+=1
        previous=active[first-1] if first else None
        following=active[index] if index<len(active) else None
        left=previous['end'] if previous else 0
        right=following['start'] if following else duration
        from _gbr_alignment import plausible_interval
        if index-first>=3 and (previous is not None or following is not None or any(w.get('estimated') for w in active[first:index])) and not plausible_interval(index-first,right-left):
            for word in active[first:index]:word.update(start=None,end=None,estimated=True,confirmed=False)
            continue
        if right<=left:
            # Recognition anchors can overlap. Keep them intact and put the
            # missing words nearby so they remain visible and draggable.
            centre=max(0,min(duration,(left+right)/2))
            span=min(duration,max(.1,(index-first)*.2))
            left=max(0,min(duration-span,centre-span/2));right=left+span
        step=(right-left)/(index-first)
        for offset,word in enumerate(active[first:index]):
            start=left+offset*step
            word.update(start=start,end=min(duration,start+step*.9),estimated=True,confirmed=False)
    return result


def validate_lyrics(data, baseline, duration):
    incoming=data.get('words')
    if not isinstance(incoming,list) or len(incoming)>20000:raise ValueError('Use up to 20,000 lyric words')
    originals={word['id']:word for word in baseline};supplied=[];seen=set();result=[]
    for word in incoming:
        if not isinstance(word,dict):raise ValueError('Invalid lyric token')
        identifier=word.get('id')
        if not isinstance(identifier,str) or identifier in seen:raise ValueError('Lyric token IDs must be unique')
        seen.add(identifier)
        if identifier in originals:original=originals[identifier];supplied.append(identifier)
        else:
            if not re.fullmatch(r'manual_[a-f0-9]{32}',identifier):raise ValueError('Lyric token IDs or order changed')
            if type(word.get('line')) not in (int,str) or len(str(word['line']))>100:raise ValueError('Invalid lyric line')
            original={'id':identifier,'text':word.get('text'),'source_text':word.get('text'),'section':str(word.get('section',''))[:200],
                      'line':word['line'],'start':None,'end':None,'manual':True,'confirmed':False,'omitted':False}
            if isinstance(word.get('source_text'),str) and len(word['source_text'])<=200:original['source_text']=word['source_text']
            if word.get('confidence') is not None:original['confidence']=number(word['confidence'],0,1,'word confidence')
        text=word.get('text')
        if not isinstance(text,str) or not text.strip() or len(text)>200 or '\n' in text or '\r' in text:raise ValueError('Enter a short lyric token')
        start,end=word.get('start'),word.get('end')
        if (start is None)!=(end is None):raise ValueError('Set both lyric start and end, or leave both untimed')
        if start is not None:
            start=number(start,0,duration,'word start');end=number(end,start,duration,'word end')
            if end<=start:raise ValueError('Word end must follow its start')
        if any(type(word.get(key,original.get(key,False))) is not bool for key in ('confirmed','omitted','estimated','break_before','backing','join_before')):raise ValueError('Invalid lyric confirmation or marker')
        edited=original.get('edited',False) or text!=original['text'] or start!=original['start'] or end!=original['end']
        from _gbr_lyrics import language_codes
        language=language_codes(word.get('language') or original.get('language') or 'en')
        if len(language)!=1:raise ValueError('Choose one language per word')
        current={**original,'edited':edited,'text':text,'start':start,'end':end,'language':language[0],
                 'confirmed':word.get('confirmed',False),'omitted':word.get('omitted',False),
                 'estimated':word.get('estimated',original.get('estimated',False))}
        for key in ('break_before','backing','join_before'):
            if key in word or key in original:current[key]=word.get(key,original.get(key,False))
        if 'vocal_override' in word:
            if type(word['vocal_override']) is not bool:raise ValueError('Invalid vocal lane override')
            current['vocal_override']=word['vocal_override']
        if 'backing' in word and word['backing']!=original.get('backing',False):
            # Older editors send only the backing flag. Treat a changed flag
            # as a manual lane edit, even when the saved lane hint is stale.
            current['vocal_override']=True
            current['vocal_lane']='secondary' if current['backing'] else 'primary'
        override=word.get('censor_override',original.get('censor_override','auto'))
        if override not in {'auto','always','never'}:raise ValueError('Choose automatic, censor or allow for this word')
        current['censor_override']=override
        parts=word.get('parts',original.get('parts'))
        if parts is not None:
            if not isinstance(parts,list) or not 1<=len(parts)<=100:raise ValueError('Use 1 to 100 highlight parts')
            clean=[];previous=0.
            for part in parts:
                if not isinstance(part,dict) or set(part)-{'text','start','end','emphasis'}:raise ValueError('Invalid highlight part')
                label=part.get('text')
                if not isinstance(label,str) or not label:raise ValueError('Highlight parts need text')
                left=number(part.get('start'),0,1,'highlight start');right=number(part.get('end'),left,1,'highlight end')
                if abs(left-previous)>.00001 or right<=left:raise ValueError('Highlight parts must run end to end')
                entry={'text':label,'start':left,'end':right}
                if 'emphasis' in part:entry['emphasis']=number(part['emphasis'],0,200,'highlight emphasis')
                clean.append(entry);previous=right
            if abs(previous-1)>.00001 or ''.join(p['text'] for p in clean)!=text:raise ValueError('Highlight parts must spell the word and cover its full duration')
            current['parts']=clean
        elif 'parts' in current:current.pop('parts')
        result.append(current)
    if supplied!=[word['id'] for word in baseline]:
        raise ValueError('Keep every supplied lyric token in order; mark a missing word omitted instead of deleting it')
    from _gbr_vocals import annotate
    return annotate(result)


def validate_light_fade(value,length):
    if not isinstance(value,dict) or set(value)-{'start','strength','curve','source','smoothing','sensitivity','fade_only','envelope'}:
        raise ValueError('Invalid lighting fade')
    curve=value.get('curve','linear');source=value.get('source','mix')
    if curve not in ('linear','exponential','logarithmic','waveform') or source not in ('mix','vocals','accompaniment'):
        raise ValueError('Invalid lighting curve or audio source')
    fade_only=value.get('fade_only',True)
    if type(fade_only) is not bool:raise ValueError('Invalid fade direction')
    result={'start':number(value.get('start',0),0,length,'fade start'),
            'strength':number(value.get('strength',1),0,1,'fade strength'),
            'curve':curve,'source':source,'fade_only':fade_only,
            'smoothing':number(value.get('smoothing',.25),.03,2,'waveform smoothing'),
            'sensitivity':number(value.get('sensitivity',1),.1,3,'waveform sensitivity')}
    if curve=='waveform' and 'envelope' in value:
        envelope=value['envelope']
        if not isinstance(envelope,list) or not 2<=len(envelope)<=128:raise ValueError('Invalid lighting envelope')
        result['envelope']=[number(item,0,1,'envelope level') for item in envelope]
    return result


def validate_light_pattern(value):
    if not isinstance(value,dict) or set(value)-{'mode','rate','direction','width','trail','fill'}:
        raise ValueError('Invalid light pattern')
    mode=value.get('mode','bloom')
    direction=value.get('direction','clockwise')
    if mode not in ('bloom','strobe','random','loop') or direction not in ('clockwise','counterclockwise'):
        raise ValueError('Invalid light pattern mode or direction')
    fill=value.get('fill',False);trail=value.get('trail',True)
    if type(fill) is not bool or type(trail) is not bool:raise ValueError('Invalid light pattern switches')
    return {'mode':mode,'direction':direction,'rate':number(value.get('rate',1),.1,2,'light pattern rate'),
            'width':number(value.get('width',.25),.05,1,'light pattern width'),'trail':trail,'fill':fill}


def lighting(data, features):
    sensitivity=number(data.get('sensitivity',1),.25,3,'light sensitivity')
    duration=features['duration'];sections=[]
    if not isinstance(data.get('sections',[]),list):raise ValueError('Sections must be a list')
    for section in data.get('sections',[]):
        if not isinstance(section,dict):raise ValueError('Invalid light section')
        start=number(section.get('start'),0,duration,'section start');end=number(section.get('end'),start,duration,'section end')
        if end<=start:raise ValueError('Section end must follow its start')
        label=section.get('label','')
        if not isinstance(label,str) or len(label)>200:raise ValueError('Invalid section label')
        sections.append({'start':start,'end':end,'boost':number(section.get('boost',1),0,3,'section boost'),'label':label})
        if section.get('pattern') is not None:sections[-1]['pattern']=validate_light_pattern(section['pattern'])
        if section.get('fade'):
            sections[-1]['fade']=validate_light_fade(section['fade'],end-start)
    if len(sections)>200:raise ValueError('At most 200 light sections per recording')
    events=[];previous=0.;last=-10.
    for frame in features['frames']:
        time=frame['t'];energy=frame['energy']
        if time-last>=.15 and energy*sensitivity>.65 and (energy-previous)*sensitivity>.1:
            events.append({'time':time,'strength':min(1,energy*sensitivity),'duration':.25});last=time
        previous=energy
    return {'format':'gbr-playback-v1','source_sha256':features['source_sha256'],'duration':duration,
            'sensitivity':sensitivity,'sections':sections,
            'dance':{'events':events,'cues':sections,'algorithm':'gbr-sensitive-rise-v3'}}
