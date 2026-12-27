import './generation-labels.js';
const names=globalThis.GBRGenerationLabels;
const capabilityColumns = [
 ['music_generation', 'Studio music'], ['test_bench','Test Bench'], ['audio_render', 'Audio render'], ['lyric_alignment', 'Align / stems'],
 ['image_generate','Image generation'], ['video_render', 'Video render'], ['video_generate', 'Video generation'], ['recording_source', 'Recordings'],
];
const priorities = [[2,'Urgent'],[1,'High'],[0,'Normal'],[-1,'Low']];
const jobLabels = {
 generation:'Music generation', generation_check:'Input check', lyric_alignment:'Lyric alignment / stems', capture_alignment:'Soundbite alignment',
 mix_master:'Mix master', mix_preview:'Mix preview', visuals:'Visual analysis', release_prepare:'Prepare release',
 image_generate:'Generate image', release_publish:'Publish', release_metadata:'Release update', video_clip:'Generate video', video_render:'Render video',
 video_export:'Export video', video_preview:'Video preview', video_import:'Import video',
};
const sourceLabels = {generation:'Generation',local:'Local processing',cloud:'Cloud processing'};
const backendLabels = {comfyui:'ComfyUI',local:'Local generation',runpod_dedicated:'RunPod dedicated',runpod_serverless:'RunPod serverless'};
const generationStages = {comfy_generating:'Generating in ComfyUI',comfy_queued:'Queued in ComfyUI',
 comfy_waiting:'Waiting for ComfyUI',downloading:'Downloading audio',uploading:'Saving to Review'};
const workerKey = (source,id) => source+'|'+id;
const jobLabel = kind => jobLabels[kind] || kind.replaceAll('_',' ');
const waiting = status => ['waiting','queued','prepared'].includes(status);
const terminal = status => ['succeeded','failed','cancelled'].includes(status);
const running = status => ['running','checking','publishing','cancel_requested'].includes(status);
const element = (tag,text) => {const node=document.createElement(tag);if(text!=null)node.textContent=text;return node;};
const button = (text,action) => {const node=element('button',text);node.type='button';node.onclick=action;return node;};

export async function loadWorkerSources(requests){
 const names=Object.keys(requests),results=await Promise.allSettled(Object.values(requests));
 const sources={},notes=[],failed=[];
 results.forEach((result,index)=>{
  const source=names[index];
  if(result.status==='fulfilled'){
   sources[source]=result.value;if(result.value.note)notes.push(result.value.note);
  }else{failed.push(source);notes.push(sourceLabels[source]+' unavailable · '+(result.reason?.message||String(result.reason)));}
 });
 return {sources,notes,failed};
}

export function initWorkerWorkspace({overview,jobsPanel,load,submit,showJobs,editWorker,toast,policy,agentConfig,cancel,reorder,liveOnly=false,autoRefresh}){
 const matrix=element('div');matrix.className='worker-workspace-scroll';matrix.tabIndex=0;
 const summary=element('p');summary.className='subtle';summary.setAttribute('role','status');
 const alerts=element('p');alerts.className='worker-workspace-alert';alerts.setAttribute('role','status');
 const offline=element('input');offline.type='checkbox';offline.checked=!liveOnly;
 const offlineLabel=element('label');offlineLabel.append(offline,' Show offline workers');
 overview.append(summary,...(liveOnly?[offlineLabel]:[]),matrix,alerts);
 const configuration=element('section');configuration.hidden=true;configuration.className='worker-agent-config';overview.append(configuration);
 function configure(worker){
  const defaults={music:true,processing:true,alignment:true,fallback_only:false,comfy_url:''};
  const values={...defaults,...worker.agent_settings};configuration.hidden=false;configuration.replaceChildren(element('h2',worker.name+' · Standalone worker settings'));
  const fields=element('div');fields.className='worker-workspace-toolbar';
  const endpoint=element('input');endpoint.type='text';endpoint.value=values.comfy_url;endpoint.placeholder='http://127.0.0.1:8188 (or blank for discovery)';const label=element('label','ComfyUI URL on this machine ');label.append(endpoint);fields.append(label);
  const switches={};for(const [key,name] of Object.entries({music:'Music generation',processing:'Processing tasks',alignment:'Lyric alignment',fallback_only:'Fallback only'})){const input=element('input');input.type='checkbox';input.checked=values[key];switches[key]=input;const label=element('label');label.append(input,' '+name);fields.append(label);}
  const save=button('Save settings',async()=>{save.disabled=true;try{await agentConfig(worker,{comfy_url:endpoint.value,...Object.fromEntries(Object.entries(switches).map(([key,input])=>[key,input.checked]))});toast?.('Worker settings saved. The agent will apply them before its next job.');configuration.hidden=true;await refresh();}catch(error){toast?.(error.message);}finally{save.disabled=false;}});
  fields.append(save,button('Close',()=>configuration.hidden=true));configuration.append(fields,element('p','For Dorne, enter the address shown in its ComfyUI console, normally http://127.0.0.1:8188. Leave blank to discover ports 8188, 8000 and 8189. The paired standalone agent checks the endpoint on that computer, not in the browser.'));configuration.scrollIntoView({block:'nearest'});
 }
 offline.onchange=()=>{saveBrowse();void refresh();};
 const toolbar=element('div');toolbar.className='worker-workspace-toolbar';
 const filter=element('select');filter.setAttribute('aria-label','Jobs for worker');
 const refreshButton=button('Refresh jobs',()=>refresh());toolbar.append(filter,refreshButton);
 const search=element('input');search.type='search';search.placeholder='Search jobs';search.setAttribute('aria-label','Search jobs');
 const stateFilter=element('select');stateFilter.setAttribute('aria-label','Job status');
 stateFilter.append(new Option('Active + recent outcomes',''),new Option('Active only','active'),new Option('Historical outcomes','history'),new Option('Running','running'),new Option('Waiting','waiting'),new Option('Failed','failed'),new Option('Completed','succeeded'),new Option('Cancelled','cancelled'));
 toolbar.append(search,stateFilter);
 const targets=element('div');targets.className='worker-drop-targets';
 const list=element('div');list.className='worker-workspace-scroll';list.tabIndex=0;
 const jobStatus=element('p');jobStatus.className='worker-workspace-alert';jobStatus.setAttribute('role','status');
 const freshness=element('p');freshness.className='worker-workspace-alert';freshness.setAttribute('role','status');
 jobsPanel.append(toolbar,freshness,targets,list,jobStatus);
 const selected=new Set();
 let preferences=null;
 const browseFields={offline,search,stateFilter};
 const saveBrowse=()=>{preferences?.saveFields(Object.keys(browseFields),k=>browseFields[k]);preferences?.write({worker:chosen});};
 let workers=[],jobs=[],chosen='',dragged=null,inFlight=null,saving=false,staleSources=[],historyLimit=0,haveLoaded=false;
 const snapshots=new Map();
 const dialog=jobsPanel.closest('dialog');
 let refreshTimer;
 if(autoRefresh)setInterval(()=>{
  const focus=document.activeElement;
  if(autoRefresh()&&!document.hidden&&!saving&&!dragged&&!(focus?.matches('select,input')&&(list.contains(focus)||matrix.contains(focus))))void refresh(true);
 },4000);
 dialog?.addEventListener('toggle',()=>{
  clearInterval(refreshTimer);
  if(dialog.open)refreshTimer=setInterval(()=>{
   const focused=document.activeElement;
   if(!jobsPanel.hidden&&!document.hidden&&!saving&&!dragged&&focused!==filter&&!list.contains(focused))void refresh(true);
  },6000);
 });

 function status(worker){
  if(worker.stale)return 'Last known';
  if(worker.enabled===false)return 'Disabled';
  if(worker.online===false)return 'Offline';
  if(!worker.online)return 'Unchecked';
  if(worker.compatible===false)return 'Incompatible';
  if(!worker.capabilities.length)return 'Awaiting capabilities';
  return worker.busy||worker.active?'Busy':'Ready';
 }
 function report(message){jobStatus.textContent=message;}
 function choose(worker=''){
  chosen=worker;saveBrowse();
  if(showJobs)showJobs();
  paintJobs();
  void refresh(true);
 }
 function paintWorkers(){
  const table=element('table');table.className='worker-workspace-table';
  const header=table.createTHead().insertRow();
  for(const label of ['Worker','Status','Detected software & models',...capabilityColumns.map(([,name])=>name),'Active','Queued here','']){
   const th=element('th',label);th.scope='col';header.append(th);
  }
  const body=table.createTBody();
  for(const worker of workers){
   const row=body.insertRow();row.dataset.workerKey=worker.key;
   const name=element('th',worker.name);name.scope='row';
   const gpu=worker.generation_gpu||(typeof worker.gpu==='object'?worker.gpu?.name:worker.gpu);
   const detail=[backendLabels[worker.backend]||sourceLabels[worker.source],names.gpu(gpu),worker.fallback_only?'Fallback only':''].filter(Boolean);
   name.append(element('small',detail.join(' · ')));row.append(name);
   row.insertCell().textContent=status(worker);
   const inventory=row.insertCell();inventory.className='worker-inventory';
   if(worker.source==='cloud'){
    const info=worker.inventory||{},age=worker.inventory_age;
    const current=age!=null&&age<90;
    const generation=worker.generation_online;
    inventory.append(element('strong',info.status?(current?'ComfyUI: '+(info.reachable?'reachable':info.status==='unchecked'?'not discovered':'unreachable'):'ComfyUI: last report (stale)'):'ComfyUI: '+(generation?'claiming jobs, inventory not reported':'not verified')));
    if(info.endpoint)inventory.append(element('small','Endpoint '+info.endpoint));
    if(info.version)inventory.append(element('small','Version '+info.version));
    if(info.reason)inventory.append(element('small',info.reason));
    inventory.append(element('small','Music dispatch: '+(generation&&(worker.capabilities.includes('music_generation')||worker.capabilities.includes('test_bench'))?'registered and live':'not currently eligible')+(age!=null?' · inventory '+age+'s ago':'')));
    for(const [label,models] of Object.entries(info.models||{})){
     inventory.append(element('small',label+': '+(models.length?models.map(names.checkpoint).join(', '):'none reported')));
    }
    if(worker.agent_mode==='standalone'&&worker.processing_online)inventory.append(element('small','Standalone background agent'));
    if(worker.running_apps)inventory.append(element('small','Detected running apps: '+(worker.running_apps.join(', ')||'none of the monitored apps')+(worker.processing_online?'':' (last report)')));
    if(worker.tools&&Object.keys(worker.tools).length)inventory.append(element('small','Processing tools: '+Object.entries(worker.tools).map(([label,available])=>label+' '+(available?'✓':'—')).join(' · ')+(worker.processing_online?'':' (last report)')));
    if(!info.status&&!worker.tools)inventory.append(element('small','Update this worker to report detected software and models.'));
   }else inventory.textContent=worker.backend||'Not reported';
   const editablePolicy=!worker.stale&&policy&&worker.source==='cloud';
   const supported=worker.reported_capabilities||worker.capabilities,checks=[];
   for(const [id,label] of capabilityColumns){
    const cell=row.insertCell(),can=worker.capabilities.includes(id);
    if(editablePolicy&&(supported.includes(id)||worker.allowed_capabilities?.includes(id))){
     const input=element('input');input.type='checkbox';input.value=id;
     input.checked=worker.allowed_capabilities==null||worker.allowed_capabilities.includes(id);
     input.setAttribute('aria-label',worker.name+' · '+label);
     input.title=supported.includes(id)?'Allow '+label:'Last selected; capability not detected now';
     cell.append(input);checks.push(input);
    }else{cell.textContent=can?'✓':'—';cell.setAttribute('aria-label',can?`${label} supported`:`${label} unavailable`);}
   }
   row.insertCell().textContent=worker.active;
   row.insertCell().textContent=worker.queued;
   const actions=row.insertCell();actions.className='worker-row-actions';
   actions.append(button('Jobs',()=>choose(worker.key)));
   if(!worker.stale&&editWorker&&worker.source==='generation')actions.append(button('Edit',()=>editWorker(worker.id)));
   if(!worker.stale&&agentConfig&&worker.source==='cloud'&&!worker.dedicated_runpod)actions.append(button('Configure ComfyUI & tasks',()=>configure(worker)));
   if(editablePolicy){
    const enabled=element('input');enabled.type='checkbox';enabled.checked=worker.enabled!==false;
    enabled.setAttribute('aria-label','Enable '+worker.name);
    const label=element('label');label.append(enabled,' Enabled');actions.append(label);
    async function savePolicy(){
     saving=true;enabled.disabled=true;checks.forEach(c=>c.disabled=true);
     try{await policy(worker,{enabled:enabled.checked,capabilities:checks.filter(c=>c.checked).map(c=>c.value)});await refresh();}
     catch(error){toast?.(error.message);paintWorkers();}finally{saving=false;}
    }
    enabled.onchange=async()=>{
      saving=true;enabled.disabled=true;checks.forEach(c=>c.disabled=true);
      try{await policy(worker,{enabled:enabled.checked,capabilities:worker.allowed_capabilities??null});await refresh();}
      catch(error){toast?.(error.message);paintWorkers();}finally{saving=false;}
    };
    checks.forEach(c=>c.onchange=savePolicy);
   }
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
   const assignment=[...list.querySelectorAll('[data-job-key]')].find(row=>row.dataset.jobKey===job.key)?.querySelector('.worker-job-low-power input');
   const allow=Boolean(assignment?.checked);
   void assign(job,worker.id,allow);
  };
 }
 async function change(job,values){
  if(saving||job.stale||!job.editable)return;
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
 const canCancel=job=>!job.stale&&!terminal(job.status)&&Boolean(job.cancellable||(job.source==='generation'&&job.kind==='generation'&&['prepared','running'].includes(job.status)));
 const selectionStatus=element('span');
 const stopSelected=button('Cancel selected',()=>stopJobs(jobs.filter(j=>selected.has(j.key)&&canCancel(j))));
 const stopAll=button('Cancel all',()=>stopJobs(jobs.filter(canCancel),true));
 if(cancel)toolbar.append(selectionStatus,stopSelected,stopAll);
 const bulkPriority=element('select');
 bulkPriority.setAttribute('aria-label','Selected jobs priority');
 bulkPriority.append(...priorities.map(([value,label])=>new Option(label,value)));
 bulkPriority.value='0';
 const shuffle=button('Shuffle jobs',()=>bulk('shuffle'));
 const applyPriority=button('Apply priority',()=>bulk('priority'));
 if(reorder)toolbar.append(shuffle,bulkPriority,applyPriority);
 const queued=()=>jobs.filter(j=>j.source==='cloud'&&j.editable&&waiting(j.status)&&(!selected.size||selected.has(j.key)));
 const group=j=>[j.kind==='generation'?'music':'processing',j.priority??0].join(':');
 async function bulk(action){
  const items=queued(),all=action==='shuffle'&&!selected.size;
  if(saving||!items.length||(!all&&!selected.size))return;
  if(all&&!confirm('Shuffle all waiting Studio jobs across all filters within each queue and priority?'))return;
  saving=true;paintJobs();
  try{
   await reorder({action,all,ids:all?[]:items.map(j=>j.id),priority:Number(bulkPriority.value)});
   if(inFlight)await inFlight;
   await refresh();
   report(action==='shuffle'?'Queue shuffled within each priority.':'Priority applied to selected waiting jobs.');
  }catch(e){report(e.message);toast?.(e.message);}
  finally{saving=false;paintJobs();}
 }
 async function stopJobs(items,all=false){
  if(saving||!items.length||!confirm('Cancel '+items.length+(all?' jobs across all filters':' selected jobs')+'? Running work may be lost.'))return;
  saving=true;paintJobs();report('Cancelling '+items.length+' jobs…');
  let completed=0,failed=[];
  for(let index=0;index<items.length;index+=5){
   await Promise.all(items.slice(index,index+5).map(async job=>{
    try{await cancel(job);selected.delete(job.key);completed++;}
    catch(error){failed.push((job.title||job.id)+': '+error.message);}
   }));
   report('Cancellation requests: '+completed+'/'+items.length);
  }
  saving=false;await refresh();
  report(completed+' cancellation requests accepted.'+(failed.length?' '+failed.length+' failed: '+failed.join('; '):''));
 }
 function paintJobs(){
  if(chosen&&haveLoaded&&!staleSources.length&&!workers.some(w=>w.key===chosen)){chosen='';preferences?.write({worker:''});}
  filter.replaceChildren(new Option('All workers',''),...workers.map(w=>new Option(w.name,w.key)));filter.value=chosen;
  const visible=jobs.filter(job=>(!chosen||job.workerKey===chosen||(!job.workerKey&&job.options.some(o=>workerKey(job.source,o.id)===chosen)))&&
   (!stateFilter.value||(stateFilter.value==='active'? !terminal(job.status):stateFilter.value==='history'?terminal(job.status):stateFilter.value==='running'?running(job.status):stateFilter.value==='waiting'?waiting(job.status):job.status===stateFilter.value))&&
   (!search.value||[job.title,jobLabel(job.kind),job.status,job.id,job.batch_id,job.cluster,job.style,job.error].join(' ').toLowerCase().includes(search.value.toLowerCase())));
  const counts=['waiting','running','failed','succeeded','cancelled'].map(status=>jobs.filter(j=>status==='waiting'?waiting(j.status):status==='running'?running(j.status):j.status===status).length);
  freshness.textContent=(staleSources.length?'Queue refresh failed — showing last confirmed data where available; affected actions disabled. ':'')+counts[0]+' waiting · '+counts[1]+' running · '+counts[2]+' failed · '+counts[3]+' completed · '+counts[4]+' cancelled'+(historyLimit?' (latest '+historyLimit+' finished generations max)':'')+' · '+visible.length+' shown';
  targets.replaceChildren(...workers.filter(w=>visible.some(job=>allowed(job,w))).map(worker=>{
   const tag=button(worker.name,()=>choose(chosen===worker.key?'':worker.key));tag.dataset.workerKey=worker.key;
   tag.title='Drop an eligible queued job here';attachDrop(tag,worker);return tag;
  }));
  if(reorder){
   const items=queued();
   for(const control of [shuffle,bulkPriority,applyPriority])control.hidden=stateFilter.value==='history';
   shuffle.disabled=saving||new Set(items.map(group)).size===items.length;
   shuffle.title=selected.size?'Shuffle selected waiting jobs within their priority':'Shuffle all waiting Studio jobs';
   applyPriority.disabled=bulkPriority.disabled=saving||!selected.size||!items.length;
  }
  const eligible=visible.filter(canCancel);
  if(cancel){
   const total=jobs.filter(j=>canCancel(j)&&selected.has(j.key)).length;
   selectionStatus.textContent=total+' selected';stopSelected.disabled=saving||!total;stopAll.disabled=saving||!jobs.some(canCancel);
  }
  const table=element('table');table.className='worker-workspace-table worker-job-table';
  const header=table.createTHead().insertRow();
  if(cancel){
   const th=element('th'),check=element('input');check.type='checkbox';check.setAttribute('aria-label','Select all visible cancellable jobs');
   check.checked=eligible.length>0&&eligible.every(j=>selected.has(j.key));check.indeterminate=!check.checked&&eligible.some(j=>selected.has(j.key));check.disabled=saving||!eligible.length;
   check.onchange=()=>{for(const job of eligible)check.checked?selected.add(job.key):selected.delete(job.key);paintJobs();};
   th.append(check);header.append(th);
  }
  for(const label of ['Job','Status / progress','Worker','Priority',...(cancel?['Actions']:[])]){const th=element('th',label);th.scope='col';header.append(th);}
  const body=table.createTBody();
  for(const job of visible){
   const row=body.insertRow();row.dataset.jobKey=job.key;
   if(cancel){const cell=row.insertCell(),check=element('input');check.type='checkbox';check.checked=selected.has(job.key);check.disabled=saving||!canCancel(job);check.setAttribute('aria-label','Select '+(job.title||job.id));check.onchange=()=>{check.checked?selected.add(job.key):selected.delete(job.key);paintJobs();};cell.append(check);row.classList.toggle('is-selected',check.checked);}
   const name=element('th',job.title || 'Untitled');name.scope='row';name.append(element('small',[jobLabel(job.kind),job.cluster,job.style].filter(Boolean).join(' · ')));
   if(job.batch_id){name.append(element('small','Batch '+job.batch_id.slice(0,10)+' · #'+(job.ordinal+1)));name.title='Run '+job.id+' · Batch '+job.batch_id;}row.append(name);
   const state=row.insertCell();state.textContent=job.status==='prepared'?'Queued':job.status==='waiting'&&job.pickup==='manual'?'Deferred':job.status==='succeeded'?'Completed':job.status.replaceAll('_',' ');
   if(job.stale)state.append(element('small','Last confirmed status'));
   if(job.completed_at)state.append(element('small',new Date(job.completed_at).toLocaleString()));
   if(job.error&&job.error!==job.detail)state.append(element('small',job.error));
   if(job.detail)state.append(element('small',generationStages[job.detail]||job.detail));
   if(running(job.status)){
    const p=job.progress||{};if(p.node_label)state.append(element('small',p.node_label));const fraction=Number.isFinite(p.fraction)?p.fraction:null;
    const progress=element('progress');progress.max=1;
    if(fraction!==null){progress.value=Math.max(0,Math.min(1,fraction));state.append(progress,element('small',Math.round(progress.value*100)+'%'));}
    else if(Number.isFinite(p.step)&&Number.isFinite(p.steps)&&p.steps>0){progress.value=Math.min(1,p.step/p.steps);state.append(progress,element('small',p.step+' / '+p.steps+' steps (current stage)'));}
    else state.append(progress);
    const elapsed=job.started_at?Math.max(0,(Date.now()-Date.parse(job.started_at))/1000):null;
    const time=s=>Math.floor(s/60)+'m '+Math.floor(s%60)+'s';
    if(Number.isFinite(elapsed))state.append(element('small',time(elapsed)+' elapsed'));
    if(Number.isFinite(p.estimated_seconds)&&Number.isFinite(elapsed))state.append(element('small','Estimated remaining: '+time(Math.max(0,p.estimated_seconds-elapsed))+(p.eta_samples?' · '+p.eta_samples+' past jobs':'')));
    else state.append(element('small','ETA unavailable'));
   }
   const assignment=row.insertCell(),priorityCell=row.insertCell(),owner=workers.find(w=>w.key===job.workerKey);
   if(cancel){
    const actions=row.insertCell();
    if(canCancel(job)){
     const stop=button('Cancel',async()=>{
      if(saving||!confirm('Cancel '+(job.title||jobLabel(job.kind))+'?'))return;
      saving=true;stop.disabled=true;
      try{await cancel(job);await refresh();report('Cancellation requested.');}
      catch(error){report(error.message);toast?.(error.message);stop.disabled=false;}finally{saving=false;}
     });stop.disabled=saving;stop.className='worker-cancel';actions.append(stop);
    }
   }
   if(!job.editable){
    assignment.textContent=owner?.name || '—';
    if(job.kind==='generation'&&owner?.generation_gpu)assignment.append(element('small',names.gpu(owner.generation_gpu)));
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
  if(!visible.length){const cell=body.insertRow().insertCell();cell.colSpan=cancel?6:4;cell.textContent=staleSources.length?'Queue unavailable or no matching last confirmed jobs.':'No matching jobs.';}
  list.replaceChildren(table);
 }
 filter.onchange=()=>{chosen=filter.value;saveBrowse();paintJobs();};search.oninput=stateFilter.onchange=()=>{saveBrowse();paintJobs();};
 async function refresh(automatic=false){
  if(inFlight)return inFlight;
  refreshButton.disabled=true;
  inFlight=(async()=>{
   try{
    const {sources,notes=[],failed=[]}=await load(automatic);
    staleSources=failed;haveLoaded=true;
    const requested=new Set([...Object.keys(sources),...failed]);
    for(const source of snapshots.keys())if(!requested.has(source))snapshots.delete(source);
    for(const [source,queue] of Object.entries(sources))snapshots.set(source,queue);
    workers=[];jobs=[];historyLimit=0;
    for(const [source,queue] of snapshots){
     const stale=failed.includes(source);historyLimit=Math.max(historyLimit,queue.history_limit||0);
     for(const worker of queue.workers){
      if(liveOnly&&worker.online!==true&&(!offline.checked||/runpod|\bpod\b/i.test(worker.name||'')||worker.generation_seen&&!worker.last_seen&&!worker.source_seen))continue;
      const capabilities=worker.capabilities|| (worker.compatible===false?[]:['music_generation']);
      workers.push({...worker,source,stale,capabilities,key:workerKey(source,worker.id),active:0,queued:0});
     }
     for(const item of [...queue.jobs,...(queue.history||[])]){
      const owner=item.worker_id||item.target_worker_id||item.default_worker_id;
      const job={...item,source,stale,key:workerKey(source,item.id),workerKey:owner?workerKey(source,owner):null,options:item.options||[],
                 editable:!stale&&(item.editable??['waiting','prepared'].includes(item.status))};
      if(item.has_attempt||stale)job.options=[];
      const worker=workers.find(w=>w.key===job.workerKey);
      if(worker){if(running(job.status))worker.active++;else if(waiting(job.status))worker.queued++;}
      jobs.push(job);
     }
    }
    for(const key of selected)if(!jobs.some(j=>j.key===key&&(j.stale||canCancel(j))))selected.delete(key);
    alerts.textContent=notes.join(' ');paintWorkers();paintJobs();
   }catch(error){staleSources=[...snapshots.keys()];if(!staleSources.length)staleSources=['cloud'];workers.forEach(w=>w.stale=true);jobs.forEach(j=>{j.stale=true;j.editable=false;j.options=[];});alerts.textContent=error.message;report(error.message);paintWorkers();paintJobs();}
   finally{inFlight=null;refreshButton.disabled=false;}
  })();
  return inFlight;
 }
 return {refresh,setPreferences(next){
  preferences=next;haveLoaded=false;selected.clear();preferences.restoreFields(Object.keys(browseFields),k=>browseFields[k],{dynamic:false});
  if(preferences.read().fields?.offline===undefined)offline.checked=!liveOnly;
  chosen=typeof preferences.read().worker==='string'?preferences.read().worker:'';
 }};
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
