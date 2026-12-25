/* Shared, read-only research visualisation for the Studio and public player. */
(function (global) {
'use strict';
const valid=v=>typeof v==='number'&&Number.isFinite(v);
const num=v=>v==null||String(v).trim()===''?null:Number.isFinite(Number(v))?Number(v):null;
const known=v=>v!=null&&!/^(?:\s*|unknown|auto|default|worker default|unclassified|not measured|none|null|n\/a|—)$/i.test(String(v).trim());
function canonical(key,value){
 if(key==='caption_source')return /^(sample|official|minimax)$/i.test(String(value??'').trim())?'sample':'custom';
 if(!known(value)||typeof value==='object')return null;
 let s=String(value).trim();
 if(key==='model'){
  const k=s.toLowerCase().replace(/[^a-z0-9]/g,'');
  if(/^(?:minimaxai)?minimax(?:music3|h3)(?:fp(?:16|32)|bf16)?$/.test(k))return 'MiniMax-Music3';
  if(k==='acestep15')return 'ACE-Step 1.5';
  return s.replace(/^.*\//,'');
 }
 if(key==='gpu_name'){
  if(s.startsWith('{')){try{const x=JSON.parse(s);return canonical(key,x.gpu_name||x.device_name||x.name||x.gpu?.name);}catch{return null;}}
  s=s.replace(/^cuda:\d+\s*/i,'').replace(/\s*:\s*cudaMallocAsync.*$/i,'').replace(/\b(?:NVIDIA|GeForce)\s*/gi,'').replace(/\bRTX\s*(?=\d)/i,'RTX ').replace(/\s+Generation$/i,'').trim();
  return /^(?:RTX|A\d|H\d|L\d|B\d|MI\d|Tesla|T4|V100|P100)/i.test(s)?s:null;
 }
 if(['dit','text_encoder','vae'].includes(key)){
  s=s.replace(/^.*[\\/]/,'').replace(/\.safetensors$/i,'').replace(/^minimax_music3_(?:text_encoder_|dit_|vae_)?/i,'').toLowerCase().replace(/prunted/g,'pruned').replace(/[ -]+/g,'_');
  return known(s)?s:null;
 }
 if(['sampler_steps','sampler_cfg','encoder_cfg','top_k'].includes(key))return num(value);
 if(['sampler','scheduler'].includes(key))return s.toLowerCase().replace(/[ -]+/g,'_');
 return s;
}
const score=r=>valid(r.quality_score)?r.quality_score:null;
const date=r=>{
 for(const stamp of (r.run_id?[r.generation_timestamp,r.generation_datetime]:[r.generation_datetime,r.generation_timestamp,r.date])){
  let v=String(stamp||'').trim(),m=v.match(/^(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})$/);
  if(m)v='20'+m[1]+'-'+m[2]+'-'+m[3]+'T'+m[4]+':'+m[5]+':00Z';
  if(!/^\d{4}-\d{2}-\d{2}/.test(v))continue;
  const t=Date.parse(v);if(Number.isFinite(t))return t;
 }return null;
};
const DAY=86400000;
const ranges=[['','All time'],['1','Last 24 hours'],['7','Last 7 days'],['30','Last 30 days'],['90','Last 90 days'],['365','Last year']];
const inRange=(t,range,now=Date.now())=>!range||Number.isFinite(t)&&t>=now-Number(range)*DAY&&t<=now;
const chronological=(a,b,order)=>{const x=date(a),y=date(b);return x==null?y==null?0:1:y==null?-1:(x-y)*(order==='old'?1:-1);};
const fmt=n=>valid(n)?n.toLocaleString('en-GB',{maximumFractionDigits:2}):'—';
const time=n=>valid(n)?Math.round(n/60)+'m '+Math.round(n%60)+'s':'—';
const londonDate=new Intl.DateTimeFormat('en-CA',{timeZone:'Europe/London',year:'numeric',month:'2-digit',day:'2-digit'});
const day=t=>{const p=Object.fromEntries(londonDate.formatToParts(new Date(t)).map(x=>[x.type,x.value]));return p.year+'-'+p.month+'-'+p.day;};
const mean=xs=>{const a=xs.filter(valid);return a.length?a.reduce((s,v)=>s+v,0)/a.length:null;};
const sum=xs=>xs.reduce((s,v)=>s+(valid(v)?v:0),0);
const song=r=>known(r.song_id)?String(r.song_id):known(r.title)?String(r.title):null;
const attempt=r=>(r.attempts||[]).filter(a=>a.status==='succeeded').at(-1);
const cost=r=>{const a=attempt(r);return a?.pricing_complete?num(a.estimated_cost_usd):num(r.historical_cost);};
const metricNames={count:'Generations',rating:'Mean rating',speed:'Compute seconds / audio minute',cost:'USD / audio minute',published:'Published share'};
function stats(rows){
 const rated=rows.map(score).filter(valid),timed=rows.filter(r=>valid(r.wall_seconds??r.compute_seconds)&&(r.wall_seconds??r.compute_seconds)>0&&r.duration>0),priced=rows.filter(r=>valid(cost(r))&&r.duration>0);
 return {count:rows.length,rated:rated.length,rating:mean(rated),speed:mean(timed.map(r=>(r.wall_seconds??r.compute_seconds)*60/r.duration)),timed:timed.length,cost:priced.length?sum(priced.map(cost))/(sum(priced.map(r=>r.duration))/60):null,priced:priced.length,published:rows.length?100*rows.filter(r=>r.published).length/rows.length:null};
}
function group(rows,key){
 const map=new Map();for(const r of rows){const values=key(r);for(const v of new Set(Array.isArray(values)?values:[values])){if(v==null||!known(v))continue;if(!map.has(v))map.set(v,[]);map.get(v).push(r);}}
 return [...map].map(([name,items])=>({name,items,...stats(items)}));
}
// Compare source groups within the same explicitly linked lyric variant. Equal weight
// per variant limits domination by songs generated hundreds of times.
function pairedCaptionStats(rows){
 const pairs=new Map();for(const r of rows){if(!known(r.song_id)||!known(r.variant_id)||!valid(score(r)))continue;const k=JSON.stringify([r.song_id,r.variant_id]);if(!pairs.has(k))pairs.set(k,{sample:[],custom:[]});pairs.get(k)[canonical('caption_source',r.caption_source)].push(score(r));}
 const matched=[...pairs.values()].filter(p=>p.sample.length&&p.custom.length);
 return {variants:matched.length,official:mean(matched.map(p=>mean(p.sample))),custom:mean(matched.map(p=>mean(p.custom))),officialCount:sum(matched.map(p=>p.sample.length)),customCount:sum(matched.map(p=>p.custom.length)),difference:mean(matched.map(p=>mean(p.custom)-mean(p.sample)))};
}
const node=(tag,cls,content)=>{const n=document.createElement(tag);if(cls)n.className=cls;if(content!==undefined)n.textContent=content;return n;};
const btn=(label,fn,cls)=>{const n=node('button',cls,label);n.type='button';n.onclick=fn;return n;};
const select=(options,value,change,label)=>{const n=node('select');n.setAttribute('aria-label',label);for(const [v,l] of options)n.add(new Option(l,v));n.value=value;n.onchange=()=>change(n.value);return n;};
const section=(title,sub)=>{const n=node('section','rx-panel');n.append(node('h2','',title));if(sub)n.append(node('p','rx-note',sub));return n;};
const states=new WeakMap(),exportsByRoot=new WeakMap();
function render(root,source,view,options={}){
 let state=states.get(root);if(!state){state={metric:'rating',minimum:1,filters:new Map(),songs:new Set(),search:'',range:'',order:'new',viewport:null,depth:false,recordLimit:30,expanded:new Set()};states.set(root,state);}
 const again=()=>render(root,source,view,options);
 if(state.externalKey!==options.filterKey){state.externalKey=options.filterKey;state.viewport=null;}
 const values=(r,k)=>k==='components'?r.components||[]:k==='song'?song(r):k==='ratingBin'?valid(score(r))?Math.round(score(r)):null:k==='affinity'?valid(r.sample_affinity)?Math.min(90,Math.floor(r.sample_affinity/10)*10):null:canonical(k,r[k]);
 const match=(r,k,v)=>{const a=values(r,k);return Array.isArray(a)?a.includes(v):a===v;};
 const rows=source.filter(r=>[...state.filters].every(([k,v])=>match(r,k,v))&&inRange(date(r),state.range));
 const selectedRows=view==='timeline'&&state.songs.size?rows.filter(r=>state.songs.has(song(r))):rows;
 const exportRows=options.exportable?[...selectedRows].sort((a,b)=>chronological(a,b,options.order||state.order)).map(r=>({...r,
  caption_source:canonical('caption_source',r.caption_source)==='sample'?'Official':'Custom',
  observed_at:date(r)==null?null:new Date(date(r)).toISOString(),estimated_cost_usd:cost(r),
  compute_seconds_per_audio_minute:valid(r.wall_seconds??r.compute_seconds)&&r.duration>0?(r.wall_seconds??r.compute_seconds)*60/r.duration:null,
  usd_per_audio_minute:valid(cost(r))&&r.duration>0?cost(r)*60/r.duration:null,
  ...Object.fromEntries(['model','dit','text_encoder','vae','gpu_name','sampler','scheduler','sampler_steps','sampler_cfg','encoder_cfg','top_k'].map(k=>['normalized_'+k,canonical(k,r[k])]))
 })):[];
 const chartRows=[],exportState={recordings:exportRows,charts:chartRows,releases:[]};exportsByRoot.set(root,exportState);
 const chart=(name,category,g,measure=state.metric)=>{if(!options.exportable)return;const {items,...metrics}=g;chartRows.push({chart:name,category,measure,value:g[measure]??null,minimum_sample:state.minimum,...metrics});};
 const toggle=(key,v)=>{if(state.filters.get(key)===v)state.filters.delete(key);else state.filters.set(key,v);again();};
 const wrap=node('div','rx-explorer'), controls=node('div','rx-controls');
 const statsAll=stats(rows),kpis=node('div','rx-kpis');
 for(const [label,v] of [['Generations',fmt(rows.length)],['Rated',fmt(statsAll.rated)],['Mean rating',fmt(statsAll.rating)+' / 5'],['Published',fmt(rows.filter(r=>r.published).length)],['Audio hours',fmt(sum(rows.map(r=>r.duration))/3600)]]){const n=node('div','rx-stat');n.append(node('span','',label),node('strong','',v));kpis.append(n);}
 controls.append(node('span','rx-label','Measure'),select(Object.entries(metricNames),state.metric,v=>{state.metric=v;again();},'Comparison measure'),node('span','rx-label','Minimum sample'),select([['1','1'],['5','5'],['10','10'],['25','25'],['50','50'],['100','100']],String(state.minimum),v=>{state.minimum=Number(v);again();},'Minimum sample'));
 if(!options.externalDates)controls.append(select(ranges,state.range,v=>{state.range=v;state.viewport=null;again();},'Date range'),select([['new','Newest'],['old','Oldest']],state.order,v=>{state.order=v;again();},'Chronological order'));
 for(const [k,v] of state.filters)controls.append(btn(String(v)+' ×',()=>{state.filters.delete(k);again();},'rx-chip'));
 if(state.filters.size||state.range)controls.append(btn('Clear chart filters',()=>{state.filters.clear();state.range='';state.viewport=null;again();}));
 wrap.append(kpis,controls);
 const layout=node('div','rx-layout');wrap.append(layout);
 const metric=state.metric, display=v=>metric==='speed'?time(v):metric==='cost'?valid(v)?'$'+v.toFixed(3):'—':metric==='published'?fmt(v)+'%':fmt(v);
 const sample=g=>metric==='rating'?g.rated:metric==='speed'?g.timed:metric==='cost'?g.priced:g.count;
 function bars(title,key,custom,measure=metric){
  const panel=section(title,'Click a category to filter all views. Values are calculated from matching recordings.');
  const size=g=>measure==='count'?g.count:sample(g);
  let groups=group(rows,r=>values(r,key)).filter(g=>size(g)>=state.minimum&&valid(g[measure])).sort((a,b)=>key==='ratingBin'||key==='affinity'?a.name-b.name:measure==='speed'||measure==='cost'?a[measure]-b[measure]:b[measure]-a[measure]);
  for(const g of groups)chart(title,custom?custom(g.name):String(g.name),g,measure);
  const max=measure==='rating'?5:measure==='published'?100:Math.max(1,...groups.map(g=>g[measure]));
  const b=node('div','rx-bars');
  for(const g of groups.slice(0,state.expanded.has(key)?groups.length:24)){const row=btn('',()=>toggle(key,g.name),'rx-bar');row.title=size(g)+' measured / '+g.count+' recordings';row.setAttribute('aria-pressed',String(state.filters.get(key)===g.name));const track=node('span','rx-bar-track'),fill=node('span','rx-bar-fill');fill.style.width=100*g[measure]/max+'%';track.append(fill);row.append(node('span','rx-bar-name',custom?custom(g.name):String(g.name)),track,node('strong','',(measure==='count'?fmt(g.count):display(g[measure]))),node('small','',fmt(size(g))+' samples'));b.append(row);}
  if(!groups.length)b.append(node('p','rx-note','No matching measured data at this sample threshold.'));
  panel.append(b);if(groups.length>24)panel.append(btn(state.expanded.has(key)?'Show fewer':'Show all '+groups.length+' categories',()=>{state.expanded.has(key)?state.expanded.delete(key):state.expanded.add(key);again();}));
  layout.append(panel);
 }
 function timeline(lineage){
  const panel=section(lineage?'Song lineage':'Generation activity','Choose songs to reveal variant branches. Dates mark observed generations, not inferred writing dates.');
  const order=options.order||state.order;
  const songTime=g=>g.items.reduce((best,r)=>{const t=date(r);return t==null?best:best==null?t:order==='old'?Math.min(best,t):Math.max(best,t);},null);
  const allSongs=group(rows,song).map(g=>({...g,time:songTime(g)})).sort((a,b)=>a.time==null?b.time==null?b.count-a.count:1:b.time==null?-1:(a.time-b.time)*(order==='old'?1:-1)||b.count-a.count);
  if(lineage){
   const tools=node('div','rx-controls'),q=node('input');q.type='search';q.placeholder='Find songs';q.value=state.search;q.oninput=()=>{state.search=q.value;paintSongs();};tools.append(q,btn('All songs',()=>{state.songs.clear();state.viewport=null;again();}));panel.append(tools);
   const picker=node('div','rx-song-picker');panel.append(picker);
   function paintSongs(){const found=allSongs.filter(g=>g.items.some(r=>String(r.title||'').toLowerCase().includes(state.search.toLowerCase())));picker.replaceChildren(...found.slice(0,24).map(g=>{const b=btn((g.items[0].title||g.name)+' · '+g.count,()=>{state.songs.has(g.name)?state.songs.delete(g.name):state.songs.add(g.name);state.viewport=null;again();},'rx-chip');b.setAttribute('aria-pressed',String(state.songs.has(g.name)));return b;}));for(const id of state.songs){if(!found.slice(0,24).some(g=>g.name===id))picker.append(btn((allSongs.find(g=>g.name===id)?.items[0].title||id)+' ×',()=>{state.songs.delete(id);state.viewport=null;again();},'rx-chip'));}if(found.length>24)picker.append(node('small','rx-note','Search '+found.length+' songs'));}paintSongs();
  }
  const selected=lineage&&state.songs.size?rows.filter(r=>state.songs.has(song(r))):rows, dated=selected.filter(r=>date(r)!=null).sort((a,b)=>date(a)-date(b));
  const ids=new Set(selected.map(r=>r.id)),hashes=new Set(selected.map(r=>String(r.audio_hash||'').slice(0,16)).filter(Boolean));
  const releases=(options.releases||[]).filter(r=>Number.isFinite(Date.parse(r.release_date||''))&&inRange(Date.parse(r.release_date),state.range)&&(!state.songs.size||!lineage||ids.has(r.recording_id)||hashes.has(r.hash))).sort((a,b)=>Date.parse(a.release_date)-Date.parse(b.release_date));
  exportState.releases=releases;
  const times=[...dated.map(date),...releases.map(r=>Date.parse(r.release_date))];
  if(!times.length){panel.append(node('p','rx-note','No dated events in this selection.'));layout.append(panel);return;}
  const min=times.reduce((a,b)=>Math.min(a,b),Infinity),max=times.reduce((a,b)=>Math.max(a,b),-Infinity),full=Math.max(60000,max-min+60000);
  const domainStart=min-30000,domainEnd=domainStart+full;
  let span=Math.min(full,Math.max(60000,state.viewport?.span||full)),start=Math.max(domainStart,Math.min(domainEnd-span,state.viewport?.start??domainStart));
  const end=start+span,scale=t=>100*(t-start)/span,visible=t=>t>=start&&t<=end;
  const tick=t=>new Intl.DateTimeFormat('en-GB',{timeZone:'Europe/London',day:'numeric',month:'short',...(span>365*DAY?{year:'numeric'}:span<3*DAY?{hour:'2-digit',minute:'2-digit',...(span<3600000?{second:'2-digit'}:{})}:{})}).format(new Date(t));
  const setView=(nextSpan,center=start+span/2)=>{const n=Math.min(full,Math.max(60000,nextSpan));state.viewport={span:n,start:Math.max(domainStart,Math.min(domainEnd-n,center-n/2))};again();};
  const toolbar=node('div','rx-time-tools'),zoomOut=btn('−',()=>setView(span*2)),zoomIn=btn('+',()=>setView(span/2)),prev=btn('‹',()=>setView(span,start+span*.1)),next=btn('›',()=>setView(span,start+span*.9));
  for(const [b,label] of [[zoomIn,'Zoom in'],[zoomOut,'Zoom out'],[prev,'Earlier'],[next,'Later']]){b.title=label;b.setAttribute('aria-label',label);}
  zoomOut.disabled=span>=full;zoomIn.disabled=span<=60000;prev.disabled=start<=domainStart;next.disabled=end>=domainEnd;
  const zoom=node('input');zoom.type='range';zoom.min='0';zoom.max='100';zoom.step='1';zoom.value=String(Math.round(100*Math.log(full/span)/Math.log(Math.max(1.00001,full/60000))));zoom.setAttribute('aria-label','Timeline zoom');zoom.onchange=()=>setView(full/Math.pow(full/60000,Number(zoom.value)/100));
  const mode=btn(state.depth?'Track view':'Depth view',()=>{state.depth=!state.depth;again();});mode.setAttribute('aria-pressed',String(state.depth));
  toolbar.append(prev,zoomOut,zoom,zoomIn,next,btn('Fit all',()=>{state.viewport=null;again();}),mode,node('strong','rx-time-range',tick(start)+' — '+tick(end)));
  panel.append(toolbar);
  const stage=node('div','rx-timeline-stage');panel.append(stage);
  stage.addEventListener('wheel',e=>{if(!e.ctrlKey&&!e.metaKey)return;e.preventDefault();const box=stage.getBoundingClientRect();setView(span*(e.deltaY>0?1.5:2/3),start+span*Math.max(0,Math.min(1,(e.clientX-box.left)/box.width)));},{passive:false});
  const axis=node('div','rx-axis');for(let i=0;i<5;i++)axis.append(node('span','',tick(start+span*i/4)));stage.append(axis);
  const inspector=node('div','rx-inspector','Select an event for details.');
  const pick=r=>{inspector.replaceChildren(node('strong','',r.title||''),node('span','',new Date(date(r)).toLocaleString('en-GB',{timeZone:'Europe/London'})+' · '+(r.cluster||'')+' / '+(r.version||'')+' · '+fmt(score(r))+' / 5'));if(options.openRecord)inspector.append(btn('Inspect recording',()=>options.openRecord(r)));};
  const showGroup=(items)=>{if(items.length===1)pick(items[0]);else{inspector.replaceChildren(node('strong','',items.length+' generations'),btn('Zoom into cluster',()=>setView(span/4,(date(items[0])+date(items.at(-1)))/2)));const list=node('div','rx-cluster-list');let offset=0;const more=btn('Show more',()=>append());const append=()=>{for(const r of items.slice(offset,offset+100))list.append(btn(tick(date(r))+' · '+(r.version||r.title||'Recording')+' · '+fmt(score(r))+'/5',()=>pick(r)));offset+=100;more.hidden=offset>=items.length;};append();inspector.append(list,more);}};
  if(state.depth){
   const scene=node('div','rx-depth-scene'),road=node('div','rx-depth-road');scene.append(road);
   // Near end of the corridor is the latest time; zoom/pan use the same linear time domain.
   const buckets=Array.from({length:6},()=>({takes:[],releases:[]}));
   for(const r of dated.filter(r=>visible(date(r))))buckets[Math.min(5,Math.floor(scale(date(r))*6/100))].takes.push(r);
   for(const r of releases.filter(r=>visible(Date.parse(r.release_date))))buckets[Math.min(5,Math.floor(scale(Date.parse(r.release_date))*6/100))].releases.push(r);
   buckets.forEach((bucket,i)=>{
    const t=start+span*(i+.5)/6,position=(i+1)/6,y=8+position**1.7*77,spread=8+position*25;
    const stamp=node('span','rx-depth-date',tick(t));stamp.style.top=y+'%';scene.append(stamp);
    for(const [kind,items] of [['takes',bucket.takes],['releases',bucket.releases]]){
     if(!items.length)continue;
     const card=btn('',()=>{if(kind==='takes')showGroup(items);else{inspector.replaceChildren(node('strong','','Release events'));for(const r of items)inspector.append(node('span','',r.title+' · '+r.release_date));}if(span>60000)inspector.append(btn('Zoom to this period',()=>setView(span/6,t)));},'rx-depth-card');
     card.style.top=y+'%';card.style.left=(50+(kind==='takes'?-spread:spread))+'%';card.style.setProperty('--depth-scale',String(.55+position*.45));card.style.zIndex=String(i+1);
     if(kind==='releases'){const r=items[0];try{const u=new URL(r.artwork_url||'',document.baseURI);if(r.artwork_url&&['https:','http:'].includes(u.protocol)&&!u.username&&!u.password){const img=node('img');img.src=u.href;img.alt='';img.loading='lazy';card.append(img);}}catch{}card.append(node('strong','',r.title),node('small','',items.length===1?r.release_date:items.length+' releases'));}
     else{card.append(node('strong','',items.length+' generations'),node('small','',fmt(stats(items).rating)+' / 5 mean rating'));}
     card.setAttribute('aria-label',tick(t)+' · '+items.length+' '+kind);scene.append(card);
    }
   });stage.append(scene);
  }else{
  if(releases.length){
   const lane=node('div','rx-release-lane'),label=node('strong','rx-release-label','Releases'),rail=node('div','rx-release-rail');lane.append(label,rail);stage.append(lane);
   // Group releases into screen-space buckets, not fictional release dates.
   const clusters=new Map();for(const r of releases.filter(r=>visible(Date.parse(r.release_date)))){const key=Math.min(11,Math.floor(scale(Date.parse(r.release_date))*12/100));if(!clusters.has(key))clusters.set(key,[]);clusters.get(key).push(r);}
   for(const items of clusters.values()){const r=items[0],card=btn('',()=>{inspector.replaceChildren(node('strong','','Released '+r.release_date));for(const item of items)inspector.append(node('span','',item.title+' · '+item.release_date));if(items.length>1)inspector.append(btn('Zoom into releases',()=>setView(span/4,Date.parse(r.release_date))));},'rx-release-card');card.style.left='clamp(28px, '+scale(Date.parse(r.release_date))+'%, calc(100% - 28px))';const art=String(r.artwork_url||'');if(art){try{const u=new URL(art,document.baseURI);if(['https:','http:'].includes(u.protocol)&&!u.username&&!u.password){const img=node('img');img.src=u.href;img.alt='';img.loading='lazy';card.append(img);}}catch{}}card.append(node('span','',r.title),node('small','',items.length>1?'+'+(items.length-1)+' releases':day(Date.parse(r.release_date))));card.title=items.map(x=>x.title+' · '+x.release_date).join('\n');rail.append(card);}
  }
  if(lineage&&state.songs.size){
   for(const g of group(dated,song)){
    stage.append(node('h3','',g.items[0].title||g.name),node('p','rx-note','First observed '+day(date(g.items[0]))+' · '+g.count+' generations · '+fmt(g.rating)+' / 5'));
    const branches=group(g.items,r=>known(r.variant_id)?String(r.variant_id):'Unlinked');
    for(const branch of branches){
     const lane=node('div','rx-lane'),name=node('div','rx-lane-name');name.append(node('strong','',branch.name==='Unlinked'?branch.name:'Variant '+branch.name),node('small','',branch.count+' · '+fmt(branch.rating)+' / 5'));const rail=node('div','rx-rail');
     const first=Math.max(0,scale(date(branch.items[0]))),last=Math.min(100,scale(date(branch.items.at(-1))));if(last>=first){const line=node('span','rx-branch');line.style.left=first+'%';line.style.width=Math.max(.3,last-first)+'%';rail.append(line);}
     const buckets=new Map();for(const r of branch.items.filter(r=>visible(date(r)))){const k=Math.min(47,Math.floor(scale(date(r))*48/100));if(!buckets.has(k))buckets.set(k,[]);buckets.get(k).push(r);}
     for(const items of buckets.values()){const r=items[0],marker=btn(items.length>1?String(items.length):'',()=>showGroup(items),'rx-dot');marker.style.left=scale(date(r))+'%';const rating=stats(items).rating;marker.style.background=valid(rating)?'hsl('+rating*24+' 65% 55%)':'#82909c';marker.title=items.length+' generation(s) · '+tick(date(r))+' · '+fmt(rating)+' / 5';marker.setAttribute('aria-label',marker.title);if(items.some(x=>x.published))marker.classList.add('rx-published');if(items.length>1)marker.classList.add('rx-cluster');rail.append(marker);}
     lane.append(name,rail);stage.append(lane);
     const caps=group(branch.items,r=>canonical('version',r.version)).sort((a,b)=>b.count-a.count);if(caps.length)stage.append(node('p','rx-caption-split',caps.slice(0,8).map(c=>c.name+' '+c.count).join(' · ')));
    }
   }
  }else{
   const count=36,bins=Array.from({length:count},()=>[]);for(const r of dated.filter(r=>visible(date(r))))bins[Math.min(count-1,Math.floor((date(r)-start)/span*count))].push(r);
   const chart=node('div','rx-histogram'),peak=Math.max(1,...bins.map(b=>b.length));bins.forEach((set,i)=>{const b=btn('',()=>{if(span>60000)setView(span/4,start+span*(i+.5)/count);else if(set.length)showGroup(set);},'rx-bin');const s=stats(set);b.style.height=Math.max(2,100*set.length/peak)+'%';b.style.background=valid(s.rating)?'hsl('+s.rating*24+' 55% 46%)':'#687685';b.title=tick(start+span*i/count)+' · '+set.length+' generations · '+fmt(s.rating)+' / 5';b.setAttribute('aria-label',b.title);chart.append(b);});stage.append(chart);
  }
  }
  panel.append(inspector,node('p','rx-note','Zoom with + / −, the slider or Ctrl + wheel. Colour represents mean rating; gold outlines indicate published generations. '+dated.filter(r=>visible(date(r))).length+' generations and '+releases.filter(r=>visible(Date.parse(r.release_date))).length+' dated releases in view.'));
  layout.append(panel);
 }
 function captionComparison(){
  const p=section('Official vs custom — matched lyric variants','Each linked lyric variant contributes equally, and must have ratings from both sources. Other parameters can still differ.');
  const result=pairedCaptionStats(rows);chartRows.push({chart:'Matched lyric variants',category:'Official vs Custom',...result});if(!result.variants)p.append(node('p','rx-note','No lyric variants have rated recordings from both caption sources.'));
  else{const cards=node('div','rx-kpis');for(const [key,value] of [['Matched variants',result.variants],['Official',fmt(result.official)+' / 5 · '+result.officialCount+' takes'],['Custom',fmt(result.custom)+' / 5 · '+result.customCount+' takes'],['Custom − official',fmt(result.difference)+' points']]){const card=node('div','rx-stat');card.append(node('span','',key),node('strong','',String(value)));cards.append(card);}p.append(cards);}
  layout.append(p);
 }
 function reviewDimensions(){
  const p=section('Four review scores','Each dimension is averaged separately over its available ratings.');
  const b=node('div','rx-bars');for(const [key,label] of [['audio_quality','Audio quality'],['composition','Composition'],['consistency','Consistency'],['realism','Realism']]){
   const measured=rows.map(r=>r.review_metrics?.[key]).filter(valid),v=mean(measured);chartRows.push({chart:'Four review scores',category:label,measure:'rating',value:v,rated:measured.length});const row=node('div','rx-bar'),track=node('span','rx-bar-track'),fill=node('span','rx-bar-fill');fill.style.width=(valid(v)?v*20:0)+'%';track.append(fill);row.append(node('span','',label),track,node('strong','',fmt(v)),node('small','',measured.length+' samples'));b.append(row);
  }p.append(b);layout.append(p);
 }
 function scatter(){
  const p=section('Quality versus cost','Each GPU is a point. Right means more expensive; higher means better rated. Click a point to filter. Only priced and rated GPUs are shown.');
  const groups=group(rows,r=>values(r,'gpu_name')).filter(g=>g.priced>=state.minimum&&g.rated>=state.minimum&&valid(g.cost)&&valid(g.rating)),peak=Math.max(.001,...groups.map(g=>g.cost));
  const chart=node('div','rx-scatter');
  for(const g of groups){const b=btn(String(g.name),()=>toggle('gpu_name',g.name),'rx-point');b.style.left=(4+89*g.cost/peak)+'%';b.style.bottom=(5+85*g.rating/5)+'%';b.title=g.name+' · $'+g.cost.toFixed(3)+' / min · '+fmt(g.rating)+' / 5 · '+g.priced+' priced, '+g.rated+' rated';chart.append(b);}
  if(!groups.length)chart.append(node('p','rx-note','No sufficiently measured GPUs.'));
  p.append(chart,node('p','rx-note','$0 — $'+peak.toFixed(3)+' per minute of audio · 0–5 rating'));layout.append(p);
 }
 function matrix(){
  const p=section('Sampler × scheduler','Choose a pair to isolate it. Unmeasured pairings stay blank.');
  const gs=group(rows,r=>{const a=values(r,'sampler'),b=values(r,'scheduler');return a&&b?a+' / '+b:null;}).filter(g=>valid(g[metric])&&sample(g)>=state.minimum);
  for(const g of gs)chart('Sampler × scheduler',g.name,g);
  const grid=node('div','rx-matrix');const max=metric==='rating'?5:Math.max(1,...gs.map(g=>g[metric]));
  const samplers=[...new Set(gs.map(g=>g.name.split(' / ')[0]))].sort(),schedulers=[...new Set(gs.map(g=>g.name.split(' / ')[1]))].sort(), lookup=new Map(gs.map(g=>[g.name,g]));
  for(const sampler of samplers){
   const row=node('div','rx-matrix-row');row.append(node('strong','rx-matrix-row-title',sampler));
   for(const scheduler of schedulers){const g=lookup.get(sampler+' / '+scheduler);if(!g)continue;const b=btn('',()=>{state.filters.set('sampler',sampler);state.filters.set('scheduler',scheduler);again();},'rx-cell');b.style.setProperty('--strength',String(Math.max(.08,g[metric]/max)));b.append(node('small','',scheduler),node('strong','',display(g[metric])),node('small','',sample(g)+' samples'));row.append(b);}grid.append(row);
  }
  p.append(grid);
  const coverage=group(rows,r=>{const a=values(r,'sampler'),b=values(r,'scheduler');return a&&b?a+' / '+b:null;});
  const observed=new Map(coverage.map(g=>[g.name,g])),sa=[...new Set(coverage.map(g=>g.name.split(' / ')[0]))],sc=[...new Set(coverage.map(g=>g.name.split(' / ')[1]))];
  const gaps=[];for(const a of sa)for(const b of sc){const g=observed.get(a+' / '+b);if(!g||g.rated<5)gaps.push({a,b,count:g?.count||0,rated:g?.rated||0});}
  if(options.exportable)for(const g of gaps)chartRows.push({chart:'Under-tested sampler / scheduler pairs',category:g.a+' / '+g.b,sampler:g.a,scheduler:g.b,count:g.count,rated:g.rated});
  if(gaps.length){const panel=section('Under-tested sampler / scheduler pairs','Fewer than five rated recordings in the current selection. Unobserved pairs are not evidence of worker compatibility.');const list=node('div','rx-records');for(const g of gaps.sort((a,b)=>a.rated-b.rated||a.count-b.count).slice(0,24)){const card=node('div','rx-record');card.append(node('strong','',g.a+' / '+g.b),node('small','',g.count+' observed · '+g.rated+' rated'));if(g.count)card.append(btn('Inspect evidence',()=>{state.filters.set('sampler',g.a);state.filters.set('scheduler',g.b);again();}));list.append(card);}panel.append(list);layout.append(panel);}
  if(!gs.length)p.append(node('p','rx-note','No measured combinations.'));layout.append(p);
 }
 function records(){const p=section('Recordings','Search using the page filters. Select a recording for its details.');const list=node('div','rx-records');for(const r of [...rows].sort((a,b)=>chronological(a,b,options.order||state.order)).slice(0,state.recordLimit)){const card=node('div','rx-record');card.append(node('strong','',r.title||'Untitled'),node('span','',[r.cluster,r.version].filter(known).join(' / ')),node('small','',(date(r)!=null?day(date(r)):'Date unavailable')+' · '+fmt(score(r))+' / 5'));if(options.openRecord){const inspect=btn('Inspect',()=>options.openRecord(r));inspect.dataset.record=r.id;card.append(inspect);}else card.append(node('small','',[canonical('model',r.model),canonical('gpu_name',r.gpu_name)].filter(Boolean).join(' · ')));list.append(card);}if(!rows.length)p.append(node('p','rx-note','No recordings match these filters.'));p.append(list);if(rows.length>state.recordLimit)p.append(btn('Show '+Math.min(30,rows.length-state.recordLimit)+' more',()=>{state.recordLimit+=30;again();}));layout.append(p);}
 switch(view){
 case 'overview':timeline(false);bars('Genre roots','cluster');bars('Caption source','caption_source',v=>v==='sample'?'Official':'Custom');reviewDimensions();break;
 case 'hardware':scatter();bars('GPU comparison','gpu_name');break;
 case 'parameters':for(const [title,key] of [['Model family','model'],['Diffusion checkpoint','dit'],['Text encoder','text_encoder'],['VAE','vae'],['Steps','sampler_steps'],['Sampler CFG','sampler_cfg'],['Encoder CFG','encoder_cfg'],['Top K','top_k']])bars(title,key);break;
 case 'sampler':matrix();bars('Sampler','sampler');bars('Scheduler','scheduler');break;
 case 'ratings':bars('Rating distribution','ratingBin',v=>v+' / 5','count');bars('Genre performance','cluster');reviewDimensions();break;
 case 'captions':captionComparison();bars('Caption components','components');bars('Official sample affinity','affinity',v=>v+'–'+(v+10)+'%');break;
 case 'timeline':timeline(true);break;
 case 'archive':records();break;
 }
 wrap.append(node('p','rx-note','Unknown or unresolved values are excluded only from the corresponding comparison. Overall totals retain those recordings. Observational comparisons are not evidence of causation.'));
 root.replaceChildren(wrap);
}
global.GBRResearchExplorer={canonical,group,stats,render,date,ranges,inRange,chronological,pairedCaptionStats,exportData:root=>exportsByRoot.get(root),reset:root=>{states.delete(root);exportsByRoot.delete(root);}};
})(globalThis);
