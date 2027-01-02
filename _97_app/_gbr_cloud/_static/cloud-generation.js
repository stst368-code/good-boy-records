import {browserState} from './browser-state.js';
import {renderMatrix,captionTileTitle} from '/static/catalogue-table.js';
import {expression} from '/tools/generation/expressions.js';
import {lyricEditor} from '/tools/writing/lyric-editor.js';
import {captionDesigner} from '/tools/writing/caption-designer.js';
import {initWritingCompare} from './writing-compare.js';
import {writingExport} from './writing-export.js';
import {writingCensorship} from './writing-censorship.js';
export {captionTileTitle};
export function initHostedGeneration({send,toast=()=>{},openResearch=()=>{}}){
 const q=id=>document.getElementById(id);
 const root=q('cloudGeneration'),queue=q('hostedQueueForm'),writing=q('hostedWritingForm');
 const lyricsCompare=initWritingCompare({send,kind:'lyrics',root:q('hostedWriting'),editor:writing.closest('.writing-lyrics-layout'),trigger:q('hostedCompareLyrics'),refreshSelection:()=>paintWritingLibrary()});
 const captionsCompare=initWritingCompare({send,kind:'captions',root:q('writingCaptions'),editor:q('cloudCaptionDesigner'),trigger:q('hostedCompareCaptions'),refreshSelection:()=>designer?.refreshLibrary()});
 q('hostedExportLyrics').onclick=()=>writingExport('lyrics',{send,toast});
 q('hostedExportCaptions').onclick=()=>writingExport('captions',{send,toast});
 const message=q('hostedQueueStatus'),writingStatus=q('hostedWritingStatus');
 let account,inputs=[],editing=null,timer,version=0,pending=null;
 let refreshing=false,batchRows=[],campaignMode="batch",campaignPending=null,researchAfter=-1,researchTicket=0,researchPanel="design";
 const url='/cloud-generation';
 const selected=new Set(),selectedCaptions=new Set();
 let hoverTimer,hoverTicket=0,hoverPopup,hoverCache=new Map();
 function previewCaption(button,row){
  let x=0,y=0;
  const hide=()=>{clearTimeout(hoverTimer);++hoverTicket;hoverPopup?.remove();hoverPopup=null;};
  button.onpointerenter=event=>{
   if(event.pointerType==='touch')return;
   hide();x=event.clientX;y=event.clientY;const ticket=hoverTicket;
   hoverTimer=setTimeout(async()=>{
    try{
     let data=hoverCache.get(row.id+':'+row.revision);
     if(!data){data=await send('/writing/caption-library/'+encodeURIComponent(row.id)+'?revision='+encodeURIComponent(row.revision));hoverCache.set(row.id+':'+row.revision,data);}
     if(ticket!==hoverTicket||!button.isConnected||!button.matches(':hover'))return;
     hoverPopup=document.createElement('div');hoverPopup.className='generation-caption-hover';hoverPopup.setAttribute('role','tooltip');hoverPopup.textContent=data.caption;
     document.body.append(hoverPopup);const rect=hoverPopup.getBoundingClientRect();
     hoverPopup.style.left=Math.max(8,Math.min(x+16,innerWidth-rect.width-8))+'px';hoverPopup.style.top=Math.max(8,Math.min(y+16,innerHeight-rect.height-8))+'px';
    }catch{}
   },1400);
  };
  button.onpointermove=event=>{x=event.clientX;y=event.clientY;};
  button.onpointerleave=hide;button.onpointerdown=hide;
 }
 const autoCheckpoints=new Set(['dit','vae','text_encoder']);
 let remixDrafts=[],remixIndex=-1,remixSwitching=false;
 let recorded=null, captions=[],visibleTracks=[],visibleCaptions=[],captionVersionRequest=0;
 const age=(value,days)=>!days||value&&Date.now()-value<=Number(days)*86400000;
 const stamp=row=>Date.parse(row.updated_at)||0;
 const titleCompare=(a,b)=>a.localeCompare(b,undefined,{numeric:true,sensitivity:'base'});
 function groupRows(rows,key){
  const groups=new Map();for(const row of rows){const k=key(row);if(!groups.has(k))groups.set(k,[]);groups.get(k).push(row);}return groups;
 }
 // The same hierarchical browser is used by Writing, Review, Library and Releases.
 // Group actions select exactly the currently filtered members.
 function grid(id,rows,selection,title,subtitle,changed){
  const root=q(id),isCaption=id==='hostedCaptionTable',groupState=new Map();
  const control=(members,name)=>{
   const choose=document.createElement('button');choose.type='button';choose.className='generation-group-select';
   choose.textContent='Select';choose.setAttribute('aria-label','Select or clear '+name);
   const state=()=>{const n=members.filter(r=>selection.has(r.id)).length;choose.dataset.count=n+' / '+members.length;choose.setAttribute('aria-pressed',String(n===members.length));};
   for(const row of members)groupState.set(row.id,state);
   choose.onclick=()=>{const all=members.every(r=>selection.has(r.id));members.forEach(r=>all?selection.delete(r.id):selection.add(r.id));grid(id,rows,selection,title,subtitle,changed);changed();};state();return choose;
  };
  const levels=isCaption?[{key:r=>r.cluster,title:r=>r.cluster},{key:r=>r.subgroup||r.style,title:r=>r.subgroup||r.style,control}]:[{key:r=>r.song_key,title:r=>r.title.replaceAll('-',' '),control}];
  renderMatrix(root,rows,{levels,leafClass:'generation-matrix-cells',empty:'No matching enabled items',leaf:row=>{
   const button=document.createElement('button');button.type='button';button.className='generation-card';button.dataset.id=row.id;
   button.setAttribute('aria-pressed',String(selection.has(row.id)));
   const name=document.createElement('strong'),meta=document.createElement('small');
   name.textContent=isCaption?captionTileTitle(captionTileTitle(row.version||row.style||'Caption',row.style),row.cluster):(row.version_name||'Variant '+row.variant_key);
   meta.textContent=isCaption?row.source:'Revision '+row.revision;button.append(name,meta);
   if(isCaption){if(row.generation_count!==undefined){const score=document.createElement('small');score.textContent=(row.average_score==null?'—':Number(row.average_score).toFixed(1))+'/'+row.generation_count;score.title='Average review score / generation count';button.append(score);}previewCaption(button,row);}
   button.onclick=()=>{selection.has(row.id)?selection.delete(row.id):selection.add(row.id);button.setAttribute('aria-pressed',String(selection.has(row.id)));groupState.get(row.id)?.();changed();};return button;
  }});
 }
 async function availability(row,kind,button){
  button.disabled=true;
  try{const saved=await send(url+'/availability',{kind,id:row.id,enabled:row.enabled===false||row.enabled===0});row.enabled=saved.enabled;if(kind==='lyrics'){if(!row.enabled)selected.delete(row.id);paintTracks();paintWritingLibrary();}}
  catch(error){toast(error.message);}finally{button.disabled=false;}
 }
 function recordedCaption(){return recorded&&q('hostedRecordedCaption').checked;}
 function count(){q('hostedSelectionCount').textContent=selected.size+' selected · '+visibleTracks.length+' visible';q('hostedCaptionCount').textContent=(selectedCaptions.size||recordedCaption())?(selectedCaptions.size+Number(!!recordedCaption()))+' selected · '+visibleCaptions.length+' visible':'Saved song captions · '+visibleCaptions.length+' visible';updatePlan();}
 function paintTracks(){
  const query=q('hostedTrackSearch').value.toLowerCase(),sort=q('hostedTrackSort').value;
  visibleTracks=inputs.filter(r=>r.enabled!==0&&r.enabled!==false&&age(stamp(r),q('hostedTrackAge').value)&&[r.title,r.song_key,r.variant_key,r.version_name].join(' ').toLowerCase().includes(query)).sort((a,b)=>sort==='title'?titleCompare(a.title,b.title)||titleCompare(a.variant_key,b.variant_key):(sort==='new'?stamp(b)-stamp(a):stamp(a)-stamp(b))||titleCompare(a.title,b.title));
  grid('hostedTrackTable',visibleTracks,selected,r=>r.title,r=>[r.version_name||'Variant '+r.variant_key,'#'+r.song_key].join(' · '),count);count();
 }
 function paintCaptions(){
  const sort=q('hostedCaptionSort').value,query=q('hostedCaptionSearch').value.toLowerCase(),root=q('hostedCaptionRoot').value,source=q('hostedCaptionSource').value;
  visibleCaptions=captions.filter(r=>r.enabled!==false&&r.enabled!==0&&age((r.updated_at||0)*1000,q('hostedCaptionAge').value)&&(!root||r.cluster===root)&&(!source||r.source===source)&&[r.cluster,r.subgroup,r.style,r.version,r.id].join(' ').toLowerCase().includes(query)).sort((a,b)=>sort==='title'?titleCompare(a.style,b.style):(sort==='new'?(b.updated_at||0)-(a.updated_at||0):(a.updated_at||0)-(b.updated_at||0))||titleCompare(a.style,b.style));
  grid('hostedCaptionTable',visibleCaptions,selectedCaptions,r=>r.style,r=>[r.cluster,r.version&&r.version!==r.style?r.version:r.source].join(' · '),()=>{if(selectedCaptions.size)q('hostedRecordedCaption').checked=false;count();void captionVersions();});count();
 }
 q('hostedTrackSearch').oninput=paintTracks;q('hostedTrackAge').onchange=q('hostedTrackSort').onchange=paintTracks;
 q('hostedCaptionSearch').oninput=paintCaptions;
 for(const id of ['hostedCaptionAge','hostedCaptionSort','hostedCaptionRoot','hostedCaptionSource'])q(id).onchange=paintCaptions;
 q('hostedClearTracks').onclick=()=>{selected.clear();paintTracks();};
 q('hostedAllTracks').onclick=()=>{visibleTracks.forEach(r=>selected.add(r.id));paintTracks();};
 q('hostedClearCaptions').onclick=()=>{q('hostedRecordedCaption').checked=false;selectedCaptions.clear();paintCaptions();void captionVersions();};
 q('hostedAllCaptions').onclick=()=>{q('hostedRecordedCaption').checked=false;visibleCaptions.forEach(r=>selectedCaptions.add(r.id));paintCaptions();void captionVersions();};
 async function captionVersions(){
  const request=++captionVersionRequest,select=q('hostedCaptionRevision'),id=selectedCaptions.size===1?[...selectedCaptions][0]:null;
  select.replaceChildren(new Option('Current versions',''));select.disabled=true;
  if(!id)return;
  try{const data=await send('/writing/caption-library/'+encodeURIComponent(id));if(request!==captionVersionRequest)return;
   options(select,[[data.current,'Current'],...data.versions.map(v=>[v.id,new Date(v.saved_at*1000).toLocaleString()])]);select.disabled=false;
  }catch(error){message.textContent=error.message;}
 }
 let censor,designer,roster=[],writingRequest=0,writingLoading=false,writingSaving=false,libraryReady=false,writingBaseline='',authoringReady=false;
 const fields=()=>({...Object.fromEntries(new FormData(writing)),do_not_release:writing.elements.do_not_release.checked,censor_ignores:censor?.ignores()||[],artists:[...writing.elements.artists.selectedOptions].map(option=>option.value)});
 function paintCredits(label='',artists=[]){
  const labels=roster.filter(row=>!row.archived||row.id===label);
  options(writing.elements.label,[['','Unassigned'],...labels.map(row=>[row.id,row.name])]);
  if(label&&!labels.some(row=>row.id===label))writing.elements.label.add(new Option(label+' (imported)',label));
  writing.elements.label.value=label;
  const people=(roster.find(row=>row.id===label)?.artists||[]).filter(row=>!row.archived||artists.includes(row.id));
  writing.elements.artists.replaceChildren(...people.map(row=>new Option(row.name,row.id,false,artists.includes(row.id))));
  for(const id of artists)if(!people.some(row=>row.id===id))writing.elements.artists.add(new Option(id+' (imported)',id,false,true));
  const list=q('hostedArtistOptions');list.replaceChildren(...[...writing.elements.artists.options].map(option=>{
   const button=document.createElement('button');button.type='button';button.textContent=option.textContent;button.setAttribute('aria-pressed',String(option.selected));
   button.onclick=()=>{option.selected=!option.selected;button.setAttribute('aria-pressed',String(option.selected));writing.dispatchEvent(new Event('input',{bubbles:true}));};return button;
  }));if(!list.children.length){const hint=document.createElement('small');hint.textContent=label?'No artists available':'Choose a label';list.append(hint);}

 }
 writing.elements.label.onchange=()=>{paintCredits(writing.elements.label.value,[]);updateWritingState();};

 function options(select,rows){
  const previous=select.value;
  select.replaceChildren(...rows.map(([id,name])=>new Option(name,id)));
  if(rows.some(([id])=>id===previous))select.value=previous;
 }
 async function recipes(){
  const view=version,value=await send(url+'/inputs');
  if(view!==version)return;
  inputs=value.inputs;libraryReady=true;
  for(const id of selected)if(!inputs.some(r=>r.id===id&&r.enabled!==0&&r.enabled!==false))selected.delete(id);paintTracks();paintWritingLibrary();
 }
 const displayTitle=row=>row.title||'Untitled';
 function paintWritingLibrary(){
  const query=q('hostedWritingSearch').value.trim().toLowerCase(),sort=q('hostedWritingSort').value;
  const tokens=query.split(/\s+/).filter(Boolean);
  const rows=inputs.filter(r=>(q('hostedShowDisabled').checked||r.enabled!==false&&r.enabled!==0)&&age(stamp(r),q('hostedWritingAge').value)&&tokens.every(token=>[r.title,r.version_name,r.variant_key,r.song_key].join(' ').toLowerCase().replaceAll('-',' ').includes(token.replaceAll('-',' ')))).sort((a,b)=>sort==='title'?titleCompare(displayTitle(a),displayTitle(b))||titleCompare(a.variant_key,b.variant_key):(sort==='new'?stamp(b)-stamp(a):stamp(a)-stamp(b))||titleCompare(displayTitle(a),displayTitle(b)));
  const list=q('hostedWritingLibrary');
  q('hostedWritingCount').textContent=rows.length+' / '+inputs.length;
  renderMatrix(list,rows,{levels:[{key:r=>r.song_key,title:displayTitle,control:(rows,name)=>lyricsCompare.groupSelector(rows,name)}],leafClass:'writing-matrix-cells',empty:libraryReady?'No matching lyric sets.':'Loading lyric library…',leaf:row=>{
   const button=document.createElement('button');button.type='button';button.dataset.id=row.id;button.setAttribute('aria-current',String(editing?.id===row.id));
   const title=document.createElement('strong');title.textContent=(row.version_name||'Variant '+row.variant_key)+(row.do_not_release?' · Do Not Release':'');
   const detail=document.createElement('small');detail.textContent='Variant '+row.variant_key+' · v'+row.revision;
   button.append(title,detail);button.onclick=()=>void loadSong(row.id);
   const wrapper=document.createElement('div');wrapper.className='writing-library-item';wrapper.dataset.disabled=String(row.enabled===0||row.enabled===false);
   const toggle=document.createElement('button');toggle.type='button';toggle.className='availability-switch';toggle.textContent=wrapper.dataset.disabled==='true'?'Disabled':'Enabled';toggle.setAttribute('aria-label',toggle.textContent+' for generation: '+row.title+' variant '+row.variant_key);toggle.setAttribute('aria-pressed',String(wrapper.dataset.disabled!=='true'));toggle.onclick=()=>availability(row,'lyrics',toggle);wrapper.append(lyricsCompare.selector(row),button,toggle);return wrapper;
  }});
 }
 function toggleSongLibrary(open){
  lyricsCompare.close();browseState?.write({songLibraryOpen:open});
  const pane=q('hostedWritingLibraryPane'),tab=q('hostedWritingLibraryToggle');pane.hidden=!open;
  pane.closest('.writing-lyrics-layout').dataset.libraryOpen=String(open);tab.setAttribute('aria-expanded',String(open));tab.textContent=open?'Song library ▾':'Song library ▸';
  if(open){paintWritingLibrary();browseState?.restoreScroll('hostedWritingLibrary',q('hostedWritingLibrary'));}
 }
 q('hostedWritingLibraryToggle').onclick=()=>toggleSongLibrary(q('hostedWritingLibraryPane').hidden);
 q('hostedShowDisabled').onchange=paintWritingLibrary;
 q('hostedWritingSearch').oninput=paintWritingLibrary;
 q('hostedWritingSort').onchange=q('hostedWritingAge').onchange=paintWritingLibrary;
 let captionBrowserStarted=false;
 function selectWritingPanel(panel){
  q('writingDeck').dataset.panel=panel;browseState?.write({writingPanel:panel});
  for(const [key,tab,content] of [['lyrics','writingLyricsTab','hostedWriting'],['captions','writingCaptionsTab','writingCaptions']]){
   const active=panel===key;const button=q(tab);button.hidden=active;button.setAttribute('aria-expanded',String(active));
   q(content).hidden=!active;
  }
  if(panel==='lyrics')paintWritingLibrary();
  if(panel==='captions'){if(!authoringReady)void loadAuthoring();if(designer&&!captionBrowserStarted){captionBrowserStarted=true;void designer.browse(browseState?.read().captionLibraryOpen!==false);}}
 }
 q('writingLyricsTab').onclick=()=>selectWritingPanel('lyrics');
 q('writingCaptionsTab').onclick=()=>selectWritingPanel('captions');
 for(const button of document.querySelectorAll('[data-writing-overview]'))button.onclick=()=>selectWritingPanel('overview');
 const nav=document.querySelector('.cloud-nav');
 if(nav&&globalThis.ResizeObserver)new ResizeObserver(()=>q('cloudWriting').style.setProperty('--writing-nav-height',nav.getBoundingClientRect().height+'px')).observe(nav);
 async function refresh(){
  if(refreshing)return;const view=version;refreshing=true;
  try{
   const value=await send(url+'/batches');if(view!==version)return;
   maxSubmission=value.max_submission??500;
   const workerSelect=q('hostedCampaignWorkers'),selectedWorkers=new Set([...workerSelect.selectedOptions].map(o=>o.value));
   workerSelect.replaceChildren(...value.workers.filter(w=>w.workflow_sha256===value.workflow_sha256).map(w=>new Option(w.name+' · '+(w.gpu||'GPU unknown')+(w.online?' · online':' · offline'),w.id,false,selectedWorkers.has(w.id))));
   updatePlan();
   q('hostedWorkers').textContent=value.online?value.online+' generation workers online':'No generation workers online · queued takes will wait';
   options(queue.elements.worker_id,[['','Any available worker'],...value.workers.filter(row=>row.online).map(row=>[row.id,row.name+' · '+row.gpu])]);
   for(const [field,inventoryKey] of [['sampler','samplers'],['scheduler','schedulers']]){
    const select=queue.elements[field],prior=select.value,defaultOption=select.options[0].text;
    const active=value.workers.filter(w=>w.online&&(!queue.elements.worker_id.value||w.id===queue.elements.worker_id.value));
    const available=[...new Set(active.flatMap(w=>w[inventoryKey]||[]))].sort();
    if(available.length){select.replaceChildren(new Option(defaultOption,''),...available.map(v=>new Option(v,v)));if(prior&&!available.includes(prior))select.add(new Option(prior+' (not reported)',prior));select.value=prior;}
   }
   batchRows=value.batches.filter(r=>['queued','running'].includes(r.status));q('hostedCancelAllBatches').disabled=!batchRows.length;
  }finally{refreshing=false;}
 }
 q('hostedCancelAllBatches').onclick=async()=>{if(!confirm('Cancel your active generations?'))return;for(const row of batchRows){try{await send(url+'/batches/'+encodeURIComponent(row.id)+'/cancel',{});}catch(e){toast(e.message);}}await refresh();};
 function action(form,status,handler){
  return async event=>{
   event?.preventDefault();
   const submit=form.querySelector('[type=submit]');
   if(submit.disabled)return;
   submit.disabled=true;status.textContent='';
   try{await handler();}catch(error){status.textContent=error.message;}
   finally{submit.disabled=false;}
  };
 }
 const numeric={duration:[false,false],sampler_steps:[true,false],encoder_cfg:[false,false],top_k:[true,false],sampler_cfg:[false,false],encoder_seed:[true,true],sampler_seed:[true,true]};
 let maxSubmission=500,pairs=[];
 function paintPairs(){
  q('hostedSamplerPairs').replaceChildren(...pairs.map((pair,index)=>{
   const b=document.createElement('button');b.type='button';b.textContent=(pair.sampler||'Default sampler')+' / '+(pair.scheduler||'Default scheduler')+' ×';
   b.setAttribute('aria-label','Remove '+b.textContent);b.onclick=()=>{pairs.splice(index,1);paintPairs();updatePlan();};return b;
  }));
  q('hostedClearPairs').hidden=!pairs.length;
 }
 q('hostedAddPair').onclick=()=>{
  const pair={sampler:queue.elements.sampler.value,scheduler:queue.elements.scheduler.value};
  if(!pairs.some(p=>p.sampler===pair.sampler&&p.scheduler===pair.scheduler)){pairs.push(pair);paintPairs();updatePlan();}
 };
 q('hostedClearPairs').onclick=()=>{pairs=[];paintPairs();updatePlan();};
 queue.addEventListener('reset',()=>{pairs=[];paintPairs();});
 function parameterCombos(values,max=maxSubmission){
  let combos=pairs.length?pairs.map(p=>Object.fromEntries(Object.entries(p).filter(([,v])=>v))):[{}];
  for(const key of [...Object.keys(numeric),...(pairs.length?[]:['sampler','scheduler']),'dit','text_encoder','model','vae']){
   if(!values[key]?.trim())continue;
   const vals=numeric[key]?expression(values[key],...numeric[key]).values:values[key].split(',').map(v=>v.trim());
   if(!vals.length||vals.some(v=>!v))throw Error('Enter explicit '+key+' values or leave blank');
   if(combos.length*vals.length>max)throw Error('Choose no more than '+maxSubmission+' takes per submission');
   combos=combos.flatMap(c=>vals.map(v=>({...c,[key]:v})));
  }return combos;
 }
 function campaignCombos(values){
  const axes=[];
  if(pairs.length)axes.push(pairs.map(p=>Object.fromEntries(Object.entries(p).filter(([,v])=>v))));
  for(const key of [...Object.keys(numeric),...(pairs.length?[]:['sampler','scheduler']),'dit','text_encoder','model','vae']){
   if(!values[key]?.trim())continue;
   const vals=numeric[key]?expression(values[key],...numeric[key]).values:values[key].split(',').map(v=>v.trim());
   if(!vals.length||vals.some(v=>v===''||v===null||v===undefined))throw Error('Invalid '+key);
   axes.push(vals.map(v=>({[key]:v})));
  }
  let rows=[{}];const pattern=values.campaign_pattern;
  if(pattern==='zip'){
   const n=Math.max(1,...axes.map(a=>a.length));
   if(axes.some(a=>a.length!==1&&a.length!==n))throw Error('Matched ranges need equal lengths or single values');
   rows=Array.from({length:n},(_,i)=>Object.assign({},...axes.map(a=>a[a.length===1?0:i])));
  }else if(pattern==='one_at_a_time'){
   const baseline=Object.assign({},...axes.map(a=>a[0]));
   rows=[baseline,...axes.flatMap(a=>a.map(v=>({...baseline,...v})))];
  }else{
   for(const axis of axes){if(rows.length*axis.length>10000)throw Error('Maximum 10,000 parameter combinations');rows=rows.flatMap(r=>axis.map(v=>({...r,...v})));}
  }
  rows=[...new Map(rows.map(r=>[JSON.stringify(r),r])).values()];
  if(rows.length>10000)throw Error('Maximum 10,000 parameter combinations');
  return rows;
 }
 function switchResearchPanel(panel){
  researchPanel=panel;
  const reviewing=campaignMode==='research'&&panel==='review';
  queue.hidden=reviewing;q('hostedResearchReview').hidden=!reviewing;
  q('hostedResearchGenerateTab').setAttribute('aria-pressed',String(!reviewing));
  q('hostedResearchReviewTab').setAttribute('aria-pressed',String(reviewing));
  if(reviewing)void refreshResearch(true);else{++researchTicket;for(const a of q('hostedResearchResults').querySelectorAll('audio'))a.pause();}
 }
 q('hostedResearchGenerateTab').onclick=()=>switchResearchPanel('design');
 q('hostedResearchReviewTab').onclick=()=>switchResearchPanel('review');
 function setCampaignMode(mode){
  campaignMode=mode;queue.elements.campaign_mode.value=mode;
  for(const el of queue.querySelectorAll('[data-campaign-field]'))el.hidden=mode==='batch';
  q('hostedResearchNavigation').hidden=mode!=='research';switchResearchPanel('design');
  q('hostedGenerationHeading').textContent=mode==='research'?'Research Lab':'Studio';
  queue.querySelector('[type=submit]').textContent=mode==='research'?'Start research experiment':mode==='studio'?'Start durable task':'Queue in Studio';
  updatePlan();

 }
 queue.elements.campaign_mode.onchange=()=>setCampaignMode(queue.elements.campaign_mode.value);
 async function refreshResearch(reset){
  if(campaignMode!=='research'||researchPanel!=='review')return;
  const ticket=++researchTicket,status=q('hostedResearchStatus'),select=q('hostedResearchExperiment'),container=q('hostedResearchResults');
  try{
   if(reset){
    const previous=select.value,{plans}=await send(url+'/campaigns');if(ticket!==researchTicket)return;
    select.replaceChildren(...plans.filter(p=>p.purpose==='research').map(p=>new Option(p.name+' · '+p.state+' · '+p.completed+'/'+p.total,p.id)));
    if([...select.options].some(o=>o.value===previous))select.value=previous;
    researchAfter=-1;container.replaceChildren();
   }
   if(!select.value){status.textContent='No experiments yet.';q('hostedResearchMore').hidden=true;return;}
   const data=await send(url+'/campaigns/'+encodeURIComponent(select.value)+'/results?after='+researchAfter+'&reviewed='+q('hostedResearchFilter').value);
   if(ticket!==researchTicket)return;
   for(const r of data.results){
    const card=document.createElement('article');card.className='cloud-device';const h=document.createElement('h3');h.textContent=(r.ordinal+1)+' · '+r.title;
    const details=document.createElement('p');details.textContent=[r.dit,r.text_encoder,r.hardware,r.duration&&Math.round(r.duration)+' sec'].filter(Boolean).join(' · ');
    const audio=document.createElement('audio');audio.controls=true;audio.preload='none';audio.src=r.audio_url;
    audio.onplay=()=>{for(const a of container.querySelectorAll('audio'))if(a!==audio)a.pause();};
    const disclosure=document.createElement('details'),summary=document.createElement('summary'),pre=document.createElement('pre');
    summary.textContent='Generation parameters and automated audio analysis';pre.style.whiteSpace='pre-wrap';pre.textContent=JSON.stringify({parameters:r.parameters,analysis:r.analysis},null,2);disclosure.append(summary,pre);
    const form=document.createElement('form'),scores=['audio_quality','composition','consistency','realism'];let revision=r.revision;
    for(const field of scores){const label=document.createElement('label'),input=document.createElement('select');label.textContent=field.replaceAll('_',' ');input.name=field;input.required=true;input.add(new Option('Choose rating',''));for(let i=0;i<=5;i++)input.add(new Option(String(i),String(i)));input.value=r.review?.[field]??'';label.append(input);form.append(label);}
    const note=document.createElement('textarea');note.name='note';note.placeholder='Review notes';note.value=r.review?.note||'';const save=document.createElement('button');save.type='submit';save.textContent='Save review';const outcome=document.createElement('span');outcome.setAttribute('role','status');form.append(note,save,outcome);
    form.onsubmit=action(form,outcome,async()=>{const payload=Object.fromEntries(new FormData(form));for(const field of scores)payload[field]=Number(payload[field]);payload.revision=revision;const result=await send(url+'/campaigns/research/'+encodeURIComponent(r.generation_id)+'/review',payload);revision=result.revision;outcome.textContent='Saved';});
    const uid=document.createElement('small');uid.textContent=r.generation_id;uid.style.overflowWrap='anywhere';const compare=document.createElement('button');compare.type='button';compare.textContent='Compare in audio playground';compare.onclick=()=>Promise.resolve(openResearch(r)).catch(e=>toast(e.message));card.append(h,uid,details,audio,compare,disclosure,form);container.append(card);
   }
   status.textContent=container.children.length+' results loaded';researchAfter=data.next_after??researchAfter;q('hostedResearchMore').hidden=data.next_after==null;
  }catch(e){if(ticket===researchTicket)status.textContent=e.message;}
 }
 q('hostedResearchRefresh').onclick=()=>refreshResearch(true);q('hostedResearchExperiment').onchange=()=>refreshResearch(true);q('hostedResearchFilter').onchange=()=>refreshResearch(true);q('hostedResearchMore').onclick=()=>refreshResearch(false);
 function luckyChoices(values,choices,randomize=false){
  if(values.caption_mode!=='random')return choices;
  if(recordedCaption()||!selectedCaptions.size)throw Error('Select catalogue captions for the lucky dip');
  const roots=Number(values.random_roots),per=Number(values.random_captions);
  if(!Number.isInteger(roots)||roots<1||!Number.isInteger(per)||per<1)throw Error('Choose positive whole numbers for lucky dip');
  const groups=[...groupRows(choices,c=>captions.find(r=>r.id===c.id)?.cluster).values()].filter(group=>group.length>=per);
  if(groups.length<roots)throw Error('Choose at least '+roots+' roots with '+per+' selected captions each');
  const sample=(array,n)=>{const copy=[...array];if(randomize)for(let i=copy.length-1;i>0;i--){const j=Math.floor(Math.random()*(i+1));[copy[i],copy[j]]=[copy[j],copy[i]];}return copy.slice(0,n);};
  return sample(groups,roots).flatMap(group=>sample(group,per));
 }
 function updatePlan(){
  try{const values=Object.fromEntries(new FormData(queue)),n=selected.size*(values.caption_mode==='random'?luckyChoices(values,[...selectedCaptions].map(id=>({id}))).length:Math.max(1,selectedCaptions.size+Number(!!recordedCaption())))*Number(values.repetitions)*(campaignMode==='batch'?parameterCombos(values):campaignCombos(values)).length;q('hostedPlanCount').textContent=values.caption_mode==='untested'?n+' candidate combinations · tested pairs skipped':n+' takes'+(n>(campaignMode==='batch'?maxSubmission:100000)?' · maximum '+(campaignMode==='batch'?maxSubmission:100000):'');}
  catch{q('hostedPlanCount').textContent='Check parameters';}
 }
 queue.addEventListener('input',updatePlan);
 queue.elements.caption_mode.onchange=()=>{const enabled=queue.elements.caption_mode.value==='random';for(const key of ['random_roots','random_captions'])queue.elements[key].closest('label').hidden=!enabled;updatePlan();};queue.elements.caption_mode.onchange();
 queue.onsubmit=action(queue,message,async()=>{
  const values=Object.fromEntries(new FormData(queue));
  const chosen=[...selected].map(id=>inputs.find(row=>row.id===id)).filter(Boolean);
  if(!chosen.length)throw Error('Choose at least one lyrics set');
  const repetitions=Number(values.repetitions),combos=campaignMode==='batch'?parameterCombos(values):campaignCombos(values);
  const order=values.order;
  const titleOrder=(a,b)=>titleCompare(a.title,b.title)||titleCompare(a.variant_key,b.variant_key);
  if(['alphabetical','caption'].includes(order))chosen.sort(titleOrder);
  if(order==='newest')chosen.sort((a,b)=>Number(b.song_key)-Number(a.song_key)||titleOrder(a,b));
  if(order==='oldest')chosen.sort((a,b)=>Number(a.song_key)-Number(b.song_key)||titleOrder(a,b));
  if(order==='filename')chosen.sort((a,b)=>titleCompare(a.file||a.song_key+'-'+a.variant_key,b.file||b.song_key+'-'+b.variant_key));
  if(order==='album')chosen.sort((a,b)=>titleCompare(a.album_name||'',b.album_name||'')||(Number(a.album_position)||Infinity)-(Number(b.album_position)||Infinity)||titleOrder(a,b));
  const captionChoices=recordedCaption()?[{recording:recorded.generation_id}]:selectedCaptions.size?[...selectedCaptions].map(id=>captions.find(r=>r.id===id)).filter(Boolean).map(r=>({id:r.id,revision:selectedCaptions.size===1?q('hostedCaptionRevision').value||r.revision:r.revision})):[null];
  if(order==='caption')captionChoices.sort((a,b)=>titleCompare(a?.id||'',b?.id||''));
  if(campaignMode!=='batch'){
   if(remixIndex>=0||recordedCaption()||recorded&&q('hostedRecordedLyrics').checked)throw Error('Select saved lyrics and captions, not frozen remix sources');
   if(['random','untested'].includes(values.caption_mode))throw Error('Durable campaigns require explicit selections, not lucky dip or untested pairs');
   if(campaignMode==='research'&&!selectedCaptions.size)throw Error('Select explicit caption revisions for research');
   const workers=[...q('hostedCampaignWorkers').selectedOptions].map(o=>o.value),name=values.campaign_name.trim();
   if(!workers.length||!name)throw Error('Enter a name and select allowed workers');
   const total=chosen.length*captionChoices.length*combos.length*repetitions;
   if(total<1||total>100000)throw Error('Choose 1–100,000 total takes');
   const payload={name,purpose:campaignMode,workers,inputs:chosen.map(r=>({id:r.id,revision:r.revision})),captions:captionChoices,recipes:combos,repetitions,order:order==='caption'?'caption':order==='shuffle'?'shuffle':'song',...(values.priority!==''?{priority:Number(values.priority)}:{})};
   const signature=JSON.stringify(payload);if(campaignPending?.signature!==signature)campaignPending={signature,id:crypto.randomUUID().replaceAll('-','')};
   if(!confirm('Start '+total+' full-track takes with '+workers.length+' allowed workers?'))return;
   const result=await send(url+'/campaigns',{...payload,id:campaignPending.id});campaignPending=null;
   message.textContent='Created · '+result.total+' planned takes. Manage in Job scheduler.';return;
  }
  if(values.caption_mode==='untested'){
   if(remixIndex>=0)throw Error('Finish or clear the remix drafts before starting a continuous plan');
   if(!selectedCaptions.size||recordedCaption()||recorded&&q('hostedRecordedLyrics').checked)throw Error('Select saved lyric and caption variants, not frozen remix sources');
   if(combos.length!==1||repetitions!==1)throw Error('Untested pairs uses one generation per pair. Choose a single set of parameters and one repetition.');
   if(!confirm('Continuously test only unseen pairs from '+chosen.length+' lyric variants and '+captionChoices.length+' caption variants? Stop the plan at any time in Job scheduler.'))return;
   const result=await send(url+'/pair-plans',{id:crypto.randomUUID().replaceAll('-',''),inputs:chosen.map(r=>({id:r.id,revision:r.revision})),captions:captionChoices,parameters:combos[0],...(values.priority!==''?{priority:Number(values.priority)}:{})});
   message.textContent='Untested-pair plan created · '+(result.candidates??'')+' candidate pairs. Manage it in Job scheduler.';return;
  }
  const perTrack=values.caption_mode==='random'?luckyChoices(values,captionChoices).length:captionChoices.length;
  if(chosen.length*combos.length*perTrack*repetitions>maxSubmission)throw Error('Choose no more than '+maxSubmission+' takes per submission');
  const make=(input,c,parameters)=>({input:input.id,revision:input.revision,repetitions,worker_id:values.worker_id||null,parameters,...(values.priority!==''?{priority:Number(values.priority)}:{}),...(c?{caption_selection:c}:{}),
   ...(recorded&&q('hostedRecordedLyrics').checked&&String(input.song_key)===String(recorded.song_key)&&String(input.variant_key)===String(recorded.variant_key)?{lyrics_recording:recorded.generation_id}:{})});
  const signature=JSON.stringify([values,pairs,chosen.map(r=>[r.id,r.revision]),captionChoices,recorded?.generation_id,q('hostedRecordedLyrics').checked]);
  let payloads=pending?.signature===signature?pending.payloads:chosen.flatMap(input=>luckyChoices(values,captionChoices,true).flatMap(c=>combos.map(parameters=>make(input,c,parameters))));
  if(order==='caption'&&pending?.signature!==signature)payloads.sort((a,b)=>titleCompare(a.caption_selection?.id||'',b.caption_selection?.id||''));
  const total=payloads.reduce((n,p)=>n+p.repetitions,0);
  if(recorded){const blanks=(recorded.missing||[]).filter(k=>!autoCheckpoints.has(k)&&!values[k]?.trim());if(blanks.length&&!confirm('Original values are unavailable for '+blanks.join(', ')+'. Use automatic worker checkpoint selection or saved defaults for these fields?'))return;}
  if(total>maxSubmission)throw Error('Choose no more than '+maxSubmission+' takes per submission');

  if(pending?.signature!==signature){
   if(order==='shuffle'){
    payloads=payloads.flatMap(p=>Array.from({length:repetitions},()=>({...p,repetitions:1})));
    for(let i=payloads.length-1;i>0;i--){const j=Math.floor(Math.random()*(i+1));[payloads[i],payloads[j]]=[payloads[j],payloads[i]];}
   }
   pending={signature,payloads,ids:payloads.map(()=>crypto.randomUUID().replaceAll('-','')),done:0};
  }
  payloads=pending.payloads;
  const queued=()=>payloads.slice(0,pending.done).reduce((n,p)=>n+p.repetitions,0);
  if(total>1&&!confirm('Queue '+total+' takes across '+chosen.length+' variants'+(values.caption_mode==='random'?' with '+perTrack+' randomly selected captions per variant':', '+captionChoices.length+' caption choices')+'?'))return;
  try{
   for(let i=pending.done;i<payloads.length;i++){
    const result=await send(url+'/batches',{...payloads[i],id:pending.ids[i]});
    pending.done=i+1;message.textContent=queued()+' / '+total+' takes queued.';
   }
  }catch(error){throw Error(queued()+' / '+total+' takes queued. '+error.message+' Retry unchanged settings to resume without duplicates.');}
  const completed=total+' takes queued.';
  pending=null;
  if(remixIndex>=0){
   remixDrafts[remixIndex].done=true;
   const next=remixDrafts.findIndex(item=>!item.done);
   if(next>=0){await activateRemix(next);message.textContent=completed+' Next remix ready.';}
   else{remixIndex=-1;remixDrafts=[];recorded=null;q('hostedRecordedSource').hidden=true;q('hostedRecordedCaption').checked=false;q('hostedRecordedLyrics').checked=false;selected.clear();selectedCaptions.clear();paintTracks();paintCaptions();count();paintRemixes();message.textContent=completed+' All remix drafts submitted.';}
  }
  try{await refresh();}catch(error){toast('Queued successfully. Worker status refresh failed: '+error.message);}
 });
 const revisionSelect=q('hostedWritingRevision');
 const snapshot=()=>JSON.stringify(fields());
 const dirty=()=>snapshot()!==writingBaseline;
 function updateWritingState(){
  const label=q('hostedWritingState');
  label.textContent=(editing?'Revision '+(editing.viewed_revision||editing.revision):'New lyric set')+(dirty()?' · Unsaved changes':'');
  label.dataset.dirty=String(dirty());
  q('hostedLegacyCaption').hidden=!writing.elements.caption.value.trim();
  q('hostedNewVariant').disabled=!editing||writingSaving||writingLoading;
 }
 function lockWriting(){
  writing.inert=writingLoading||writingSaving;
  q('hostedSaveLyrics').disabled=writingLoading||writingSaving;
  q('hostedNewInput').disabled=writingSaving;
  updateWritingState();
 }
 writing.addEventListener('input',updateWritingState);
 writing.addEventListener('change',updateWritingState);
 window.addEventListener('beforeunload',event=>{if(dirty()){event.preventDefault();event.returnValue='';}});
 function mayReplace(){return !dirty()||confirm('Discard unsaved lyric and song detail changes?');}
 function installVersions(result,revision){
  options(revisionSelect,result.versions.map(row=>[String(row.revision),'Revision '+row.revision+(row.revision===result.current?' (current)':'')+(row.editor?.startsWith('worker:')?' · imported':'')+' · '+new Date(row.created_at).toLocaleDateString()]));
  revisionSelect.value=String(revision);revisionSelect.disabled=false;
 }
 function loadFields(value){
  const meta=value.metadata;
  if(!meta||typeof meta.lyrics!=='string')throw Error('This saved revision has no readable lyrics payload. The current draft was preserved.');
  for(const name of ['title','song_id','variant_id','cluster','style','language','lyrics','caption','version_name','version_note','album_name','album_position','inspiration_author','inspiration_track']){
   writing.elements[name].value=meta[name]??({title:value.title,song_id:value.song_key,variant_id:value.variant_key,language:'en'}[name]??'');
  }
  writing.elements.do_not_release.checked=meta.do_not_release===true;
  censor?.setIgnores(meta.censor_ignores||[]);paintCredits(meta.label||'',meta.artists||[]);writing.elements.lyrics.dispatchEvent(new Event('input',{bubbles:true}));
  writing.elements.lyrics.scrollTop=0;
  writing.elements.song_id.readOnly=writing.elements.variant_id.readOnly=true;
 }
 async function loadSong(id,revision=null){
  if(writingSaving)return;
  if(!revision&&editing?.id===id&&!writingLoading&&(!editing.viewed_revision||editing.viewed_revision===editing.revision)){toggleSongLibrary(false);return;}
  if(!mayReplace()){revisionSelect.value=String(editing?.viewed_revision||editing?.revision||'');return;}
  const request=++writingRequest;writingLoading=true;lockWriting();writingStatus.textContent='Opening saved lyrics…';
  try{
   const path=url+'/inputs/'+encodeURIComponent(id);
   const [value,history]=await Promise.all([send(path+(revision?'/versions/'+encodeURIComponent(revision):'')),send(path+'/versions')]);
   if(request!==writingRequest)return;
   loadFields(value);editing=value;installVersions(history,value.viewed_revision||value.revision);writingBaseline=snapshot();
   writingStatus.textContent=revision?'Viewing revision '+value.viewed_revision+'; saving creates a new revision.':'';
   paintWritingLibrary();toggleSongLibrary(false);
  }catch(error){if(request===writingRequest){writingStatus.textContent='Could not open lyrics: '+error.message;revisionSelect.value=String(editing?.viewed_revision||editing?.revision||'');}}
  finally{if(request===writingRequest){writingLoading=false;lockWriting();}}
 }
 q('hostedNewInput').onclick=()=>{
  if(writingSaving||!mayReplace())return;
  ++writingRequest;writingLoading=false;editing=null;writing.reset();censor?.setIgnores([]);writing.elements.caption.value='';
  revisionSelect.replaceChildren(new Option('Not saved yet',''));revisionSelect.disabled=true;
  writing.elements.song_id.readOnly=writing.elements.variant_id.readOnly=false;
  paintCredits();writing.elements.lyrics.dispatchEvent(new Event('input',{bubbles:true}));
  writingBaseline=snapshot();writingStatus.textContent='';lockWriting();paintWritingLibrary();writing.elements.title.focus();
 };
 revisionSelect.onchange=()=>{if(editing)void loadSong(editing.id,revisionSelect.value);};
 async function persistLyrics(newVariant){
  if(writingLoading||writingSaving||!writing.reportValidity())return;
  if(newVariant&&(!editing||!confirm('Save as a new lyric variant without replacing the existing lyrics?')))return;
  writingSaving=true;lockWriting();writingStatus.textContent='Saving lyrics…';
  try{
   const values=fields(),expected=editing?.revision||0;
   if(editing&&values.title!==editing.title&&!confirm('Rename the parent song and all linked recordings to '+values.title+'?'))return;
   if(newVariant){
    const variants=inputs.filter(r=>r.song_key===editing.song_key).map(r=>Number(r.variant_key)||0);
    values.song_id=editing.song_key;values.variant_id=String(Math.max(Number(editing.variant_key)||0,...variants)+1);
   }
   const saved=await send(url+'/inputs',{...values,expected_revision:newVariant?0:expected,...(editing?{expected_title:editing.title}:{}),parameters:editing?.parameters||{}});
   editing={parameters:editing?.parameters||{},...saved};writing.elements.song_id.value=saved.song_key;writing.elements.variant_id.value=saved.variant_key;
   writing.elements.song_id.readOnly=writing.elements.variant_id.readOnly=true;
   writingBaseline=snapshot();let status=newVariant?'Saved new lyric variant '+saved.variant_key+'.':'Saved revision '+saved.revision+'.';
   try{await Promise.all([recipes(),send(url+'/inputs/'+encodeURIComponent(saved.id)+'/versions').then(history=>installVersions(history,saved.revision))]);paintWritingLibrary();}
   catch(error){status+=' Library refresh failed: '+error.message;}
   writingStatus.textContent=status+(saved.publication_warning?' '+saved.publication_warning:'');
  }catch(error){writingStatus.textContent=error.message;}
  finally{writingSaving=false;lockWriting();}
 }
 q('hostedNewVariant').onclick=()=>void persistLyrics(true);
 writing.onsubmit=event=>{event.preventDefault();void persistLyrics(false);};
 q('hostedInspectCaption').onclick=async()=>{
  selectWritingPanel('captions');
  if(!authoringReady)await loadAuthoring();
  if(authoringReady)designer?.importText(writing.elements.caption.value);
 };
 let authoringRequest=null;
 function loadAuthoring(){
  if(authoringRequest)return authoringRequest;
  authoringRequest=(async()=>{
   try{
    const authoring=await send('/writing/authoring');designer.configure(authoring);authoringReady=true;
    q('hostedAlbumNames').replaceChildren(...(authoring.albums||[]).map(name=>new Option(name,name)));
    q('hostedGenreRoots').replaceChildren(...(authoring.clusters||[]).map(name=>new Option(name,name)));
   }catch(error){toast('Caption catalogue unavailable: '+error.message);}
   finally{authoringRequest=null;}
  })();return authoringRequest;
 }
 q('hostedRecordedCaption').onchange=()=>{if(recordedCaption())selectedCaptions.clear();paintCaptions();void captionVersions();};
 q('hostedClearRecorded').onclick=()=>{recorded=null;q('hostedRecordedSource').hidden=true;q('hostedRecordedCaption').checked=false;q('hostedRecordedLyrics').checked=false;count();};
 async function loadRecording(data){
   recorded=data;pending=null;selected.clear();selectedCaptions.clear();
   queue.reset();queue.elements.caption_mode.value='all';queue.elements.caption_mode.onchange();queue.elements.worker_id.value='';queue.elements.repetitions.value='1';
   for(const [key,value] of Object.entries(data.parameters))if(queue.elements[key]&&!autoCheckpoints.has(key)&&value!=null){const field=queue.elements[key];if(field.tagName==='SELECT'&&![...field.options].some(o=>o.value===String(value)))field.add(new Option(String(value)+' (recorded)',String(value)));field.value=String(value);}
   for(const id of ['hostedTrackSearch','hostedCaptionSearch','hostedTrackAge','hostedCaptionAge','hostedCaptionRoot','hostedCaptionSource'])q(id).value='';
   const input=inputs.find(r=>String(r.song_key)===String(data.song_key)&&String(r.variant_key)===String(data.variant_key)&&r.enabled!==false&&r.enabled!==0);
   if(input)selected.add(input.id);
   q('hostedRecordedSource').hidden=false;
   q('hostedRecordedTitle').textContent=data.title+' · Variant '+data.variant_key+' · '+[data.cluster,data.style].filter(Boolean).join(' / ');
   q('hostedRecordedLyrics').checked=!!input&&data.lyrics!==null;
   q('hostedRecordedLyrics').disabled=!input||data.lyrics===null;
   q('hostedRecordedCaption').checked=!!data.caption.trim()&&data.caption_enabled!==false;
   q('hostedRecordedCaption').disabled=!data.caption.trim()||data.caption_enabled===false;
   q('hostedRecordedWarnings').textContent=[...(data.warnings||[]),...(!input?['Original lyric variant is unavailable or disabled. Select another variant.']:data.lyrics===null?['Recorded lyrics unavailable; using the current lyric revision.']:[])].join(' ');
   message.textContent='';paintTracks();paintCaptions();await captionVersions();count();
   for(const [id,key] of [['hostedTrackTable',input?.id]])if(key)q(id).querySelector('[data-id="'+CSS.escape(key)+'"]')?.scrollIntoView({block:'nearest'});
 }

 function snapshotRemix(){
  if(remixIndex<0||remixDrafts[remixIndex].done)return;
  remixDrafts[remixIndex].draft={values:Object.fromEntries(new FormData(queue)),selected:[...selected],captions:[...selectedCaptions],revision:q('hostedCaptionRevision').value,recorded:!!recorded,lyrics:q('hostedRecordedLyrics').checked,caption:q('hostedRecordedCaption').checked,pending};
 }
 function paintRemixes(){
  const list=q('hostedRemixList');list.hidden=!remixDrafts.length;
  const remaining=remixDrafts.filter(row=>!row.done).length;
  q('hostedRemixCount').textContent=remaining+' remix drafts remaining';
  const cards=q('hostedRemixCards');cards.replaceChildren();
  for(const [i,item] of remixDrafts.entries()){
   const button=document.createElement('button');button.type='button';button.disabled=item.done||remixSwitching;button.setAttribute('aria-pressed',String(i===remixIndex));
   const title=document.createElement('strong'),detail=document.createElement('small');title.textContent=item.data.title+' · Variant '+item.data.variant_key;detail.textContent=item.done?'Queued':(item.data.style||'Recorded caption')+' · '+item.data.generation_id.slice(0,8);
   button.append(title,detail);button.onclick=()=>{if(!queue.querySelector('[type=submit]').disabled)activateRemix(i).catch(e=>toast(e.message));};cards.append(button);
  }
 }
 async function activateRemix(index){
  if(remixSwitching||index===remixIndex||!remixDrafts[index]||remixDrafts[index].done)return;
  snapshotRemix();remixSwitching=true;remixIndex=index;paintRemixes();
  const submit=queue.querySelector('[type=submit]'),wasDisabled=submit.disabled;submit.disabled=true;
  try{
   const item=remixDrafts[index];await loadRecording(item.data);
   const draft=item.draft;
   if(draft){
    for(const [key,value] of Object.entries(draft.values))if(queue.elements[key]){const field=queue.elements[key];if(field.tagName==='SELECT'&&![...field.options].some(o=>o.value===value))field.add(new Option(value+' (saved draft)',value));field.value=value;}
    selected.clear();for(const id of draft.selected)if(inputs.some(r=>r.id===id&&r.enabled!==false&&r.enabled!==0))selected.add(id);
    selectedCaptions.clear();for(const id of draft.captions)if(captions.some(r=>r.id===id&&r.enabled!==false&&r.enabled!==0))selectedCaptions.add(id);
    if(!draft.recorded){recorded=null;q('hostedRecordedSource').hidden=true;}
    q('hostedRecordedLyrics').checked=!!recorded&&draft.lyrics;q('hostedRecordedCaption').checked=!!recorded&&draft.caption;
    pending=draft.pending;queue.elements.caption_mode.onchange();paintTracks();paintCaptions();await captionVersions();
    if([...q('hostedCaptionRevision').options].some(o=>o.value===draft.revision))q('hostedCaptionRevision').value=draft.revision;
    count();
   }
  }finally{remixSwitching=false;submit.disabled=wasDisabled;paintRemixes();}
 }
 q('hostedClearRemixes').onclick=()=>{
  if(queue.querySelector('[type=submit]').disabled||!confirm('Discard remaining remix drafts? Already queued jobs will not be cancelled.'))return;
  remixDrafts=[];remixIndex=-1;pending=null;recorded=null;
  q('hostedRecordedSource').hidden=true;q('hostedRecordedCaption').checked=false;q('hostedRecordedLyrics').checked=false;
  queue.reset();selected.clear();selectedCaptions.clear();queue.elements.caption_mode.onchange();paintTracks();paintCaptions();void captionVersions();count();paintRemixes();
 };
 writingBaseline=snapshot();updateWritingState();
 const browseIds=['hostedTrackSearch','hostedTrackAge','hostedTrackSort','hostedCaptionSearch','hostedCaptionAge','hostedCaptionSort','hostedCaptionRoot','hostedCaptionSource','hostedWritingSearch','hostedWritingAge','hostedWritingSort','hostedShowDisabled'];
 let browseState=null,browseAccount=null;
 const scrollIds=['hostedTrackTable','hostedCaptionTable','hostedWritingLibrary','captionLibraryTree'];
 const rememberScroll=()=>{for(const id of scrollIds)browseState?.saveScroll(id,q(id));};
 const restoreScroll=()=>{for(const id of scrollIds)browseState?.restoreScroll(id,q(id));};
 function setAccount(profile){
  const key=profile.username||profile.login;
  if(key===browseAccount)return;
  lyricsCompare.reset();captionsCompare.reset();selected.clear();selectedCaptions.clear();browseAccount=key;browseState=browserState('generation-writing',profile);browseState.restoreFields(browseIds,q,{dynamic:['hostedCaptionRoot']});
 }
 for(const id of scrollIds.slice(0,3))q(id)?.addEventListener('scroll',()=>browseState?.saveScroll(id,q(id)));
 for(const id of browseIds){q(id)?.addEventListener('change',()=>browseState?.saveFields(browseIds,q));q(id)?.addEventListener('input',()=>browseState?.saveFields(browseIds,q));}
 return {
  setAccount,setCampaignMode,
  async openWriting(){
   if(!designer){
    lyricEditor(writing.elements.lyrics,{language:writing.elements.language});
    censor=writingCensorship(writing.elements.lyrics,q('writingCensorPanel'),{api:send,toast,changed:updateWritingState});
    designer=captionDesigner(q('cloudCaptionDesigner'),{api:send,toast,matrixBrowser:true,onLibraryChange:open=>browseState?.write({captionLibraryOpen:open}),onLibraryRendered:()=>browseState?.restoreScroll('captionLibraryTree',q('captionLibraryTree')),compareSelector:row=>captionsCompare.selector(row),onAvailability:row=>send(url+'/availability',{kind:'caption',id:row.id,enabled:row.enabled===false||row.enabled===0}),onIdentity:(id,value)=>send('/writing/caption-library/'+encodeURIComponent(id)+'/identity',value)});
    const fields=['captionLibrarySearch','captionShowDisabled','captionOrigin'];
    const prefs=browserState('writing-captions',{username:browseAccount});
    prefs.restoreFields(fields,q,{dynamic:false});prefs.bindFields(fields,q);
    q('captionLibraryTree').addEventListener('scroll',()=>browseState?.saveScroll('captionLibraryTree',q('captionLibraryTree')));
    const saved=browseState?.read()||{};
    toggleSongLibrary(saved.songLibraryOpen??!q('hostedWritingLibraryPane').hidden);
    selectWritingPanel(['lyrics','captions','overview'].includes(saved.writingPanel)?saved.writingPanel:'overview');
   }
   // Fetch separately: a failed caption or roster request must not prevent
   // opening a saved lyric set. Do not reconstruct either editor on tab switch.
   void censor.refresh();const result=await Promise.allSettled([recipes(),loadAuthoring(),send('/releases/roster').then(profiles=>{
    const hadChanges=dirty(),label=writing.elements.label.value,artists=[...writing.elements.artists.selectedOptions].map(option=>option.value);
    roster=profiles.labels;paintCredits(label,artists);if(!hadChanges)writingBaseline=snapshot();updateWritingState();
   })]);
   if(result[0].status==='rejected')writingStatus.textContent='Lyric library unavailable: '+result[0].reason.message;
   if(result[2].status==='rejected')toast('Credits unavailable: '+result[2].reason.message);
   restoreScroll();
  },
  async openSong({songId,variantId}){
   const matches=inputs.filter(row=>String(row.song_key)===String(songId)&&String(row.variant_key)===String(variantId));
   if(matches.length!==1)throw Error('The release does not identify exactly one current lyric variant. Check its song / variant links in Releases.');
   selectWritingPanel('lyrics');await loadSong(matches[0].id);
  },
  async benchDraft(kind,meta,trial){
   if(kind==='captions'){selectWritingPanel('captions');if(!authoringReady)await loadAuthoring();if(authoringReady)designer.importText(meta.caption);return;}
   if(!mayReplace())return;
   const update=trial.input_id&&confirm('Use the original lyric set as the basis for a new revision? Cancel creates a new song draft instead.');
   if(update){
    const current=await send(url+'/inputs/'+encodeURIComponent(trial.input_id));
    if(current.revision!==trial.input_revision)throw Error('The original lyrics have changed since this trial. Send as a new song instead.');
    loadFields(current);editing=current;installVersions(await send(url+'/inputs/'+encodeURIComponent(trial.input_id)+'/versions'),current.revision);writingBaseline=snapshot();
   }else{
    editing=null;writing.reset();censor?.setIgnores([]);writing.elements.caption.value='';writing.elements.song_id.readOnly=writing.elements.variant_id.readOnly=false;paintCredits();revisionSelect.replaceChildren(new Option('Not saved yet',''));revisionSelect.disabled=true;writingBaseline=snapshot();
   }
   for(const key of ['title','lyrics','cluster','style'])writing.elements[key].value=meta[key]||'';
   writing.elements.lyrics.dispatchEvent(new Event('input',{bubbles:true}));selectWritingPanel('lyrics');updateWritingState();paintWritingLibrary();
   writingStatus.textContent='Trial loaded as a draft. Save to keep these lyrics.';
  },
  canLoadRecording(){
   if(queue.querySelector('[type=submit]').disabled)return false;
   return !(remixDrafts.some(item=>!item.done)||selected.size||selectedCaptions.size||recorded||[...queue.querySelectorAll('.generation-parameters input,.generation-parameters select')].some(i=>!['repetitions','random_roots','random_captions','caption_mode','order','worker_id','campaign_mode','campaign_name','campaign_pattern','campaign_workers'].includes(i.name)&&i.value.trim()))||confirm('Replace the current generation selections and parameters with this recording?');
  },
  async loadRecordings(data){
   remixDrafts=data.map(row=>({data:row,done:false,draft:null}));remixIndex=-1;
   await activateRemix(0);
  },
  async open(profile){
   setAccount(profile);account=profile;
   const staff=['owner','studio'].includes(account.role);
   q('generationManageJobs').hidden=!staff;q('hostedScopedQueue').hidden=staff;q('hostedWorkerLabel').hidden=!staff;q('hostedCaptionBrowser').hidden=!staff;if(!staff)selectedCaptions.clear();
   if(staff){try{captions=(await send('/writing/caption-library')).captions;for(const id of selectedCaptions)if(!captions.some(r=>r.id===id&&r.enabled!==0&&r.enabled!==false))selectedCaptions.delete(id);options(q('hostedCaptionRoot'),[['','All roots'],...[...new Set(captions.map(c=>c.cluster))].sort(titleCompare).map(v=>[v,v])]);paintCaptions();await captionVersions();}catch(error){message.textContent='Caption catalogue unavailable: '+error.message;}}else captions=[];
   await Promise.all([recipes(),refresh()]);restoreScroll();
   timer=setInterval(()=>{if(!root.hidden&&!document.hidden)refresh().catch(error=>{message.textContent=error.message;});},15000);
  },
  close(){rememberScroll();version++;++researchTicket;for(const a of q('hostedResearchResults').querySelectorAll('audio'))a.pause();clearInterval(timer);clearTimeout(hoverTimer);++hoverTicket;hoverPopup?.remove();hoverPopup=null;},
 };
}

