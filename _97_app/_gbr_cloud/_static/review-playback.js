export const reviewTime=seconds=>Math.floor(seconds/60)+':'+String(Math.floor(seconds%60)).padStart(2,'0');

export function initReviewPlayback(root,audio){
 const canvas=root.querySelector('#waveform'),context=canvas.getContext('2d');
 const play=root.querySelector('#reviewPlay'),timing=root.querySelector('#reviewTime');
 const status=root.querySelector('#waveStatus');
 let duration=0,wave=null,frame=0,playingFull=false;
 function paint(){
  if(!canvas.clientWidth||!canvas.clientHeight)return;
  const ratio=Math.min(2,devicePixelRatio||1),width=canvas.clientWidth,height=canvas.clientHeight,mid=height/2;
  const bufferWidth=Math.round(width*ratio),bufferHeight=Math.round(height*ratio);
  if(canvas.width!==bufferWidth||canvas.height!==bufferHeight){canvas.width=bufferWidth;canvas.height=bufferHeight;}
  context.setTransform(ratio,0,0,ratio,0,0);context.clearRect(0,0,width,height);
  if(!duration)return;
  const x=time=>time/duration*width;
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
  playingFull=true;audio.currentTime=Math.max(0,Math.min(duration,seconds));paint();
 }
 async function playAudio(){
  try{await audio.play();}catch(error){if(error.name!=='AbortError')status.textContent=error.message;}
 }
 async function startFull(){
  if(!duration)return;
  playingFull=true;paint();
  if(audio.ended)audio.currentTime=0;
  await playAudio();
 }
 function tick(){paint();}
 function animate(){tick();frame=audio.paused?0:requestAnimationFrame(animate);}
 audio.addEventListener('play',()=>{play.textContent='❚❚ Pause';if(!frame)frame=requestAnimationFrame(animate);});
 for(const event of ['pause','ended'])audio.addEventListener(event,()=>{play.textContent='▶ Play';paint();});
 for(const event of ['timeupdate','seeked','loadedmetadata'])audio.addEventListener(event,tick);
 canvas.onpointerdown=event=>{if(duration&&event.button===0)seek(position(event));};
 canvas.onkeydown=event=>{
  if(!['ArrowLeft','ArrowRight'].includes(event.key))return;
  event.preventDefault();seek(audio.currentTime+(event.key==='ArrowLeft'?-2:2));
 };
 play.onclick=()=>audio.paused?startFull():audio.pause();
 new ResizeObserver(paint).observe(canvas);
 return {
  seek,start:startFull,startFull,
  get playingFull(){return playingFull;},
  select(take){
   duration=take?.duration||0;playingFull=false;wave=null;
   status.textContent=take?'Loading waveform…':'';
   paint();
  },
  waveform(value){
   wave=value;
   status.textContent=value?'':'Waveform unavailable';paint();
  }
 };
}


/** Keep a review screen awake only while listening. Browsers release screen
 * locks when hidden, so retry on return without changing playback state. */
export function initReviewAwake(audio,button,{nav=navigator,doc=document,storage=localStorage}={}){
 let wanted=false,lock=null,pending=false,active=true;
 try{wanted=storage.getItem('gbr:review-awake')==='1';}catch{}
 const supported=typeof nav.wakeLock?.request==='function';
 const shouldHold=()=>supported&&wanted&&active&&!audio.paused&&!audio.ended&&doc.visibilityState==='visible';
 function paint(){
  button.disabled=!supported;
  button.textContent=!supported?'Awake unavailable':!wanted?'Awake off':lock?'Awake on':'Awake on · standby';
  button.setAttribute('aria-pressed',String(wanted&&supported));
  button.title=!supported?'This browser does not support screen wake lock.':wanted?'Keep the screen awake while listening; background playback depends on your browser.':'Keep the screen awake during review playback.';
 }
 async function sync(){
  if(!shouldHold()){
   const previous=lock;lock=null;paint();
   if(previous)try{await previous.release();}catch{}
   return;
  }
  if(lock||pending)return;
  pending=true;
  try{
   const next=await nav.wakeLock.request('screen');
   if(!shouldHold()){await next.release();return;}
   lock=next;
   next.addEventListener('release',()=>{if(lock===next){lock=null;paint();}},{once:true});
  }catch{}finally{pending=false;paint();}
 }
 button.onclick=()=>{
  wanted=!wanted;
  try{storage.setItem('gbr:review-awake',wanted?'1':'0');}catch{}
  paint();void sync();
 };
 for(const event of ['play','pause','ended','emptied'])audio.addEventListener(event,()=>void sync());
 doc.addEventListener('visibilitychange',()=>void sync());
 paint();
 return {open(){active=true;void sync();},close(){active=false;void sync();}};
}
