// Selection and sort share the same ordered queue used by playback.
export const styleKey=take=>[take.cluster||'',take.style||''].join(' / ');
export const priority=take=>take.diffusion_priority==null?-2:Number(take.diffusion_priority);
export function queryMatches(take,query){
 const words=String(query||'').trim().toLowerCase().split(/\s+/).filter(Boolean);
 const haystack=[take.title,take.variant_name,take.variant_key,take.cluster,take.style,take.generation_id].join(' ').toLowerCase();
 return words.every(word=>haystack.includes(word));
}
export function priorityMatches(take,value){
 return !value||(value==='unknown'?take.diffusion_priority==null:String(take.diffusion_priority)===value);
}
export function filteredQueue(rows,{songs=null,styles=null,query='',priorityFilter='',order='newest',priorityFirst=false,shuffleKey=()=>0}={}){
 return rows.filter(t=>(songs===null||songs.has(t.song_key))&&(styles===null||styles.has(styleKey(t)))&&queryMatches(t,query)&&priorityMatches(t,priorityFilter))
  .sort((a,b)=>(priorityFirst?priority(b)-priority(a):0)||(order==='shuffle'?shuffleKey(a)-shuffleKey(b):(order==='oldest'?1:-1)*((Date.parse(a.created_at)||0)-(Date.parse(b.created_at)||0)))||String(a.generation_id).localeCompare(String(b.generation_id)));
}
