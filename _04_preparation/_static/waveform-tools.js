// Snap only to measured amplitude transitions, never to an arbitrary time grid.
export function snapWordTiming(wave,word,edge,delta,tolerance){
 const points=wave?.snap_points;
 if(!points?.length||!Number.isFinite(delta)||!(tolerance>0))return null;
 let best=null;
 for(const side of edge==='move'?['start','end']:[edge]){
  const target=word[side]+delta;if(!Number.isFinite(target))continue;
  let low=0,high=points.length;
  while(low<high){const middle=(low+high)>>>1;if(points[middle]<target)low=middle+1;else high=middle;}
  for(const index of [low-1,low]){
   const time=points[index];if(!Number.isFinite(time))continue;
   const distance=Math.abs(time-target);
   if(distance<=tolerance&&(!best||distance<best.distance))best={time,edge:side,delta:time-word[side],distance};
  }
 }
 return best;
}

// Packed stereo extrema at a maximum 160k buckets. Retain attacks/releases
// during zoom-out by aggregating extrema instead of skipping intermediate bins.
const details=new WeakMap();
function decoded(wave){
 const detail=wave?.detail_peaks;
 if(!detail||detail.encoding!=='s16le-minmax'||!detail.count||detail.count>160000||!(detail.step>0))return null;
 if(details.has(detail))return details.get(detail);
 let raw;try{raw=atob(detail.data);}catch{return null;}if(raw.length!==detail.count*4)return null;
 const bytes=new Uint8Array(raw.length);for(let i=0;i<raw.length;i++)bytes[i]=raw.charCodeAt(i);
 const view=new DataView(bytes.buffer),lo=new Float32Array(detail.count),hi=new Float32Array(detail.count);
 for(let i=0;i<detail.count;i++){lo[i]=view.getInt16(i*4,true)/32767;hi[i]=view.getInt16(i*4+2,true)/32767;}
 // Cache power-of-two peak levels for fast rendering at arbitrary zoom.
 const levels=[{lo,hi,step:detail.step}];
 while(levels.at(-1).lo.length>1){
  const old=levels.at(-1),n=Math.ceil(old.lo.length/2),low=new Float32Array(n),high=new Float32Array(n);
  for(let i=0;i<n;i++){const k=i*2,j=Math.min(k+1,old.lo.length-1);low[i]=Math.min(old.lo[k],old.lo[j]);high[i]=Math.max(old.hi[k],old.hi[j]);}
  levels.push({lo:low,hi:high,step:old.step*2});
 }
 details.set(detail,levels);return levels;
}
export function waveformDetailStep(wave,mode,pixelSeconds){
 const levels=decoded(wave);
 if(mode==='overview'||!levels)return wave?.peak_step||0;
 const wanted=mode==='auto'?Math.max(levels[0].step,pixelSeconds):mode==='fine'?levels[0].step:Number(mode)/1000;
 return levels.reduce((best,item)=>item.step<=wanted?item.step:best,levels[0].step);
}
export function waveformPeak(wave,time,mode='auto',pixelSeconds=0){
 const levels=mode==='overview'?null:decoded(wave);
 if(!levels){
  if(!wave?.peaks?.length)return [0,0];
  const step=wave.peak_step||wave.duration/wave.peaks.length;
  const i=Math.max(0,Math.min(wave.peaks.length-1,Math.floor(time/step)));
  return wave.peaks[i]?.[0]||[0,0];
 }
 const wanted=waveformDetailStep(wave,mode,pixelSeconds),width=Math.max(wanted,pixelSeconds,levels[0].step);
 // Use a stable bucket grid when zoomed in and retain min/max over every
 // covered bucket when zoomed out. No interpolation invents detail.
 const level=levels.reduce((best,item)=>item.step<=width?item:best,levels[0]);
 const i=Math.max(0,Math.min(level.lo.length-1,Math.floor(time/level.step)));
 if(pixelSeconds<=level.step)return [level.lo[i],level.hi[i]];
 let lo=level.lo[i],hi=level.hi[i];const last=Math.min(level.lo.length-1,Math.floor((time+pixelSeconds)/level.step));
 for(let j=i+1;j<=last;j++){lo=Math.min(lo,level.lo[j]);hi=Math.max(hi,level.hi[j]);}
 return [lo,hi];
}
export async function detailFromAudio(buffer){
 const hop=Math.max(1,Math.round(buffer.sampleRate*.0025),Math.ceil(buffer.length/160000)),count=Math.ceil(buffer.length/hop);
 const raw=new Uint8Array(count*4),view=new DataView(raw.buffer),channels=Array.from({length:buffer.numberOfChannels},(_,i)=>buffer.getChannelData(i));
 for(let i=0;i<count;i++){
  let lo=Infinity,hi=-Infinity;const end=Math.min(buffer.length,(i+1)*hop);
  for(let n=i*hop;n<end;n++)for(const samples of channels){const v=samples[n];lo=Math.min(lo,v);hi=Math.max(hi,v);}
  view.setInt16(i*4,Math.round(Math.max(-1,Math.min(1,lo))*32767),true);
  view.setInt16(i*4+2,Math.round(Math.max(-1,Math.min(1,hi))*32767),true);
  if(i%8192===8191)await new Promise(resolve=>setTimeout(resolve,0));
 }
 let binary='';for(let i=0;i<raw.length;i+=16384)binary+=String.fromCharCode(...raw.subarray(i,i+16384));
 return {encoding:'s16le-minmax',step:hop/buffer.sampleRate,count,data:btoa(binary)};
}
