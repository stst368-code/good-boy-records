// Both the player and Studio use the same two independent lighting envelopes.
// Automatic energy rises remain subtle; manually authored cues light the sky.
(function(root){
 const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
 const smooth=v=>{v=clamp(v,0,1);return v*v*(3-2*v);};
 function autoEvents(frames,sensitivity=1){
  const events=[];let previous=0,last=-10;
  for(const {t:time,energy} of frames||[]){
   if(time-last>=.15&&energy*sensitivity>.65&&(energy-previous)*sensitivity>.1){
    events.push({time,strength:Math.min(1,energy*sensitivity),duration:.25});last=time;
   }
   previous=energy;
  }
  return events;
 }
 function automaticAt(events,now){
  let drive=0,progress=0;
  for(const e of events||[]){
   const at=Number(e?.time),strength=clamp(Number(e?.strength)||0,0,1);
   if(!Number.isFinite(at)||strength<=0)continue;
   const length=clamp(Number(e.duration)||(.65+1.1*strength),.55,2.4),start=at-.08;
   if(now<start||now>at+length)continue;
   const p=clamp((now-start)/(length+.08),0,1);
   const value=strength*Math.min(1,p/.10)*Math.pow(Math.max(0,1-Math.max(0,p-.10)/.90),1.35);
   if(value>drive){drive=value;progress=p;}
  }
  return {drive,progress};
 }
 function fadeAt(fade,time,length){
  if(!fade)return smooth((length-time)/Math.min(.24,length*.25));
  const progress=clamp((time-fade.start)/Math.max(.001,length-fade.start),0,1);
  let remaining=1-progress;
  if(fade.curve==='exponential')remaining**=2;
  if(fade.curve==='logarithmic')remaining=Math.sqrt(remaining);
  if(fade.curve==='waveform'&&fade.envelope?.length>=2){
   const point=progress*(fade.envelope.length-1),index=Math.floor(point);
   const from=fade.envelope[index],to=fade.envelope[index+1]??from;
   remaining=from+(to-from)*(point-index);
  }
  const edge=clamp((length-time)/.02,0,1);
  return clamp(1-(1-remaining)*fade.strength,0,1)*edge;
 }
 const wrap=v=>((v%1)+1)%1;
 function activePatterns(cues,now,reduced=false){
  const result=[];
  for(const cue of cues||[]){
   const start=Number(cue.start),end=Number(cue.end),length=end-start;
   if(!Number.isFinite(start)||!Number.isFinite(end)||length<=0||now<start||now>=end)continue;
   const elapsed=now-start,rise=Math.min(.12,length*.25);
   const strength=clamp((Number(cue.boost)||0)/1.5,0,1)*smooth(elapsed/rise)*fadeAt(cue.fade,elapsed,length);
   const pattern=cue.pattern||{},rate=clamp(Number(pattern.rate)||1,.1,2);
   result.push({strength,mode:reduced?'bloom':pattern.mode||'bloom',phase:elapsed*rate,
     direction:pattern.direction==='counterclockwise'?-1:1,width:clamp(Number(pattern.width)||.25,.05,1),
     trail:pattern.trail!==false,fill:pattern.fill===true});
  }
  return result;
 }
 function starAt(patterns,angle=0,seed=0){
  let drive=0;
  for(const p of patterns){
   let weight=1;
   if(p.mode==='strobe')weight=wrap(p.phase)<.5?1:0;
   if(p.mode==='random'){
    const step=Math.floor(p.phase),fraction=wrap(p.phase);
    const hash=wrap(Math.sin(seed*127.1+step*311.7)*43758.5453);
    weight=hash<p.width?(p.trail?Math.min(1,fraction*5)*Math.min(1,(1-fraction)*5):1):0;
   }
   if(p.mode==='loop'){
    const distance=wrap(p.phase-angle*p.direction);
    if(p.fill){weight=p.phase>=1||wrap(angle*p.direction)<=p.phase?1:0;}
    else weight=distance<p.width?(p.trail?1-distance/p.width:1):0;
   }
   drive=Math.max(drive,p.strength*weight);
  }
  return drive;
 }
 function manualAt(cues,now){return activePatterns(cues,now).reduce((maximum,p)=>Math.max(maximum,p.mode==='strobe'&&wrap(p.phase)>=.5?0:p.strength),0);}
 const manualCues=payload=>Array.isArray(payload?.dance?.cues)?payload.dance.cues:Array.isArray(payload?.sections)?payload.sections:[];
 root.GBRLighting=Object.freeze({autoEvents,automaticAt,manualAt,manualCues,fadeAt,activePatterns,starAt});
})(globalThis);
