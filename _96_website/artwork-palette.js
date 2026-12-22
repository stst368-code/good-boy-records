/* Extract a display palette from artwork; genre colours still classify the map. */
(function(root){
 const clamp=(n,lo,hi)=>Math.max(lo,Math.min(hi,n));
 const hex=rgb=>'#'+rgb.map(v=>Math.round(clamp(v,0,255)).toString(16).padStart(2,'0')).join('');
 const lightness=rgb=>.2126*rgb[0]+.7152*rgb[1]+.0722*rgb[2];
 function visible(rgb){
  // Preserve hue, but lift near-black colours so controls remain legible.
  const l=lightness(rgb),mix=l<100?(100-l)/(255-l):0;
  return rgb.map(v=>Math.round(v+(255-v)*mix));
 }
 function extract(data){
  const bins=new Map(), neutral=[0,0,0];let pixels=0;
  for(let i=0;i+3<data.length;i+=4){
   if(data[i+3]<180)continue;
   const rgb=[data[i],data[i+1],data[i+2]],max=Math.max(...rgb),min=Math.min(...rgb);
   rgb.forEach((v,j)=>neutral[j]+=v);pixels++;
   const sat=max?(max-min)/max:0, l=lightness(rgb);
   // Ignore pure borders and white text where a useful coloured area exists.
   if(max<20||min>245)continue;
   const weight=(.6+sat*1.4)*(.55+.45*Math.min(1,l/65));
   const key=rgb.map(v=>Math.floor(v/32)).join(',');
   const item=bins.get(key)||{weight:0,total:[0,0,0]};
   item.weight+=weight;rgb.forEach((v,j)=>item.total[j]+=v*weight);bins.set(key,item);
  }
  const colours=[...bins.values()].sort((a,b)=>b.weight-a.weight).map(item=>({rgb:item.total.map(v=>v/item.weight),weight:item.weight}));
  if(!colours.length){if(!pixels)return null;const colour=hex(visible(neutral.map(v=>v/pixels)));return {accent:colour,gas:colour};}
  const primary=colours[0].rgb;
  const secondary=colours.find(item=>item.weight>=colours[0].weight*.18&&Math.hypot(...item.rgb.map((v,i)=>v-primary[i]))>85)?.rgb||primary;
  return {accent:hex(visible(primary)),gas:hex(visible(secondary))};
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
