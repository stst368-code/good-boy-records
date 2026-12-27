import '/static/generation-labels.js';
import {exportDialog} from './data-export.js';
import {browserState} from './browser-state.js';
import './research-explorer.js';
const labels=globalThis.GBRGenerationLabels;
import {initPlayground} from './research-playground.js';
const el=(tag,text,cls)=>{const node=document.createElement(tag);if(text!=null)node.textContent=text;if(cls)node.className=cls;return node;};
const finite=value=>typeof value==='number'&&Number.isFinite(value);
const explorer=globalThis.GBRResearchExplorer;
export function initResearch({root,send,toast}){
 let loadError='',data=null,account=null,active='Overview',sortRows=[],request=0,loading=false,complete=false,visible=false,resumeCursor='',loadedPages=0,changeVersion=0,changeLoading=false,lastChangeCheck=0;
 const playground=initPlayground({send,toast});
 const header=el('header',null,'research-header'),title=el('h1','Research');
 const exportButton=el('button','Export data');exportButton.type='button';
 let preferences=null,accountKey=null;
 const controls=el('div',null,'research-controls'),refresh=el('button','Refresh D1 data'),publish=el('button','Publish public snapshot','primary'),state=el('span','', 'subtle');
 const backfillState=el('span','','subtle'),backfillButton=el('button','Pause historical backfill');
 let backfill=null,backfillChecking=false,lastBackfillCheck=0;
 controls.append(refresh,publish,state,backfillState,backfillButton);header.append(title,exportButton,controls);
 backfillButton.hidden=true;
 function paintBackfill(){
  const running=backfill?.state==='running',paused=backfill?.state==='paused';
  backfillButton.hidden=account?.role!=='owner'||!running&&!paused;
  backfillButton.textContent=paused?'Resume historical backfill':'Pause historical backfill';
  backfillState.textContent=backfill?.state==='complete'
   ?'Historical cache verified · '+(backfill.validation?.eligible??backfill.processed)+' recordings'
   :backfill?.state==='pending'?'Historical backfill pending'
   :backfill?'Historical backfill '+(paused?'paused':backfill.retry_at>Date.now()/1000?'retry scheduled':'running')+' · '+backfill.processed+' / '+backfill.target_count+' identities processed':'';
  publish.disabled=!complete||account?.role!=='owner'||backfill?.state!=='complete';
 }
 async function checkBackfill(){
  if(backfillChecking||Date.now()-lastBackfillCheck<15000)return;
  backfillChecking=true;lastBackfillCheck=Date.now();
  try{backfill=await send('/research/backfill');paintBackfill();}
  catch(error){backfillState.textContent='Historical backfill status unavailable';}
  finally{backfillChecking=false;}
 }
 backfillButton.onclick=async()=>{
  backfillButton.disabled=true;
  try{backfill=await send('/research/backfill',{action:backfill.state==='paused'?'resume':'pause'});paintBackfill();}
  catch(error){toast(error.message);}
  finally{backfillButton.disabled=false;}
 };
 const filters=el('div',null,'research-controls'),rootFilter=el('select'),age=el('select'),order=el('select'),search=el('input'),review=el('select');
 for(const [v,l] of explorer.ranges)age.add(new Option(l,v));order.add(new Option('Newest','new'));order.add(new Option('Oldest','old'));search.type='search';search.placeholder='Find song, genre, model or GPU';
 rootFilter.setAttribute('aria-label','Genre root');age.setAttribute('aria-label','Date range');order.setAttribute('aria-label','Chronological order');search.setAttribute('aria-label','Search recordings');
 review.append(new Option('All recordings',''),new Option('Rated','rated'),new Option('Unrated','unrated'),new Option('Published','published'));
 filters.append(rootFilter,age,order,review,search);
 const tabs=el('nav',null,'research-tabs'),body=el('div',null,'research-body');
 const names=['Overview','Hardware & cost','Models & parameters','Sampler & scheduler','Ratings','Caption components','Song lineage','Recordings','Playground'];
 for(const name of names){const button=el('button',name);button.onclick=()=>{if(active!==name)playground.close();active=name;savePreferences();paint();if(name!=='Playground'){if(!complete&&!loading)void load();else if(complete)void refreshChanges();}};tabs.append(button);}
 root.replaceChildren(header,filters,tabs,body);
 const browseFields={root:rootFilter,age,order,review,search};
 for(const [key,input] of Object.entries(browseFields))input.id='research-filter-'+key;
 function savePreferences(){preferences?.saveFields(Object.keys(browseFields),k=>browseFields[k]);preferences?.write({active});}
 [rootFilter,age,order,review,search].forEach(input=>input.addEventListener(input===search?'input':'change',()=>{savePreferences();paint();}));
 exportButton.onclick=()=>{
  try{
   let datasets;
   if(active==='Playground'){const p=playground.exportData();datasets=[{id:'playground-candidates',label:'All matching candidate recordings',rows:async()=>p.candidates},{id:'playground-comparison',label:'Selected comparison recordings and measured analysis',rows:async()=>p.selected}];}
   else{if(!complete||loading)throw Error('Wait for the complete Research dataset to load before exporting.');const snapshot=explorer.exportData(body);if(!snapshot)throw Error('Research data is unavailable.');
    const slug=active.toLowerCase().replace(/[^a-z0-9]+/g,'-');
    datasets=[{id:'research-'+slug,label:'Recording-level data (all matching)',rows:async()=>snapshot.recordings}];
    if(snapshot.charts.length)datasets.push({id:'research-'+slug+'-charts',label:'Chart summaries (all matching categories)',rows:async()=>snapshot.charts});
    if(active==='Caption components')datasets.push({id:'research-caption-component-membership',label:'Recording × caption component (one row per component)',rows:async()=>snapshot.recordings.flatMap(r=>(r.components||[]).map(component=>({audio_id:r.id,generation_id:r.generation_id,song_id:r.song_id,variant_id:r.variant_id,cluster:r.cluster,caption_source:r.caption_source,quality_score:r.quality_score,component})))});
    if(snapshot.releases.length)datasets.push({id:'research-'+slug+'-releases',label:'Release timeline events',rows:async()=>snapshot.releases});
   }
   exportDialog({title:'Export '+active,datasets,toast});
  }catch(e){toast(e.message);}
 };
 function selected(){
  const q=search.value.trim().toLowerCase();return (data?.generations||[]).filter(r=>
   (!rootFilter.value||r.cluster===rootFilter.value)&&explorer.inRange(explorer.date(r),age.value)&&
   (!review.value||review.value==='rated'&&finite(r.quality_score)||review.value==='unrated'&&!finite(r.quality_score)||review.value==='rejected'&&r.publishing_status==='rejected'||review.value==='published'&&r.published)&&
   (!q||[r.title,r.cluster,r.version,r.model,r.dit,r.text_encoder,r.gpu_name,r.sampler,r.scheduler].some(x=>String(x||'').toLowerCase().includes(q))));
 }
 function paint(){
  for(const btn of tabs.children)btn.toggleAttribute('aria-current',btn.textContent===active);
  const isPlayground=active==='Playground';
  controls.hidden=filters.hidden=isPlayground;
  if(isPlayground){if(!body.contains(playground.root))body.replaceChildren(playground.root);void playground.open();return;}
  if(!data){body.replaceChildren(el('p',loadError||'Loading research data…','subtle'));return;}
  const views={'Overview':'overview','Hardware & cost':'hardware','Models & parameters':'parameters','Sampler & scheduler':'sampler','Ratings':'ratings','Caption components':'captions','Song lineage':'timeline','Recordings':'archive'};
  const recordings=selected(),hashes=new Set(recordings.map(r=>String(r.audio_hash||'').slice(0,16)).filter(Boolean));
  const filtered=!!(rootFilter.value||review.value||search.value.trim());
  const releases=(data.releases||[]).filter(r=>explorer.inRange(Date.parse(r.release_date),age.value)&&(!filtered||hashes.has(r.hash)));
  explorer.render(body,recordings,views[active],{externalDates:true,exportable:true,filterKey:[rootFilter.value,review.value,search.value,age.value].join('|'),order:order.value,releases});
  if(!complete)body.prepend(el('p','Partial results · more recordings are loading.','subtle'));
 }
 function updateDerived(next){
  next.count=next.generations.length;next.review_count=next.generations.reduce((n,r)=>n+(r.review_count||0),0);next.hidden_count=next.generations.filter(r=>r.hidden).length;
  const counts=new Map();for(const r of [...next.generations].sort((a,b)=>String(a.generation_timestamp||'').localeCompare(String(b.generation_timestamp||''))||a.id.localeCompare(b.id))){r.lineage={};for(const [k,v] of Object.entries({overall:'all',song:r.song_id,variant:r.song_id+'|'+r.variant_id,cluster:r.cluster,style:r.cluster+'|'+r.version})){if(v==null)continue;const key=k+'|'+v,n=(counts.get(key)||0)+1;counts.set(key,n);r.lineage[k]=n;}}
 }
 async function refreshChanges(force=false){
  if(visible)void checkBackfill();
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
  void checkBackfill();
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
    if(++loadedPages===1||loadedPages%16===0) {if(active!=='Playground')paint();}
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
  finally{if(token===request){loading=false;refresh.disabled=false;paintBackfill();}}
 }
 refresh.onclick=()=>load(true);
 publish.onclick=async()=>{
  const publicCount=data.generations.filter(r=>!r.hidden).length,previous=data.published_snapshot?.recordings||0;
  const smaller=publicCount<previous;
  if(!confirm(smaller?`D1 has only ${publicCount} public-eligible recordings versus ${previous} previously published. Publishing will replace that snapshot. Continue?`:'Publish the complete D1 research snapshot to the public GBR site? Hidden recordings and raw lyrics/captions are excluded.'))return;
  publish.disabled=true;state.textContent='Publishing verified research snapshot…';
  try{const result=await send('/research/publish',{allow_smaller:smaller});toast('Published '+result.recordings+' recordings');await load(true);}
  catch(error){state.textContent=error.message;toast(error.message);}finally{paintBackfill();}
 };
 function setAccount(session){account=session;const key=session.username||session.login;if(key===accountKey)return;accountKey=key;preferences=browserState('research',session);playground.setPreferences(browserState('playground',session),key);preferences.restoreFields(Object.keys(browseFields),k=>browseFields[k],{dynamic:['root']});const saved=preferences.read().active;if(names.includes(saved))active=saved;}
 return {open(session){setAccount(session);visible=true;publish.hidden=session.role!=='owner';void checkBackfill();paint();if(active!=='Playground'){if(!complete&&!loading)return load();if(complete)return refreshChanges();}},
 async openRecording(session,record){setAccount(session);visible=true;active='Playground';savePreferences();paint();await playground.openRecording(record);},
 close(){visible=false;playground.close();},
 reset(){visible=false;accountKey=null;preferences=null;explorer.reset(body);playground.reset();data=null;backfill=null;lastBackfillCheck=0;backfillState.textContent='';backfillButton.hidden=true;resumeCursor='';loadedPages=0;changeVersion=0;lastChangeCheck=0;complete=false;active='Playground';++request;loading=false;}};
}
