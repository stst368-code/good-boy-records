"""Pure annotations for a rendered timeline; usable without audio/model libraries."""
import hashlib
import json
from .project_model import projected_words,raw_lyrics,spans
from .editorial import lighting


def audio_key(project,source_sha,clip_hashes):
    music=[{k:v for k,v in section.items() if k!='label'} for section in project['segments']]
    sounds=[{k:v for k,v in clip.items() if k not in {'id','label'}} for clip in project['sounds']]
    identity=[source_sha,music,sounds,project['mix'],project.get('stem_task_id'),clip_hashes]
    if project.get('vocal_cuts'):identity.append(project['vocal_cuts'])
    raw=json.dumps(identity,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def annotations(project,source_sha,revision,features,final_duration):
    words=projected_words(project)
    words=[{**word,'start':max(0,min(final_duration,word['start'])),'end':min(final_duration,word['end'])} for word in words]
    words=[word for word in words if word['end']>word['start']]
    lyrics={'format':'gbr-lyrics-v1','source_sha256':source_sha,'language':project['language'],'words':words,
        'raw_lyrics':raw_lyrics(words),'approved':project['approved'],'song_project_id':revision}
    offsets={s['id']:s['at'] for s in spans(project)};sections=[]
    for cue in project['lighting']['cues']:
        at=offsets[cue['segment_id']]+cue['offset'] if cue.get('segment_id') else cue['at']
        end=min(features['duration'],at+cue['duration'])
        if end>at:sections.append({'start':at,'end':end,'boost':cue['boost'],'label':cue['label']})
    lights=lighting({'sensitivity':project['lighting']['sensitivity'],'sections':sections},features)
    return lyrics,lights
