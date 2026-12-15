import {spans,warp} from './song-model.js';

const clamp=(value,low,high)=>Math.max(low,Math.min(high,value));

// Keep just the most recent movement audible. A large pointer jump must not
// leave seconds of queued sound playing after the finger has stopped.
export function scrubWindow(from,to,elapsed){
 const delta=to-from;if(!Number.isFinite(delta)||Math.abs(delta)<.00002)return null;
 const direction=Math.sign(delta),rate=clamp(Math.abs(delta)/clamp(elapsed,.008,.12),.025,8);
 const length=Math.min(Math.abs(delta),rate*.08,.64);
 return {from:to-direction*length,to,rate,direction};
}

// Read only a short fragment, including reverse motion. Avoid a second copy of
// the complete song on phones, and honour the same arrangement as the waveform.
export function scrubBuffer(context,original,project,from,to){
 const rate=original.sampleRate,direction=Math.sign(to-from),count=Math.round(Math.abs(to-from)*rate);
 if(!direction||count<1)return null;
 const low=Math.min(from,to),high=Math.max(from,to),pieces=[];
 const sections=spans(project),joined=sections.some(s=>s.overlap>0);
 for(const [index,segment] of sections.entries()){
  if(segment.until<=low||segment.at>=high)continue;
  const gain=segment.kind==='gap'||segment.mode==='mute'?0:10**((segment.gain_db||0)/20);
  for(const [left,right,start,end] of warp(segment))pieces.push({left:segment.at+left,right:segment.at+right,start,end,gain,section:segment,outgoing:sections[index+1]?.overlap||0});
 }
 if(!pieces.some(p=>p.gain))return null;
 if(direction<0)pieces.reverse();
 const result=context.createBuffer(original.numberOfChannels,count,rate);
 for(let channel=0;channel<result.numberOfChannels;channel++){
  const input=original.getChannelData(channel),output=result.getChannelData(channel);let index=0;
  for(let i=0;i<count;i++){
   const time=from+direction*(i+(direction<0?1:0))/rate;
   while(index<pieces.length&&(direction>0?time>=pieces[index].right:time<pieces[index].left))index++;
   const active=joined?pieces:[pieces[index]];
   for(const part of active){
    if(!part||!part.gain||time<part.left||time>=part.right)continue;
    const point=(part.start+(time-part.left)/(part.right-part.left)*(part.end-part.start))*rate-(part.end<part.start?1:0);
    if(point<0||point>input.length-1)continue;
    const base=Math.floor(point),fraction=point-base,section=part.section;
    const enter=section.overlap?Math.sin(Math.PI/2*clamp((time-section.at)/section.overlap,0,1)):1;
    const exit=part.outgoing?Math.sin(Math.PI/2*clamp((section.until-time)/part.outgoing,0,1)):1;
    output[i]+=(input[base]*(1-fraction)+input[Math.min(base+1,input.length-1)]*fraction)*part.gain*Math.min(enter,exit);
   }
  }
 }
 return result;
}

export function createSongScrubber({getContext,getAudio,getProject}){
 let motion=null;const voices=new Set();
 function discard(voice){try{voice.source.stop();voice.source.disconnect();voice.gain.disconnect();}catch{}voices.delete(voice);}
 function stop(){motion=null;for(const voice of voices)discard(voice);}
 async function start(at,time=performance.now()){
  stop();const current=motion={at,time,ready:false,rate:0},context=getContext();
  const [,original]=await Promise.all([context.resume(),getAudio()]);
  if(motion===current){current.context=context;current.original=original;current.ready=true;}
 }
 function move(at,time=performance.now()){
  if(!motion)return 0;
  const current=motion,window=scrubWindow(current.at,at,(time-current.time)/1000);current.at=at;current.time=time;current.rate=0;
  if(!current.ready||!window)return 0;
  const {context,original}=current,buffer=scrubBuffer(context,original,getProject(),window.from,window.to);
  if(!buffer)return 0;
  while(voices.size>=4)discard(voices.values().next().value);
  const source=context.createBufferSource(),gain=context.createGain(),voice={source,gain};
  const when=context.currentTime+.004,length=buffer.duration/window.rate,fade=Math.min(.003,length/3);
  source.buffer=buffer;source.playbackRate.value=window.rate;source.connect(gain);gain.connect(context.destination);
  gain.gain.setValueAtTime(0,when);gain.gain.linearRampToValueAtTime(1,when+fade);
  gain.gain.setValueAtTime(1,when+length-fade);gain.gain.linearRampToValueAtTime(0,when+length);
  source.onended=()=>{source.disconnect();gain.disconnect();voices.delete(voice);};voices.add(voice);source.start(when);
  current.rate=window.direction*window.rate;return current.rate;
 }
 return {start,move,stop,active:()=>Boolean(motion),rate:()=>motion?.rate||0};
}
