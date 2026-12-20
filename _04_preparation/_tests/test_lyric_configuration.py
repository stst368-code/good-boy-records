import json
from pathlib import Path
import subprocess
import tempfile
import shutil

import pytest
from _gbr_preparation.editorial import lighting, validate_light_pattern

ROOT=Path(__file__).resolve().parents[2]


def node(script, data=None):
    with tempfile.TemporaryDirectory() as folder:
        target=Path(folder)
        (target/'package.json').write_text('{"type":"module"}')
        for name in ('_04_preparation/_static/song-model.js','_04_preparation/_static/lyric-configuration.js','_96_website/lighting.js'):
            dest=target/name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/name,dest)
        return json.loads(subprocess.check_output(['node','--input-type=module','-e',script],
            cwd=target,input=json.dumps(data).encode()))


def test_phrase_configuration_preserves_word_timings_and_copies_cue_fractions():
    project={'segments':[{'id':'music','kind':'audio','start':0,'end':20,'mode':'normal'}],
        'words':[{'id':k,'text':t,'start':a,'end':b} for k,t,a,b in [
            ('a','hello',1,2),('b','world',2.2,3),('c','Hello,',5,7),('d','world',7.5,8),('e','unrelated',10,11)]],
        'lighting':{'sensitivity':1,'cues':[{'at':1.5,'duration':.5,'segment_id':None,'boost':2,'label':'word',
            'fade':{'start':.25},'pattern':{'mode':'loop'}},{'at':5,'duration':.3,'segment_id':None,'boost':1,'label':'old'},
            {'at':9,'duration':1,'segment_id':None,'boost':1,'label':'unrelated'}]}}
    project['words'][0]['parts']=[{'text':'hel','start':0,'end':.7,'emphasis':180},{'text':'lo','start':.7,'end':1,'emphasis':45}]
    project['words'][3]['parts']=[{'text':'wor','start':0,'end':.3},{'text':'ld','start':.3,'end':1}]
    value=node("""import fs from 'node:fs'; import {planLyricConfiguration} from './_04_preparation/_static/lyric-configuration.js';
    const p=JSON.parse(fs.readFileSync(0,'utf8')), plan=planLyricConfiguration(p,new Set(['a','b']),'1:a');
    plan.apply();console.log(JSON.stringify({p,count:plan.count,occurrences:plan.occurrences}));""",project)
    assert value['count']==value['occurrences']==1
    assert [(w['start'],w['end']) for w in value['p']['words']]==[(w['start'],w['end']) for w in project['words']]
    assert [p['text'] for p in value['p']['words'][2]['parts']]==['Hel','lo,']
    assert value['p']['words'][2]['parts'][0]['emphasis']==180
    assert value['p']['words'][3]['parts'] is None
    cues=value['p']['lighting']['cues'];assert len(cues)==3
    copy=cues[-1];assert (copy['at'],copy['duration'],copy['fade']['start'])==pytest.approx((6,1,.5))
    assert copy['pattern']=={'mode':'loop'}
    assert cues[1]['label']=='unrelated'


def test_pattern_validation_survives_publication_and_is_deterministic():
    pattern=validate_light_pattern({'mode':'loop','direction':'counterclockwise','rate':.5,'width':.2,'trail':True,'fill':False})
    sidecar=lighting({'sections':[{'start':1,'end':3,'boost':1.5,'pattern':pattern}]},
        {'duration':5,'frames':[],'source_sha256':'a'*64})
    assert sidecar['dance']['cues'][0]['pattern']==pattern
    with pytest.raises(ValueError):validate_light_pattern({'mode':'strobe','rate':10})
    value=node("""import './_96_website/lighting.js';
      const l=globalThis.GBRLighting,c=[{start:0,end:5,boost:1.5,pattern:{mode:'loop',rate:1,width:.25,direction:'clockwise'}}];
      const a=l.activePatterns(c,1.2), b=l.activePatterns(c,1.2,true);
      const r=[{start:0,end:5,boost:1.5,pattern:{mode:'random',rate:1,width:.5}}],s=l.activePatterns(r,1.4);
      console.log(JSON.stringify({near:l.starAt(a,.1,1),far:l.starAt(a,.6,2),reduced:l.starAt(b,.6,2),same:l.starAt(s,.1,123)===l.starAt(s,.2,123)}));""")
    assert value['near']>0 and value['far']==0 and value['reduced']==1 and value['same']
