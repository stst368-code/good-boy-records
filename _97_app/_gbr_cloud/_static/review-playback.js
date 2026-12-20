export const reviewTime=seconds=>Math.floor(seconds/60)+':'+String(Math.floor(seconds%60)).padStart(2,'0');

export function initReviewPlayback(root,audio){
 const canvas=root.querySelector('#waveform'),context=canvas.getContext('2d');
 const play=root.querySelector('#reviewPlay'),timing=root.querySelector('#reviewTime');
 const setRange=root.querySelector('#selectRange'),rangePlay=root.querySelector('#playRange');
 const status=root.querySelector('#waveStatus'),points=root.querySelector('#nextPoint');
 let duration=0,wave=null,range=null,selecting=false,dragStart=null,frame=0;
 let rangeEnd=null,playingFull=false;
 function paint(){
  if(!canvas.clientWidth||!canvas.clientHeight)return;
  const ratio=Math.min(2,devicePixelRatio||1),width=canvas.clientWidth,height=canvas.clientHeight,mid=height/2;
  const bufferWidth=Math.round(width*ratio),bufferHeight=Math.round(height*ratio);
  if(canvas.width!==bufferWidth||canvas.height!==bufferHeight){canvas.width=bufferWidth;canvas.height=bufferHeight;}
  context.setTransform(ratio,0,0,ratio,0,0);context.clearRect(0,0,width,height);
  if(!duration)return;
  const x=time=>time/duration*width;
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
 function position(event){
  const box=canvas.getBoundingClientRect();
  return Math.max(0,Math.min(duration,(event.clientX-box.left)/box.width*duration));
 }
 function seek(seconds){
  rangeEnd=null;playingFull=true;audio.currentTime=Math.max(0,Math.min(duration,seconds));paint();
 }
 function setSelecting(value){
  selecting=value;setRange.setAttribute('aria-pressed',String(value));canvas.dataset.selecting=String(value);
 }
 async function playAudio(){
  try{await audio.play();}catch(error){if(error.name!=='AbortError')status.textContent=error.message;}
 }
 async function startFull(){
  if(!duration)return;
  rangeEnd=null;playingFull=true;paint();
  if(audio.ended)audio.currentTime=0;
  await playAudio();
 }
 async function startRange(){
  if(!duration||!range)return;
  playingFull=false;rangeEnd=range[1];audio.currentTime=range[0];
  await playAudio();
 }
 function tick(){
  if(!audio.paused&&!audio.seeking&&rangeEnd!==null&&audio.currentTime>=rangeEnd-.012){
   rangeEnd=null;audio.pause();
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
 rangePlay.onclick=startRange;
 points.onclick=()=>{
  const next=wave?.snap_points?.map(item=>Number(item.time??item.t??item)).find(time=>time>audio.currentTime+.08);
  if(Number.isFinite(next))seek(next);
 };
 play.onclick=()=>audio.paused?startFull():audio.pause();
 new ResizeObserver(paint).observe(canvas);
 return {
  seek,start:startFull,startFull,
  get playingFull(){return playingFull;},
  select(take){
   duration=take?.duration||0;rangeEnd=null;playingFull=false;wave=range=null;dragStart=null;setSelecting(false);
   points.hidden=rangePlay.hidden=true;
   status.textContent=take?'Loading waveform…':'';
   paint();
  },
  waveform(value){
   wave=value;points.hidden=!value?.snap_points?.length;
   status.textContent=value?'':'Waveform unavailable';paint();
  }
 };
}
