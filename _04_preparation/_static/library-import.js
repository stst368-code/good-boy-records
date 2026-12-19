export function initImportReview({q,api,toast,esc,onFinished}){
 const endpoint='/releases/library/import';
 const panel=q('libraryImportReview'),issues=q('libraryImportIssues'),path=q('libraryImportPath');
 let stateKey='',request=0;
 const guard=fn=>async(...args)=>{
  try{await fn(...args);}
  catch(error){q('libraryImportStatus').textContent=error.message;toast(error.message);}
 };
 function show(state){
  const running=state.status==='running';
  const complete=state.status==='verified';
  const syncing=state.sync?(state.sync.queued||0)+(state.sync.running||0):0;
  q('libraryImportStatus').textContent=[
   state.status.replaceAll('_',' '),`${state.completed||0}/${state.items?.length||0} imported`,
   state.failed?`${state.failed} failed`:'',state.review_remaining?`${state.review_remaining} song links to review`:'',
   state.message,state.sync?`R2 · ${state.sync.done||0} aligned, ${syncing} active, ${state.sync.failed||0} failed`:'',
  ].filter(Boolean).join(' · ');
  if(state.directory)path.value=state.directory;
  path.disabled=Boolean(state.directory);
  q('libraryImportProgress').max=state.items?.length||1;
  q('libraryImportProgress').value=state.completed||0;
  q('libraryImportStart').disabled=running||complete;
  q('libraryImportPause').hidden=!running;
  q('libraryImportStart').textContent=state.items?.length?'Run reviewed imports / retry':'Scan and import showcase';
  q('libraryImportFinish').hidden=!state.ready_to_finish;
  if(complete)onFinished();
  const list=(state.items||[]).map((item,index)=>({item,index})).filter(({item})=>
   item.error||item.sync_error||item.result?.notes?.some(n=>n.startsWith('Master song identity unavailable'))||item.cleanup_pending?.length||item.decision&&item.status==='pending');
  const signature=JSON.stringify([state.id,running,list.map(({item,index})=>[index,item.title,item.error,item.conflict,item.status,item.sync_error,item.decision,item.result?.notes,item.cleanup_pending])]);
  if(stateKey===signature)return;
  stateKey=signature;
  issues.innerHTML=list.map(({item,index})=>{
   const missing=item.result?.notes?.some(n=>n.startsWith('Master song identity unavailable'));
   const inspect=!running&&(missing||item.error||item.decision&&item.status==='pending');
   const message=item.decision&&item.status==='pending'?'Decision saved':item.error||item.sync_error||(missing?'Choose the catalogue song and variant.':'Close open files and resume source cleanup.');
   return `<article class="prep-task"><strong>${esc(item.title)}</strong><p>${esc(message)}</p>${inspect?`<button type="button" data-import-review="${index}">Review match</button>`:''}</article>`;
  }).join('');
  for(const button of issues.querySelectorAll('[data-import-review]')){
   button.onclick=guard(()=>open(state.id,button.dataset.importReview));
  }
 }
 async function open(job,index){
  const sequence=++request;
  panel.hidden=false;panel.textContent='Checking the source and its generation matches…';
  const url=`${endpoint}/${encodeURIComponent(job)}/${index}`;
  try{
   const review=await api(url);
   if(sequence!==request)return;
   panel.innerHTML=`<form class="prep-card"><h3>${esc(review.title)}</h3>
    <p>${esc(review.filename)} · ${review.duration.toFixed(2)} seconds</p>
    <label>Generation with identical audio<select name="generation"><option value="">Choose a generation</option></select></label>
    <label>Catalogue song<select name="song"><option value="">Choose a song</option></select></label>
    <label>Variant<select name="variant"></select></label><div data-import-aliases></div>
    <div class="prep-actions"><button type="submit">Save decision</button><button type="button" data-import-close>Close review</button></div>
    <p data-import-result role="status"></p></form>`;
   const form=panel.querySelector('form'),fields=form.elements;
   const choice=(label,value)=>new Option(label,String(value));
   for(const candidate of review.candidates){
    const label=[candidate.title||candidate.filename,candidate.style,candidate.generation_datetime||candidate.recorded_at,
     candidate.sampler_seed!=null?`seed ${candidate.sampler_seed}`:'',candidate.exact_yaml?'Exact YAML':'',
     !candidate.available?'Different public release':'',candidate.id.slice(0,8)].filter(Boolean).join(' · ');
    const option=choice(label,candidate.id);option.disabled=!candidate.available;fields.generation.append(option);
   }
   if(!review.candidates.length){fields.generation.options[0].text='Import with the selected catalogue identity';fields.generation.disabled=true;}
   fields.song.append(...review.songs.map(song=>choice(song.title,song.id)));
   function variants(selected){
    fields.variant.replaceChildren(choice('Original (1)',1),...review.variants.filter(v=>String(v.song_id)===fields.song.value&&v.id!==1).map(v=>choice(v.title+' ('+v.id+')',v.id)));
    fields.variant.value=[...fields.variant.options].some(o=>o.value===String(selected))?String(selected):'1';
   }
   fields.song.onchange=()=>variants(1);
   fields.generation.onchange=()=>{
    const candidate=review.candidates.find(row=>fields.generation.value===row.id);
    fields.song.disabled=fields.variant.disabled=Boolean(candidate?.song_id);
    if(candidate?.song_id){
     fields.song.value=String(candidate.song_id);variants(candidate.variant_id);
     if(candidate.variant_id&&!Array.from(fields.variant.options).some(option=>option.value===String(candidate.variant_id))){
      fields.variant.add(choice('Recorded variant ('+candidate.variant_id+')',candidate.variant_id));
      fields.variant.value=String(candidate.variant_id);
     }
    }
   };
   const available=review.candidates.filter(row=>row.available);
   fields.generation.value=review.previous.generation_id||(available.length===1?available[0].id:'');
   fields.song.value=review.previous.song_id||review.guessed_song_id;
   variants(review.previous.variant_id||review.guessed_variant_id);
   fields.generation.onchange();
   for(const field of review.aliases){
    const label=document.createElement('label'),select=document.createElement('select');
    label.textContent='Value for '+field.current;
    select.name='alias-'+field.current;
    select.append(choice('Choose a value',''),choice(field.current+': '+field.current_value,field.current),choice(field.legacy+': '+field.legacy_value,field.legacy));
    select.value=review.previous.aliases?.[field.current]||'';select.required=true;
    label.append(select);form.querySelector('[data-import-aliases]').append(label);
   }
   form.querySelector('[data-import-close]').onclick=()=>{++request;panel.hidden=true;};
   form.onsubmit=event=>{
    event.preventDefault();
    const button=form.querySelector('[type=submit]'),result=form.querySelector('[data-import-result]');
    button.disabled=true;
    api(url,{token:review.token,generation_id:fields.generation.value||null,song_id:fields.song.value,
     variant_id:Number(fields.variant.value),aliases:Object.fromEntries(review.aliases.map(field=>[field.current,fields['alias-'+field.current].value]))})
     .then(state=>{show(state);panel.hidden=true;}).catch(error=>{result.textContent=error.message;}).finally(()=>{button.disabled=false;});
   };
   fields.generation.focus();
  }catch(error){if(sequence===request)panel.textContent=error.message;throw error;}
 }
 q('libraryImportStart').onclick=guard(async()=>{
  panel.hidden=true;++request;
  show(await api(endpoint,{directory:path.value,synchronise:q('libraryImportSync').checked}));
 });
 q('libraryImportPause').onclick=guard(async()=>{await api(endpoint+'/pause',{});q('libraryImportStatus').textContent='Pause requested after the current recording.';});
 q('libraryImportFinish').onclick=guard(async()=>show(await api(endpoint+'/finish',{})));
 return show;
}
