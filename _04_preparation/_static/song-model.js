export const uid=()=>crypto.randomUUID().replaceAll('-','');
export const clone=value=>structuredClone(value);
export const size=segment=>segment.kind==='gap'?segment.duration:segment.end-segment.start;
export function joinOverlap(previous,segment){
 return previous?.kind==='audio'&&segment?.kind==='audio'?Math.min(.5,size(previous)/2,size(segment)/2,Math.max(0,Number(segment.crossfade_in)||0)):0;
}
export function spans(project){
 let at=0,previous=null;
 return (project?.segments||[]).map(segment=>{
  const overlap=joinOverlap(previous,segment),start=at-overlap,row={...segment,at:start,until:start+size(segment),overlap};at=row.until;previous=row;return row;
 });
}
export const duration=project=>spans(project).at(-1)?.until||0;
export function normalizeJoins(project){
 for(const [i,segment] of project.segments.entries()){
  const overlap=joinOverlap(project.segments[i-1],segment);
  if(overlap>0)segment.crossfade_in=overlap;else delete segment.crossfade_in;
 }
}
export function warp(segment){
 const length=size(segment),source=segment.start||0,mode=segment.mode||'normal';
 if(['normal','mute'].includes(mode))return [[0,length,source,source+length]];
 if(mode==='reverse')return [[0,length,source+length,source]];
 if(mode==='stutter'){const step=Math.min(.25,length);return Array.from({length:Math.ceil(length/step)},(_,i)=>[i*step,Math.min(length,(i+1)*step),source,source+Math.min(step,length-i*step)]);}
 const knots=mode==='scratch'?[[0,0],[.18,.65],[.38,.12],[.57,.78],[.76,.28],[1,1]]:Array.from({length:33},(_,i)=>[i/32,mode==='start'?(i/32)**2/2:i/32-(i/32)**2/2]);
 return knots.slice(1).map(([b,d],i)=>{const [a,c]=knots[i];return [a*length,b*length,source+c*length,source+d*length];});
}
export function sounds(project){const offsets=new Map(spans(project).map(s=>[s.id,s.at]));return project.sounds.map(s=>({...s,position:s.segment_id?(offsets.get(s.segment_id)||0)+s.offset:s.at}));}
export function words(project){
 const result=[],groups=new Map(),displayLines=new Map();let group=0,previousEnd=null,line=0,previous=null,lastText='';
 for(const word of project.words){const key=String(word.section)+'|'+String(word.line);if(!word.join_before&&(/[,.!?，。！？][)\]"'’”]*$/u.test(lastText)||(word.break_before??(previous!==null&&key!==previous))))line++;displayLines.set(word.id,line);previous=key;lastText=word.text;}
 for(const segment of spans(project)){
  if(segment.kind==='gap')continue;
  const normal=segment.mode==='normal';
  if(!normal||previousEnd==null||Math.abs(segment.start-previousEnd)>.00001)group++;
  previousEnd=normal?segment.end:null;if(segment.mode==='mute')continue;
  let occurrence=0,lastRight=null,lastDirection=null;
  for(const [at,end,left,right] of warp(segment)){
   const direction=right>left;
   if(lastRight==null||Math.abs(left-lastRight)>.00001||direction!==lastDirection)occurrence++;
   lastRight=right;lastDirection=direction;
   for(const word of project.words){
    if(word.omitted||word.start==null)continue;
    const low=Math.max(Math.min(left,right),word.start),high=Math.min(Math.max(left,right),word.end);
    if(high<=low)continue;
    const a=at+(low-left)/(right-left)*(end-at),b=at+(high-left)/(right-left)*(end-at);
    const key=normal?`${group}:${word.id}`:`${segment.id}:${occurrence}:${word.id}`;
    if(groups.has(key)){const current=groups.get(key);current.start=Math.min(current.start,segment.at+Math.min(a,b));current.end=Math.max(current.end,segment.at+Math.max(a,b));}
    else {const current={...word,line:(normal?group:segment.id+':'+occurrence)+':'+displayLines.get(word.id),source_line:word.line,id:key,source_id:word.id,segment_id:segment.id,start:segment.at+Math.min(a,b),end:segment.at+Math.max(a,b)};groups.set(key,current);result.push(current);}
   }
  }
 }
 result.sort((a,b)=>a.start-b.start||a.end-b.end);
 result.forEach((word,index)=>word.break_before=!!index&&result[index-1].line!==word.line);
 return result;
}
export function split(project,time){
 const index=spans(project).findIndex(s=>time>s.at+.009&&time<s.until-.009);
 if(index<0)return null;
 const timeline=spans(project),from=timeline[index],next=timeline[index+1];
 if(from.overlap&&time<from.at+2*from.overlap||next?.overlap&&time>from.until-2*next.overlap)throw Error('Split outside the existing crossfade, or shorten that join first.');
 const segment=project.segments[index],offset=time-spans(project)[index].at,right=clone(segment);right.id=uid();delete right.crossfade_in;
 if(segment.kind==='gap'){right.duration-=offset;segment.duration=offset;}
 else {
  if(!['normal','mute'].includes(segment.mode))throw Error('Split a normal music section before adding a record gesture');
  right.start=segment.start+offset;right.effect_offset=(segment.effect_offset||0)+offset;segment.end=right.start;
 }
 for(const event of [...project.sounds,...project.lighting.cues])if(event.segment_id===segment.id&&event.offset>=offset){event.segment_id=right.id;event.offset-=offset;}
 project.segments.splice(index+1,0,right);normalizeJoins(project);return right.id;
}
export function insertGap(project,time,seconds,label='Break'){
 split(project,time);
 const index=spans(project).findIndex(s=>s.at>=time-.009),gap={id:uid(),kind:'gap',duration:seconds,label};
 project.segments.splice(index<0?project.segments.length:index,0,gap);normalizeJoins(project);return gap.id;
}
export function gesture(project,start,end,mode){
 if(end-start<.01)throw Error('Drag a range on the ruler or music waveform first');
 if(['scratch','stop','start','stutter'].includes(mode)&&end-start>30)throw Error('Select up to 30 seconds for a record gesture');
 split(project,end);split(project,start);
 for(const span of spans(project))if(span.kind==='audio'&&span.at>=start-.009&&span.until<=end+.009){
  project.segments.find(s=>s.id===span.id).mode=mode;
 }
 project.approved=false;
}
export function duplicate(project,id){
 const index=project.segments.findIndex(s=>s.id===id);
 if(index<0)return;
 const copy=clone(project.segments[index]);copy.id=uid();copy.label=(copy.label||'Music')+' copy';
 const events=project.sounds.filter(s=>s.segment_id===id).map(s=>({...clone(s),id:uid(),segment_id:copy.id}));
 const cues=project.lighting.cues.filter(s=>s.segment_id===id).map(s=>({...clone(s),segment_id:copy.id}));
 project.segments.splice(index+1,0,copy);project.sounds.push(...events);project.lighting.cues.push(...cues);normalizeJoins(project);project.approved=false;
 return copy.id;
}
// Remove an interval from the edit list and ripple the remaining timeline.
// Lyrics retain source time and project onto the new arrangement automatically.
export function cutRange(project,start,end,fade=.025){
 const total=duration(project);start=Math.max(0,Math.min(total,start));end=Math.max(start,Math.min(total,end));
 if(end-start<.02||total-(end-start)<.02)throw Error('Select a smaller audio range, leaving at least one music section.');
 const original=spans(project);
 for(const boundary of [start,end])if(original.some(section=>section.overlap>0&&boundary>section.at+.00001&&boundary<section.at+section.overlap-.00001))throw Error('Move the cut outside the existing crossfade, or shorten that join first.');
 split(project,end);split(project,start);
 const timeline=spans(project),removed=timeline.filter(s=>s.at>=start-.009&&s.until<=end+.009);
 const dropped=new Set(removed.map(s=>s.id));
 if(!dropped.size||dropped.size===project.segments.length)throw Error('Select a range with valid cut boundaries.');
 const after=timeline.find(s=>!dropped.has(s.id)&&s.at>=end-.009),before=timeline.filter(s=>!dropped.has(s.id)&&s.until<=start+.009).at(-1);
 project.segments=project.segments.filter(s=>!dropped.has(s.id));
 if(after){
  const next=project.segments.find(s=>s.id===after.id);
  if(before&&before.kind==='audio'&&next.kind==='audio')next.crossfade_in=Math.min(.5,Math.max(0,fade),size(before)/2,size(next)/2);
  else delete next.crossfade_in;
 }
 normalizeJoins(project);
 const newTotal=duration(project),removedLength=total-newTotal,seam=Math.max(0,end-removedLength);
 const shift=t=>Math.min(newTotal,Math.max(0,t<=start?t:t>=end?t-removedLength:seam));
 const offsets=new Map(spans(project).map(s=>[s.id,s.at]));
 project.sounds=project.sounds.filter(s=>!dropped.has(s.segment_id)&&(s.segment_id||s.at<start||s.at>=end));
 for(const clip of project.sounds){
  if(clip.segment_id)clip.at=Math.max(0,Math.min(newTotal,offsets.get(clip.segment_id)+clip.offset));
  else if(clip.at>=end)clip.at=shift(clip.at);
  else if(clip.at+clip.duration>start){
   clip.duration=Math.max(.01,Math.min(clip.duration,start-clip.at));clip.fade_in=Math.min(clip.fade_in,clip.duration/2);clip.fade_out=Math.min(clip.fade_out,clip.duration/2);
  }
 }
 project.lighting.cues=project.lighting.cues.filter(c=>!dropped.has(c.segment_id)&&(c.segment_id||c.at<start||c.at+c.duration>end));
 for(const cue of project.lighting.cues){
  if(cue.segment_id){cue.at=Math.max(0,Math.min(newTotal,offsets.get(cue.segment_id)+cue.offset));continue;}
  const until=shift(cue.at+cue.duration);cue.at=shift(cue.at);cue.duration=Math.max(.01,Math.min(120,until-cue.at));
 }
 project.mix.effects=(project.mix.effects||[]).filter(effect=>{
  if(effect.range){
   const left=shift(effect.range.start),right=shift(effect.range.end);
   if(right-left<.01)return false;
   effect.range.start=left;effect.range.end=right;
   effect.range.fade_in=Math.min(effect.range.fade_in||0,(right-left)/2);
   effect.range.fade_out=Math.min(effect.range.fade_out||0,(right-left)/2);
  }
  if(effect.automation){
   const points=effect.automation.filter(p=>p.time<=start||p.time>=end).map(p=>({...p,time:shift(p.time)})).sort((a,b)=>a.time-b.time);
   effect.automation=points.filter((p,i)=>i===points.length-1||points[i+1].time-p.time>1e-6);
  }
  return true;
 });
 project.approved=false;return {id:after?.id||before?.id,time:seam,removed:removedLength};
}
export function remove(project,id,fade=0){
 const section=spans(project).find(s=>s.id===id);
 if(section)return cutRange(project,section.at,section.until,fade);
 project.sounds=project.sounds.filter(s=>s.id!==id);
}
export function move(project,id,direction){
 const index=project.segments.findIndex(s=>s.id===id),to=index+direction;
 if(index<0||to<0||to>=project.segments.length)return;
 [project.segments[index],project.segments[to]]=[project.segments[to],project.segments[index]];normalizeJoins(project);project.approved=false;
}

// Change a join after auditioning it; source-relative lyrics and attached
// clips already follow the edited spans. Ripple timeline-absolute metadata.
export function setJoinFade(project,id,seconds){
 const old=spans(project),index=old.findIndex(s=>s.id===id),section=old[index],previous=old[index-1];
 if(!section||!previous||section.kind!=='audio'||previous.kind!=='audio')throw Error('Select a music section after another music section.');
 const segment=project.segments[index],value=Math.min(.5,size(previous)/2,size(segment)/2,Math.max(0,Number(seconds)||0));
 if(value)segment.crossfade_in=value;else delete segment.crossfade_in;
 normalizeJoins(project);
 const current=spans(project),newTotal=duration(project),delta=current[index].at-section.at,adjust=t=>Math.min(newTotal,Math.max(0,t>=section.at?t+delta:t));
 const offsets=new Map(current.map(s=>[s.id,s.at]));
 for(const object of [...project.sounds,...project.lighting.cues])object.at=object.segment_id?Math.min(newTotal,(offsets.get(object.segment_id)||0)+object.offset):adjust(object.at);
 for(const effect of project.mix.effects||[]){
  if(effect.range){const start=Math.min(Math.max(0,newTotal-.01),adjust(effect.range.start)),end=Math.min(newTotal,Math.max(start+.01,adjust(effect.range.end)));effect.range.start=start;effect.range.end=end;effect.range.fade_in=Math.min(effect.range.fade_in||0,(end-start)/2);effect.range.fade_out=Math.min(effect.range.fade_out||0,(end-start)/2);}
  if(effect.automation){effect.automation=effect.automation.map(p=>({...p,time:adjust(p.time)})).sort((a,b)=>a.time-b.time).filter((p,i,list)=>i===list.length-1||list[i+1].time-p.time>1e-6);}
 }
 project.approved=false;return value;
}
export function sourceRanges(project,start,end){
 const ranges=[];
 for(const segment of spans(project)){
  if(segment.kind!=='audio'||segment.mode==='mute'||segment.until<=start||segment.at>=end)continue;
  for(const [a,b,left,right] of warp(segment)){
   const from=Math.max(start,segment.at+a),to=Math.min(end,segment.at+b);
   if(to<=from)continue;
   const x=left+(from-segment.at-a)/(b-a)*(right-left),y=left+(to-segment.at-a)/(b-a)*(right-left);
   const low=Math.max(segment.start,Math.min(x,y)),high=Math.min(segment.end,Math.max(x,y));
   if(high-low>=.01)ranges.push({start:low,end:high,word_ids:[]});
  }
 }
 return ranges;
}
export function addVocalCuts(project,ranges,stemTask){
 if(!stemTask)throw Error('Separated vocals and accompaniment are required.');
 const cuts=project.vocal_cuts||=[],items=ranges.filter(c=>c.end-c.start>=.01).sort((a,b)=>a.start-b.start),merged=[];
 if(!items.length)throw Error('Select sung words or a music range.');
 for(const range of items){
  const last=merged.at(-1);
  if(last&&range.start<=last.end+.005){last.end=Math.max(last.end,range.end);last.word_ids=[...new Set([...last.word_ids,...range.word_ids||[]])];}
  else merged.push({...range,word_ids:[...range.word_ids||[]]});
 }
 if(cuts.length+merged.length>1000)throw Error('Use up to 1,000 vocal cuts.');
 for(const range of merged){
  const ids=new Set(range.word_ids);
  // A range-based cut also removes words fully contained in the muted interval.
  for(const word of project.words)if(!word.omitted&&(ids.has(word.id)||word.start!=null&&word.start>=range.start-1e-7&&word.end<=range.end+1e-7)){ids.add(word.id);word.omitted=true;}
  cuts.push({id:uid(),start:range.start,end:range.end,fade:Math.min(.015,(range.end-range.start)/4),word_ids:[...ids]});
 }
 project.vocal_cuts=cuts;project.stem_task_id=stemTask;project.approved=false;
}
export function restoreVocalCut(project,id){
 const removed=project.vocal_cuts?.find(c=>c.id===id);
 if(!removed)return;
 project.vocal_cuts=project.vocal_cuts.filter(c=>c.id!==id);
 for(const word of project.words)if(removed.word_ids.includes(word.id)&&!project.vocal_cuts.some(c=>c.word_ids.includes(word.id)||word.start!=null&&word.start>=c.start-1e-7&&word.end<=c.end+1e-7))word.omitted=false;
 if(!project.vocal_cuts.length)delete project.vocal_cuts;
 project.approved=false;
}
export function projectedVocalCuts(project){
 const result=[];
 for(const segment of spans(project)){
  if(segment.kind!=='audio'||segment.mode==='mute')continue;
  for(const [a,b,left,right] of warp(segment))for(const cut of project.vocal_cuts||[]){
   const low=Math.max(Math.min(left,right),cut.start),high=Math.min(Math.max(left,right),cut.end);
   if(high<=low||left===right)continue;
   const x=a+(low-left)/(right-left)*(b-a),y=a+(high-left)/(right-left)*(b-a);
   result.push({...cut,position:segment.at+Math.min(x,y),until:segment.at+Math.max(x,y)});
  }
 }
 return result;
}
