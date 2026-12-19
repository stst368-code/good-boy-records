import {spans,warp,sounds,size,duration} from './song-model.js';
import {releaseTempoClock} from './song-tempo.js';
import {createSongScrubber} from './song-scrub.js';
import {detailFromAudio} from './waveform-tools.js';

// The draft player auditions arrangement edits and samples. FFmpeg renders the
// complete mastering chain for the processed audition and release master.
const soundUrl=id=>'/api/preparation/sounds/'+encodeURIComponent(id)+'/audio';
export function createSongPlayer({getProject,sourceUrl,clipUrl=soundUrl,getStemAssets=()=>null,toast,onTick}){
 let context=null,sourceBuffer=null,sourceKey='',position=0,anchor=0,playing=false,loading=0;
 let nodes=[],timer=null,scheduled=new Set(),musicBus=null,masterBus=null;
 const decoded=new Map(),pending=new Map();
 const processed=new Audio();processed.preload='metadata';processed.preservesPitch=false;
 let previewStart=0,previewEnd=0,previewKey='',mode='draft',loop=null,speed=1,stopAt=null;
 let previewClock=releaseTempoClock(),previewTime=0;
 const scrubber=createSongScrubber({getContext:()=>context||=new AudioContext(),getAudio:()=>arrangementSource(),getProject});
 const time=()=>mode==='processed'&&!processed.paused?previewClock.input(previewTime+processed.currentTime):
  playing?Math.max(anchor,Math.min(duration(getProject()),anchor+(context.currentTime-position)*speed)):anchor;
 const active=()=>playing||!processed.paused;
 async function buffer(url){
  if(decoded.has(url)){const value=decoded.get(url);decoded.delete(url);decoded.set(url,value);return value;}
  if(pending.has(url))return pending.get(url);
  const audioContext=context;
  const promise=(async()=>{
   const response=await fetch(url);if(!response.ok)throw Error('Audio unavailable. Reload the song or import the clip again.');
   const result=await audioContext.decodeAudioData(await response.arrayBuffer());
   decoded.set(url,result);
   while(decoded.size>4)decoded.delete(decoded.keys().next().value);
   return result;
  })();pending.set(url,promise);
  try{return await promise;}finally{pending.delete(url);}
 }
 function stopNodes(){
  for(const node of nodes){try{node.stop?.();node.disconnect();}catch{}}
  nodes=[];scheduled.clear();if(timer)clearInterval(timer);timer=null;
 }
 function pause(){const at=time();scrubber.stop();++loading;playing=false;processed.pause();anchor=at;stopNodes();onTick?.();}
 function curveAt(event,at){
  const local=at-event.position;if(local<0||local>=event.duration)return 0;
  return Math.min(1,event.fade_in?local/event.fade_in:1,event.fade_out?(event.duration-local)/event.fade_out:1);
 }
 function duckGain(event,at){return 1+(10**(event.duck_db/20)-1)*curveAt(event,at);}
 function outputWhen(at){return position+(at-anchor)/speed;}
 function connectMusic(project){
  masterBus=context.createGain();masterBus.gain.value=1;masterBus.connect(context.destination);nodes.push(masterBus);
  musicBus=context.createGain();let output=musicBus;nodes.push(musicBus);
  for(const event of sounds(project).filter(s=>s.duck_db)){
   const gain=context.createGain(),param=gain.gain;nodes.push(gain);output.connect(gain);output=gain;
   param.setValueAtTime(duckGain(event,anchor),context.currentTime);
   if(event.position>anchor)param.setValueAtTime(event.fade_in?1:10**(event.duck_db/20),outputWhen(event.position));
   if(event.fade_in&&event.position+event.fade_in>anchor)param.linearRampToValueAtTime(10**(event.duck_db/20),outputWhen(event.position+event.fade_in));
   if(event.position+event.duration-event.fade_out>anchor)param.setValueAtTime(10**(event.duck_db/20),outputWhen(event.position+event.duration-event.fade_out));
   if(event.fade_out&&event.position+event.duration>anchor)param.linearRampToValueAtTime(1,outputWhen(event.position+event.duration));
   if(event.position+event.duration>anchor)param.setValueAtTime(1,outputWhen(event.position+event.duration));
  }
  output.connect(masterBus);
 }
 function warped(segment){
  const rate=sourceBuffer.sampleRate,count=Math.round(size(segment)*rate),result=context.createBuffer(sourceBuffer.numberOfChannels,count,rate);
  const low=Math.max(0,Math.round(segment.start*rate)),high=Math.min(sourceBuffer.length-1,Math.ceil(segment.end*rate)-1);
  for(let channel=0;channel<result.numberOfChannels;channel++){
   const original=sourceBuffer.getChannelData(channel),target=result.getChannelData(channel);
   for(const [left,right,begin,end] of warp(segment)){
    const first=Math.round(left*rate),last=Math.min(count,Math.round(right*rate));
    for(let index=first;index<last;index++){
     const point=Math.max(low,Math.min(high,(begin+(index/rate-left)/(right-left)*(end-begin))*rate-(end<begin?1:0)));
     const base=Math.floor(point),fraction=point-base;
     const edgeStart=segment.mode==='stutter'?first:0,edgeEnd=segment.mode==='stutter'?last:count;
     const edge=Math.max(0,Math.min(1,(index-edgeStart)/(rate*.002),(edgeEnd-1-index)/(rate*.002)));
     target[index]=(original[base]*(1-fraction)+original[Math.min(base+1,high)]*fraction)*edge;
    }
   }
  }
  return result;
 }
 function sectionEnvelope(segment,at,outgoing=0){
  const enter=segment.overlap>0?Math.sin(Math.PI/2*Math.max(0,Math.min(1,(at-segment.at)/segment.overlap))):1;
  const exit=outgoing>0?Math.sin(Math.PI/2*Math.max(0,Math.min(1,(segment.until-at)/outgoing))):1;
  return Math.min(enter,exit);
 }
 function scheduleMusic(segment,now,outgoing=0){
  if(segment.kind==='gap'||segment.mode==='mute')return;
  const from=Math.max(segment.at,now),end=Math.min(segment.until,stopAt??Infinity);
  if(end<=from)return;
  const source=context.createBufferSource(),gain=context.createGain();nodes.push(source,gain);
  source.buffer=['normal','mute'].includes(segment.mode)?sourceBuffer:warped(segment);
  source.playbackRate.value=speed;
  const gainLevel=10**((segment.gain_db||0)/20);
  gain.gain.setValueAtTime(gainLevel*sectionEnvelope(segment,from,outgoing),Math.max(context.currentTime,outputWhen(from)));
  const knots=[];
  if(segment.overlap)for(let i=1;i<=12;i++)knots.push(segment.at+segment.overlap*i/12);
  if(outgoing)for(let i=0;i<=12;i++)knots.push(segment.until-outgoing+outgoing*i/12);
  for(const at of knots.sort((a,b)=>a-b))if(at>from&&at<=end)gain.gain.linearRampToValueAtTime(gainLevel*sectionEnvelope(segment,at,outgoing),outputWhen(at));
  source.connect(gain);gain.connect(musicBus);
  source.start(Math.max(context.currentTime,outputWhen(from)),
   segment.mode==='normal'?segment.start+from-segment.at:from-segment.at,end-from);
 }
 async function scheduleSound(event,now,ticket){
  const clip=await buffer(clipUrl(event.clip_id));
  if(!playing||ticket!==loading)return;
  const from=Math.max(event.position,time()),end=Math.min(duration(getProject()),event.position+event.duration,stopAt??Infinity);
  if(end<=from)return;
  const node=context.createBufferSource(),gain=context.createGain();nodes.push(node,gain);
  node.buffer=clip;node.playbackRate.value=speed;node.connect(gain);
  if(context.createStereoPanner){const pan=context.createStereoPanner();pan.pan.value=event.pan||0;gain.connect(pan);pan.connect(masterBus);nodes.push(pan);}else gain.connect(masterBus);
  const when=Math.max(context.currentTime,outputWhen(from)),level=10**(event.gain_db/20);
  gain.gain.setValueAtTime(level*curveAt(event,from),when);
  for(const at of [event.position+event.fade_in,event.position+event.duration-event.fade_out,event.position+event.duration]){
   if(at>from)gain.gain.linearRampToValueAtTime(level*curveAt(event,at===event.position+event.duration?at-.000001:at),outputWhen(at));
  }
  node.start(when,event.trim+from-event.position,end-from);
 }
 function pump(){
  if(!playing)return;
  const project=getProject(),now=time();
  if(loop&&now>=loop.end-.01){seek(loop.start);return;}
  if(stopAt!=null&&now>=stopAt){pause();anchor=stopAt;stopAt=null;return;}
  if(now>=duration(project)-.005){pause();anchor=0;onTick?.();return;}
  const sections=spans(project);
  for(const [index,segment] of sections.entries()){
   if(segment.until<=now||segment.at>now+8||scheduled.has(segment.id))continue;
   scheduled.add(segment.id);scheduleMusic(segment,now,sections[index+1]?.overlap||0);
  }
  for(const event of sounds(project)){
   if(event.position+event.duration<=now||event.position>now+8||scheduled.has(event.id))continue;
   scheduled.add(event.id);scheduleSound(event,now,loading).catch(error=>{if(playing){pause();toast(error.message);}});
  }
  onTick?.();
 }
 async function editedStemBuffer(original,project){
  const assets=getStemAssets(project.stem_task_id);
  if(!assets?.vocals||!assets?.accompaniment)throw Error('The separated vocal and accompaniment files are not available for this recording yet.');
  const [vocal,backing]=await Promise.all([buffer(assets.vocals),buffer(assets.accompaniment)]),rate=original.sampleRate;
  const result=context.createBuffer(original.numberOfChannels,original.length,rate);
  const vGain=10**((project.mix.vocal_db||0)/20),aGain=10**((project.mix.accompaniment_db||0)/20),preserve=vGain===1&&aGain===1;
  // decodeAudioData resamples to the same context rate. Mix in bounded chunks;
  // preserve source duration even if the separated files end a few samples early.
  const cuts=project.vocal_cuts||[];
  for(let c=0;c<result.numberOfChannels;c++){
   const v=vocal.getChannelData(Math.min(c,vocal.numberOfChannels-1)),a=backing.getChannelData(Math.min(c,backing.numberOfChannels-1)),out=result.getChannelData(c),dry=original.getChannelData(c);
   for(let at=0;at<out.length;at+=262144){
    const end=Math.min(at+262144,out.length),local=cuts.filter(cut=>cut.start<end/rate&&cut.end>at/rate);
    for(let n=at;n<end;n++){
     let gain=1;const t=n/rate;
     for(const cut of local)if(t>=cut.start&&t<cut.end){
      const phase=cut.fade?Math.min(1,Math.max(0,Math.min((t-cut.start)/cut.fade,(cut.end-t)/cut.fade))):1;
      gain*=1-phase*phase*(3-2*phase);
     }
     out[n]=preserve?dry[n]*gain+(a[n]||0)*(1-gain):(v[n]||0)*vGain*gain+(a[n]||0)*aGain;
    }
    if(at%1048576===0)await new Promise(resolve=>setTimeout(resolve,0));
   }
  }
  return result;
 }
 function arrangementKey(url,project){
  const cuts=project.vocal_cuts||[];
  return cuts.length?url+'#'+JSON.stringify([project.stem_task_id,cuts,project.mix.vocal_db,project.mix.accompaniment_db]):url;
 }
 async function arrangementSource(){
  const url=sourceUrl(),project=getProject(),key=arrangementKey(url,project);
  if(sourceKey===key&&sourceBuffer)return sourceBuffer;
  const original=await buffer(url),next=project.vocal_cuts?.length?await editedStemBuffer(original,project):original;
  if(getProject()&&key===arrangementKey(sourceUrl(),getProject())){sourceBuffer=next;sourceKey=key;}
  return next;
 }
 async function play(){
  if(active())return;
  scrubber.stop();
  const ticket=++loading;
  document.getElementById('audio')?.pause();
  if(mode==='processed'){
   if(!previewKey)throw Error('Render a processed preview first');
   if(anchor<previewStart||anchor>=previewEnd)anchor=previewStart;
   processed.currentTime=previewClock.output(anchor)-previewTime;
   try{await processed.play();}catch(error){if(ticket!==loading)return;throw error;}
   return;
  }
  const audioContext=context||=new AudioContext();
  try{await audioContext.resume();}catch(error){if(ticket!==loading||context!==audioContext)return;throw error;}
  if(ticket!==loading||context!==audioContext)return;
  try{await arrangementSource();}catch(error){if(ticket!==loading)return;throw error;}
  if(ticket!==loading)return;
  if(anchor>=duration(getProject()))anchor=0;
  playing=true;position=context.currentTime+.04;connectMusic(getProject());pump();timer=setInterval(pump,120);
 }
 function seek(at){const resume=active();pause();anchor=Math.max(0,Math.min(duration(getProject()),at));if(resume)play().catch(error=>toast(error.message));onTick?.();}
 processed.onended=()=>{anchor=previewEnd;if(loop&&loop.start>=previewStart&&loop.end<=previewEnd){anchor=loop.start;processed.currentTime=previewClock.output(anchor)-previewTime;processed.play().catch(error=>toast(error.message));}onTick?.();};
 processed.ontimeupdate=()=>{
  if(!processed.paused&&loop&&loop.start>=previewStart&&loop.end<=previewEnd&&previewClock.input(previewTime+processed.currentTime)>=loop.end)processed.currentTime=previewClock.output(loop.start)-previewTime;
  if(!processed.paused&&stopAt!=null&&previewClock.input(previewTime+processed.currentTime)>=stopAt){pause();anchor=stopAt;stopAt=null;}
 };
 return {time,active,pause,play,seek,
  async waveformDetail(){context ||= new AudioContext();return detailFromAudio(await buffer(sourceUrl()));},
  async lightAudio(source,stemId){
   const url=source==='mix'?sourceUrl():getStemAssets(stemId)?.[source];
   if(!url)throw Error('Separate the requested stem before generating this envelope.');
   context ||= new AudioContext();
   return buffer(url);
  },
  scrubStart(at,time){pause();mode='draft';anchor=Math.max(0,Math.min(duration(getProject()),at));onTick?.();return scrubber.start(anchor,time);},
  scrubTo(at,time){anchor=Math.max(0,Math.min(duration(getProject()),at));const rate=scrubber.move(anchor,time);onTick?.();return rate;},
  scrubEnd(){scrubber.stop();onTick?.();},scrubbing:scrubber.active,
  setMode(value){pause();mode=value;},
  setLoop(value){loop=value;},
  setStop(value){stopAt=value;},
  setSpeed(value){
   value=Math.max(.2,Math.min(1.5,Number(value)||1));
   if(value===speed)return;
   const at=time();processed.playbackRate=value;
   // A slider sends many changes while playing. Re-schedule synchronously
   // on the existing decoded draft, without cancelling a pending play.
   if(playing){++loading;stopNodes();anchor=at;speed=value;position=context.currentTime+.02;connectMusic(getProject());pump();if(playing)timer=setInterval(pump,120);}
   else speed=value;
   onTick?.();
  },
  preview(url,start,seconds,tempo){if(mode==='processed')pause();previewKey=url;previewStart=start;previewEnd=start+seconds;previewClock=releaseTempoClock(tempo);previewTime=previewClock.output(start);processed.src=url;},
  invalidate(stopDraft=true){if(stopDraft||mode==='processed')pause();mode='draft';previewKey='';processed.removeAttribute('src');processed.load();},
  reset(){pause();anchor=0;stopAt=null;loop=null;speed=1;mode='draft';previewKey='';previewStart=previewEnd=0;processed.playbackRate=1;processed.removeAttribute('src');processed.load();sourceKey='';sourceBuffer=null;decoded.clear();pending.clear();},
  close(){this.reset();context?.close().catch(()=>{});context=null;}
 };
}
