/* Extract a display palette from artwork; genre colours still classify the map. */
(function(root){
 const clamp=(n,lo,hi)=>Math.max(lo,Math.min(hi,n));
 const hex=rgb=>'#'+rgb.map(v=>Math.round(clamp(v,0,255)).toString(16).padStart(2,'0')).join('');
 function visible(rgb){
  const max=Math.max(...rgb),min=Math.min(...rgb),span=max-min;
  if(!span)return rgb;
  const value=Math.max(185,max),sat=Math.max(.58,span/max);
  return rgb.map(v=>value*(1-sat+sat*(v-min)/span));
 }
 function extract(data){
  const bins=new Map();
  for(let i=0;i+3<data.length;i+=4){
   if(data[i+3]<180)continue;
   const rgb=[data[i],data[i+1],data[i+2]],max=Math.max(...rgb),min=Math.min(...rgb),chroma=max-min,sat=max?chroma/max:0;
   if(max<45||chroma<40||sat<.40)continue;
   const weight=sat*sat*sat*(chroma/255)*(.6+.4*max/255);
   const key=rgb.map(v=>Math.floor(v/32)).join(',');
   const item=bins.get(key)||{weight:0,total:[0,0,0]};
   item.weight+=weight;rgb.forEach((v,j)=>item.total[j]+=v*weight);bins.set(key,item);
  }
  const colours=[...bins.values()].sort((a,b)=>b.weight-a.weight).map(item=>({rgb:item.total.map(v=>v/item.weight),weight:item.weight}));
  if(!colours.length)return null;
  const primary=colours[0].rgb, vivid=visible(primary);
  const secondary=colours.find(item=>item.weight>=colours[0].weight*.18&&Math.hypot(...visible(item.rgb).map((v,i)=>v-vivid[i]))>85)?.rgb||primary;
  return {accent:hex(vivid),gas:hex(visible(secondary))};
 }
 const cache=new Map();
 function load(url){
  if(!url)return Promise.resolve(null);
  if(cache.has(url))return cache.get(url);
  const result=new Promise(resolve=>{
   const image=new Image();image.crossOrigin='anonymous';image.decoding='async';
   image.onerror=()=>resolve(null);
   image.onload=()=>{
    try{const canvas=document.createElement('canvas');canvas.width=48;canvas.height=48;
     const ctx=canvas.getContext('2d',{willReadFrequently:true});ctx.drawImage(image,0,0,48,48);
     resolve(extract(ctx.getImageData(0,0,48,48).data));
    }catch{resolve(null);}
   };
   image.src=url;
  });
  cache.set(url,result);if(cache.size>128)cache.delete(cache.keys().next().value);
  return result;
 }
 root.GBRArtworkPalette=Object.freeze({extract,load});
})(globalThis);
