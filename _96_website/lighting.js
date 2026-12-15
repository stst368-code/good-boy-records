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
 function manualAt(cues,now){
  let drive=0;
  for(const cue of cues||[]){
   const start=Number(cue.start),end=Number(cue.end),length=end-start;
   if(!Number.isFinite(start)||!Number.isFinite(end)||length<=0||now<start||now>=end)continue;
   // A smooth rise and fall, not a repeated strobe. The cue holds between
   // the ramps, so resizing changes the duration of the whole-sky bloom.
   const rise=Math.min(.12,length*.25),fall=Math.min(.24,length*.25);
   const strength=clamp((Number(cue.boost)||0)/1.5,0,1);
   drive=Math.max(drive,strength*smooth((now-start)/rise)*smooth((end-now)/fall));
  }
  return drive;
 }
 const manualCues=payload=>Array.isArray(payload?.dance?.cues)?payload.dance.cues:Array.isArray(payload?.sections)?payload.sections:[];
 root.GBRLighting=Object.freeze({autoEvents,automaticAt,manualAt,manualCues});
})(globalThis);
