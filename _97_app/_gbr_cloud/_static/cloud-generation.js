import {expression} from '/tools/generation/expressions.js';
import {lyricEditor} from '/tools/writing/lyric-editor.js';
import {captionDesigner} from '/tools/writing/caption-designer.js';
export function initHostedGeneration({send,toast=()=>{}}){
 const q=id=>document.getElementById(id);
 const root=q('cloudGeneration'),queue=q('hostedQueueForm'),writing=q('hostedWritingForm');
 const message=q('hostedQueueStatus'),writingStatus=q('hostedWritingStatus');
 let account,inputs=[],selectedBatch=null,editing=null,timer,version=0,pending=null;
 let refreshing=false,batchRows=[],stopping=false;
 const selectedBatches=new Set(),selectedTakes=new Set();
 const url='/cloud-generation';
 const selected=new Set(),selectedCaptions=new Set();
 let captions=[],visibleTracks=[],visibleCaptions=[],captionVersionRequest=0;
 const age=(value,days)=>!days||value&&Date.now()-value<=Number(days)*86400000;
 const stamp=row=>Date.parse(row.updated_at)||0;
 const titleCompare=(a,b)=>a.localeCompare(b,undefined,{numeric:true,sensitivity:'base'});
 function grid(id,rows,selection,title,subtitle,changed){
  const root=q(id),fragment=document.createDocumentFragment();
  for(const row of rows){
   const button=document.createElement('button');button.type='button';button.className='generation-card';
   button.setAttribute('aria-pressed',String(selection.has(row.id)));button.dataset.id=row.id;
   const name=document.createElement('strong'),meta=document.createElement('small');name.textContent=title(row);meta.textContent=subtitle(row);
   button.append(name,meta);button.onclick=()=>{selection.has(row.id)?selection.delete(row.id):selection.add(row.id);button.setAttribute('aria-pressed',String(selection.has(row.id)));changed();};fragment.append(button);
  }
  if(!rows.length){const empty=document.createElement('p');empty.className='generation-empty';empty.textContent='No matching items';fragment.append(empty);}
  root.replaceChildren(fragment);
 }
 function count(){q('hostedSelectionCount').textContent=selected.size+' selected · '+visibleTracks.length+' visible';q('hostedCaptionCount').textContent=selectedCaptions.size?selectedCaptions.size+' selected · '+visibleCaptions.length+' visible':'Saved song captions · '+visibleCaptions.length+' visible';updatePlan();}
 function paintTracks(){
  const query=q('hostedTrackSearch').value.toLowerCase(),sort=q('hostedTrackSort').value;
  visibleTracks=inputs.filter(r=>age(stamp(r),q('hostedTrackAge').value)&&[r.title,r.song_key,r.variant_key,r.version_name].join(' ').toLowerCase().includes(query)).sort((a,b)=>sort==='title'?titleCompare(a.title,b.title)||titleCompare(a.variant_key,b.variant_key):(sort==='new'?stamp(b)-stamp(a):stamp(a)-stamp(b))||titleCompare(a.title,b.title));
  grid('hostedTrackTable',visibleTracks,selected,r=>r.title,r=>[r.version_name||'Variant '+r.variant_key,'#'+r.song_key].join(' · '),count);count();
 }
 function paintCaptions(){
  const sort=q('hostedCaptionSort').value,query=q('hostedCaptionSearch').value.toLowerCase(),root=q('hostedCaptionRoot').value,source=q('hostedCaptionSource').value;
  visibleCaptions=captions.filter(r=>age((r.updated_at||0)*1000,q('hostedCaptionAge').value)&&(!root||r.cluster===root)&&(!source||r.source===source)&&[r.cluster,r.style,r.version,r.id].join(' ').toLowerCase().includes(query)).sort((a,b)=>sort==='title'?titleCompare(a.style,b.style):(sort==='new'?(b.updated_at||0)-(a.updated_at||0):(a.updated_at||0)-(b.updated_at||0))||titleCompare(a.style,b.style));
  grid('hostedCaptionTable',visibleCaptions,selectedCaptions,r=>r.style,r=>[r.cluster,r.version&&r.version!==r.style?r.version:r.source].join(' · '),()=>{count();void captionVersions();});count();
 }
 q('hostedTrackSearch').oninput=paintTracks;q('hostedTrackAge').onchange=q('hostedTrackSort').onchange=paintTracks;
 q('hostedCaptionSearch').oninput=paintCaptions;
 for(const id of ['hostedCaptionAge','hostedCaptionSort','hostedCaptionRoot','hostedCaptionSource'])q(id).onchange=paintCaptions;
 q('hostedClearTracks').onclick=()=>{selected.clear();paintTracks();};
 q('hostedAllTracks').onclick=()=>{visibleTracks.forEach(r=>selected.add(r.id));paintTracks();};
 q('hostedClearCaptions').onclick=()=>{selectedCaptions.clear();paintCaptions();void captionVersions();};
 q('hostedAllCaptions').onclick=()=>{visibleCaptions.forEach(r=>selectedCaptions.add(r.id));paintCaptions();void captionVersions();};
 async function captionVersions(){
  const request=++captionVersionRequest,select=q('hostedCaptionRevision'),id=selectedCaptions.size===1?[...selectedCaptions][0]:null;
  select.replaceChildren(new Option('Current versions',''));select.disabled=true;
  if(!id)return;
  try{const data=await send('/writing/caption-library/'+encodeURIComponent(id));if(request!==captionVersionRequest)return;
   options(select,[[data.current,'Current'],...data.versions.map(v=>[v.id,new Date(v.saved_at*1000).toLocaleString()])]);select.disabled=false;
  }catch(error){message.textContent=error.message;}
 }
 let designer,roster=[],writingRequest=0,writingLoading=false,writingSaving=false,libraryReady=false,writingBaseline='',authoringReady=false;
 const fields=()=>({...Object.fromEntries(new FormData(writing)),artists:[...writing.elements.artists.selectedOptions].map(option=>option.value)});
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
  for(const id of selected)if(!inputs.some(r=>r.id===id))selected.delete(id);paintTracks();paintWritingLibrary();
 }
 const displayTitle=row=>row.title||'Untitled';
 function paintWritingLibrary(){
  const query=q('hostedWritingSearch').value.trim().toLowerCase(),sort=q('hostedWritingSort').value;
  const tokens=query.split(/\s+/).filter(Boolean);
  const rows=inputs.filter(r=>age(stamp(r),q('hostedWritingAge').value)&&tokens.every(token=>[r.title,r.version_name,r.variant_key,r.song_key].join(' ').toLowerCase().replaceAll('-',' ').includes(token.replaceAll('-',' ')))).sort((a,b)=>sort==='title'?titleCompare(displayTitle(a),displayTitle(b))||titleCompare(a.variant_key,b.variant_key):(sort==='new'?stamp(b)-stamp(a):stamp(a)-stamp(b))||titleCompare(displayTitle(a),displayTitle(b)));
  const list=q('hostedWritingLibrary'),fragment=document.createDocumentFragment(),scroll=list.scrollTop;
  q('hostedWritingCount').textContent=rows.length+' / '+inputs.length;
  for(const row of rows){
   const button=document.createElement('button');button.type='button';button.dataset.id=row.id;button.setAttribute('aria-current',String(editing?.id===row.id));
   const title=document.createElement('strong');title.textContent=displayTitle(row).replaceAll('-',' ');
   const detail=document.createElement('small');detail.textContent='Variant '+row.variant_key+(row.version_name?' · '+row.version_name:'')+' · v'+row.revision;
   button.append(title,detail);button.onclick=()=>void loadSong(row.id);fragment.append(button);
  }
  if(!rows.length){const p=document.createElement('p');p.textContent=libraryReady?'No matching lyric sets.':'Loading lyric library…';fragment.append(p);}
  list.replaceChildren(fragment);list.scrollTop=scroll;
 }
 q('hostedWritingSearch').oninput=paintWritingLibrary;
 q('hostedWritingSort').onchange=q('hostedWritingAge').onchange=paintWritingLibrary;
 function selectWritingPanel(panel){
  q('writingDeck').dataset.panel=panel;
  for(const [key,tab,content] of [['lyrics','writingLyricsTab','hostedWriting'],['captions','writingCaptionsTab','writingCaptions']]){
   const active=panel===key;const button=q(tab);button.hidden=active;button.setAttribute('aria-expanded',String(active));
   q(content).hidden=!active;
  }
  if(panel==='lyrics')paintWritingLibrary();
  if(panel==='captions'&&!authoringReady)void loadAuthoring();
 }
 q('writingLyricsTab').onclick=()=>selectWritingPanel('lyrics');
 q('writingCaptionsTab').onclick=()=>selectWritingPanel('captions');
 for(const button of document.querySelectorAll('[data-writing-overview]'))button.onclick=()=>selectWritingPanel('overview');
 const nav=document.querySelector('.cloud-nav');
 if(nav&&globalThis.ResizeObserver)new ResizeObserver(()=>q('cloudWriting').style.setProperty('--writing-nav-height',nav.getBoundingClientRect().height+'px')).observe(nav);
 async function showBatch(id){
  if(selectedBatch!==id)selectedTakes.clear();selectedBatch=id;
  const view=version,result=await send(url+'/batches/'+encodeURIComponent(id));
  if(view!==version||selectedBatch!==id)return;
  q('hostedBatchDetails').hidden=false;q('hostedBatchTitle').textContent=result.title||'Generation batch';
  q('hostedTakes').replaceChildren(...result.jobs.map(row=>{
   const item=document.createElement('li');
   item.textContent=[`Take ${row.ordinal+1}`,row.status,row.worker,row.error||row.progress?.phase?.replaceAll('_',' ')].filter(Boolean).join(' · ');
   if(['queued','running'].includes(row.status)){
    const cancel=document.createElement('button');cancel.type='button';cancel.textContent='Cancel take';
    cancel.onclick=async()=>{if(!confirm('Cancel this take?'))return;cancel.disabled=true;
     try{await send(url+'/takes/'+encodeURIComponent(row.id)+'/cancel',{});await refresh();}
     catch(error){message.textContent=error.message;cancel.disabled=false;}};
    const check=document.createElement('input');check.type='checkbox';check.checked=selectedTakes.has(row.id);check.setAttribute('aria-label','Select take '+(row.ordinal+1));check.onchange=()=>{check.checked?selectedTakes.add(row.id):selectedTakes.delete(row.id);};item.prepend(check,' ');item.append(' ',cancel);
   }
   return item;
  }));
  const eligible=result.jobs.filter(row=>['queued','running'].includes(row.status));const active=eligible.length>0;
  let stop=q('hostedCancelSelectedTakes');if(!stop){stop=document.createElement('button');stop.type='button';stop.id='hostedCancelSelectedTakes';stop.textContent='Cancel selected takes';q('hostedTakes').before(stop);}
  stop.hidden=!active;stop.onclick=()=>cancelItems(eligible.filter(r=>selectedTakes.has(r.id)),'takes',selectedTakes);
  let cancelBatch=q('hostedCancelBatch');
  if(!cancelBatch){cancelBatch=document.createElement('button');cancelBatch.type='button';cancelBatch.id='hostedCancelBatch';cancelBatch.textContent='Cancel remaining takes';q('hostedTakes').before(cancelBatch);}
  cancelBatch.hidden=!active;cancelBatch.onclick=async()=>{if(!confirm('Cancel all unfinished takes in this batch?'))return;cancelBatch.disabled=true;
   try{await send(url+'/batches/'+encodeURIComponent(id)+'/cancel',{});await refresh();}
   catch(error){message.textContent=error.message;}finally{cancelBatch.disabled=false;}};
 }
 const activeBatch=r=>['queued','running'].includes(r.status);
 function batchControls(){
  const eligible=batchRows.filter(activeBatch),count=eligible.filter(r=>selectedBatches.has(r.id)).length;
  q('hostedSelectBatches').checked=eligible.length>0&&count===eligible.length;q('hostedSelectBatches').indeterminate=count>0&&count<eligible.length;
  q('hostedCancelSelectedBatches').disabled=stopping||!count;q('hostedCancelAllBatches').disabled=stopping||!eligible.length;
 }
 async function cancelItems(items,kind,selection){
  if(stopping||!items.length||!confirm('Cancel '+items.length+' '+kind+'? Running work may be lost.'))return;
  stopping=true;batchControls();let done=0,errors=[];
  for(const row of items){try{await send(url+'/'+kind+'/'+encodeURIComponent(row.id)+'/cancel',{});done++;selection.delete(row.id);}catch(e){errors.push(e.message);}}
  stopping=false;await refresh();message.textContent=done+' cancellation requests accepted.'+(errors.length?' '+errors.length+' failed: '+errors.join('; '):'');
 }
 q('hostedSelectBatches').onchange=()=>{for(const r of batchRows.filter(activeBatch))q('hostedSelectBatches').checked?selectedBatches.add(r.id):selectedBatches.delete(r.id);void refresh();};
 q('hostedCancelSelectedBatches').onclick=()=>cancelItems(batchRows.filter(r=>activeBatch(r)&&selectedBatches.has(r.id)),'batches',selectedBatches);
 q('hostedCancelAllBatches').onclick=()=>cancelItems(batchRows.filter(activeBatch),'batches',selectedBatches);
 async function refresh(){
  if(refreshing)return;
  const view=version;refreshing=true;
  try{
   const value=await send(url+'/batches');
   if(view!==version)return;
   q('hostedWorkers').textContent=value.online?`${value.online} generation ${value.online===1?'worker':'workers'} online`:'No generation workers online. Studio will hold queued takes.';
   options(queue.elements.worker_id,[['','Any available worker'],...value.workers.filter(row=>row.online).map(row=>[row.id,row.name+' · '+row.gpu+(row.online?'':' · offline')])]);
   batchRows=value.batches;for(const id of selectedBatches)if(!batchRows.some(r=>r.id===id&&activeBatch(r)))selectedBatches.delete(id);batchControls();
   q('hostedBatches').replaceChildren(...value.batches.map(row=>{
    const item=document.createElement('li'),button=document.createElement('button');
    button.type='button';button.className='quiet-button';
    button.textContent=`${row.title} · ${row.completed}/${row.takes} · ${row.status}`;
    button.onclick=()=>showBatch(row.id).catch(error=>{message.textContent=error.message;});
    if(activeBatch(row)){const check=document.createElement('input');check.type='checkbox';check.checked=selectedBatches.has(row.id);check.setAttribute('aria-label','Select batch '+row.title);check.onchange=()=>{check.checked?selectedBatches.add(row.id):selectedBatches.delete(row.id);batchControls();};item.append(check);}
    item.append(button);return item;
   }));
   if(selectedBatch)await showBatch(selectedBatch);
  }finally{refreshing=false;}
 }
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
 function parameterCombos(values,max=500){
  let combos=[{}];
  for(const key of [...Object.keys(numeric),'sampler','scheduler','dit','text_encoder']){
   if(!values[key]?.trim())continue;
   const vals=numeric[key]?expression(values[key],...numeric[key]).values:values[key].split(',').map(v=>v.trim());
   if(!vals.length||vals.some(v=>!v))throw Error('Enter explicit '+key+' values or leave blank');
   if(combos.length*vals.length>max)throw Error('Choose no more than 500 takes per submission');
   combos=combos.flatMap(c=>vals.map(v=>({...c,[key]:v})));
  }return combos;
 }
 function updatePlan(){
  try{const values=Object.fromEntries(new FormData(queue)),n=selected.size*Math.max(1,selectedCaptions.size)*Number(values.repetitions)*parameterCombos(values).length;q('hostedPlanCount').textContent=n+' takes'+(n>500?' · maximum 500':'');}
  catch{q('hostedPlanCount').textContent='Check parameters';}
 }
 queue.addEventListener('input',updatePlan);
 queue.onsubmit=action(queue,message,async()=>{
  const values=Object.fromEntries(new FormData(queue));
  const chosen=[...selected].map(id=>inputs.find(row=>row.id===id)).filter(Boolean);
  if(!chosen.length)throw Error('Choose at least one lyrics set');
  const repetitions=Number(values.repetitions),combos=parameterCombos(values);
  const order=values.order;
  const titleOrder=(a,b)=>titleCompare(a.title,b.title)||titleCompare(a.variant_key,b.variant_key);
  if(['alphabetical','caption'].includes(order))chosen.sort(titleOrder);
  if(order==='newest')chosen.sort((a,b)=>Number(b.song_key)-Number(a.song_key)||titleOrder(a,b));
  if(order==='oldest')chosen.sort((a,b)=>Number(a.song_key)-Number(b.song_key)||titleOrder(a,b));
  if(order==='filename')chosen.sort((a,b)=>titleCompare(a.file||a.song_key+'-'+a.variant_key,b.file||b.song_key+'-'+b.variant_key));
  if(order==='album')chosen.sort((a,b)=>titleCompare(a.album_name||'',b.album_name||'')||(Number(a.album_position)||Infinity)-(Number(b.album_position)||Infinity)||titleOrder(a,b));
  const captionChoices=selectedCaptions.size?[...selectedCaptions].map(id=>captions.find(r=>r.id===id)).filter(Boolean).map(r=>({id:r.id,revision:selectedCaptions.size===1?q('hostedCaptionRevision').value||r.revision:r.revision})):[null];
  if(order==='caption')captionChoices.sort((a,b)=>titleCompare(a?.id||'',b?.id||''));
  if(chosen.length*combos.length*captionChoices.length*repetitions>500)throw Error('Choose no more than 500 takes per submission');
  const make=(input,c,parameters)=>({input:input.id,revision:input.revision,repetitions,worker_id:values.worker_id||null,parameters,...(c?{caption_selection:c}:{})});
  let payloads=order==='caption'?captionChoices.flatMap(c=>chosen.flatMap(input=>combos.map(parameters=>make(input,c,parameters)))):chosen.flatMap(input=>captionChoices.flatMap(c=>combos.map(parameters=>make(input,c,parameters))));
  const total=payloads.length*repetitions;if(total>500)throw Error('Choose no more than 500 takes per submission');
  const signature=JSON.stringify([order,payloads]);
  if(pending?.signature!==signature){
   if(order==='shuffle'){
    payloads=payloads.flatMap(p=>Array.from({length:repetitions},()=>({...p,repetitions:1})));
    for(let i=payloads.length-1;i>0;i--){const j=Math.floor(Math.random()*(i+1));[payloads[i],payloads[j]]=[payloads[j],payloads[i]];}
   }
   pending={signature,payloads,ids:payloads.map(()=>crypto.randomUUID().replaceAll('-','')),done:0};
  }
  payloads=pending.payloads;
  const queued=()=>payloads.slice(0,pending.done).reduce((n,p)=>n+p.repetitions,0);
  if(total>1&&!confirm('Queue '+total+' takes across '+chosen.length+' variants, '+captionChoices.length+' caption choices and '+combos.length+' parameter combinations?'))return;
  try{
   for(let i=pending.done;i<payloads.length;i++){
    const result=await send(url+'/batches',{...payloads[i],id:pending.ids[i]});
    pending.done=i+1;selectedBatch=result.id;message.textContent=queued()+' / '+total+' takes queued.';
   }
  }catch(error){throw Error(queued()+' / '+total+' takes queued. '+error.message+' Retry unchanged settings to resume without duplicates.');}
  pending=null;
  await refresh();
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
  paintCredits(meta.label||'',meta.artists||[]);writing.elements.lyrics.dispatchEvent(new Event('input',{bubbles:true}));
  writing.elements.lyrics.scrollTop=0;
  writing.elements.song_id.readOnly=writing.elements.variant_id.readOnly=true;
 }
 async function loadSong(id,revision=null){
  if(writingSaving||(!revision&&editing?.id===id&&!writingLoading&&(!editing.viewed_revision||editing.viewed_revision===editing.revision)))return;
  if(!mayReplace()){revisionSelect.value=String(editing?.viewed_revision||editing?.revision||'');return;}
  const request=++writingRequest;writingLoading=true;lockWriting();writingStatus.textContent='Opening saved lyrics…';
  try{
   const path=url+'/inputs/'+encodeURIComponent(id);
   const [value,history]=await Promise.all([send(path+(revision?'/versions/'+encodeURIComponent(revision):'')),send(path+'/versions')]);
   if(request!==writingRequest)return;
   loadFields(value);editing=value;installVersions(history,value.viewed_revision||value.revision);writingBaseline=snapshot();
   writingStatus.textContent=revision?'Viewing revision '+value.viewed_revision+'; saving creates a new revision.':'';
   paintWritingLibrary();
  }catch(error){if(request===writingRequest){writingStatus.textContent='Could not open lyrics: '+error.message;revisionSelect.value=String(editing?.viewed_revision||editing?.revision||'');}}
  finally{if(request===writingRequest){writingLoading=false;lockWriting();}}
 }
 q('hostedNewInput').onclick=()=>{
  if(writingSaving||!mayReplace())return;
  ++writingRequest;writingLoading=false;editing=null;writing.reset();writing.elements.caption.value='';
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
   if(newVariant){
    const variants=inputs.filter(r=>r.song_key===editing.song_key).map(r=>Number(r.variant_key)||0);
    values.song_id=editing.song_key;values.variant_id=String(Math.max(Number(editing.variant_key)||0,...variants)+1);
   }
   const saved=await send(url+'/inputs',{...values,expected_revision:newVariant?0:expected,parameters:editing?.parameters||{}});
   editing={parameters:editing?.parameters||{},...saved};writing.elements.song_id.value=saved.song_key;writing.elements.variant_id.value=saved.variant_key;
   writing.elements.song_id.readOnly=writing.elements.variant_id.readOnly=true;
   writingBaseline=snapshot();let status=newVariant?'Saved new lyric variant '+saved.variant_key+'.':'Saved revision '+saved.revision+'.';
   try{await Promise.all([recipes(),send(url+'/inputs/'+encodeURIComponent(saved.id)+'/versions').then(history=>installVersions(history,saved.revision))]);paintWritingLibrary();}
   catch(error){status+=' Library refresh failed: '+error.message;}
   writingStatus.textContent=status;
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
 writingBaseline=snapshot();updateWritingState();
 return {
  async openWriting(){
   if(!designer){
    lyricEditor(writing.elements.lyrics,{language:writing.elements.language});
    designer=captionDesigner(q('cloudCaptionDesigner'),{api:send,toast});
   }
   // Fetch separately: a failed caption or roster request must not prevent
   // opening a saved lyric set. Do not reconstruct either editor on tab switch.
   const result=await Promise.allSettled([recipes(),loadAuthoring(),send('/releases/roster').then(profiles=>{
    const hadChanges=dirty(),label=writing.elements.label.value,artists=[...writing.elements.artists.selectedOptions].map(option=>option.value);
    roster=profiles.labels;paintCredits(label,artists);if(!hadChanges)writingBaseline=snapshot();updateWritingState();
   })]);
   if(result[0].status==='rejected')writingStatus.textContent='Lyric library unavailable: '+result[0].reason.message;
   if(result[2].status==='rejected')toast('Credits unavailable: '+result[2].reason.message);
  },
  async benchDraft(kind,meta,trial){
   if(kind==='captions'){selectWritingPanel('captions');if(!authoringReady)await loadAuthoring();if(authoringReady)designer.importText(meta.caption);return;}
   if(!mayReplace())return;
   const update=confirm('Use the original lyric set as the basis for a new revision? Cancel creates a new song draft instead.');
   if(update){
    const current=await send(url+'/inputs/'+encodeURIComponent(trial.input_id));
    if(current.revision!==trial.input_revision)throw Error('The original lyrics have changed since this trial. Send as a new song instead.');
    loadFields(current);editing=current;installVersions(await send(url+'/inputs/'+encodeURIComponent(trial.input_id)+'/versions'),current.revision);writingBaseline=snapshot();
   }else{
    editing=null;writing.reset();writing.elements.caption.value='';writing.elements.song_id.readOnly=writing.elements.variant_id.readOnly=false;paintCredits();revisionSelect.replaceChildren(new Option('Not saved yet',''));revisionSelect.disabled=true;writingBaseline=snapshot();
   }
   for(const key of ['title','lyrics','cluster','style'])writing.elements[key].value=meta[key]||'';
   writing.elements.lyrics.dispatchEvent(new Event('input',{bubbles:true}));selectWritingPanel('lyrics');updateWritingState();paintWritingLibrary();
   writingStatus.textContent='Trial loaded as a draft. Save to keep these lyrics.';
  },
  async open(profile){
   account=profile;
   const staff=['owner','studio'].includes(account.role);
   q('hostedWorkerLabel').hidden=!staff;q('hostedCaptionBrowser').hidden=!staff;if(!staff)selectedCaptions.clear();
   if(staff){try{captions=(await send('/writing/caption-library')).captions;for(const id of selectedCaptions)if(!captions.some(r=>r.id===id))selectedCaptions.delete(id);options(q('hostedCaptionRoot'),[['','All roots'],...[...new Set(captions.map(c=>c.cluster))].sort(titleCompare).map(v=>[v,v])]);paintCaptions();await captionVersions();}catch(error){message.textContent='Caption catalogue unavailable: '+error.message;}}else captions=[];
   await Promise.all([recipes(),refresh()]);
   timer=setInterval(()=>{if(!root.hidden&&!document.hidden)refresh().catch(error=>{message.textContent=error.message;});},6000);
  },
  close(){version++;clearInterval(timer);selectedBatch=null;q('hostedBatchDetails').hidden=true;},
 };
}
