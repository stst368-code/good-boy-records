const capabilityColumns = [
 ['music_generation', 'Music'], ['audio_render', 'Audio render'], ['lyric_alignment', 'Align / stems'],
 ['video_render', 'Video render'], ['video_generate', 'Video generation'], ['recording_source', 'Recordings'],
];
const priorities = [[2,'Urgent'],[1,'High'],[0,'Normal'],[-1,'Low']];
const jobLabels = {
 generation:'Music generation', generation_check:'Input check', lyric_alignment:'Lyric alignment / stems', capture_alignment:'Soundbite alignment',
 mix_master:'Mix master', mix_preview:'Mix preview', visuals:'Visual analysis', release_prepare:'Prepare release',
 release_publish:'Publish', release_metadata:'Release update', video_clip:'Generate video', video_render:'Render video',
 video_export:'Export video', video_preview:'Video preview', video_import:'Import video',
};
const sourceLabels = {generation:'Generation',local:'Local processing',cloud:'Cloud processing'};
const backendLabels = {comfyui:'ComfyUI',local:'Local generation',runpod_dedicated:'RunPod dedicated',runpod_serverless:'RunPod serverless'};
const generationStages = {comfy_generating:'Generating in ComfyUI',comfy_queued:'Queued in ComfyUI',
 comfy_waiting:'Waiting for ComfyUI',downloading:'Downloading audio',uploading:'Saving to Review'};
const workerKey = (source,id) => source+'|'+id;
const jobLabel = kind => jobLabels[kind] || kind.replaceAll('_',' ');
const running = status => ['running','checking','publishing','cancel_requested'].includes(status);
const element = (tag,text) => {const node=document.createElement(tag);if(text!=null)node.textContent=text;return node;};
const button = (text,action) => {const node=element('button',text);node.type='button';node.onclick=action;return node;};

export async function loadWorkerSources(requests){
 const names=Object.keys(requests),results=await Promise.allSettled(Object.values(requests));
 const sources={},notes=[];
 results.forEach((result,index)=>{
  const source=names[index];
  if(result.status==='fulfilled'){
   sources[source]=result.value;if(result.value.note)notes.push(result.value.note);
  }else notes.push(sourceLabels[source]+' unavailable · '+result.reason.message);
 });
 return {sources,notes};
}

export function initWorkerWorkspace({overview,jobsPanel,load,submit,showJobs,editWorker,toast}){
 const matrix=element('div');matrix.className='worker-workspace-scroll';matrix.tabIndex=0;
 const summary=element('p');summary.className='subtle';summary.setAttribute('role','status');
 const alerts=element('p');alerts.className='worker-workspace-alert';alerts.setAttribute('role','status');
 overview.append(summary,matrix,alerts);
 const toolbar=element('div');toolbar.className='worker-workspace-toolbar';
 const filter=element('select');filter.setAttribute('aria-label','Jobs for worker');
 const refreshButton=button('Refresh jobs',()=>refresh());toolbar.append(filter,refreshButton);
 const targets=element('div');targets.className='worker-drop-targets';
 const list=element('div');list.className='worker-workspace-scroll';list.tabIndex=0;
 const jobStatus=element('p');jobStatus.className='worker-workspace-alert';jobStatus.setAttribute('role','status');
 jobsPanel.append(toolbar,targets,list,jobStatus);
 let workers=[],jobs=[],chosen='',dragged=null,inFlight=null,saving=false;
 const dialog=jobsPanel.closest('dialog');
 let refreshTimer;
 dialog?.addEventListener('toggle',()=>{
  clearInterval(refreshTimer);
  if(dialog.open)refreshTimer=setInterval(()=>{
   const focused=document.activeElement;
   if(!jobsPanel.hidden&&!document.hidden&&!saving&&!dragged&&focused!==filter&&!list.contains(focused))void refresh(true);
  },6000);
 });

 function status(worker){
  if(worker.enabled===false)return 'Disabled';
  if(worker.online===false)return 'Offline';
  if(!worker.online)return 'Unchecked';
  if(worker.compatible===false)return 'Incompatible';
  if(!worker.capabilities.length)return 'Awaiting capabilities';
  return worker.busy||worker.active?'Busy':'Ready';
 }
 function report(message){jobStatus.textContent=message;}
 function choose(worker=''){
  chosen=worker;
  if(showJobs)showJobs();
  paintJobs();
  void refresh(true);
 }
 function paintWorkers(){
  const table=element('table');table.className='worker-workspace-table';
  const header=table.createTHead().insertRow();
  for(const label of ['Worker','Status',...capabilityColumns.map(([,name])=>name),'Active','Queued here','']){
   const th=element('th',label);th.scope='col';header.append(th);
  }
  const body=table.createTBody();
  for(const worker of workers){
   const row=body.insertRow();row.dataset.workerKey=worker.key;
   const name=element('th',worker.name);name.scope='row';
   const gpu=worker.generation_gpu||(typeof worker.gpu==='object'?worker.gpu?.name:worker.gpu);
   const detail=[backendLabels[worker.backend]||sourceLabels[worker.source],gpu,worker.fallback_only?'Fallback only':''].filter(Boolean);
   name.append(element('small',detail.join(' · ')));row.append(name);
   row.insertCell().textContent=status(worker);
   for(const [id,label] of capabilityColumns){
    const cell=row.insertCell(),can=worker.capabilities.includes(id);
    cell.textContent=can?'✓':'—';cell.setAttribute('aria-label',can?`${label} supported`:`${label} unavailable`);
   }
   row.insertCell().textContent=worker.active;
   row.insertCell().textContent=worker.queued;
   const actions=row.insertCell();actions.className='worker-row-actions';
   actions.append(button('Jobs',()=>choose(worker.key)));
   if(editWorker&&worker.source==='generation')actions.append(button('Edit',()=>editWorker(worker.id)));
   attachDrop(row,worker);
  }
  if(!workers.length){const cell=body.insertRow().insertCell();cell.colSpan=header.children.length;cell.textContent='No workers available.';}
  matrix.replaceChildren(table);
  summary.textContent=`${workers.filter(w=>status(w)==='Ready').length} ready · ${jobs.filter(j=>running(j.status)).length} active · ${jobs.filter(j=>j.status==='waiting'||j.status==='queued'||j.status==='prepared').length} queued`;
 }
 function allowed(job,worker){return job?.editable&&worker&&job.source===worker.source&&job.options.some(option=>option.id===worker.id);}
 function resetDrop(){dragged=null;for(const node of [matrix,targets])for(const target of node.querySelectorAll('.worker-drop-ready,.worker-drop-over'))target.classList.remove('worker-drop-ready','worker-drop-over');}
 function attachDrop(node,worker){
  node.ondragover=event=>{
   const job=jobs.find(item=>item.key===dragged);
   if(!allowed(job,worker))return;
   event.preventDefault();event.dataTransfer.dropEffect='move';node.classList.add('worker-drop-over');
  };
  node.ondragleave=()=>node.classList.remove('worker-drop-over');
  node.ondrop=event=>{
   const job=jobs.find(item=>item.key===dragged);resetDrop();
   if(!allowed(job,worker))return;
   event.preventDefault();
   const assignment=[...list.querySelectorAll('[data-job-key]')].find(row=>row.dataset.jobKey===job.key)?.querySelector('input');
   const allow=Boolean(assignment?.checked);
   void assign(job,worker.id,allow);
  };
 }
 async function change(job,values){
  if(saving)return;
  saving=true;report('Updating job…');
  try{await submit(job.source,job.id,values);await refresh();report('Job updated.');}
  catch(error){report(error.message);toast?.(error.message);paintJobs();}
  finally{saving=false;}
 }
 function assign(job,id,allow){
  const option=job.options.find(item=>item.id===id);
  if(option?.warnings?.length&&!allow){report(option.warnings.join('. ')+'. Select Allow low power for this job to assign it.');paintJobs();return;}
  return change(job,{worker_id:id,...(job.source==='cloud'?{allow_low_power:allow}:{})});
 }
 function paintJobs(){
  if(chosen&&!workers.some(w=>w.key===chosen))chosen='';
  filter.replaceChildren(new Option('All workers',''),...workers.map(w=>new Option(w.name,w.key)));filter.value=chosen;
  const visible=chosen?jobs.filter(job=>job.workerKey===chosen||(!job.workerKey&&job.options.some(o=>workerKey(job.source,o.id)===chosen))):jobs;
  targets.replaceChildren(...workers.filter(w=>visible.some(job=>allowed(job,w))).map(worker=>{
   const tag=button(worker.name,()=>choose(chosen===worker.key?'':worker.key));tag.dataset.workerKey=worker.key;
   tag.title='Drop an eligible queued job here';attachDrop(tag,worker);return tag;
  }));
  const table=element('table');table.className='worker-workspace-table worker-job-table';
  const header=table.createTHead().insertRow();
  for(const label of ['Job','Status','Worker','Priority']){const th=element('th',label);th.scope='col';header.append(th);}
  const body=table.createTBody();
  for(const job of visible){
   const row=body.insertRow();row.dataset.jobKey=job.key;
   const name=element('th',job.title || 'Untitled');name.scope='row';name.append(element('small',jobLabel(job.kind)));row.append(name);
   const state=row.insertCell();state.textContent=job.status==='prepared'?'Queued':job.status==='waiting'&&job.pickup==='manual'?'Deferred':job.status.replaceAll('_',' ');
   if(job.detail)state.append(element('small',generationStages[job.detail]||job.detail));
   const assignment=row.insertCell(),priorityCell=row.insertCell(),owner=workers.find(w=>w.key===job.workerKey);
   if(!job.editable){
    assignment.textContent=owner?.name || '—';
    if(job.kind==='generation'&&owner?.generation_gpu)assignment.append(element('small',owner.generation_gpu));
    priorityCell.textContent=priorities.find(([value])=>value===job.priority)?.[1] || 'Normal';continue;
   }
   const select=element('select');select.setAttribute('aria-label','Assign '+(job.title||jobLabel(job.kind))+' to worker');
   select.append(new Option(job.pickup==='manual'&&!job.target_worker_id?'Deferred':'Automatic pickup',''));
   if(job.target_worker_id&&!job.options.some(option=>option.id===job.target_worker_id))select.append(new Option(owner?.name||'Assigned worker unavailable',job.target_worker_id));
   for(const option of job.options){
    const worker=workers.find(w=>w.key===workerKey(job.source,option.id));
    if(worker)select.append(new Option(`${worker.name}${option.warnings?.length?' · low power':''}`,worker.id));
   }
   if(job.pickup==='manual'&&!job.target_worker_id)select.append(new Option('Automatic pickup','@auto'));
   select.value=job.target_worker_id||'';select.disabled=!job.options.length&&!job.target_worker_id&&job.pickup!=='manual';
   const allow=element('input');allow.type='checkbox';allow.checked=Boolean(job.allow_low_power);
   select.onchange=()=>void assign(job,select.value&&select.value!=='@auto'?select.value:null,allow.checked);
   assignment.append(select);
   if(job.options.some(o=>o.warnings?.length)){
    const warning=element('label');warning.className='worker-job-low-power';warning.append(allow,' Allow low power');assignment.append(warning);
   }
   const priority=element('select');priority.setAttribute('aria-label','Priority for '+(job.title||jobLabel(job.kind)));
   priority.append(...priorities.map(([value,label])=>new Option(label,value)));priority.value=job.priority??0;
   priority.onchange=()=>void change(job,{priority:Number(priority.value)});priorityCell.append(priority);
   if(job.options.length){
    name.draggable=true;name.title='Drag this job to a compatible worker, or use the assignment menu';
    name.ondragstart=event=>{
     dragged=job.key;event.dataTransfer.setData('text/plain',job.key);event.dataTransfer.effectAllowed='move';
     for(const node of [matrix,targets])for(const target of node.querySelectorAll('[data-worker-key]')){
      if(allowed(job,workers.find(w=>w.key===target.dataset.workerKey)))target.classList.add('worker-drop-ready');
     }
    };
    name.ondragend=resetDrop;
   }
  }
  if(!visible.length){const cell=body.insertRow().insertCell();cell.colSpan=4;cell.textContent='No active or queued jobs.';}
  list.replaceChildren(table);
 }
 filter.onchange=()=>{chosen=filter.value;paintJobs();};
 async function refresh(automatic=false){
  if(inFlight)return inFlight;
  refreshButton.disabled=true;
  inFlight=(async()=>{
   try{
    const {sources,notes=[]}=await load(automatic);
    workers=[];jobs=[];
    for(const [source,queue] of Object.entries(sources)){
     for(const worker of queue.workers){
      const capabilities=worker.capabilities|| (worker.compatible===false?[]:['music_generation']);
      workers.push({...worker,source,capabilities,key:workerKey(source,worker.id),active:0,queued:0});
     }
     for(const item of queue.jobs){
      const owner=item.worker_id||item.target_worker_id||item.default_worker_id;
      const job={...item,source,key:workerKey(source,item.id),workerKey:owner?workerKey(source,owner):null,options:item.options||[],
                 editable:item.editable??['waiting','prepared'].includes(item.status)};
      if(item.has_attempt)job.options=[];
      const worker=workers.find(w=>w.key===job.workerKey);
      if(worker){if(running(job.status))worker.active++;else worker.queued++;}
      jobs.push(job);
     }
    }
    alerts.textContent=notes.join(' ');paintWorkers();paintJobs();
   }catch(error){alerts.textContent=error.message;report(error.message);}
   finally{inFlight=null;refreshButton.disabled=false;}
  })();
  return inFlight;
 }
 return {refresh};
}

export async function cloudWorkerQueue(api){
 try{return await api('/cloud/worker-queue');}
 catch(error){
  if(error.status!==404)throw error;
  const [devices,processing]=await Promise.all([api('/cloud/devices'),api('/preparation/processing')]);
  return {workers:devices.devices,jobs:(processing.items||[]).filter(job=>['waiting','running','queued'].includes(job.status)).map(job=>({...job,editable:false})),
          note:'Update hosted Studio to assign cloud jobs or change their priority.'};
 }
}
