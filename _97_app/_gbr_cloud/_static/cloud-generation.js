export function initHostedGeneration({send}){
 const q=id=>document.getElementById(id);
 const root=q('cloudGeneration'),queue=q('hostedQueueForm'),writing=q('hostedWritingForm');
 const message=q('hostedQueueStatus'),writingStatus=q('hostedWritingStatus');
 let account,inputs=[],selectedBatch=null,editing=null,timer,version=0,pending=null;
 let refreshing=false;
 const url='/cloud-generation';

 function options(select,rows){
  const previous=select.value;
  select.replaceChildren(...rows.map(([id,name])=>new Option(name,id)));
  if(rows.some(([id])=>id===previous))select.value=previous;
 }
 async function recipes(){
  const view=version,value=await send(url+'/inputs');
  if(view!==version)return;
  inputs=value.inputs;
  options(queue.elements.input,[['','Choose a Writing input'],...inputs.map(row=>[row.id,`${row.title} · variant ${row.variant_key}`])]);
 }
 async function showBatch(id){
  selectedBatch=id;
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
    item.append(' ',cancel);
   }
   return item;
  }));
  const active=result.jobs.some(row=>['queued','running'].includes(row.status));
  let cancelBatch=q('hostedCancelBatch');
  if(!cancelBatch){cancelBatch=document.createElement('button');cancelBatch.type='button';cancelBatch.id='hostedCancelBatch';cancelBatch.textContent='Cancel remaining takes';q('hostedTakes').before(cancelBatch);}
  cancelBatch.hidden=!active;cancelBatch.onclick=async()=>{if(!confirm('Cancel all unfinished takes in this batch?'))return;cancelBatch.disabled=true;
   try{await send(url+'/batches/'+encodeURIComponent(id)+'/cancel',{});await refresh();}
   catch(error){message.textContent=error.message;}finally{cancelBatch.disabled=false;}};
 }
 async function refresh(){
  if(refreshing)return;
  const view=version;refreshing=true;
  try{
   const value=await send(url+'/batches');
   if(view!==version)return;
   q('hostedWorkers').textContent=value.online?`${value.online} generation ${value.online===1?'worker':'workers'} online`:'No generation workers online. Studio will hold queued takes.';
   options(queue.elements.worker_id,[['','Any available worker'],...value.workers.filter(row=>row.online).map(row=>[row.id,row.name+' · '+row.gpu+(row.online?'':' · offline')])]);
   q('hostedBatches').replaceChildren(...value.batches.map(row=>{
    const item=document.createElement('li'),button=document.createElement('button');
    button.type='button';button.className='quiet-button';
    button.textContent=`${row.title} · ${row.completed}/${row.takes} · ${row.status}`;
    button.onclick=()=>showBatch(row.id).catch(error=>{message.textContent=error.message;});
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
  const input=inputs.find(row=>row.id===values.input);
  if(!input)throw Error('Choose a Writing input to generate');
  const controls=Object.fromEntries(['duration','sampler_steps','sampler','scheduler','dit','text_encoder']
    .filter(key=>values[key]?.trim()).map(key=>[key,values[key].trim()]));
  const payload={input:input.id,revision:input.revision,repetitions:Number(values.repetitions),
                 worker_id:values.worker_id||null,parameters:controls};
  const signature=JSON.stringify(payload);
  if(pending?.signature!==signature)pending={signature,id:crypto.randomUUID().replaceAll('-','')};
  const result=await send(url+'/batches',{...payload,id:pending.id});
  message.textContent=`${result.takes} ${result.takes===1?'take':'takes'} queued in Studio.`;
  pending=null;selectedBatch=result.id;
  await refresh();
 });
 q('hostedNewInput').onclick=()=>{
  editing=null;writing.reset();writing.elements.song_id.readOnly=writing.elements.variant_id.readOnly=false;
  writingStatus.textContent='';writing.elements.title.focus();
 };
 q('hostedLoadInput').onclick=action(writing,writingStatus,async()=>{
  const id=queue.elements.input.value;
  if(!id)throw Error('Choose a Writing input in the queue form');
  const value=await send(url+'/inputs/'+encodeURIComponent(id));
  for(const [key,field] of Object.entries(value.metadata))if(writing.elements[key])writing.elements[key].value=field;
  editing=value;writing.elements.song_id.readOnly=writing.elements.variant_id.readOnly=true;
  writingStatus.textContent='Editing revision '+value.revision+'.';
 });
 writing.onsubmit=action(writing,writingStatus,async()=>{
  const fields=Object.fromEntries(new FormData(writing));
  const saved=await send(url+'/inputs',{...fields,expected_revision:editing?.revision||0,parameters:editing?.parameters||{}});
  editing={...editing,...saved};
  writing.elements.song_id.value=saved.song_key;writing.elements.variant_id.value=saved.variant_key;
  writing.elements.song_id.readOnly=writing.elements.variant_id.readOnly=true;
  await recipes();queue.elements.input.value=saved.id;
  writingStatus.textContent='Saved revision '+saved.revision+'.';
 });
 return {
  async open(profile){
   account=profile;
   const staff=['owner','studio'].includes(account.role);
   q('hostedWriting').hidden=q('hostedWorkerLabel').hidden=!staff;
   await Promise.all([recipes(),refresh()]);
   timer=setInterval(()=>{if(!root.hidden&&!document.hidden)refresh().catch(error=>{message.textContent=error.message;});},6000);
  },
  close(){version++;clearInterval(timer);selectedBatch=null;q('hostedBatchDetails').hidden=true;},
 };
}
