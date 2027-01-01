import {exportDialog} from './data-export.js';
import {browserState} from './browser-state.js';
import {renderMatrix} from '/static/catalogue-table.js';
import '/static/generation-labels.js';
const names=globalThis.GBRGenerationLabels;
import {showDownloads} from '/static/track-downloads.js';
import {REVIEW_SCORES as SCORES} from '/static/review-ratings.js';
const el=(tag,cls,text)=>{const n=document.createElement(tag);if(cls)n.className=cls;if(text!=null)n.textContent=text;return n;};
const time=s=>Math.floor((s||0)/60)+':'+String(Math.floor((s||0)%60)).padStart(2,'0');
const state=r=>r.publication_status==='published'?'published':r.publication_status==='selected'?'approved':r.publication_status==='withdrawn'?'withdrawn':r.review||r.fully_rated?'reviewed':'unreviewed';
const average=r=>r.review&&SCORES.every(([k])=>Number.isFinite(r.review[k]))?SCORES.reduce((a,[k])=>a+r.review[k],0)/4:null;
export function initLibrary({send,toast,openPreparation,remix,openResearch}){
 const root=document.getElementById('cloudLibrary'),q=id=>document.getElementById(id);
 root.innerHTML=`<header class="library-heading"><h1>Library</h1><div class="actions"><button id="libRecordings" aria-pressed="true">Recordings</button><button id="libExceptions" aria-pressed="false">Exceptions</button><button id="libRefresh">Refresh</button><button id="libWebsite">Website releases</button><button id="libExport">Export data</button></div></header>
 <div class="library-filters"><label>Track / style / UID<input type="search" id="libSearch" placeholder="Search library"></label><label>Variant<select id="libVariant"><option value="">All variants</option></select></label><label>Root<select id="libRoot"><option value="">All roots</option></select></label><label>Status<select id="libState"><option value="">All statuses</option><option value="reviewed">Reviewed reference</option><option value="unreviewed">Unreviewed</option><option value="pending">Pending release (all)</option><option value="approved">Approved for release</option><option value="withdrawn">Withdrawn</option><option value="published">Published (Studio record)</option><option value="label">Label recommendations</option></select></label><label>Date range<select id="libAge"><option value="">All time</option><option value="1">Last 24 hours</option><option value="7">Last 7 days</option><option value="30">Last 30 days</option><option value="90">Last 90 days</option><option value="365">Last year</option></select></label><label>Order<select id="libSort"><option value="title">Track A–Z</option><option value="title-desc">Track Z–A</option><option value="new">Newest generated</option><option value="modified">Last modified</option><option value="old">Oldest</option><option value="score">Highest score</option></select></label>
 <div class="library-score-filter"><label>Minimum <output id="libMinValue">0</output><input id="libMin" aria-label="Minimum average rating" type="range" min="0" max="5" step=".25" value="0"></label><label>Maximum <output id="libMaxValue">5</output><input id="libMax" aria-label="Maximum average rating" type="range" min="0" max="5" step=".25" value="5"></label></div><label class="library-check"><input id="libUnrated" type="checkbox" checked> Include unrated</label><label>Bookmarks<select id="libBookmarks"><option value="any">All recordings</option><option value="all">All users’ bookmarks</option><option value="mine">My bookmarks</option></select></label></div>
 <div class="library-actions"><strong id="libCount"></strong><button id="libAll">Select loaded</button><button id="libClear">Clear selection</button><button id="libRemixSelected" disabled>Remix selected</button><button data-bulk="unflagged">Remove publish flags</button><button data-bulk="approved">Approve selected</button><button id="libUndo" disabled>Undo last action / batch</button><output id="libStatus" role="status"></output></div>
 <div id="libPlayer" class="library-player" hidden><button id="libPlay">Play</button><div><strong id="libNow"></strong><div class="library-wave"><canvas id="libWave"></canvas><input id="libSeek" type="range" min="0" max="1" step=".01" aria-label="Playback position"></div></div><output id="libTime">0:00</output></div><div id="libResults"></div><button id="libMore" type="button" hidden>Load more recordings</button><section id="libExceptionPage" class="library-exceptions" hidden>
 <div class="exception-toolbar"><label>Find track or issue<input type="search" id="exceptionSearch" placeholder="e.g. dont get lost"></label><label>Issue<select id="exceptionFilter"><option value="">All issues</option></select></label><button id="exceptionSelect">Select visible</button><button id="exceptionClear">Clear selection</button><output id="exceptionCount"></output></div>
 <div class="exception-toolbar"><label>Find target song<input type="search" id="exceptionTargetSearch" placeholder="Filter target variants"></label><label>Assign parent<select id="exceptionParent"><option value="">Keep existing parent</option></select></label><label>Assign variant<select id="exceptionVariant"><option value="">Keep existing assignment</option></select></label><label>Assign caption<select id="exceptionCaption"><option value="">Keep existing caption</option></select></label><button class="primary" id="exceptionApply">Apply to selected</button><button id="exceptionMatches">Apply exact caption matches</button><button id="exceptionRepairCaptions">Repair caption links</button><button id="exceptionStopRepair" hidden>Stop repair</button><button id="exceptionRecover">Recover original lyrics and captions</button></div>
 <p id="exceptionStatus" role="status"></p><div id="exceptionDuplicateParents" hidden></div><div id="exceptionRows"></div></section>`;
 const expanded=new Set(),detailsCache=new Map(),exceptionExpanded=new Set();
 const normalizeSearch=value=>String(value||'').normalize('NFKD').toLowerCase().replace(/[\u0300-\u036f]/g,'').replace(/[’']/g,'').replace(/[-_]+/g,' ').replace(/\s+/g,' ').trim();
 const dateTime=value=>{const d=new Date(value);return Number.isFinite(d.getTime())?d.toLocaleString('en-GB',{dateStyle:'medium',timeStyle:'medium'}):value||'Date unavailable';};
 let account,exceptionMode=false,exceptionData=null,exceptionVisible=[],exceptionSelected=new Set(),exceptionBusy=false;
 let rows=[],visible=[],selection=new Map(),stack=[],ticket=0,playing=null,busy=false,wave=null,storageKey=null;
 let remixLoading=false,loaded=false,indexed=false,loadCursor=null,scrollPosition=0,loadingPage=false,filterTimer=null,preferences=null,facetsReady=false,filterKey=null;
 const exceptionFilterIds=['exceptionSearch','exceptionFilter'];
 const filterIds=['libSearch','libVariant','libRoot','libState','libAge','libSort','libMin','libMax','libUnrated','libBookmarks'];
 const remember=()=>{try{if(storageKey)localStorage.setItem(storageKey,JSON.stringify(stack));}catch{}};
 const audio=new Audio();audio.preload='metadata';
 const status=q('libStatus'),path=r=>'/collaboration/takes/'+encodeURIComponent(r.generation_id);
 function options(id,values){const node=q(id),old=node.value;node.replaceChildren(new Option(id==='libRoot'?'All roots':'All variants',''),...values.map(v=>new Option(v,v)));if(old&&!values.includes(old))node.add(new Option(old+' (no longer listed)',old));node.value=old;}
 function buttons(){q('libCount').textContent=rows.length+' matching recordings loaded'+(loaded?'':' · more available')+' · '+selection.size+' selected';q('libUndo').disabled=busy||!stack.length;q('libRemixSelected').disabled=busy||remixLoading||!selection.size;root.querySelectorAll('[data-bulk]').forEach(b=>b.disabled=busy||!selection.size);}
 const labels={model:'Model',dit:'DiT checkpoint',text_encoder:'Text encoder',vae:'VAE',duration:'Target duration (s)',sampler_steps:'Steps',encoder_cfg:'Encoder CFG',top_k:'Top K',sampler_cfg:'Sampler CFG',encoder_seed:'Encoder seed',sampler_seed:'Sampler seed',sampler:'Sampler',scheduler:'Scheduler',gpu_name:'GPU',usable_vram_bytes:'Usable VRAM',vram_total:'VRAM',ram_total_bytes:'RAM',execution_mode:'Execution',revision:'Model revision',checkpoint_sha256:'Checkpoint hashes'};
 const display=v=>v==null||v===''?'Not recorded':typeof v==='object'?JSON.stringify(v):String(v);
 function detailTable(title,values){
  const section=el('section','library-detail-section'),list=el('dl','library-detail-values');section.append(el('h3','',title),list);
  for(const [key,value] of Object.entries(values)){list.append(el('dt','',labels[key]||key.replaceAll('_',' ')),el('dd','',key.endsWith('_bytes')&&typeof value==='number'?(value/1024**3).toFixed(1)+' GiB':display(names.field(key,value))));}
  return section;
 }
 async function details(r){
  if(!detailsCache.has(r.generation_id)){
   const promise=send(path(r)+'/generation-settings').catch(e=>{detailsCache.delete(r.generation_id);throw e;});
   detailsCache.set(r.generation_id,promise);
  }return detailsCache.get(r.generation_id);
 }
 async function showDetails(r,panel){
  panel.replaceChildren(el('p','subtle','Loading generation details…'));
  try{
   const data=await details(r);if(!panel.isConnected)return;
   const caption=el('section','library-detail-caption');caption.append(el('h3','','Caption'),el('pre','',data.caption||'Caption not recorded'));
   const values={};for(const key of ['model','dit','text_encoder','vae','duration','sampler_steps','sampler','scheduler','encoder_cfg','top_k','sampler_cfg','encoder_seed','sampler_seed'])values[key]=data.parameters[key];
   const hardware={gpu_name:data.hardware.gpu_name,execution_mode:data.execution_mode};
   for(const key of ['usable_vram_bytes','vram_total','cpu','ram_total_bytes','gpu_count','gpu_uuid'])if(data.hardware[key]!=null)hardware[key]=data.hardware[key];
   const columns=el('div','library-detail-column');columns.append(detailTable('Generation parameters',values),detailTable('Hardware',hardware));
   if(Object.keys(data.models).length)columns.append(detailTable('Resolved models',data.models));
   if(Object.keys(data.environment).length)columns.append(detailTable('Software',data.environment));
   panel.replaceChildren(caption,columns);
   if(r.team_ratings?.length){const reviews=el('section','library-detail-caption');reviews.append(el('h3','','Recorded reviews'));for(const rating of r.team_ratings)reviews.append(el('p','subtle',rating.reviewer+' · '+SCORES.map(([k,label])=>label+' '+(rating[k]??'—')+'/5').join(' · ')+(rating.note?' · '+rating.note:'')));panel.append(reviews);}
   if(r.bookmark_reviewers?.length)panel.append(el('p','subtle','Bookmarked by '+r.bookmark_reviewers.join(', ')));
   if(data.warnings.length)panel.append(el('p','library-detail-warning',data.warnings.join(' ')));
  }catch(e){panel.replaceChildren(el('p','subtle',e.message));}
 }
 function paint(){
  q('libMinValue').textContent=q('libMin').value;q('libMaxValue').textContent=q('libMax').value;
  visible=rows;
  renderMatrix(q('libResults'),visible,{levels:q('libSort').value.startsWith('title')?[
   {key:r=>r.song_key,title:r=>r.title},{key:r=>r.variant_key,title:r=>r.variant_name||'Variant '+(r.variant_key||'1')}
  ]:[],leafClass:'library-grid',empty:'No recordings match these filters.',leaf:r=>{
    const card=el('article','library-take');card.dataset.id=r.generation_id;card.classList.toggle('current',playing===r);
    const top=el('div','library-take-top'),check=el('input');check.type='checkbox';check.checked=selection.has(r.generation_id);check.setAttribute('aria-label','Select '+r.title+' '+dateTime(r.created_at));check.onchange=()=>{check.checked?selection.set(r.generation_id,r):selection.delete(r.generation_id);buttons();};
    const play=el('button','library-play',playing===r&&!audio.paused?'Pause':'Play');play.onclick=()=>void playTrack(r);const bookmark=el('button','library-bookmark',r.bookmarked?'★':'☆');bookmark.setAttribute('aria-label','Bookmark '+r.title);bookmark.setAttribute('aria-pressed',String(!!r.bookmarked));bookmark.onclick=async()=>{
     bookmark.disabled=true;
     try{
      Object.assign(r,await send(path(r)+'/queue',{field:'bookmarked',enabled:!r.bookmarked,include_reviewers:true}));
      bookmark.textContent=r.bookmarked?'★':'☆';
      bookmark.setAttribute('aria-pressed',String(r.bookmarked));
      bookmark.title=!r.bookmarked&&r.bookmark_reviewers?.length?'Bookmarked by another reviewer':'';
      if(q('libBookmarks').value!=='any')void load();else if(!bookmark.isConnected)paint();
      else if(!panel.hidden)void showDetails(r,panel);
     }catch(e){toast(e.message);}finally{bookmark.disabled=false;}
    };
    const title=el('div','library-take-title');title.append(el('strong','',r.title+' · '+(r.style||'Caption not recorded')),el('small','',[r.variant_name||('Variant '+r.variant_key),'Generated '+dateTime(r.created_at),r.modified_at?'Modified '+dateTime(r.modified_at):'',time(r.duration),r.compressed_archive?'Opus archive':r.source_availability==='offline'?'Source offline':''].filter(Boolean).join(' · ')));
    const uid=el('button','library-generation-id',r.generation_id);uid.type='button';uid.title='Copy generation ID: '+r.generation_id;uid.setAttribute('aria-label',uid.title);uid.onclick=async()=>{try{await navigator.clipboard.writeText(r.generation_id);toast('Generation ID copied');}catch{const range=document.createRange();range.selectNodeContents(uid);const selection=window.getSelection();selection.removeAllRanges();selection.addRange(range);}};title.append(uid);
    const download=el('button','','Download');download.onclick=()=>showDownloads(r.generation_id);top.append(check,play,title,bookmark,download);card.append(top);
    if(r.bookmark_reviewers?.length&&!r.bookmarked)bookmark.title='Bookmarked by another reviewer';
    const found=exceptionData?.issues.find(x=>x.generation_id===r.generation_id);
    const flags=found?.issues||[!r.parent_exists?'Missing parent song':'',!r.variant_exists?'Missing variant':'',(r.caption_linked===false||r.caption_linked===0||!r.caption_id)?'Caption not linked':'',r.artwork_unverified?'Published artwork missing or unverified':''].filter(Boolean);
    if(r.label_reviewers?.length&&!['published','withdrawn'].includes(r.publication_status)){const flagged=el('div','library-label-recommendation');flagged.append(el('small','','Flagged for label by '+r.label_reviewers.join(', ')));const handled=el('button','','Mark handled');handled.onclick=async()=>{handled.disabled=true;try{await send(path(r)+'/label-handled',{});r.label_reviewers=[];if(selection.has(r.generation_id))selection.get(r.generation_id).label_reviewers=[];if(q('libState').value==='label')await load();else paint();}catch(e){toast(e.message);handled.disabled=false;}};flagged.append(handled);card.append(flagged);}
    if(flags.length){const flag=el('button','library-issue',flags.join(' · '));flag.onclick=async()=>{await openExceptions();q('exceptionSearch').value=r.generation_id;paintExceptions();};card.append(flag);}
    const ratings=el('div','library-ratings'),draft={...r.review};const shorts=['Audio','Composition','Consistency','Realism'];
    const save=el('button','','Save ratings');save.disabled=true;
    SCORES.forEach(([key,label],i)=>{const wrap=el('label','',shorts[i]),select=el('select');select.setAttribute('aria-label',label);select.append(new Option('—',''),...Array.from({length:6},(_,i)=>new Option(String(i),String(i))));select.value=draft[key]??'';select.onchange=()=>{draft[key]=select.value===''?undefined:Number(select.value);save.disabled=!SCORES.every(([k])=>Number.isInteger(draft[k]));};wrap.append(select);ratings.append(wrap);});
    const avg=el('strong','library-average',average(r)===null?'Unrated':average(r).toFixed(2)+'/5');save.onclick=async()=>{save.disabled=true;try{const result=await send(path(r)+'/review',{...draft,note:r.review?.note||'',revision:r.review_revision});r.review=result.review;r.review_revision=result.revision;r.fully_rated=true;paint();if(q('libState').value||['score','modified'].includes(q('libSort').value)||q('libMin').value!=='0'||q('libMax').value!=='5'||!q('libUnrated').checked)void load();}catch(e){toast(e.message);save.disabled=false;}};ratings.append(avg,save);card.append(ratings);
    const bar=el('div','library-state');for(const [key,label] of [['unflagged','Unflagged'],['approved','Pending release'],['published','Published']]){const b=el('button','',label);b.setAttribute('aria-pressed',String((key==='unflagged'?['reviewed','unreviewed'].includes(state(r)):state(r)===key)));b.disabled=busy||(key==='unflagged'?['reviewed','unreviewed'].includes(state(r)):state(r)===key)||(key!=='unflagged'&&!r.fully_rated&&!['approved','published'].includes(state(r)));if(b.disabled&&key!=='unflagged'&&!r.fully_rated)b.title='Save all four ratings before approving';b.onclick=()=>void change([r],key);bar.append(b);}
    const note=el('small','library-state-note',state(r)==='reviewed'?(r.publish_pending?'Flagged · awaiting full review':'Reviewed · no decision'):state(r)==='unreviewed'?(r.publish_pending?'Flagged · awaiting full review':'Awaiting review'):state(r)==='published'?'Studio marked published · verify in Releases':state(r)==='approved'?'Pending release · preparation queue':state(r)==='withdrawn'?'Withdrawn':r.publish_pending?'Flagged · awaiting full review':'Rejected');
    const prep=el('button','',state(r)==='published'?'Edit release':'Prepare');prep.disabled=!['published','approved'].includes(state(r));prep.onclick=async()=>{try{if(!r.source_ready){const v=await send(path(r)+'/stage',{});if(v.state!=='ready'){toast('Source transfer queued; reopen when ready.');return;}}await openPreparation(state(r)==='published'?{published:r.generation_id}:{recording:r.generation_id});}catch(e){toast(e.message);}};bar.append(prep);card.append(bar,note);
    const actions=el('div','library-detail-actions'),toggle=el('button','','Generation details'),remixButton=el('button','','Remix'),panel=el('div','library-generation-details');
    panel.hidden=!expanded.has(r.generation_id);toggle.setAttribute('aria-expanded',String(!panel.hidden));card.classList.toggle('expanded',!panel.hidden);
    toggle.onclick=()=>{panel.hidden=!panel.hidden;toggle.setAttribute('aria-expanded',String(!panel.hidden));card.classList.toggle('expanded',!panel.hidden);if(panel.hidden)expanded.delete(r.generation_id);else{expanded.add(r.generation_id);void showDetails(r,panel);}};
    remixButton.onclick=async()=>{remixButton.disabled=true;try{await remixRows([r]);}finally{remixButton.disabled=false;}};
    actions.append(toggle,remixButton);if(openResearch){const compare=el('button','','Compare');compare.onclick=()=>openResearch(r).catch(e=>toast(e.message));actions.append(compare);}card.append(actions,panel);if(!panel.hidden)void showDetails(r,panel);return card;
  }});buttons();
 }
 function draw(){const canvas=q('libWave'),w=canvas.clientWidth,h=canvas.clientHeight;if(!w||!h)return;canvas.width=w;canvas.height=h;const ctx=canvas.getContext('2d');ctx.fillStyle='#162630';ctx.fillRect(0,0,w,h);const peaks=wave?.peaks||[];ctx.fillStyle='#77becb';for(let i=0;i<w&&peaks.length;i++){const p=peaks[Math.min(peaks.length-1,Math.floor(i/w*peaks.length))],v=Array.isArray(p)?Math.max(0,...p.flat().map(Math.abs)):Math.abs(p);ctx.fillRect(i,h/2-v*h/2,1,Math.max(1,v*h));} }
 async function playTrack(r){if(playing?.generation_id===r.generation_id){audio.paused?await audio.play().catch(e=>toast(e.message)):audio.pause();return;}playing=r;wave=null;q('libPlayer').hidden=false;q('libNow').textContent=r.title+' · Variant '+r.variant_key;audio.src='/api'+path(r)+'/audio';draw();if(!exceptionMode)paint();audio.play().catch(e=>toast('Audio unavailable: '+e.message));try{const data=await send(path(r)+'/waveform');if(playing===r){wave=data;draw();}}catch{}}
 q('libPlay').onclick=()=>playing&&playTrack(playing);q('libSeek').oninput=()=>{if(Number.isFinite(audio.duration))audio.currentTime=Number(q('libSeek').value);};
 audio.ontimeupdate=audio.onloadedmetadata=()=>{q('libSeek').max=Number.isFinite(audio.duration)?audio.duration:1;q('libSeek').value=audio.currentTime;q('libTime').textContent=time(audio.currentTime)+' / '+time(audio.duration);};
 for(const event of ['play','pause','ended'])audio.addEventListener(event,()=>{q('libPlay').textContent=audio.paused?'Play':'Pause';if(playing){const b=q('libResults').querySelector('[data-id="'+CSS.escape(playing.generation_id)+'"] .library-play');if(b)b.textContent=audio.paused?'Play':'Pause';for(const p of root.querySelectorAll('.exception-play'))p.textContent=p.dataset.recording===playing.generation_id&&!audio.paused?'Pause':'Play';}});
 async function remixRows(items){
  if(remixLoading||!items.length)return;
  remixLoading=true;buttons();const request=ticket;
  try{
   const data=[];
   for(const [i,r] of items.entries()){
    status.textContent='Loading remix '+(i+1)+' / '+items.length;
    data.push(await details(r));
    if(root.hidden||request!==ticket)return;
   }
   status.textContent='';await remix(data);
  }catch(e){status.textContent=e.message;toast(e.message);}
  finally{remixLoading=false;buttons();}
 }
 q('libRemixSelected').onclick=()=>remixRows([...selection.values()]);
 function filters(){
  return new URLSearchParams({queue:'all',library:'true',paged:'true',search:q('libSearch').value,variant:q('libVariant').value,root:q('libRoot').value,status:q('libState').value,age:q('libAge').value,order:q('libSort').value,min:q('libMin').value,max:q('libMax').value,unrated:String(q('libUnrated').checked),bookmarks:q('libBookmarks').value});
 }
 async function load({resume=false}={}){
  const params=filters(),key=params.toString();
  if(!resume||filterKey!==key){rows=[];loadCursor=null;loaded=false;filterKey=key;loadingPage=false;paint();}
  if(loadingPage||loaded||root.hidden||exceptionMode)return;
  const request=++ticket;loadingPage=true;status.textContent='Loading recordings…';q('libMore').disabled=true;
  if(!facetsReady)params.set('facets','true');
  if(loadCursor)params.set('page_cursor',loadCursor);
  try{
   const page=await send('/collaboration/takes?'+params);
   if(request!==ticket)return;
   const byId=new Map(rows.map(r=>[r.generation_id,r]));
   for(const r of page.takes){byId.set(r.generation_id,r);if(selection.has(r.generation_id))selection.set(r.generation_id,r);}
   rows=[...byId.values()];loadCursor=page.next_cursor??null;loaded=loadCursor===null;
   if(page.facets){options('libRoot',page.facets.roots);options('libVariant',page.facets.variants);facetsReady=true;}
   status.textContent='';paint();
  }catch(e){if(request===ticket)status.textContent=e.message;}
  finally{if(request===ticket){loadingPage=false;q('libMore').disabled=false;q('libMore').hidden=loaded||exceptionMode;buttons();}}
 }
 q('libExport').onclick=()=>{
  const params=filters(),accountAtStart=account;
  const datasets=exceptionMode?[{id:'library-exceptions',label:'All matching catalogue exceptions',rows:async()=>{if(!exceptionData)throw Error('Wait for catalogue exceptions to load.');return [...exceptionVisible];}}]:[
   {id:'library-recordings',label:'All recordings matching Library filters',rows:async(progress,cancelled)=>{
    const result=new Map();let cursor=null;const seen=new Set();
    do{if(cancelled()||account!==accountAtStart)return [];if(cursor)params.set('page_cursor',cursor);const page=await send('/collaboration/takes?'+params);if(cancelled()||account!==accountAtStart)return [];
     for(const r of page.takes)result.set(r.generation_id,r);progress(result.size);cursor=page.next_cursor??null;if(cursor&&seen.has(cursor))throw Error('Library paging did not advance. Please retry.');seen.add(cursor);if(cursor)await new Promise(r=>setTimeout(r,100));
    }while(cursor);return [...result.values()];
   }},
   ...(selection.size?[{id:'library-selected',label:'Selected recordings ('+selection.size+')',rows:async()=>[...selection.values()]}]:[])
  ];exportDialog({title:'Export Library',datasets,toast});
 };
 q('libMore').onclick=()=>load({resume:true});
 const observer=globalThis.IntersectionObserver?new IntersectionObserver(entries=>{if(entries.some(e=>e.isIntersecting)&&!root.hidden&&!exceptionMode&&!loadingPage&&!loaded)void load({resume:true});},{rootMargin:'180px'}):null;
 observer?.observe(q('libMore'));
 function scheduleFilter(){
  clearTimeout(filterTimer);ticket++;loadingPage=false;loaded=false;loadCursor=null;filterKey=null;rows=[];q('libMore').hidden=true;
  preferences?.saveFields(filterIds,q);status.textContent='Filtering…';paint();
  filterTimer=setTimeout(()=>{filterTimer=null;void load();},180);
 }

 async function change(items,target){if(busy||!items.length)return;const retract=items.filter(r=>state(r)==='published'&&target!=='published').length;if((items.length>1||retract)&&!confirm((retract?retract+' published recording(s) will be removed from the player. ':'')+'Change '+items.length+' recording(s)?'))return;busy=true;buttons();let actions=[],failed=[];for(const r of items){try{const result=await send(path(r)+'/library-status',{status:target,expected:{publication_status:r.publication_status,publication_revision:r.publication_revision??null,rejected:Number(!!r.rejected)}});actions.push(result.action);Object.assign(r,result);const current=rows.find(x=>x.generation_id===r.generation_id);if(current&&current!==r)Object.assign(current,result);}catch(e){failed.push(r.title+': '+e.message);}}if(actions.length)stack.push(actions);remember();busy=false;status.textContent=actions.length+' changed'+(failed.length?' · '+failed.join('; '):'');paint();if(q('libState').value||q('libSort').value==='modified')void load();}
 q('libUndo').onclick=async()=>{if(busy||!stack.length)return;busy=true;buttons();const actions=stack.pop(),failed=[];for(const id of actions.slice().reverse()){try{const v=await send('/collaboration/library/undo/'+id,{});const r=rows.find(r=>r.generation_id===v.generation_id);if(r)Object.assign(r,v);if(selection.has(v.generation_id))Object.assign(selection.get(v.generation_id),v);}catch(e){failed.push(id);toast(e.message);}}if(failed.length)stack.push(failed);remember();busy=false;status.textContent=(actions.length-failed.length)+' restored'+(failed.length?' · '+failed.length+' could not be restored':'');paint();};
 for(const id of filterIds)q(id).oninput=()=>{if(Number(q('libMin').value)>Number(q('libMax').value)){if(id==='libMin')q('libMax').value=q('libMin').value;else q('libMin').value=q('libMax').value;}scheduleFilter();};
 let authoringRoots;
 async function inspectException(r,panel){
  panel.replaceChildren(el('p','subtle','Loading recorded source…'));
  try{
   const data=await details(r);if(!panel.isConnected)return;
   const lyrics=el('section'),caption=el('section');lyrics.append(el('h3','','Original lyrics'),el('pre','',data.lyrics??'Original lyrics unavailable'));caption.append(el('h3','','Original caption'),el('pre','',data.caption||'Original caption unavailable'));
   const layout=el('div','exception-source-grid');layout.append(lyrics,caption);panel.replaceChildren(layout);
   const feedback=el('output');panel.append(feedback);
   const parent=el('select');parent.append(new Option('Create new parent song',''));const unique=[...new Map(exceptionData.variants.map(v=>[v.song_id,v])).values()];
   for(const p of unique)parent.add(new Option(p.title,p.song_id));if(unique.some(p=>p.song_id===r.song_key))parent.value=r.song_key;
   const filter=el('input');filter.type='search';filter.placeholder='Find parent song';filter.oninput=()=>{const selected=parent.value;parent.replaceChildren(new Option('Create new parent song',''),...unique.filter(p=>normalizeSearch(p.title).includes(normalizeSearch(filter.value))).map(p=>new Option(p.title,p.song_id)));if([...parent.options].some(o=>o.value===selected))parent.value=selected;};
   const title=el('input');title.value=data.title;title.placeholder='New song title';const variant=el('input');variant.placeholder='New variant name (optional)';const addLyrics=el('button','','Save as lyric variant & link');addLyrics.disabled=data.lyrics==null;
   addLyrics.onclick=async()=>{if(!confirm('Create a new lyric variant from this recording and link this recording to it?'))return;addLyrics.disabled=true;try{const chosen=unique.find(p=>p.song_id===parent.value),next=chosen?String(Math.max(0,...exceptionData.variants.filter(v=>v.song_id===chosen.song_id).map(v=>Number(v.variant_id)||0))+1):'1';const result=await send('/cloud-generation/inputs',{title:chosen?.title||title.value,song_id:chosen?.song_id,variant_id:next,version_name:variant.value,lyrics:data.lyrics,caption:'',language:data.language||'en',expected_revision:0});
    await send('/collaboration/library/exceptions',{ids:[r.generation_id],song_key:result.song_key,variant_key:result.variant_key});await audit();q('exceptionStatus').textContent='Lyric variant created and linked.';
   }catch(e){feedback.textContent=e.message;addLyrics.disabled=false;}};
   const controls=el('div','exception-import-controls');controls.append(filter,parent,title,variant,addLyrics);lyrics.append(controls);
   const rootSelect=el('select');rootSelect.append(new Option('Choose genre root',''));const name=el('input');name.value=data.style||'';name.placeholder='Caption name';
   const addCaption=el('button','','Save as caption & link');addCaption.disabled=!data.caption;caption.append(rootSelect,name,addCaption);
   authoringRoots||=send('/writing/authoring').then(v=>v.clusters).catch(e=>{authoringRoots=null;throw e;});
   const roots=await authoringRoots;rootSelect.append(...roots.map(v=>new Option(v,v)));if(roots.includes(data.cluster))rootSelect.value=data.cluster;
   addCaption.onclick=async()=>{if(!rootSelect.value||!name.value.trim()){feedback.textContent='Choose a root and caption name';return;}if(!confirm('Save the recorded caption and link this recording to it?'))return;addCaption.disabled=true;try{const parsed=await send('/writing/caption-import',{root:rootSelect.value,text:data.caption});if(!parsed.recipe)throw Error('Caption root could not be resolved');const result=await send('/writing/caption-recipes',{request_id:crypto.randomUUID().replaceAll('-',''),version:name.value,recipe:parsed.recipe,edited_caption:data.caption});await send('/collaboration/library/exceptions',{ids:[r.generation_id],caption_id:result.id});await audit();q('exceptionStatus').textContent='Caption created and linked.';}catch(e){feedback.textContent=e.message;addCaption.disabled=false;}};
  }catch(e){panel.replaceChildren(el('p','subtle',e.message));}
 }
 function targetVariants(){
  if(!exceptionData)return;const select=q('exceptionVariant'),old=select.value,query=normalizeSearch(q('exceptionTargetSearch').value),parent=q('exceptionParent'),prev=parent.value;
  const parents=[...new Map(exceptionData.variants.map(r=>[r.song_id,r])).values()];
  parent.replaceChildren(new Option('Keep existing parent',''),...parents.filter(r=>normalizeSearch(r.title).includes(query)).map(r=>new Option(r.title,r.song_id)));if([...parent.options].some(o=>o.value===prev))parent.value=prev;
  const selectedParents=[...new Set(exceptionData.issues.filter(r=>exceptionSelected.has(r.generation_id)&&r.parent_exists).map(r=>r.song_key))];
  const target=parent.value||(selectedParents.length===1?selectedParents[0]:'');
  select.replaceChildren(new Option('Keep existing variant',''),...exceptionData.variants.filter(r=>r.variant_id&&r.song_id===target).map(r=>new Option(r.variant_name||'Variant '+r.variant_id,r.variant_id)));if([...select.options].some(o=>o.value===old))select.value=old;

 }
 function paintExceptions(){
  if(!exceptionData)return;
  const query=normalizeSearch(q('exceptionSearch').value),filter=q('exceptionFilter').value;
  exceptionVisible=exceptionData.issues.filter(r=>normalizeSearch([r.catalogue_title,r.title,r.generation_id,r.song_key,r.variant_key,r.caption_id,...r.issues].join(' ')).includes(query)&&(!filter||r.issues.includes(filter)));
  q('exceptionCount').textContent=exceptionVisible.length+' exceptions · '+exceptionSelected.size+' selected';
  targetVariants();q('exceptionRecover').disabled=exceptionBusy;q('exceptionRepairCaptions').disabled=exceptionBusy;
  q('exceptionApply').disabled=exceptionBusy||!exceptionSelected.size;
  q('exceptionMatches').disabled=exceptionBusy||!exceptionData.issues.some(r=>exceptionSelected.has(r.generation_id)&&r.suggested_caption_id);
  q('exceptionRows').replaceChildren(...exceptionVisible.map(r=>{
   const row=el('article','exception-row'),check=el('input');check.type='checkbox';check.checked=exceptionSelected.has(r.generation_id);check.setAttribute('aria-label','Select '+(r.catalogue_title||r.title));check.onchange=()=>{check.checked?exceptionSelected.add(r.generation_id):exceptionSelected.delete(r.generation_id);paintExceptions();};
   const title=el('div');title.append(el('strong','',r.catalogue_title||r.title),el('small','','Song '+r.song_key+' · '+(r.variant_name||r.variant_key||'No variant')));
   const flags=el('div');flags.append(el('strong','library-issue',r.issues.join(' · ')));if(r.suggested_caption_id){const c=exceptionData.captions.find(c=>c.id===r.suggested_caption_id);flags.append(el('small','','Exact caption: '+(c?.version||c?.style||r.suggested_caption_id)));}
   const action=el('button','','Select');action.onclick=()=>{exceptionSelected.clear();exceptionSelected.add(r.generation_id);if(r.suggested_caption_id)q('exceptionCaption').value=r.suggested_caption_id;paintExceptions();};
   const play=el('button','exception-play',playing?.generation_id===r.generation_id&&!audio.paused?'Pause':'Play');play.dataset.recording=r.generation_id;play.onclick=()=>void playTrack(r);
   const inspect=el('button','','Source / import'),panel=el('div','exception-source');panel.hidden=!exceptionExpanded.has(r.generation_id);
   inspect.setAttribute('aria-expanded',String(!panel.hidden));inspect.onclick=()=>{panel.hidden=!panel.hidden;inspect.setAttribute('aria-expanded',String(!panel.hidden));if(panel.hidden)exceptionExpanded.delete(r.generation_id);else{exceptionExpanded.add(r.generation_id);void inspectException(r,panel);}};
   row.append(check,title,flags,action,play,inspect,panel);if(!panel.hidden)void inspectException(r,panel);
   if(r.publication_status==='published'&&r.issues.some(i=>i.includes('artwork'))){const art=el('button','','Edit artwork');art.onclick=()=>openPreparation({published:r.generation_id});row.append(art);}
   return row;
  }));
 }
 async function audit(){
  q('exceptionStatus').textContent='Checking catalogue links…';
  try{
   exceptionData=await send('/collaboration/library/exceptions');const duplicates=q('exceptionDuplicateParents');duplicates.replaceChildren();
   const groups=exceptionData.duplicate_parents||[];duplicates.hidden=!groups.length;
   if(groups.length){duplicates.append(el('h3','',groups.length+' possible duplicate parent groups'));for(const group of groups){const row=el('div','exception-toolbar');for(const parent of group){const b=el('button','',parent.title+' · '+parent.variants+' variants · '+parent.id);b.onclick=()=>{q('exceptionSearch').value=parent.id;paintExceptions();};row.append(b);}duplicates.append(row);}}
   const current=q('exceptionFilter').value;
   q('exceptionFilter').replaceChildren(new Option('All issues',''),...[...new Set(exceptionData.issues.flatMap(r=>r.issues))].map(i=>new Option(i,i)));q('exceptionFilter').value=[...q('exceptionFilter').options].some(o=>o.value===current)?current:'';
   targetVariants();
   q('exceptionCaption').replaceChildren(new Option('Keep existing caption',''),...exceptionData.captions.map(r=>new Option(r.cluster+' / '+r.style+' · '+r.version,r.id)));
   exceptionSelected=new Set([...exceptionSelected].filter(id=>exceptionData.issues.some(r=>r.generation_id===id)));
   q('exceptionStatus').textContent='';paintExceptions();if(!exceptionMode)paint();
  }catch(e){q('exceptionStatus').textContent=e.message;toast(e.message);}
 }
 function rememberPageScroll(){if(!root.hidden)preferences?.write({pageScroll:{...preferences.read().pageScroll,[exceptionMode?'exceptions':'recordings']:window.scrollY}});}
 function showExceptionMode(){exceptionMode=true;preferences?.write({mode:'exceptions'});audio.pause();q('libRecordings').setAttribute('aria-pressed','false');q('libExceptions').setAttribute('aria-pressed','true');for(const node of [root.querySelector('.library-filters'),root.querySelector('.library-actions'),q('libPlayer'),q('libResults'),q('libMore')])node.hidden=true;q('libExceptionPage').hidden=false;}
 async function openExceptions(){rememberPageScroll();showExceptionMode();await audit();if(!root.hidden)window.scrollTo(0,Number(preferences?.read().pageScroll?.exceptions)||0);}
 q('libRecordings').onclick=()=>{rememberPageScroll();audio.pause();exceptionMode=false;preferences?.write({mode:'recordings'});q('libRecordings').setAttribute('aria-pressed','true');q('libExceptions').setAttribute('aria-pressed','false');q('libExceptionPage').hidden=true;for(const node of [root.querySelector('.library-filters'),root.querySelector('.library-actions'),q('libResults')])node.hidden=false;if(rows.length){paint();q('libMore').hidden=loaded;}else void load({resume:true});requestAnimationFrame(()=>{if(!root.hidden&&!exceptionMode)window.scrollTo(0,Number(preferences?.read().pageScroll?.recordings)||0);});};
 q('libExceptions').onclick=openExceptions;window.addEventListener('pagehide',rememberPageScroll);
 q('exceptionSearch').oninput=q('exceptionFilter').onchange=()=>{preferences?.write({exceptionFields:preferences.captureFields(exceptionFilterIds,q)});paintExceptions();};q('exceptionTargetSearch').oninput=targetVariants;q('exceptionParent').onchange=targetVariants;
 q('exceptionSelect').onclick=()=>{exceptionVisible.forEach(r=>exceptionSelected.add(r.generation_id));paintExceptions();};
 q('exceptionClear').onclick=()=>{exceptionSelected.clear();paintExceptions();};
 async function applyExceptions(exact=false){
  if(exceptionBusy||!exceptionSelected.size)return;
  const chosen=exceptionData.issues.filter(r=>exceptionSelected.has(r.generation_id)),groups=new Map();
  const parent=q('exceptionParent').value,variant=q('exceptionVariant').value,caption=q('exceptionCaption').value;
  if(!exact&&!parent&&!variant&&!caption){q('exceptionStatus').textContent='Choose at least one assignment.';return;}
  for(const row of chosen){const cid=exact?row.suggested_caption_id:caption;if(exact&&!cid)continue;const args=exact?{caption_id:cid}:{...(parent?{song_key:parent}:{}),...(variant?{variant_key:variant}:{}),...(cid?{caption_id:cid}:{})};const key=JSON.stringify(args);if(!groups.has(key))groups.set(key,[]);groups.get(key).push(row.generation_id);}
  const total=[...groups.values()].reduce((n,a)=>n+a.length,0);if(!total||!confirm('Update catalogue assignments for '+total+' recordings? Original audio and generation history remain unchanged.'))return;
  exceptionBusy=true;paintExceptions();let count=0,warnings=[];
  try{for(const [key,ids] of groups)for(let i=0;i<ids.length;i+=12){const result=await send('/collaboration/library/exceptions',{...JSON.parse(key),ids:ids.slice(i,i+12)});count+=result.updated;if(result.publication_warning)warnings.push(result.publication_warning);}}
  catch(e){warnings.push(e.message);}
  finally{exceptionBusy=false;await audit();q('exceptionStatus').textContent=count+' updated. '+warnings.join(' · ');}
 }
 let stopCaptionRepair=false;
 q('exceptionStopRepair').onclick=()=>{stopCaptionRepair=true;q('exceptionStopRepair').disabled=true;};
 q('exceptionRepairCaptions').onclick=async()=>{
  if(exceptionBusy||!confirm('Repair caption links across generation history? Exact originals missing from the catalogue will be recovered as custom captions. Ambiguous or unavailable originals remain exceptions. No review or publication decisions change.'))return;
  exceptionBusy=true;stopCaptionRepair=false;q('exceptionStopRepair').hidden=false;q('exceptionStopRepair').disabled=false;paintExceptions();
  let checked=0,linked=0,created=0,unresolved=0,message='';
  try{
   do{
    const r=await send('/collaboration/library/exceptions/repair-captions',{create:true});
    checked+=r.checked;linked+=r.linked;created+=r.created;unresolved+=r.unresolved;
    q('exceptionStatus').textContent=checked+' checked · '+linked+' linked · '+created+' recovered · '+unresolved+' unresolved';
    if(!r.more||stopCaptionRepair)break;
    await new Promise(resolve=>setTimeout(resolve,750));
   }while(!stopCaptionRepair);
  }catch(e){message=' · '+e.message+' (resume using Repair caption links)';}
  finally{exceptionBusy=false;q('exceptionStopRepair').hidden=true;await audit();q('exceptionStatus').textContent=checked+' checked · '+linked+' linked · '+created+' new captions · '+unresolved+' unresolved'+(stopCaptionRepair?' · paused':message);}
 };
 q('exceptionRecover').onclick=async()=>{
  if(exceptionBusy)return;
  const items=exceptionData.issues.filter(r=>exceptionSelected.has(r.generation_id)).filter(r=>r.issues.some(i=>!i.includes('artwork'))).sort((a,b)=>String(a.generated_at||'').localeCompare(String(b.generated_at||'')));
  if(!items.length){q('exceptionStatus').textContent='Select recordings first, or use Repair caption links for the whole catalogue.';return;}if(!confirm('Recover exact original lyrics and captions for '+items.length+' recordings? Ambiguous assignments stay unresolved.'))return;
  exceptionBusy=true;paintExceptions();let changed=0,unresolved=0,variants=0,captions=0,errors=[];
  for(const [i,r] of items.entries()){
   q('exceptionStatus').textContent='Recovering '+(i+1)+' / '+items.length;
   try{const result=await send('/collaboration/library/exceptions/recover',{generation_id:r.generation_id});if(result.changes.length)changed++;if(result.issues.length)unresolved++;if(result.changes.includes('created lyric variant'))variants++;if(result.changes.includes('created caption'))captions++;}
   catch(e){errors.push((r.catalogue_title||r.title)+': '+e.message);}
   await new Promise(resolve=>setTimeout(resolve,200));
  }
  exceptionBusy=false;await audit();q('exceptionStatus').textContent=changed+' recordings updated · '+variants+' lyric variants created · '+captions+' captions created · '+unresolved+' need review · '+errors.length+' errors'+(errors.length?' — '+errors.slice(0,3).join('; '):'');
 };
 q('exceptionApply').onclick=()=>applyExceptions();q('exceptionMatches').onclick=()=>applyExceptions(true);
 q('libWebsite').onclick=()=>openPreparation({library:true}).catch(e=>toast(e.message));
 q('libRefresh').onclick=()=>{detailsCache.clear();facetsReady=false;return exceptionMode?audit():load();};q('libAll').onclick=()=>{visible.forEach(r=>selection.set(r.generation_id,r));paint();};q('libClear').onclick=()=>{selection.clear();paint();};root.querySelectorAll('[data-bulk]').forEach(b=>b.onclick=()=>change([...selection.values()],b.dataset.bulk));
 return {
  async open(profile){
   const same=!!account&&(account.username||account.login)===(profile.username||profile.login)&&account.role===profile.role;
   account=profile;storageKey='gbr:library-undo:'+(profile.login||profile.username);preferences=browserState('library',profile);
   if(!same){
    exceptionMode=false;exceptionData=null;exceptionSelected.clear();exceptionExpanded.clear();q('libRecordings').setAttribute('aria-pressed','true');q('libExceptions').setAttribute('aria-pressed','false');q('libExceptionPage').hidden=true;for(const panel of [root.querySelector('.library-filters'),root.querySelector('.library-actions'),q('libResults')])panel.hidden=false;
    rows=[];visible=[];selection.clear();expanded.clear();detailsCache.clear();indexed=false;loaded=false;loadCursor=null;filterKey=null;facetsReady=false;scrollPosition=Number(preferences.read().scroll)||0;preferences.restoreFields(filterIds,q,{dynamic:['libVariant','libRoot']});preferences.restoreFields(exceptionFilterIds,q,{fields:preferences.read().exceptionFields||{},dynamic:['exceptionFilter']});
    if(preferences.read().mode==='exceptions')showExceptionMode();
    try{stack=JSON.parse(localStorage.getItem(storageKey)||'[]');}catch{stack=[];}
   }
   // Keep the existing cards on return: rebuilding them loses their measured
   // heights, expanded details and the browser's scroll position.
   const restore=()=>{
    const position=Number(preferences.read().pageScroll?.[exceptionMode?'exceptions':'recordings']??scrollPosition)||0;
    const restoreTicket=ticket,mode=exceptionMode;
    requestAnimationFrame(()=>requestAnimationFrame(()=>{
     if(!root.hidden&&ticket===restoreTicket&&exceptionMode===mode)window.scrollTo({top:position,behavior:'instant'});
    }));
   };
   if(same&&rows.length)buttons();
   const request=++ticket;
   if(!indexed){
    let result;do{result=await send('/collaboration/library/index',{});if(request!==ticket)return;}while(result.more);
    indexed=true;
   }
   if(!rows.length&&!loaded&&!exceptionMode)await load({resume:true});else q('libMore').hidden=loaded||exceptionMode;
   if(root.hidden)return;
   if(exceptionMode)await audit();
   else if(same&&(filterKey!==filters().toString()||['new','modified'].includes(q('libSort').value)))await load();
   restore();
  },
  close(){if(!root.hidden){rememberPageScroll();scrollPosition=window.scrollY;preferences?.write({scroll:scrollPosition});}clearTimeout(filterTimer);filterTimer=null;ticket++;loadingPage=false;audio.pause();}
 };
}
