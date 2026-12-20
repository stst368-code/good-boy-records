// Copy relative lyric highlights and timeline lighting, never lyric timing.
import {words,spans} from './song-model.js';
const clone=value=>structuredClone(value);
const core=text=>text.normalize('NFC').replace(/^\p{P}+|\p{P}+$/gu,'').toLocaleLowerCase();
const lane=w=>Boolean(w.backing);
const timed=w=>!w.omitted&&Number.isFinite(w.start)&&Number.isFinite(w.end)&&w.end>w.start;
const key=w=>core(w.text);
const eps=.00001;
function transferParts(source,target){
 if(!source.parts?.length){target.parts=null;return;}
 const from=source.text.match(/^\p{P}*/u)[0].length,to=target.text.match(/^\p{P}*/u)[0].length;
 const raw=source.text.replace(/^\p{P}+|\p{P}+$/gu,'');
 const dest=target.text.replace(/^\p{P}+|\p{P}+$/gu,'');
 if(raw.length!==dest.length)throw Error('Matching spelling uses different character lengths; select an exact spelling.');
 let offset=0,last=0;
 target.parts=source.parts.map((part,index)=>{
  offset+=part.text.length;
  const end=index===source.parts.length-1?target.text.length:Math.max(0,Math.min(dest.length,offset-from))+to;
  const text=target.text.slice(last,end);last=end;
  if(!text)throw Error('A split includes punctuation absent in a matching word; adjust that split first.');
  return {...clone(part),text};
 });
}
function projectionGroups(project,ids){
 const projected=words(project).filter(w=>ids.has(w.source_id));
 const grouped=new Map();
 for(const w of projected){const group=w.id.slice(0,w.id.lastIndexOf(':'));if(!grouped.has(group))grouped.set(group,[]);grouped.get(group).push(w);}
 return [...grouped.values()].map(g=>g.sort((a,b)=>a.start-b.start));
}
function mapTime(source,target,t){
 const points=source.flatMap((w,i)=>[[w.start,target[i].start],[w.end,target[i].end]]);
 for(let i=1;i<points.length;i++){
  const [a,x]=points[i-1],[b,y]=points[i];
  if(t<=b+eps)return b>a?x+(y-x)*Math.max(0,Math.min(1,(t-a)/(b-a))):y;
 }
 return points.at(-1)[1];
}
export function planLyricConfiguration(project,ids,occurrenceId){
 const chosen=project.words.filter(w=>ids.has(w.id));
 if(!chosen.length||chosen.some(w=>!timed(w)||lane(w)!==lane(chosen[0])))throw Error('Select timed words in one vocal lane.');
 const sequence=project.words.filter(w=>lane(w)===lane(chosen[0]));
 const first=sequence.indexOf(chosen[0]);
 if(chosen.some((w,i)=>sequence[first+i]!==w))throw Error('Select consecutive words in one vocal lane.');
 const pattern=chosen.map(key);
 if(pattern.some(v=>!v))throw Error('Select words, not punctuation alone.');
 const sourceGroups=projectionGroups(project,new Set(chosen.map(w=>w.id))).filter(g=>g.length===chosen.length&&g.every((w,i)=>w.source_id===chosen[i].id));
 const source=sourceGroups.find(g=>g.some(w=>w.id===occurrenceId))||sourceGroups[0];
 if(!source)throw Error('Select a complete occurrence on the arrangement timeline.');
 const offsets=new Map(spans(project).map(s=>[s.id,s.at]));
 const cues=project.lighting.cues.map(c=>{const start=c.segment_id?(offsets.get(c.segment_id)||0)+c.offset:c.at;return {cue:c,start,end:start+c.duration};});
 const inside=(c,g)=>c.start>=g[0].start-eps&&c.end<=g.at(-1).end+eps;
 const templates=cues.filter(c=>inside(c,source));
 const matches=[],targets=[],used=new Set(chosen.map(w=>w.id));
 for(const matchingLane of [sequence,project.words.filter(w=>lane(w)!==lane(chosen[0]))])for(let i=0;i<=matchingLane.length-pattern.length;i++){
  const group=matchingLane.slice(i,i+pattern.length);
  if(!group.every((w,j)=>timed(w)&&key(w)===pattern[j]))continue;
  if(group.every((w,j)=>w.id===chosen[j].id)){targets.push(...sourceGroups.filter(g=>g!==source));i+=pattern.length-1;continue;}
  if(group.some(w=>used.has(w.id)))continue;
  matches.push(group);group.forEach(w=>used.add(w.id));i+=pattern.length-1;
  targets.push(...projectionGroups(project,new Set(group.map(w=>w.id))).filter(g=>g.length===group.length&&g.every((w,j)=>w.source_id===group[j].id)));
 }
 const edits=matches.flatMap(g=>g.map((w,i)=>{const copy=clone(w);transferParts(chosen[i],copy);return copy;}));
 const removals=new Set(),additions=[];
 for(const group of targets){
  for(const c of cues)if(inside(c,group)&&!templates.includes(c))removals.add(c.cue);
  for(const c of templates){
   const start=mapTime(source,group,c.start),end=mapTime(source,group,c.end);
   if(end-start<.01-eps||end-start>120+eps)throw Error('A copied light cue would be outside the supported duration.');
   const copy={...clone(c.cue),segment_id:null,at:start,offset:0,duration:Math.max(.01,end-start)};
   if(copy.fade)copy.fade.start=Math.max(0,Math.min(copy.duration,mapTime(source,group,c.start+copy.fade.start)-start));
   additions.push(copy);
  }
 }
 if(cues.length-removals.size+additions.length>200)throw Error('This would exceed the 200 light cue limit. Select a smaller configuration.');
 return {count:matches.length,occurrences:targets.length,apply(){
  for(const edit of edits){const word=project.words.find(w=>w.id===edit.id);word.parts=edit.parts??null;}
  project.lighting.cues=project.lighting.cues.filter(c=>!removals.has(c)).concat(additions);
 }};
}
