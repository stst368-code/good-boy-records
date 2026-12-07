"""Scrub audio follows pointer speed/direction without retaining an audio backlog."""
import base64
import json
from pathlib import Path
import subprocess

import pytest

STATIC=Path(__file__).resolve().parents[1]/'_static'


def javascript(script,value=None):
    uri=lambda text:'data:text/javascript;base64,'+base64.b64encode(text.encode()).decode()
    module=(STATIC/'song-scrub.js').read_text().replace('./song-model.js',uri((STATIC/'song-model.js').read_text()))
    loader='const m=await import('+json.dumps(uri(module))+');const input='+json.dumps(value)+';'
    return json.loads(subprocess.check_output(['node','--input-type=module','-e',loader+script],text=True))


@pytest.mark.parametrize('start,end,elapsed,rate',[(1,1.05,.1,.5),(1,1.2,.1,2),(1,.8,.1,2)])
def test_scrubbing_uses_drag_speed_in_both_directions(start,end,elapsed,rate):
    result=javascript('console.log(JSON.stringify(m.scrubWindow(...input)));',[start,end,elapsed])
    assert result['rate']==pytest.approx(rate)
    assert result['direction']==(1 if end>start else -1)
    assert result['to']==end and abs(result['to']-result['from'])/rate<=.080001


def test_stationary_pointer_is_silent_and_big_jumps_have_bounded_audio():
    assert javascript('console.log(JSON.stringify(m.scrubWindow(1,1,.1)));') is None
    value=javascript('console.log(JSON.stringify(m.scrubWindow(0,300,.016)));')
    assert value['rate']==8 and value['to']==300
    assert abs(value['from']-value['to'])<=.640001


BUFFER_FIXTURE='''
const original={sampleRate:100,numberOfChannels:2,getChannelData:c=>Float32Array.from({length:1000},(_,i)=>(c?-1:1)*i/1000)};
const context={createBuffer:(channels,length,rate)=>{
 const data=Array.from({length:channels},()=>new Float32Array(length));
 return {numberOfChannels:channels,duration:length/rate,getChannelData:c=>data[c]};
}};
const out=m.scrubBuffer(context,original,input.project,input.from,input.to);
console.log(JSON.stringify(out?Array.from({length:out.numberOfChannels},(_,c)=>Array.from(out.getChannelData(c))):null));
'''


def test_scrub_fragments_follow_source_trim_gain_and_reverse_without_full_song_copies():
    project={'segments':[{'id':'a','kind':'audio','start':1,'end':3,'mode':'normal','gain_db':-6}]}
    forward=javascript(BUFFER_FIXTURE,{'project':project,'from':0,'to':.5})
    reverse=javascript(BUFFER_FIXTURE,{'project':project,'from':.5,'to':0})
    expected=[i/1000*10**(-6/20) for i in range(100,150)]
    assert forward[0]==pytest.approx(expected,abs=1e-7)
    assert reverse[0]==pytest.approx(expected[::-1],abs=1e-7)
    assert forward[1]==pytest.approx([-n for n in expected],abs=1e-7)


def test_scrub_fragments_respect_silence_and_arrangement_changes():
    project={'segments':[{'id':'a','kind':'audio','start':0,'end':1,'mode':'normal'},
                         {'id':'gap','kind':'gap','duration':.5},
                         {'id':'b','kind':'audio','start':4,'end':5,'mode':'normal'}]}
    result=javascript(BUFFER_FIXTURE,{'project':project,'from':.8,'to':1.8})
    assert result[0][:20]==pytest.approx([i/1000 for i in range(80,100)],abs=1e-7)
    assert result[0][20:70]==pytest.approx([0]*50,abs=1e-7)
    assert result[0][70:]==pytest.approx([i/1000 for i in range(400,430)],abs=1e-7)
    assert javascript(BUFFER_FIXTURE,{'project':project,'from':1.1,'to':1.4}) is None


def test_scrub_respects_reverse_music_and_mute():
    project={'segments':[{'id':'a','kind':'audio','start':1,'end':2,'mode':'reverse'}]}
    result=javascript(BUFFER_FIXTURE,{'project':project,'from':0,'to':.1})
    assert result[0]==pytest.approx([i/1000 for i in range(199,189,-1)],abs=1e-7)
    project['segments'][0]['mode']='mute'
    assert javascript(BUFFER_FIXTURE,{'project':project,'from':0,'to':.1}) is None


def test_cancelled_decode_cannot_restart_scrubbing_or_replace_new_recording():
    result=javascript('''
let resolve;const starts=[],stops=[];
const original={sampleRate:100,numberOfChannels:1,getChannelData:()=>new Float32Array(1000).fill(.2)};
const context={currentTime:0,destination:{},resume:async()=>{},
 createBuffer:(channels,length,rate)=>({numberOfChannels:channels,duration:length/rate,getChannelData:()=>new Float32Array(length)}),
 createGain:()=>({gain:{setValueAtTime(){},linearRampToValueAtTime(){}},connect(){},disconnect(){}}),
 createBufferSource:()=>({playbackRate:{value:0},connect(){},disconnect(){},stop(){stops.push(1)},start(){starts.push(this.playbackRate.value)}})};
let delayed=true;const scrub=m.createSongScrubber({getContext:()=>context,getProject:()=>({segments:[{id:'a',kind:'audio',start:0,end:10,mode:'normal'}]}),getAudio:()=>delayed?new Promise(r=>resolve=r):Promise.resolve(original)});
const old=scrub.start(0,0);scrub.stop();delayed=false;await scrub.start(1,0);
resolve(original);await old;
const rate=scrub.move(1.05,100);
for(let i=0;i<100;i++)scrub.move(1.06+i*.01,200+i*10);
scrub.stop();const stopped=starts.length;scrub.move(5,2000);
console.log(JSON.stringify({rate,starts:starts.length,stops:stops.length,after:starts.length-stopped,active:scrub.active()}));
''')
    assert result['rate']==pytest.approx(.5)
    assert result['starts']==101 and result['stops']==101 and not result['active'] and not result['after']
