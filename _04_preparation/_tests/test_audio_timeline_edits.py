"""Verify source-bound vocal mutes and actual overlapping music edits."""
import json
from pathlib import Path
import subprocess
import sys
import numpy as np
import pytest
import soundfile as sf
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT),str(ROOT/'_04_preparation')]
from _gbr_preparation.project_audio import assemble
from _gbr_preparation.project_model import duration, spans, validate
from _gbr_preparation.project_annotations import audio_key


def project(seconds=6):
    return {'version':1,'segments':[{'id':'section','kind':'audio','mode':'normal','start':0,'end':seconds}],
            'sounds':[],'words':[],'approved':True,'language':'en',
            'lighting':{'sensitivity':1,'cues':[]},'mix':{'vocal_db':0,'accompaniment_db':0}}


def test_crossfade_is_real_and_frame_accurate(tmp_path):
    rate=4000;source=tmp_path/'source.wav'
    signal=np.repeat([.25,-.45,.75],2*rate).astype(np.float32)
    sf.write(source,signal,rate,subtype='FLOAT')
    doc=project()
    doc['segments']=[{**doc['segments'][0],'end':2},{**doc['segments'][0],'id':'after','start':4,'crossfade_in':.1}]
    doc=validate(doc,6,[])
    assert duration(doc)==pytest.approx(3.9)
    assert spans(doc)[1]['at']==pytest.approx(1.9)
    out=assemble({'kind':'mix_master','source':str(source),'output':str(tmp_path/'mix'),'recipe':{'song_project':doc}})
    audio,_=sf.read(out,dtype='float32')
    assert len(audio)==round(3.9*rate)
    assert np.all(audio[:round(1.9*rate)]==.25) and np.all(audio[2*rate:]==.75)
    assert not np.any(audio==-.45)
    midpoint=round(1.95*rate)
    assert audio[midpoint]==pytest.approx((.25+.75)/np.sqrt(2),abs=.004)
    assert abs(audio[round(1.9*rate)]-audio[round(1.9*rate)-1])<.004
    assert abs(audio[2*rate]-audio[2*rate-1])<.004


def test_vocal_cut_keeps_accompaniment_and_source_duration(tmp_path):
    rate=8000;t=np.arange(rate*3)/rate
    v=(.25*np.sin(2*np.pi*200*t)).astype(np.float32)
    b=(.10*np.cos(2*np.pi*500*t)).astype(np.float32)
    source=(b+v).astype(np.float32)
    for name,audio in [('source',source),('vocals',v),('accompaniment',b)]:
        sf.write(tmp_path/(name+'.wav'),audio,rate,subtype='FLOAT')
    doc=project(3);doc['stem_task_id']='separation';old=audio_key(doc,'original',{})
    doc['vocal_cuts']=[{'id':'removed-vocal','start':1.,'end':1.6,'fade':.015,'word_ids':[]}]
    clean=validate(doc,3,[]);assert len(clean['vocal_cuts'])==1
    assert audio_key(doc,'original',{})!=old
    request={'kind':'mix_master','source':str(tmp_path/'source.wav'),'output':str(tmp_path/'mix'),
             'recipe':{'song_project':clean},'stems':{k:str(tmp_path/(k+'.wav')) for k in ('vocals','accompaniment')}}
    out=assemble(request);actual,_=sf.read(out,dtype='float32')
    assert len(actual)==len(t)
    assert np.array_equal(actual[t<1],source[t<1]) and np.array_equal(actual[t>=1.6],source[t>=1.6])
    assert np.array_equal(actual[(t>1.03)&(t<1.57)],b[(t>1.03)&(t<1.57)])
    with pytest.raises(ValueError,match='requires|require'):
        assemble({**request,'stems':None})
    with pytest.raises(ValueError,match='Separate the vocals'):
        validate({**doc,'stem_task_id':None},3,[])


def test_browser_cut_and_vocal_restore_are_non_destructive():
    script="""import fs from 'node:fs';const s=await import(process.argv[1]);const p=JSON.parse(fs.readFileSync(0,'utf8'));
    const before=structuredClone(p);const result=s.cutRange(p,2,4,.1),after=s.words(p);s.setJoinFade(p,result.id,.2);
    const edit=structuredClone(before);s.addVocalCuts(edit,[{start:2.5,end:3,word_ids:['middle']}],'stems');
    const muted=s.words(edit),cut=edit.vocal_cuts[0];s.restoreVocalCut(edit,cut.id);
    console.log(JSON.stringify({result,after,adjusted:s.duration(p),muted,restored:s.words(edit),duration:s.duration(edit)}));
    """
    doc=project();doc['words']=[{'id':i,'text':i,'start':start,'end':end,'line':0,'section':''} for i,start,end in [('first',.6,1),('middle',2.5,3),('last',4.5,5)]]
    result=json.loads(subprocess.check_output(['node','--input-type=module','-e',script,str(ROOT/'_04_preparation/_static/song-model.js')],input=json.dumps(doc).encode()))
    assert [w['text'] for w in result['after']]==['first','last']
    assert result['after'][-1]['start']==pytest.approx(2.4)
    assert result['adjusted']==pytest.approx(3.8)
    assert [w['text'] for w in result['muted']]==['first','last']
    assert [w['text'] for w in result['restored']]==['first','middle','last']
    assert result['duration']==6


def test_part_emphasis_does_not_change_timing_ratios():
    script="""const m=await import(process.argv[1]);const word={text:'built',parts:m.wordParts('built','b|uil|t',[10,80,10])};word.parts[1].emphasis=180;
    m.setPartShare(word,0,20);console.log(JSON.stringify(word.parts));"""
    parts=json.loads(subprocess.check_output(['node','--input-type=module','-e',script,str(ROOT/'_04_preparation/_static/lyric-tools.js')]))
    assert parts[0]['end']==pytest.approx(.2)
    assert parts[1]['emphasis']==180 and 'emphasis' not in parts[0]
    base={'id':'word','text':'built','start':1.,'end':2.,'language':'en','line':0}
    doc=project();doc['words']=[{**base,'parts':parts}]
    assert validate(doc,6,[base])['words'][0]['parts'][1]['emphasis']==180
    doc['words'][0]['parts'][1]['emphasis']=201
    with pytest.raises(ValueError,match='highlight emphasis'):validate(doc,6,[base])
