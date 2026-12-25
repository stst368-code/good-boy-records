import '/static/generation-labels.js';
const labels=globalThis.GBRGenerationLabels;
import {initPlayground} from './research-playground.js';
const el=(tag,text,cls)=>{const node=document.createElement(tag);if(text!=null)node.textContent=text;if(cls)node.className=cls;return node;};
const finite=value=>typeof value==='number'&&Number.isFinite(value);
const avg=values=>{const a=values.filter(finite);return a.length?a.reduce((x,y)=>x+y,0)/a.length:null;};
const fmt=(n,places=2)=>finite(n)?n.toLocaleString(undefined,{maximumFractionDigits:places}):'—';
const money=n=>finite(n)?'$'+n.toFixed(3):'—';
const seconds=n=>finite(n)?Math.floor(n/60)+'m '+Math.round(n%60)+'s':'—';
const wall=r=>r.wall_seconds??r.compute_seconds;
const hourly=r=>(r.attempts||[]).filter(a=>a.status==='succeeded').at(-1)?.hourly_usd;
const cost=r=>{const a=(r.attempts||[]).filter(a=>a.status==='succeeded').at(-1);return a?.pricing_complete?a.estimated_cost_usd:null;};
const date=r=>String(r.generation_timestamp||'').slice(0,10);
function groups(rows,keys){
 const result=new Map();
 for(const r of rows)for(const key of new Set(keys(r))){const name=key||'Unknown';if(!result.has(name))result.set(name,[]);result.get(name).push(r);}
 return [...result].map(([name,items])=>{
  const rated=items.filter(r=>finite(r.quality_score)),timed=items.filter(r=>finite(wall(r))&&r.duration>0),priced=items.filter(r=>finite(cost(r))&&r.duration>0);
  return {name,n:items.length,rated:rated.length,rating:avg(rated.map(r=>r.quality_score)),rejected:items.filter(r=>r.publishing_status==='rejected').length,
    timing:avg(timed.map(r=>wall(r)*60/r.duration)),timed:timed.length,cost:priced.length?priced.reduce((s,r)=>s+cost(r),0)/(priced.reduce((s,r)=>s+r.duration,0)/60):null,priced:priced.length,
    hourly:avg(items.map(hourly)),vram:avg(items.map(r=>r.usable_vram_bytes? r.usable_vram_bytes/1024**3:null)),metrics:['audio_quality','composition','consistency','realism'].map(k=>avg(items.map(r=>r.review_metrics?.[k])))};
 });
}
function table(rows,columns){
 const wrap=el('div',null,'research-scroll'),t=el('table'),h=t.createTHead().insertRow();let sort=null,descending=true;
 const b=t.createTBody();
 function paint(){
  const sorted=sort?[...rows].sort((a,b)=>{const x=sort.value(a),y=sort.value(b);if(x==null)return y==null?0:1;if(y==null)return -1;return (typeof x==='number'&&typeof y==='number'?x-y:String(x).localeCompare(String(y)))*(descending?-1:1);}):rows;
  b.replaceChildren(...sorted.map(r=>{const tr=el('tr');for(const c of columns){const td=el('td',c.format?c.format(c.value(r)):String(c.value(r)??'—'));if(c.value===ratingValue&&finite(r.rating))td.style.setProperty('--score',r.rating/5);tr.append(td);}return tr;}));
 }
 for(const c of columns){const th=el('th'),button=el('button',c.label);button.onclick=()=>{descending=sort===c?!descending:true;sort=c;paint();};th.append(button);h.append(th);}
 paint();wrap.append(t);return wrap;
}
const ratingValue=r=>r.rating;
const cols=[{label:'Group',value:r=>r.name},{label:'Takes',value:r=>r.n},{label:'Rated',value:r=>r.rated},{label:'Quality / 5',value:ratingValue,format:v=>fmt(v,2)},
 {label:'Rejected',value:r=>r.rejected},{label:'Time / min audio',value:r=>r.timing,format:seconds},{label:'Timed',value:r=>r.timed},{label:'USD / min audio',value:r=>r.cost,format:money},{label:'Priced',value:r=>r.priced}];
function section(title,content){const s=el('section',null,'research-panel');s.append(el('h2',title),content);return s;}
function dailyChart(rows){
 const data=groups(rows.filter(r=>date(r)),r=>[date(r)]).sort((a,b)=>a.name.localeCompare(b.name)),max=Math.max(1,...data.map(r=>r.n));
 const chart=el('div',null,'research-chart');for(const d of data){const bar=el('div',null,'research-day'),fill=el('div');fill.style.height=(100*d.n/max)+'%';fill.style.background=d.rating==null?'#65727f':`hsl(${d.rating*24} 58% 48%)`;bar.title=d.name+' · '+d.n+' recordings · quality '+fmt(d.rating);bar.append(fill,el('small',d.name.slice(5)));chart.append(bar);}return chart;
}
export function initResearch({root,send,toast}){
 let loadError='',data=null,account=null,active='Playground',sortRows=[],request=0,loading=false,complete=false,visible=false,resumeCursor='',loadedPages=0,changeVersion=0,changeLoading=false,lastChangeCheck=0;
 const playground=initPlayground({send,toast});
 const header=el('header',null,'research-header'),title=el('h1','Research');
 const controls=el('div',null,'research-controls'),refresh=el('button','Refresh D1 data'),publish=el('button','Publish public snapshot','primary'),state=el('span','', 'subtle');
 controls.append(refresh,publish,state);header.append(title,controls);
 const filters=el('div',null,'research-controls'),rootFilter=el('select'),from=el('input'),to=el('input'),search=el('input'),review=el('select');
 from.type=to.type='date';search.type='search';search.placeholder='Find song, genre, model or GPU';
 rootFilter.setAttribute('aria-label','Genre root');from.setAttribute('aria-label','From date');to.setAttribute('aria-label','To date');search.setAttribute('aria-label','Search recordings');
 review.append(new Option('All recordings',''),new Option('Rated','rated'),new Option('Unrated','unrated'),new Option('Rejected','rejected'),new Option('Published','published'));
 filters.append(rootFilter,from,to,review,search);
 const tabs=el('nav',null,'research-tabs'),body=el('div',null,'research-body');
 const names=['Overview','Hardware & cost','Models & parameters','Sampler & scheduler','Ratings','Caption components','Song lineage','Recordings','Playground'];
 for(const name of names){const button=el('button',name);button.onclick=()=>{if(active!==name)playground.close();active=name;paint();if(name!=='Playground'){if(!complete&&!loading)void load();else if(complete)void refreshChanges();}};tabs.append(button);}
 root.replaceChildren(header,filters,tabs,body);
 [rootFilter,from,to,review,search].forEach(input=>input.addEventListener(input===search?'input':'change',paint));
 function selected(){
  const q=search.value.trim().toLowerCase();return (data?.generations||[]).filter(r=>
   (!rootFilter.value||r.cluster===rootFilter.value)&&(!from.value||date(r)>=from.value)&&(!to.value||date(r)<=to.value)&&
   (!review.value||review.value==='rated'&&finite(r.quality_score)||review.value==='unrated'&&!finite(r.quality_score)||review.value==='rejected'&&r.publishing_status==='rejected'||review.value==='published'&&r.published)&&
   (!q||[r.title,r.cluster,r.version,r.model,r.dit,r.text_encoder,r.gpu_name,r.sampler,r.scheduler].some(x=>String(x||'').toLowerCase().includes(q))));
 }
 function paint(){
  for(const btn of tabs.children)btn.toggleAttribute('aria-current',btn.textContent===active);
  const isPlayground=active==='Playground';
  controls.hidden=filters.hidden=isPlayground;
  if(isPlayground){if(!body.contains(playground.root))body.replaceChildren(playground.root);void playground.open();return;}
  if(!data){body.replaceChildren(el('p',loadError||'Loading research data…','subtle'));return;}
  const rows=selected(),summary=groups(rows,()=>['All'])[0],rated=rows.filter(r=>finite(r.quality_score));
  const cards=el('div',null,'research-kpis');
  for(const [label,value] of [['Recordings',fmt(rows.length,0)],['Reviewed',fmt(rated.length,0)],['Mean quality',fmt(summary?.rating)],['Rated · not published',fmt(rows.filter(r=>finite(r.quality_score)&&!r.published).length,0)],['Audio duration',seconds(rows.reduce((s,r)=>s+(r.duration||0),0))],['Published',fmt(rows.filter(r=>r.published).length,0)]]){
   const card=el('div',null,'research-stat');card.append(el('span',label),el('strong',value));cards.append(card);
  }body.replaceChildren(cards);
  const by=(title,keys,columns=cols)=>section(title,table(groups(rows,keys).sort((a,b)=>b.n-a.n||a.name.localeCompare(b.name)),columns));
  if(active==='Overview'){
   if(data.inventory)body.append(section('Recording ledger and media registration',table(Object.entries(data.inventory),[{label:'Measure',value:r=>r[0].replaceAll('_',' ')},{label:'Count',value:r=>r[1],format:v=>fmt(v,0)}])));
   body.append(section('Generation timeline · colour by mean rating',dailyChart(rows)),by('Genre roots',r=>[r.cluster]),by('Caption source',r=>[r.caption_source]));
   if(data.runs?.length)body.append(section('Generation ledger · all dates',table(data.runs,[{label:'Status',value:r=>r.status},{label:'Runs',value:r=>r.count}])));
  }else if(active==='Hardware & cost'){
   body.append(el('p','Time uses recorded end-to-end wall time when available, otherwise Comfy execution time. USD/min uses the GPU hourly rate and measured wall time; unknown rates or durations are not zero.','subtle'),by('Hardware',r=>[labels.gpu(r.gpu_name)],[...cols,{label:'USD / hour',value:r=>r.hourly,format:money},{label:'VRAM (GiB)',value:r=>r.vram,format:fmt}]));
  }else if(active==='Models & parameters'){
   for(const [name,key] of [['Model','model'],['Diffusion checkpoint','dit'],['Text encoder','text_encoder'],['Steps','sampler_steps'],['Sampler CFG','sampler_cfg'],['Encoder CFG','encoder_cfg'],['Top K','top_k']])body.append(by(name,r=>[String(labels.field(key,r[key])??'Unknown')]));
  }else if(active==='Sampler & scheduler'){
   body.append(by('Sampler × scheduler',r=>[(r.sampler||'Unknown')+' / '+(r.scheduler||'Unknown')]),by('Sampler',r=>[r.sampler]),by('Scheduler',r=>[r.scheduler]));
  }else if(active==='Ratings'){
   body.append(by('Rating distribution',r=>[finite(r.quality_score)?(Math.floor(r.quality_score*2)/2).toFixed(1)+'–'+Math.min(5,Math.floor(r.quality_score*2)/2+.5).toFixed(1):'Unrated']),
    by('Quality by genre',r=>[r.cluster],[...cols.slice(0,4),...['Audio quality','Composition','Consistency','Realism'].map((label,i)=>({label,value:r=>r.metrics[i],format:fmt}))]));
  }else if(active==='Caption components'){
   body.append(el('p','Positive vocabulary matches in frozen generation captions. These are descriptive associations, not causal effects; use sample size and root filters.','subtle'),by('Recognised caption components',r=>r.components||[]),by('Official sample affinity vs review rating',r=>[finite(r.sample_affinity)?Math.floor(r.sample_affinity/10)*10+'–'+Math.min(100,Math.floor(r.sample_affinity/10)*10+10):'Not measured']));
  }else if(active==='Song lineage'){
   body.append(by('Song / variant',r=>[(r.title||'Untitled')+' · variant '+(r.variant_id||'unknown')]),section('Generation chronology',table([...rows].sort((a,b)=>(b.lineage?.overall||0)-(a.lineage?.overall||0)),[
    {label:'Track',value:r=>r.title},{label:'Style',value:r=>r.version},{label:'Date',value:date},...['overall','song','variant','cluster','style'].map(k=>({label:k,value:r=>r.lineage?.[k]})),{label:'Rating',value:r=>r.quality_score,format:fmt}])));
  }else{
   body.append(section('Recordings',table(rows,[{label:'Track',value:r=>r.title},{label:'Root',value:r=>r.cluster},{label:'Style',value:r=>r.version},{label:'Date',value:date},{label:'GPU',value:r=>labels.gpu(r.gpu_name)},{label:'Rating',value:r=>r.quality_score,format:fmt},{label:'Status',value:r=>r.hidden?'Private / hidden':r.publishing_status},{label:'Duration',value:r=>r.duration,format:seconds},{label:'Compute',value:wall,format:seconds}])));
  }
 }
 function updateDerived(next){
  next.count=next.generations.length;next.review_count=next.generations.reduce((n,r)=>n+(r.review_count||0),0);next.hidden_count=next.generations.filter(r=>r.hidden).length;
  const counts=new Map();for(const r of [...next.generations].sort((a,b)=>String(a.generation_timestamp||'').localeCompare(String(b.generation_timestamp||''))||a.id.localeCompare(b.id))){r.lineage={};for(const [k,v] of Object.entries({overall:'all',song:r.song_id,variant:r.song_id+'|'+r.variant_id,cluster:r.cluster,style:r.cluster+'|'+r.version})){if(v==null)continue;const key=k+'|'+v,n=(counts.get(key)||0)+1;counts.set(key,n);r.lineage[k]=n;}}
 }
 async function refreshChanges(force=false){
  if(!data||!complete||changeLoading||loading||(!force&&Date.now()-lastChangeCheck<15000))return;
  const token=request;changeLoading=true;lastChangeCheck=Date.now();
  try{
   let page,changed=false;
   do{
    page=await send('/research/changes?after='+changeVersion);
    if(token!==request)return;
    if(page.reset){await load(true);return;}
    if(page.ids.length){
     const ids=new Set(page.ids);data.generations=data.generations.filter(r=>!ids.has(r.id)).concat(page.generations);changed=true;
    }
    changeVersion=page.version;
    if(page.more&&visible&&active!=='Playground')await new Promise(r=>setTimeout(r,250));
   }while(page.more&&visible&&active!=='Playground');
   if(changed){updateDerived(data);if(active!=='Playground')paint();}
   state.textContent=data.count+' recordings · '+data.review_count+' reviews';
  }catch(error){state.textContent='Research update: '+error.message;}
  finally{changeLoading=false;}
 }
 async function load(force=false){
  if(loading)return;if(force){data=null;resumeCursor='';loadedPages=0;complete=false;}
  const token=++request;loading=true;refresh.disabled=true;publish.disabled=true;state.textContent='Reading D1 ledger…';
  try{loadError='';complete=false;let cursor=resumeCursor,next=data,limit=40;
   do{
    let page;
    for(let retry=0;;retry++){
     try{page=await send('/research?cursor='+encodeURIComponent(cursor)+'&limit='+limit);break;}
     catch(e){if(retry>=4||![429,500,502,503,504].includes(e.status))throw e;limit=Math.max(5,Math.floor(limit/2));await new Promise(r=>setTimeout(r,1000*(retry+1)));}
    }
    if(token!==request)return;
    if(!next){next=page;changeVersion=page.change_version||0;}else next.generations.push(...page.generations);
    cursor=page.next_cursor;resumeCursor=cursor;data=next;state.textContent='Reading '+next.generations.length+' recordings…';
    if(++loadedPages===1||loadedPages%8===0) {if(active!=='Playground')paint();}
    if(cursor&&(!visible||active==='Playground'))return;
    if(cursor){
     // Larger pages only when the durable projection is warm; cold pages stay bounded.
     const warm=page.cache_misses===0;limit=warm?80:40;
     await new Promise(r=>setTimeout(r,warm?150:250));
    }
   }while(cursor);
   updateDerived(next);data=next;
   const previous=rootFilter.value;rootFilter.replaceChildren(new Option('All roots',''),...[...new Set(data.generations.map(r=>r.cluster).filter(Boolean))].sort().map(v=>new Option(v,v)));rootFilter.value=previous;
   complete=true;state.textContent=data.published_snapshot?`Public snapshot: ${data.published_snapshot.recordings} recordings · ${String(data.published_snapshot.generated_at).slice(0,10)}`:'No public research snapshot found';
   paint();
  }catch(error){loadError=error.message;state.textContent=(data?'Partial data · ':'')+error.message;if(active!=='Playground')paint();toast(error.message);}
  finally{if(token===request){loading=false;refresh.disabled=false;publish.disabled=!complete||account?.role!=='owner';}}
 }
 refresh.onclick=()=>load(true);
 publish.onclick=async()=>{
  const publicCount=data.generations.filter(r=>!r.hidden).length,previous=data.published_snapshot?.recordings||0;
  const smaller=publicCount<previous;
  if(!confirm(smaller?`D1 has only ${publicCount} public-eligible recordings versus ${previous} previously published. Publishing will replace that snapshot. Continue?`:'Publish the complete D1 research snapshot to the public GBR site? Hidden recordings and raw lyrics/captions are excluded.'))return;
  publish.disabled=true;state.textContent='Publishing verified research snapshot…';
  try{const result=await send('/research/publish',{allow_smaller:smaller});toast('Published '+result.recordings+' recordings');await load(true);}
  catch(error){state.textContent=error.message;toast(error.message);}finally{publish.disabled=false;}
 };
 return {open(session){account=session;visible=true;publish.hidden=session.role!=='owner';paint();if(active!=='Playground'){if(!complete&&!loading)return load();if(complete)return refreshChanges();}},
 async openRecording(session,record){account=session;visible=true;active='Playground';paint();await playground.openRecording(record);},
 close(){visible=false;playground.close();},
 reset(){visible=false;playground.reset();data=null;resumeCursor='';loadedPages=0;changeVersion=0;lastChangeCheck=0;complete=false;active='Playground';++request;loading=false;}};
}
