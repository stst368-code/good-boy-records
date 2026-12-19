import {catalogueTable} from '/static/catalogue-table.js';
import {expression} from '/tools/generation/expressions.js';
import {lyricEditor} from '/tools/writing/lyric-editor.js';
import {captionDesigner} from '/tools/writing/caption-designer.js';
export function initHostedGeneration({send}){
 const q=id=>document.getElementById(id);
 const root=q('cloudGeneration'),queue=q('hostedQueueForm'),writing=q('hostedWritingForm');
 const message=q('hostedQueueStatus'),writingStatus=q('hostedWritingStatus');
 let account,inputs=[],selectedBatch=null,editing=null,timer,version=0,pending=null;
 let refreshing=false,batchRows=[],stopping=false;
 const selectedBatches=new Set(),selectedTakes=new Set();
 const url='/cloud-generation';
 const selected=new Set();
 const trackTable=catalogueTable({root:q('hostedTrackTable'),label:'Generation songs and variants',selection:()=>selected,onChange:selectionCount,columns:[['song_key','Song ID'],['variant_key','Variant']]});
 function selectionCount(){q('hostedSelectionCount').textContent=selected.size?selected.size+' selected (including hidden selections)':'';}
 let captions=[];
 const selectedCaptions=new Set();
 const captionTable=catalogueTable({root:q('hostedCaptionTable'),label:'Independent caption catalogue',groupNoun:'roots',leafNoun:'captions',selection:()=>selectedCaptions,onChange:()=>{q('hostedCaptionCount').textContent=selectedCaptions.size?selectedCaptions.size+' selected (current versions)':'';},columns:[['source','Source'],['version','Version']]});
 q('hostedSelectCaptions').onclick=()=>{q('hostedCaptionBrowser').hidden=!q('hostedCaptionBrowser').hidden;paintCaptions();};
 q('hostedCaptionSearch').oninput=paintCaptions;
 q('hostedClearCaptions').onclick=()=>{selectedCaptions.clear();q('hostedCaptionCount').textContent='';paintCaptions();};
 const age=(value,days)=>!days||value&&Date.now()-value<=Number(days)*86400000;
 const stamp=row=>Date.parse(row.updated_at)||0;
 function paintTracks(){
  const query=q('hostedTrackSearch').value.toLowerCase(),sort=q('hostedTrackSort').value;
  trackTable.render(inputs.filter(r=>age(stamp(r),q('hostedTrackAge').value)&&[r.title,r.song_key,r.variant_key].join(' ').toLowerCase().includes(query)).map(r=>({...r,parent_id:r.song_key,parent_title:r.title,subtitle:'Variant '+r.variant_key,updated_at:stamp(r)})),{reveal:!!query,sort:sort==='title'?'title':'updated_at',direction:sort==='new'?-1:1});selectionCount();
 }
 q('hostedSelectTracks').onclick=()=>{q('hostedTrackBrowser').hidden=!q('hostedTrackBrowser').hidden;paintTracks();};
 q('hostedTrackSearch').oninput=paintTracks;q('hostedTrackAge').onchange=q('hostedTrackSort').onchange=paintTracks;
 q('hostedClearTracks').onclick=()=>{selected.clear();paintTracks();};
 function paintCaptions(){
  const sort=q('hostedCaptionSort').value,previous=q('hostedCaption').value;
  const rows=captions.filter(r=>age((r.updated_at||0)*1000,q('hostedCaptionAge').value)).sort((a,b)=>sort==='title'?a.style.localeCompare(b.style):sort==='new'?(b.updated_at||0)-(a.updated_at||0):(a.updated_at||0)-(b.updated_at||0));
  const query=q('hostedCaptionSearch').value.toLowerCase();
  captionTable.render(rows.filter(r=>[r.cluster,r.style,r.version,r.id].join(' ').toLowerCase().includes(query)).map(r=>({...r,parent_id:r.cluster,parent_title:r.cluster,title:r.style,subtitle:r.version||r.id,updated_at:r.updated_at||0})),{reveal:!!query,sort:sort==='title'?'title':'updated_at',direction:sort==='new'?-1:1});
  options(q('hostedCaption'),[['','Use each song’s saved caption'],...rows.map(r=>[r.id,r.cluster+' · '+r.style+(r.updated_at?' · '+new Date(r.updated_at*1000).toLocaleDateString():'')])]);
  if(previous&&!rows.some(r=>r.id===previous))message.textContent='Caption excluded by age filter; choose another caption.';
  if(q('hostedCaption').value!==previous)void captionVersions();
 }
 q('hostedCaptionAge').onchange=q('hostedCaptionSort').onchange=paintCaptions;
 async function captionVersions(){
  const select=q('hostedCaptionRevision'),id=q('hostedCaption').value;select.replaceChildren();select.disabled=true;
  if(!id)return;
  try{const data=await send('/writing/caption-library/'+encodeURIComponent(id));if(q('hostedCaption').value!==id)return;
   options(select,[[data.current,'Current'],...data.versions.map(v=>[v.id,new Date(v.saved_at*1000).toLocaleString()])]);select.disabled=false;
  }catch(error){message.textContent=error.message;}
 }
 q('hostedCaption').onchange=captionVersions;
 let designer;

 function options(select,rows){
  const previous=select.value;
  select.replaceChildren(...rows.map(([id,name])=>new Option(name,id)));
  if(rows.some(([id])=>id===previous))select.value=previous;
 }
 async function recipes(){
  const view=version,value=await send(url+'/inputs');
  if(view!==version)return;
  inputs=value.inputs;
  const rows=[['','Choose a Writing input'],...[...inputs].sort((a,b)=>stamp(b)-stamp(a)).map(row=>[row.id,`${row.title} · variant ${row.variant_key}`])];
  options(queue.elements.input,rows);options(q('hostedWritingSource'),rows);paintTracks();
 }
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
 queue.onsubmit=action(queue,message,async()=>{
  const values=Object.fromEntries(new FormData(queue));
  const chosen=inputs.filter(row=>selected.size?selected.has(row.id):row.id===values.input);
  if(!chosen.length)throw Error('Choose at least one Writing input to generate');
  const repetitions=Number(values.repetitions);
  let combos=[{}];
  const numeric={duration:[false,false],sampler_steps:[true,false],encoder_cfg:[false,false],top_k:[true,false],sampler_cfg:[false,false],encoder_seed:[true,true],sampler_seed:[true,true]};
  for(const key of [...Object.keys(numeric),'sampler','scheduler','dit','text_encoder']){
   if(!values[key]?.trim())continue;
   const vals=numeric[key]?expression(values[key],...numeric[key]).values:values[key].split(',').map(v=>v.trim());
   if(!vals.length||vals.some(v=>!v))throw Error('Enter explicit '+key+' values or leave blank');
   if(combos.length*vals.length*chosen.length*repetitions>500)throw Error('Choose no more than 500 takes per submission');
   combos=combos.flatMap(c=>vals.map(v=>({...c,[key]:v})));
  }
  const caption=captions.find(r=>r.id===q('hostedCaption').value);
  const captionChoices=selectedCaptions.size?captions.filter(r=>selectedCaptions.has(r.id)).map(r=>({id:r.id,revision:r.revision})):caption?[{id:caption.id,revision:q('hostedCaptionRevision').value||caption.revision}]:[null];
  if(chosen.length*combos.length*captionChoices.length*repetitions>500)throw Error('Choose no more than 500 takes per submission');
  const payloads=chosen.flatMap(input=>combos.flatMap(parameters=>captionChoices.map(c=>({input:input.id,revision:input.revision,repetitions,worker_id:values.worker_id||null,parameters,...(c?{caption_selection:c}:{})}))));
  const total=payloads.length*repetitions;if(total>500)throw Error('Choose no more than 500 takes per submission');
  const signature=JSON.stringify(payloads);
  if(pending?.signature!==signature)pending={signature,ids:payloads.map(()=>crypto.randomUUID().replaceAll('-','')),done:0};
  if(total>1&&!confirm('Queue '+total+' takes across '+chosen.length+' variants, '+captionChoices.length+' caption choices and '+combos.length+' parameter combinations?'))return;
  try{
   for(let i=pending.done;i<payloads.length;i++){
    const result=await send(url+'/batches',{...payloads[i],id:pending.ids[i]});
    pending.done=i+1;selectedBatch=result.id;message.textContent=pending.done*repetitions+' / '+total+' takes queued.';
   }
  }catch(error){throw Error(pending.done*repetitions+' / '+total+' takes queued. '+error.message+' Retry unchanged settings to resume without duplicates.');}
  pending=null;
  await refresh();
 });
 q('hostedNewInput').onclick=()=>{
  editing=null;writing.reset();q('hostedWritingRevision').replaceChildren();q('hostedWritingRevision').disabled=true;writing.elements.song_id.readOnly=writing.elements.variant_id.readOnly=false;
  writingStatus.textContent='';writing.elements.title.focus();
 };
 q('hostedLoadInput').onclick=action(writing,writingStatus,async()=>{
  const id=q('hostedWritingSource').value||queue.elements.input.value;
  if(!id)throw Error('Choose a Writing input in the queue form');
  const value=await send(url+'/inputs/'+encodeURIComponent(id));
  loadFields(value);
  editing=value;writing.elements.song_id.readOnly=writing.elements.variant_id.readOnly=true;
  await versions(value.id);writingStatus.textContent='Editing revision '+value.revision+'.';
 });
 function loadFields(value){for(const name of ['title','song_id','variant_id','cluster','style','language','lyrics','caption','version_name','version_note'])writing.elements[name].value=value.metadata[name]||'';writing.elements.lyrics.dispatchEvent(new Event('input',{bubbles:true}));}
 async function versions(id){const result=await send(url+'/inputs/'+encodeURIComponent(id)+'/versions');options(q('hostedWritingRevision'),result.versions.map(row=>[String(row.revision),'Revision '+row.revision+' · '+new Date(row.created_at).toLocaleString()]));q('hostedWritingRevision').value=String(result.current);q('hostedWritingRevision').disabled=false;}
 q('hostedWritingRevision').onchange=async()=>{if(!editing)return;if(!confirm('Load this saved revision? Unsaved edits will be replaced. Saving creates a new revision.')){q('hostedWritingRevision').value=String(editing.viewed_revision||editing.revision);return;}try{const value=await send(url+'/inputs/'+editing.id+'/versions/'+q('hostedWritingRevision').value);loadFields(value);editing=value;writingStatus.textContent='Viewing revision '+value.viewed_revision+'; save to create a new revision.';}catch(error){writingStatus.textContent=error.message;}};
 q('hostedNewVariant').onclick=action(writing,writingStatus,async()=>{
  if(!editing)throw Error('Save or open a song before creating a lyric variant');
  if(!confirm('Save a new variant without replacing the existing lyrics?'))return;
  const fields=Object.fromEntries(new FormData(writing));const variants=inputs.filter(r=>r.song_key===editing.song_key).map(r=>Number(r.variant_key)||0);
  const variant=String(Math.max(Number(editing.variant_key)||0,...variants)+1);
  const saved=await send(url+'/inputs',{...fields,song_id:editing.song_key,variant_id:variant,expected_revision:0,parameters:editing.parameters||{}});
  editing={...editing,...saved};writing.elements.variant_id.value=variant;await recipes();q('hostedWritingSource').value=saved.id;await versions(saved.id);writingStatus.textContent='Saved new lyric variant '+variant+'.';
 });
 writing.onsubmit=action(writing,writingStatus,async()=>{
  const fields=Object.fromEntries(new FormData(writing));
  const saved=await send(url+'/inputs',{...fields,expected_revision:editing?.revision||0,parameters:editing?.parameters||{}});
  editing={...editing,...saved};
  writing.elements.song_id.value=saved.song_key;writing.elements.variant_id.value=saved.variant_key;
  writing.elements.song_id.readOnly=writing.elements.variant_id.readOnly=true;
  await recipes();queue.elements.input.value=q('hostedWritingSource').value=saved.id;
  await versions(saved.id);writingStatus.textContent='Saved revision '+saved.revision+'.';
 });
 return {
  async openWriting(){
   if(!designer){
    lyricEditor(writing.elements.lyrics,{language:writing.elements.language});
    designer=captionDesigner(q('cloudCaptionDesigner'),{api:send,toast:msg=>{writingStatus.textContent=msg;}});
    const use=document.createElement('button');use.type='button';use.textContent='Use live caption in this song';use.onclick=()=>{
     const text=q('captionLibraryText').value;if(!text.trim())return;
     if(writing.elements.caption.value&&!confirm('Replace the song’s current caption with the live caption?'))return;
     writing.elements.caption.value=text;writing.elements.cluster.value=q('captionCluster').value;writing.elements.caption.dispatchEvent(new Event('input',{bubbles:true}));writingStatus.textContent='Caption copied into song. Save the Writing input.';
    };q('cloudCaptionDesigner').before(use);
   }
   designer.configure(await send('/writing/authoring'));await recipes();
  },
  async open(profile){
   account=profile;
   const staff=['owner','studio'].includes(account.role);
   for(const id of ['hostedWorkerLabel','hostedCaptionLabel','hostedSelectCaptions','hostedCaptionRevisionLabel','hostedCaptionAgeLabel','hostedCaptionSortLabel'])q(id).hidden=!staff;
   if(staff){try{captions=(await send('/writing/caption-library')).captions;paintCaptions();await captionVersions();}catch(error){message.textContent='Caption catalogue unavailable: '+error.message;}}else captions=[];
   await Promise.all([recipes(),refresh()]);
   timer=setInterval(()=>{if(!root.hidden&&!document.hidden)refresh().catch(error=>{message.textContent=error.message;});},6000);
  },
  close(){version++;clearInterval(timer);selectedBatch=null;q('hostedBatchDetails').hidden=true;},
 };
}
