"""Pure annotations for a rendered timeline; usable without audio/model libraries."""
import hashlib
import json
from .project_model import projected_words,raw_lyrics,spans
from .editorial import lighting
from .project_tempo import TempoMap


def audio_key(project,source_sha,clip_hashes):
    music=[{k:v for k,v in section.items() if k!='label'} for section in project['segments']]
    sounds=[{k:v for k,v in clip.items() if k not in {'id','label'}} for clip in project['sounds']]
    identity=[source_sha,music,sounds,project['mix'],project.get('stem_task_id'),clip_hashes]
    if project.get('vocal_cuts'):identity.append(project['vocal_cuts'])
    if project.get('tempo'):identity.append({'tempo':project['tempo']})
    raw=json.dumps(identity,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def rendered_words(project, final_duration):
    clock = TempoMap(project.get('tempo'))
    words = []
    for word in projected_words(project):
        start, end = word['start'], word['end']
        left = max(0, min(final_duration, clock.output(start)))
        right = min(final_duration, clock.output(end))
        if right <= left:
            continue
        if project.get('tempo') and word.get('parts'):
            length = end - start
            word['parts'] = [
                {**part, **{key: max(0, min(1, (clock.output(start + part[key] * length) - left) / (right - left)))
                           for key in ('start', 'end')}}
                for part in word['parts']
            ]
        words.append({**word, 'start':left, 'end':right})
    return words


def annotations(project,source_sha,revision,features,final_duration):
    words=rendered_words(project,final_duration)
    clock=TempoMap(project.get('tempo'))
    lyrics={'format':'gbr-lyrics-v1','source_sha256':source_sha,'language':project['language'],'words':words,
        'raw_lyrics':raw_lyrics(words),'approved':project['approved'],'song_project_id':revision,
        'lyric_contrast':project.get('lyric_contrast',1)}
    if 'poi' in project:
        lyrics['poi']=min(final_duration-.001,clock.output(project['poi']))
    offsets={s['id']:s['at'] for s in spans(project)};sections=[]
    for cue in project['lighting']['cues']:
        at=offsets[cue['segment_id']]+cue['offset'] if cue.get('segment_id') else cue['at']
        end=min(features['duration'],clock.output(at+cue['duration']))
        left=clock.output(at)
        if end<=left:continue
        section={'start':left,'end':end,'boost':cue['boost'],'label':cue['label']}
        if cue.get('pattern'):section['pattern']=cue['pattern']
        if cue.get('fade'):
            fade=cue['fade']
            fade_at=min(end,clock.output(at+fade['start']))
            section['fade']={**fade,'start':fade_at-left}
            if project.get('tempo') and (envelope:=fade.get('envelope')):
                length=max(.001,cue['duration']-fade['start'])
                last=len(envelope)-1
                levels=[]
                for index in range(last+1):
                    point=min(last,max(0,(clock.input(fade_at+(end-fade_at)*index/last)-at-fade['start'])/length*last))
                    low=int(point)
                    levels.append(envelope[low]+(envelope[min(last,low+1)]-envelope[low])*(point-low))
                section['fade']['envelope']=levels
        sections.append(section)
    lights=lighting({'sensitivity':project['lighting']['sensitivity'],'sections':sections},features)
    return lyrics,lights
