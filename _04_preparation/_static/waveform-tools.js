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
