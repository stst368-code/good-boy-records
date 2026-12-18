const MODES={fast:10,quick:20,standard:50};
export const reviewTime=seconds=>Math.floor(seconds/60)+':'+String(Math.floor(seconds%60)).padStart(2,'0');

export function initReviewPlayback(root,audio){
 const canvas=root.querySelector('#waveform'),context=canvas.getContext('2d');
 const play=root.querySelector('#reviewPlay'),timing=root.querySelector('#reviewTime');
 const setRange=root.querySelector('#selectRange'),rangePlay=root.querySelector('#playRange');
 const status=root.querySelector('#waveStatus'),points=root.querySelector('#nextPoint');
 const modes=[...root.querySelectorAll('[data-mode]')];
 let duration=0,wave=null,mode='quick',windowIndex=0,range=null,selecting=false,dragStart=null,frame=0;
 let windows=[],playlist=[],playingFull=false;
 function samples(){
  const seconds=Math.min(duration,MODES[mode]||duration);
  if(seconds>=duration)return [[0,duration]];
  const centers=mode==='fast'?[.5]:mode==='quick'?[.30,.70]:[.17,.5,.83];
  const half=seconds/centers.length/2;
  return centers.map(center=>{
   const start=Math.max(0,Math.min(duration-2*half,duration*center-half));
   return [start,start+2*half];
  });
 }
 function paint(){
  if(!canvas.clientWidth||!canvas.clientHeight)return;
  const ratio=Math.min(2,devicePixelRatio||1),width=canvas.clientWidth,height=canvas.clientHeight,mid=height/2;
  const bufferWidth=Math.round(width*ratio),bufferHeight=Math.round(height*ratio);
  if(canvas.width!==bufferWidth||canvas.height!==bufferHeight){canvas.width=bufferWidth;canvas.height=bufferHeight;}
  context.setTransform(ratio,0,0,ratio,0,0);context.clearRect(0,0,width,height);
  if(!duration)return;
  const x=time=>time/duration*width;
  context.fillStyle='#d4a96222';
  for(const [start,end] of windows)context.fillRect(x(start),0,x(end-start),height);
  if(range){context.fillStyle='#89bcc84c';context.fillRect(x(range[0]),0,x(range[1]-range[0]),height);}
  context.fillStyle='#78bcc8';
  const peaks=wave?.peaks||[];
  for(let pixel=0;pixel<width&&peaks.length;pixel++){
   const peak=peaks[Math.min(peaks.length-1,Math.floor(pixel/width*peaks.length))];
   const low=Math.min(0,...peak.map(pair=>pair[0])),high=Math.max(0,...peak.map(pair=>pair[1]));
   context.fillRect(pixel,mid-high*mid,1,Math.max(1,(high-low)*mid));
  }
  context.fillStyle='#f3cb7d';context.fillRect(Math.min(width-1,x(audio.currentTime||0)),0,1,height);
  timing.value=`${reviewTime(audio.currentTime||0)} / ${reviewTime(duration)}`;
 }
 function refreshMode(){
  windows=samples();
  for(const button of modes){
   button.setAttribute('aria-pressed',String(button.dataset.mode===mode));
   button.classList.toggle('active',button.dataset.mode===mode);
  }
  root.querySelector('#modeDescription').textContent=mode==='full'?'Full take':MODES[mode]+'-second overview';
  paint();
 }
 function position(event){
  const box=canvas.getBoundingClientRect();
  return Math.max(0,Math.min(duration,(event.clientX-box.left)/box.width*duration));
 }
 function seek(seconds){
  playlist=[];playingFull=!audio.paused;mode='full';audio.currentTime=Math.max(0,Math.min(duration,seconds));refreshMode();
 }
 function setSelecting(value){
  selecting=value;setRange.setAttribute('aria-pressed',String(value));canvas.dataset.selecting=String(value);
 }
 async function playAudio(){
  try{await audio.play();}catch(error){if(error.name!=='AbortError')status.textContent=error.message;}
 }
 async function startFull(){
  if(!duration)return;
  playlist=[];playingFull=true;mode='full';refreshMode();
  if(audio.ended)audio.currentTime=0;
  await playAudio();
 }
 async function start(segments,followPosition=true){
  if(!segments&&mode==='full')return startFull();
  segments??=windows;
  if(!duration||!segments.length)return;
  playingFull=false;playlist=segments;
  const index=followPosition?playlist.findIndex(([a,b])=>a<=audio.currentTime&&audio.currentTime<b-.03):-1;
  windowIndex=Math.max(0,index);
  if(index<0)audio.currentTime=playlist[0][0];
  await playAudio();
 }
 function tick(){
  if(!audio.paused&&!audio.seeking&&playlist.length&&audio.currentTime>=playlist[windowIndex][1]-.012){
   if(++windowIndex<playlist.length)audio.currentTime=playlist[windowIndex][0];
   else{playlist=[];audio.pause();}
  }
  paint();
 }
 function animate(){tick();frame=audio.paused?0:requestAnimationFrame(animate);}
 audio.addEventListener('play',()=>{play.textContent='Pause review audio';if(!frame)frame=requestAnimationFrame(animate);});
 for(const event of ['pause','ended'])audio.addEventListener(event,()=>{play.textContent='Play review audio';paint();});
 for(const event of ['timeupdate','seeked','loadedmetadata'])audio.addEventListener(event,tick);
 canvas.onpointerdown=event=>{
  if(!duration||event.button!==0)return;
  if(!selecting&&!event.shiftKey){seek(position(event));return;}
  dragStart=position(event);rangePlay.hidden=true;canvas.setPointerCapture(event.pointerId);
 };
 canvas.onpointermove=event=>{
  if(dragStart===null)return;
  const at=position(event);range=[Math.min(at,dragStart),Math.max(at,dragStart)];paint();
 };
 canvas.onpointerup=()=>{
  if(dragStart===null)return;
  if(!range||range[1]-range[0]<.05){seek(dragStart);range=null;}
  rangePlay.hidden=!range;dragStart=null;setSelecting(false);paint();
 };
 canvas.onpointercancel=()=>{dragStart=null;setSelecting(false);};
 canvas.onkeydown=event=>{
  if(!['ArrowLeft','ArrowRight'].includes(event.key))return;
  event.preventDefault();seek(audio.currentTime+(event.key==='ArrowLeft'?-2:2));
 };
 setRange.onclick=()=>setSelecting(!selecting);
 rangePlay.onclick=()=>start([range],false);
 points.onclick=()=>{
  const next=wave?.snap_points?.map(item=>Number(item.time??item.t??item)).find(time=>time>audio.currentTime+.08);
  if(Number.isFinite(next))seek(next);
 };
 play.onclick=()=>audio.paused?start(playlist.length?playlist:undefined):audio.pause();
 for(const button of modes)button.onclick=()=>{audio.pause();playlist=[];playingFull=false;mode=button.dataset.mode;refreshMode();};
 new ResizeObserver(paint).observe(canvas);
 return {
  seek,start,startFull,
  get playingFull(){return playingFull;},
  select(take){
   duration=take?.duration||0;playlist=[];playingFull=false;wave=range=null;dragStart=null;setSelecting(false);
   points.hidden=rangePlay.hidden=true;
   status.textContent=take?'Loading waveform…':'';
   refreshMode();
  },
  waveform(value){
   wave=value;points.hidden=!value?.snap_points?.length;
   status.textContent=value?'':'Waveform unavailable';paint();
  }
 };
}
