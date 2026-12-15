// Source-word operations are shared by dragging, keyboard nudges and the dock.
const bound=(x,a,b)=>Math.max(a,Math.min(b,x));
export function sourceTime(project,time){
 let at=0,previous=null,found=null;
 for(const section of project.segments){
  const length=section.kind==='gap'?section.duration:section.end-section.start;
  if(previous?.kind==='audio'&&section.kind==='audio')at-=Math.min(.5,(previous.end-previous.start)/2,length/2,Math.max(0,Number(section.crossfade_in)||0));
  if(time>=at&&time<=at+length&&section.kind==='audio'&&section.mode==='normal')found=section.start+time-at;
  at+=length;previous=section;
 }
 return found;
}
export function selectedWords(project,ids){return project.words.filter(w=>ids.has(w.id)&&!w.omitted&&w.start!=null&&w.end!=null);}
export function censorPhrase(project,ids){
 const selected=project.words.filter(w=>ids.has(w.id));
 if(!selected.length||selected.some(w=>w.omitted))throw Error('Select sung lyric words for the censor book.');
 const backing=Boolean(selected[0].backing),lane=project.words.filter(w=>Boolean(w.backing)===backing);
 const first=lane.indexOf(selected[0]),last=lane.indexOf(selected.at(-1));
 if(selected.some(w=>Boolean(w.backing)!==backing)||last-first+1!==selected.length)throw Error('Select consecutive words in one vocal lane for a phrase.');
 if(selected.slice(0,-1).some(w=>/[.!?。！？][)\]"'’”]*$/u.test(w.text)))throw Error('Choose a phrase within one sentence.');
 return selected.map(w=>w.text).join(' ').trim().replace(/\s+/gu,' ').toLowerCase();
}
export function checked(word){word.confirmed=true;word.estimated=false;word.edited=true;}
const timed=word=>!word.omitted&&word.start!=null&&word.end!=null;
function ripple(original,edit){
 const words=structuredClone(original),before=new Map(original.map(w=>[w.id,w]));
 edit(words);const ordered=words.filter(timed),left=new Set(),right=new Set();
 for(const word of ordered){
  const old=before.get(word.id);
  if(word.start<old.start-1e-9)left.add(word.id);
  if(word.end>old.end+1e-9)right.add(word.id);
 }
 // Word-array order is the supplied lyric order. Only collisions propagate:
 // moving a word left never pulls its following neighbour along.
 for(const backing of [false,true]){
 const lane=ordered.filter(w=>Boolean(w.backing)===backing);
 for(let i=lane.length-1;i>0;i--){
  const word=lane[i],previous=lane[i-1],overlap=previous.end-word.start;
  if(left.has(word.id)&&overlap>1e-9){previous.start-=overlap;previous.end-=overlap;left.add(previous.id);}
 }
 for(let i=1;i<lane.length;i++){
  const previous=lane[i-1],word=lane[i],overlap=previous.end-word.start;
  if(right.has(previous.id)&&overlap>1e-9){word.start+=overlap;word.end+=overlap;right.add(word.id);}
 }
 }
 return words;
}
function fits(words,total){return words.filter(timed).every(w=>w.start>=-1e-8&&w.end<=total+1e-8&&w.end>w.start);}
function commitTiming(project,original,result,total){
 const before=new Map(original.map(w=>[w.id,w]));let moved=false;
 for(const word of result){
  const old=before.get(word.id);
  if(word.start!==old.start||word.end!==old.end){word.start=Math.max(0,word.start);word.end=Math.min(total,word.end);checked(word);moved=true;}
 }
 if(!moved)return;
 project.words=result;project.approved=false;
}
export function nudgeWords(project,ids,delta,total,collision='push'){
 const items=selectedWords(project,ids);if(!items.length)return;
 if(!Number.isFinite(delta)||!delta)return;
 const original=project.words,selected=new Set(items.map(w=>w.id)),minimums=new Map(original.filter(timed).map(w=>[w.id,Math.min(.02,w.end-w.start)]));
 const lanes=words=>[false,true].map(backing=>words.filter(w=>timed(w)&&Boolean(w.backing)===backing));
 const existingOverlaps=new Map(lanes(original).flatMap(a=>a.map((w,i)=>[w.id,i?Math.max(0,a[i-1].end-w.start):0])));
 const trial=fraction=>{
  const edit=words=>{for(const word of words)if(selected.has(word.id)){word.start+=delta*fraction;word.end+=delta*fraction;}};
  if(collision!=='trim')return ripple(original,edit);
  const result=structuredClone(original);edit(result);
  for(const ordered of lanes(result)){
  for(let i=1;i<ordered.length;i++){
   const previous=ordered[i-1],word=ordered[i];
   if(previous.end<=word.start+1e-9)continue;
   if(delta>0&&selected.has(previous.id)&&!selected.has(word.id))word.start=previous.end;
   else if(delta<0&&selected.has(word.id)&&!selected.has(previous.id))previous.end=word.start;
  }
  }
  return result;
 };
 const valid=result=>fits(result,total)&&(collision!=='trim'||lanes(result).every(a=>a.every((w,i)=>w.end-w.start>=minimums.get(w.id)-1e-8&&(!i||a[i-1].end-w.start<=existingOverlaps.get(w.id)+1e-8))));
 let result=trial(1);
 if(collision!=='trim'&&!fits(result,total)){
  const active=result.filter(timed),overflow=delta>0?Math.max(...active.map(w=>w.end))-total:-Math.min(...active.map(w=>w.start));
  const permitted=delta>0?Math.max(0,delta-overflow):Math.min(0,delta+overflow);
  result=trial(permitted/delta);
 }
 if(!valid(result)){
  let low=0,high=1;result=structuredClone(original);
  for(let i=0;i<28;i++){const middle=(low+high)/2,candidate=trial(middle);if(valid(candidate)){low=middle;result=candidate;}else high=middle;}
  if(low<1e-8)return;
 }
 commitTiming(project,original,result,total);
}
export function resizeWords(project,ids,length,total,activeId=null,newStart=null){
 const items=selectedWords(project,ids);if(!items.length)return;
 if(!Number.isFinite(length)||length<=0)throw Error('Enter a positive word length.');
 const original=project.words,selected=new Set(items.map(w=>w.id)),minimum=Math.min(.02,...items.map(w=>w.end-w.start));
 length=Math.max(minimum,length);
 const trial=size=>ripple(original,words=>{for(const word of words)if(selected.has(word.id)){if(word.id===activeId&&newStart!=null)word.start=word.end-size;word.end=word.start+size;}});
 let result=trial(length);
 if(!fits(result,total)){
  let low=minimum,high=length;result=trial(low);
  if(!fits(result,total))throw Error('There is no room for this word length before the audio boundary.');
  for(let i=0;i<28;i++){const middle=(low+high)/2,candidate=trial(middle);if(fits(candidate,total)){low=middle;result=candidate;}else high=middle;}
 }
 commitTiming(project,original,result,total);
}
export function packWords(project,ids,total){
 const items=selectedWords(project,ids),lengths=items.map(w=>w.end-w.start),ordered=project.words.filter(w=>timed(w)&&Boolean(w.backing)===Boolean(items[0]?.backing));
 if(!items.length)return;
 if(items.some(w=>Boolean(w.backing)!==Boolean(items[0].backing)))throw Error('Lay out one vocal lane at a time.');
 const first=ordered.findIndex(w=>w.id===items[0].id),last=ordered.findIndex(w=>w.id===items.at(-1).id);
 if(last-first+1!==items.length)throw Error('Select consecutive words to lay them end to end. Shift-click the first and last word.');
 let at=items[0].start;
 if(at+lengths.reduce((a,b)=>a+b,0)>total+.00001)throw Error('These words will not fit before the end of the audio. Shorten them first.');
 const original=project.words,targets=new Map(items.map((w,i)=>{const start=at;at+=lengths[i];return [w.id,{start,end:at}];}));
 const result=ripple(original,words=>{for(const word of words)if(targets.has(word.id))Object.assign(word,targets.get(word.id));});
 if(!fits(result,total))throw Error('There is no room to lay out these words without passing the audio boundary.');
 commitTiming(project,original,result,total);
}
export function pauseWord(items,time){
 const current=items.findIndex(w=>time>=w.start&&time<w.end);
 if(current>=0)return items[current>0&&time-items[current].start<.2*(items[current].end-items[current].start)?current-1:current];
 return items.filter(w=>w.start<=time).at(-1)||items[0]||null;
}
export function wordParts(text,split,weights=null,previousParts=null){
 const labels=split.split('|').map(s=>s.trim());
 if(labels.some(s=>!s)||labels.join('')!==text)throw Error('Separate parts with |, keeping the exact spelling of the word.');
 if(labels.length>100)throw Error('Use up to 100 highlight parts.');
 const values=weights||labels.map(s=>Array.from(s).length);
 if(values.length!==labels.length||values.some(v=>!Number.isFinite(v)||v<=0))throw Error('Each highlight part needs a positive length.');
 const total=values.reduce((a,b)=>a+b,0);let at=0;
 return labels.map((label,i)=>{
  const start=at;at+=values[i]/total;
  const same=previousParts?.[i]?.text===label?previousParts[i]:previousParts?.filter(p=>p.text===label).length===1?previousParts.find(p=>p.text===label):null;
  return {text:label,start,end:i===labels.length-1?1:at,...(same?.emphasis!=null?{emphasis:same.emphasis}:{})};
 });
}
// Whole-percent shares with a guaranteed positive share for every part.
// Reallocate the remainder proportionally, using the largest remainders.
export function percentageShares(weights,total=100){
 if(!weights.length||weights.length>total)throw Error('Use fewer emphasis parts.');
 const positive=weights.map(w=>Math.max(0,w)),sum=positive.reduce((a,b)=>a+b,0);
 const raw=positive.map(w=>sum?w/sum*total:total/weights.length);
 const result=raw.map(v=>Math.max(1,Math.floor(v))),order=raw.map((v,i)=>({i,r:v-Math.floor(v)})).sort((a,b)=>b.r-a.r||a.i-b.i);
 // Very small parts still get 1%; take those points from the largest surplus.
 while(result.reduce((a,b)=>a+b,0)>total){
  const i=result.map((v,i)=>({i,s:v-raw[i]})).filter(x=>result[x.i]>1).sort((a,b)=>b.s-a.s||a.i-b.i)[0].i;
  result[i]--;
 }
 let remaining=total-result.reduce((a,b)=>a+b,0);
 for(let i=0;i<remaining;i++)result[order[i%order.length].i]++;
 return result;
}
export function partShares(parts){return percentageShares(parts.map(p=>(p.end-p.start)*100));}
export function setPartShare(word,index,share){
 const old=word.parts;
 if(!old?.length||old.length<2||!Number.isInteger(index)||index<0||index>=old.length||!Number.isFinite(share))throw Error('Select a highlight part.');
 const chosen=bound(Math.round(share),1,101-old.length);
 const others=percentageShares(old.filter((_,i)=>i!==index).map(p=>p.end-p.start),100-chosen);
 const shares=old.map((_,i)=>i===index?chosen:others.shift());
 word.parts=wordParts(word.text,old.map(p=>p.text).join('|'),shares,old);word.edited=true;
 return shares;
}
export function movePartBoundary(word,index,fraction){
 if(!Array.isArray(word.parts)||!Number.isInteger(index)||index<0||index>=word.parts.length-1||!Number.isFinite(fraction))throw Error('Choose an existing highlight divider.');
 const left=word.parts[index],right=word.parts[index+1],epsilon=Math.min(.001,(right.end-left.start)/3);
 const rounded=Math.round(fraction*100)/100;
 const low=Math.max(left.start+epsilon,Math.floor(left.start*100+1+1e-7)/100),high=Math.min(right.end-epsilon,Math.ceil(right.end*100-1-1e-7)/100);
 const value=low<=high?bound(rounded,low,high):bound(fraction,left.start+epsilon,right.end-epsilon);
 left.end=right.start=value;word.edited=true;
 return value;
}
export function insertWords(project,text,start,end,reference=null,language='en',replaceId=null){
 let current=reference?.language||language.split(/[,\s]+/)[0]||'en';const tokens=[];
 for(const piece of text.split(/(\{[a-zA-Z]{2,3}(?:-[a-zA-Z]{2,8})?\})/g)){
  if(/^\{[a-zA-Z]{2,3}(?:-[a-zA-Z]{2,8})?\}$/.test(piece)){current=piece.slice(1,-1).toLowerCase();continue;}
  for(const value of piece.trim().split(/\s+/).filter(Boolean))tokens.push({text:value,language:current});
 }
 if(!tokens.length||tokens.some(w=>w.text.length>200))throw Error('Enter short lyric words.');
 if(tokens.length>200||end-start<.02)throw Error('Choose a longer range for these lyrics.');
 const slot=(end-start)/tokens.length,line=reference?.line??('manual_'+crypto.randomUUID().slice(0,8));
 const made=tokens.map(({text,language},i)=>({id:'manual_'+crypto.randomUUID().replaceAll('-',''),text,source_text:text,
  manual:true,line,section:reference?.section||'',
  language,start:start+i*slot,end:start+(i+1)*slot,
  confirmed:true,estimated:false,edited:true,omitted:false,confidence:null}));
 if(replaceId){
  const index=project.words.findIndex(w=>w.id===replaceId),original=project.words[index];
  if(index<0)throw Error('This lyric word is no longer present.');
  made[0]={...original,...made[0],id:original.id,source_text:original.source_text,manual:original.manual||false,
   parts:tokens.length===1&&tokens[0].text===original.text?original.parts:null};
  project.words.splice(index,1,...made);
 }else{
  let index=project.words.findIndex(w=>w.start!=null&&w.start>=start);
  if(index<0)index=project.words.length;project.words.splice(index,0,...made);
 }
 project.language=[...new Set([...(project.language||'en').split(',').map(s=>s.trim()),...made.map(w=>w.language)])].join(', ');
 project.approved=false;return made;
}
export function followStart(time,start,span,total){
 if(span>=total-.01)return 0;
 if(time<start+span*.08||time>start+span*.88)return bound(time-span*.18,0,Math.max(0,total-span));
 return start;
}

export const endsLyricLine=text=>/[,.!?，。！？][)\]"'’”]*$/.test(String(text||''));
export function copyWords(project,ids){
 const words=selectedWords(project,ids);if(!words.length)throw Error('Select timed lyric words to copy.');
 const start=Math.min(...words.map(w=>w.start));
 return {format:'gbr-lyric-clipboard-v1',words:words.map(w=>({...structuredClone(w),start:w.start-start,end:w.end-start}))};
}
export function pasteWords(project,clipboard,start,total){
 if(clipboard?.format!=='gbr-lyric-clipboard-v1'||!Array.isArray(clipboard.words)||!clipboard.words.length||clipboard.words.length>2000)throw Error('Copy a selection of lyric words first.');
 const copied=structuredClone(clipboard.words);
 if(!Number.isFinite(start)||start<0||copied.some(w=>typeof w.text!=='string'||!w.text.trim()||w.text.length>200||!Number.isFinite(w.start)||!Number.isFinite(w.end)||w.start<0||w.end<=w.start))throw Error('Invalid copied lyrics.');
 const trial=structuredClone(project.words),prefix='paste_'+crypto.randomUUID().replaceAll('-',''),lines=new Map();
 const made=copied.map(word=>{
  const key=String(word.section)+'|'+String(word.line);if(!lines.has(key))lines.set(key,prefix+'_'+lines.size);
  return {...word,id:'manual_'+crypto.randomUUID().replaceAll('-',''),manual:true,edited:true,line:lines.get(key),start:start+word.start,end:start+word.end};
 });
 for(const backing of [false,true]){
  const group=made.filter(w=>Boolean(w.backing)===backing);if(!group.length)continue;
  const at=Math.min(...group.map(w=>w.start));
  let index=trial.findIndex(w=>timed(w)&&Boolean(w.backing)===backing&&w.end>at+1e-8);
  if(index<0)index=trial.length;
  group[0].break_before=true;trial.splice(index,0,...group);
  let tail=Math.max(...group.map(w=>w.end)),first=true;
  for(const word of trial.slice(index+group.length)){
   if(!timed(word)||Boolean(word.backing)!==backing)continue;
   if(first){word.break_before=true;first=false;}
   if(word.start>=tail-1e-8)break;
   const shift=tail-word.start;word.start+=shift;word.end+=shift;checked(word);tail=word.end;
  }
 }
 if(!fits(trial,total))throw Error('The copied lyrics and pushed words will not fit before the audio ends. Choose an earlier point.');
 if(trial.length>20000)throw Error('Use up to 20,000 lyric words.');
 project.words=trial;project.approved=false;return made;
}
export function lyricBlocks(items,{includeOmitted=false}={}){
 const blocks=[];let previous=null,last=null;
 for(const word of items){
  const key=String(word.section)+'|'+String(word.line);
  if(!blocks.length||(!word.join_before&&(endsLyricLine(last?.text)||(word.break_before??(previous!==null&&key!==previous)))))blocks.push([]);
  if(includeOmitted||!word.omitted)blocks.at(-1).push(word);
  previous=key;last=word;
 }
 return blocks.filter(block=>block.length);
}

export function fitWordEnd({start,at,sectionEnd,next,cursor}){
 if(!Number.isFinite(next)&&!(Number.isFinite(cursor)&&cursor>at+.02))return null;
 const limit=Math.min(sectionEnd,Number.isFinite(next)?start+next-at:Infinity);
 const end=Number.isFinite(cursor)&&cursor>at+.02?Math.min(limit,start+cursor-at):limit;
 return end>start+.01?end:null;
}

export function editLyricBlocks(project,ids,action){
 const items=project.words.filter(w=>ids.has(w.id)&&!w.omitted);if(!items.length)throw Error('Select lyric words first.');
 // Materialise inferred boundaries before changing any, so joining a source
 // line does not change unrelated boundaries in older projects.
 let previous=null;
 for(const word of project.words){const key=String(word.section)+'|'+String(word.line);word.break_before??=previous!==null&&key!==previous;previous=key;}
 if(action==='split'){items[0].break_before=true;items[0].join_before=false;}
 if(action==='join'){
  const block=lyricBlocks(project.words).find(b=>b.includes(items[0]));
  if(block?.[0]){block[0].break_before=false;block[0].join_before=true;}
 }
 if(action==='splitAfter'||action==='joinNext'){
  const last=items.at(-1),lane=project.words.filter(w=>!w.omitted&&Boolean(w.backing)===Boolean(last.backing));
  const block=lyricBlocks(lane).find(b=>b.includes(last)),end=action==='joinNext'?block?.at(-1)||last:last;
  const next=lane[lane.indexOf(end)+1];if(next){next.break_before=action==='splitAfter';next.join_before=action==='joinNext';}
 }
 if(action==='isolate'){
  const first=project.words.indexOf(items[0]),last=project.words.indexOf(items.at(-1));
  if(project.words.slice(first,last+1).some(w=>!w.omitted&&!ids.has(w.id)))throw Error('Select consecutive words to make one display line.');
  items.forEach((w,i)=>w.break_before=i===0);if(project.words[last+1])project.words[last+1].break_before=true;
 }
 project.approved=false;
}
