import '/api/preparation/lyric-assets/lighting.js';
import {spans,warp,duration} from './song-model.js';

export function timelineCues(project){
 const offsets=new Map(spans(project).map(s=>[s.id,s.at])),total=duration(project);
 return project.lighting.cues.map((cue,index)=>{
  const start=cue.segment_id?(offsets.get(cue.segment_id)||0)+cue.offset:cue.at;
  return {...cue,index,start,end:Math.min(total,start+cue.duration)};
 }).filter(cue=>cue.end>cue.start);
}

function sourceFrames(project,wave){
 const source=wave?.light_energy?.length?wave.light_energy:wave?.peaks?.map(channels=>Math.sqrt(channels.reduce((sum,p)=>sum+Math.max(Math.abs(p[0]),Math.abs(p[1]))**2,0)/Math.max(1,channels.length)));
 if(!source?.length)return [];
 const sourceStep=wave.light_energy?.length?wave.light_step:wave.peak_step||wave.duration/source.length;
 if(!Number.isFinite(sourceStep)||sourceStep<=0)return [];
 const total=duration(project),step=Math.max(.1,total/18000),sections=spans(project).map(s=>({...s,pieces:s.kind==='audio'?warp(s):[]}));
 const frames=[];let i=0,maximum=0;
 for(let n=0;n*step<total;n++){
  const t=n*step;
  while(i<sections.length-1&&t>=sections[i].until)i++;
  const section=sections[i],local=t-section.at,piece=section.mode!=='mute'&&section.pieces.find(p=>local>=p[0]&&local<p[1]);
  let energy=0;
  if(piece){const at=piece[2]+(local-piece[0])/(piece[1]-piece[0])*(piece[3]-piece[2]);energy=(source[Math.min(source.length-1,Math.max(0,Math.floor((at+1e-7)/sourceStep)))]||0)*10**((section.gain_db||0)/20);}
  maximum=Math.max(maximum,energy);frames.push({t:Math.round(t*10000)/10000,energy});
 }
 if(maximum)for(const frame of frames)frame.energy/=maximum;
 return frames;
}

export function createLightPreview(host){
 const panel=host.ownerDocument.createElement('section');panel.className='song-light-preview';panel.setAttribute('aria-label','Visual effects preview');
 panel.innerHTML='<header><strong>Visual effects</strong><button id="songAddLight" class="secondary" type="button">＋ Cue</button></header><div class="song-light-display"><canvas id="songLightPreview" aria-label="Star lighting preview"></canvas><div class="song-light-meters"><label>Auto <meter id="songAutoLightMeter" min="0" max="1" value="0"></meter><output id="songAutoLightValue">0%</output></label><label>Cue <meter id="songManualLightMeter" min="0" max="1" value="0"></meter><output id="songManualLightValue">0%</output></label></div></div><div class="song-light-settings"><label>Auto sensitivity<input id="songSensitivity" type="range" min=".25" max="3" step=".05" value="1" aria-label="Automatic light sensitivity"></label><output id="songSensitivityValue">1.00×</output><small id="songLightSource">Loading analysis…</small></div>';
 const q=id=>panel.querySelector('#'+id),canvas=q('songLightPreview'),ctx=canvas.getContext('2d');
 let key='',previousWave=null,events=[],cues=[],latestProject=null,latestWave=null,latestTime=0;
 const stars=Array.from({length:48},(_,i)=>({x:((i*127+29)%997)/997,y:((i*347+93)%991)/991,r:1+(i%5)*.15,offset:i%7,period:2+i%4}));
 function update(project,wave,time){
  if(!project)return [];
  latestProject=project;latestWave=wave;latestTime=time;
  const signature=JSON.stringify([project.segments,project.lighting.sensitivity]);
  if(signature!==key||wave!==previousWave){
   key=signature;previousWave=wave;events=GBRLighting.autoEvents(sourceFrames(project,wave),project.lighting.sensitivity);
   q('songLightSource').textContent=!wave?'Analysis loading':wave.light_energy?.length?'Source energy · final mix may differ':'Cached waveform estimate · final mix may differ';
  }
  cues=timelineCues(project);
  const reduced=matchMedia('(prefers-reduced-motion: reduce)').matches,patterns=GBRLighting.activePatterns(cues,time,reduced);
  const auto=GBRLighting.automaticAt(events,time).drive,manual=GBRLighting.manualAt(cues,time);
  for(const [id,value] of [['Auto',auto],['Manual',manual]]){
   q('song'+id+'LightMeter').value=value;q('song'+id+'LightValue').value=Math.round(value*100)+'%';
  }
  q('songSensitivityValue').value=Number(project.lighting.sensitivity).toFixed(2)+'×';
  canvas.dataset.autoDrive=String(auto);canvas.dataset.manualDrive=String(manual);
  const w=canvas.clientWidth,h=canvas.clientHeight;if(!w||!h)return events;
  const dpr=Math.min(2,devicePixelRatio||1);if(canvas.width!==Math.round(w*dpr)||canvas.height!==Math.round(h*dpr)){canvas.width=Math.round(w*dpr);canvas.height=Math.round(h*dpr);}
  ctx.setTransform(dpr,0,0,dpr,0,0);ctx.fillStyle='#0a141f';ctx.fillRect(0,0,w,h);
  const wash=ctx.createRadialGradient(w/2,h/2,0,w/2,h/2,Math.max(w/2,h));
  wash.addColorStop(0,patterns.some(p=>p.mode==='bloom')&&manual>.04?`rgba(241,176,87,${manual*.31})`:`rgba(96,196,213,${.07+auto*.22})`);
  wash.addColorStop(1,'transparent');ctx.fillStyle=wash;ctx.fillRect(0,0,w,h);
  for(const [i,star] of stars.entries()){
   const beat=1-Math.min(1,((time*2-star.offset)%star.period+star.period)%star.period/.75);
   const manual=GBRLighting.starAt(patterns,Math.atan2(star.y-.5,star.x-.5)/(2*Math.PI),i+1);
   const brightness=Math.min(1,Math.max(.4+(i%4)*.08+auto*beat*.47,manual));
   const radius=star.r*(1+auto*beat*.9+manual*1.45),x=6+star.x*(w-12),y=6+star.y*(h-12);
   ctx.globalAlpha=brightness;ctx.fillStyle=manual>.1?'#fff3d8':'#c5f2ff';ctx.beginPath();ctx.arc(x,y,radius,0,Math.PI*2);ctx.fill();
   if(manual>.15&&i%3===0){ctx.strokeStyle='#ffe0a1';ctx.lineWidth=.85;ctx.beginPath();ctx.moveTo(x-radius*2.1,y);ctx.lineTo(x+radius*2.1,y);ctx.moveTo(x,y-radius*2.1);ctx.lineTo(x,y+radius*2.1);ctx.stroke();}
  }
  ctx.globalAlpha=1;
  return events;
 }
 const resize=new ResizeObserver(()=>update(latestProject,latestWave,latestTime));resize.observe(canvas);
 return {panel,update};
}

export function waveformFade(project,cue,audio){
 const fade=cue.fade,count=64;
 const sections=spans(project).filter(segment=>segment.kind==='audio'&&segment.mode!=='mute')
  .map(segment=>({...segment,pieces:warp(segment)}));
 const channels=Array.from({length:audio.numberOfChannels},(_,i)=>audio.getChannelData(i));
 const rate=audio.sampleRate,begin=cue.start+fade.start;
 const amplitude=time=>{
  const section=sections.find(segment=>time>=segment.at&&time<segment.until);
  if(!section)return 0;
  const local=time-section.at,piece=section.pieces.find(([start,end])=>local>=start&&local<end);
  if(!piece)return 0;
  const [start,end,from,to]=piece;
  const center=Math.floor((from+(local-start)/(end-start)*(to-from))*rate);
  const half=Math.max(1,Math.floor(rate*fade.smoothing*.5));
  const step=Math.max(1,Math.floor(half/150));
  let energy=0,samples=0;
  for(const channel of channels){
   for(let n=Math.max(0,center-half);n<Math.min(channel.length,center+half);n+=step){energy+=channel[n]**2;samples++;}
  }
  return Math.sqrt(energy/Math.max(1,samples))*10**((section.gain_db||0)/20);
 };
 const values=Array.from({length:count},(_,i)=>amplitude(begin+Math.max(0,cue.end-begin)*i/(count-1)));
 const ceiling=Math.max(.0001,...values);
 let previous=1;
 return values.map((value,index)=>{
  const t=index/(count-1),level=index===0?1:Math.min(1,value/ceiling*fade.sensitivity)*(1-t);
  previous=fade.fade_only?Math.min(previous,level):level;
  return Math.round(previous*1000)/1000;
 });
}
