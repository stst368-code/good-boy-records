import {offlineReleasePath,offlineReleases} from './offline-releases.js';
import {d1Profiler} from './d1-profile.js';
import {browserState} from './browser-state.js';
import {initPreparation} from '/tools/preparation/preparation.js';
import {initActivity} from '/static/studio-ui.js';
import {initWorkerStatus} from '/static/worker-status.js';
import {cloudWorkerQueue,initWorkerWorkspace,loadWorkerSources} from '/static/worker-workspace.js';
import {renderChoice,processingKind} from '/static/cloud-controls.js';
import {initDesktop} from '/desktop.js';
import {initTeam} from '/team.js';
import {initLibrary} from '/cloud-library.js';
import {initBench} from '/cloud-bench.js';
import {initHostedGeneration} from '/cloud-generation.js';
const q=id=>document.getElementById(id),esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let toastTimer,prep,session,historyEditor,rosterEditor,review,research,navState;
const staff=()=>session?.role==='owner'||session?.role==='studio';
const can=permission=>staff()||session?.permissions.includes(permission);
function toast(message){q('toast').textContent=message;q('toast').hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>q('toast').hidden=true,6000);}
function queued(){try{return JSON.parse(localStorage.getItem('gbr-cloud-outbox')||'{}');}catch{return {};}}
function offlineRecordings(){try{return JSON.parse(localStorage.getItem('gbr-cloud-offline-recordings')||'[]');}catch{return [];}}
const pendingReads=new Map(),profiler=d1Profiler();
function send(path,body){
 if(body!==undefined)return requestAPI(path,body);
 if(pendingReads.has(path))return pendingReads.get(path);
 const promise=(async()=>{
  for(let attempt=0;;attempt++){
   try{return await requestAPI(path,body);}
   catch(error){
    // Research handles retries itself; Review queue never automatically
    // retries a failed snapshot (especially rate limits).
    if(path==='/collaboration/review-queue'||path.startsWith('/research')||attempt>=3||!(error.network||[429,502,503,504,520,522,524].includes(error.status)))throw error;
    const delay=(error.retryAfter||[0.4,1,2.5][attempt])*1000;
    await new Promise(resolve=>setTimeout(resolve,Math.min(delay,10000)+Math.random()*150));
   }
  }
 })().finally(()=>{if(pendingReads.get(path)===promise)pendingReads.delete(path);});
 pendingReads.set(path,promise);return promise;
}
async function requestAPI(path,body){
 if(body===undefined&&!navigator.onLine&&path.startsWith('/preparation/projects?')&&staff()){
  return offlineReleases(await caches.open('gbr-cloud-offline-v1'),offlineRecordings(),new URLSearchParams(path.split('?')[1]));
 }
 let response;
 try{response=await fetch('/api'+path,{method:body===undefined?'GET':'POST',headers:{'X-GBR-Request':'1',...(body===undefined?{}:{'Content-Type':'application/json'})},body:body===undefined?undefined:JSON.stringify(body)});}
 catch(cause){const error=Error('Connection to Studio interrupted: '+path.split('?')[0],{cause});error.network=true;throw error;}

 if(staff()&&navigator.onLine)profiler.record(path,response.headers.get('Server-Timing'),response.status);
 const value=await response.json().catch(error=>{if(response.ok)throw error;return {};});
 if(!response.ok){
  const error=Error(value.detail||'Studio request failed ('+response.status+'): '+path.split('?')[0]);error.status=response.status;error.retryAfter=Number(response.headers.get('Retry-After'))||0;
  if(error.status===401&&session&&navigator.onLine&&path!=='/cloud/login')lockSession();
  throw error;
 }
 if(body===undefined&&!navigator.onLine&&path.startsWith('/preparation/projects?'))value.projects=value.projects.filter(p=>offlineRecordings().includes(p.generation_id));
 return value;
}
async function api(path,body){
 if(body!==undefined&&processingKind(path,body)){
  const kind=processingKind(path,body);const choice=await renderChoice(send,path,{...body,kind});if(!choice)throw Error('Processing request cancelled');body={...body,...choice};
 }
 try{return await send(path,body);}
 catch(error){
  if(staff()&&body!==undefined&&/\/song-project$/.test(path)&&!error.status){
   const pending=queued();pending[path]=body;localStorage.setItem('gbr-cloud-outbox',JSON.stringify(pending));
   clearTimeout(syncRetry);syncRetry=setTimeout(flush,15000);
   throw Error('Offline: this version is saved on this device and will sync after reconnection.');
  }
  throw error;
 }
}
let flushing=null,syncRetry=null;
async function flush(){
 // navigator.onLine is advisory: some mobile browsers miss the reconnect
 // event. A queued save retries the actual request and keeps its CAS guard.
 if(!staff()||!Object.keys(queued()).length)return;
 if(session.offline)return reconnect();
 if(flushing)return flushing;
 clearTimeout(syncRetry);
 flushing=(async()=>{
  for(const [path,body] of Object.entries(queued())){
   if(!staff())return;
   try{
    const result=await send(path,body),latest=queued();
    if(JSON.stringify(latest[path])===JSON.stringify(body))delete latest[path];
    else if(latest[path]?.parent_revision_id===body.parent_revision_id&&latest[path]?.source_sha256===body.source_sha256)latest[path].parent_revision_id=result.revision_id;
    localStorage.setItem('gbr-cloud-outbox',JSON.stringify(latest));window.dispatchEvent(new CustomEvent('gbr:cloud-saved',{detail:{generation_id:path.split('/')[3],parent_revision_id:body.parent_revision_id,submitted:body.project,result}}));toast('Offline edits synced.');
   }catch(error){
    toast(error.status===409?'Your offline edits are retained. Another device saved a newer version; review both versions before saving.':!error.status?'Offline edits are queued. Sync will retry automatically.':error.message);
    if(!error.status||error.status>=500||error.status===429)syncRetry=setTimeout(flush,15000);return;
   }
  }
  if(Object.keys(queued()).length)syncRetry=setTimeout(flush,100);
 })();
 try{await flushing;}finally{flushing=null;}
}
const tabViews={cloudReviewTab:'cloudReview',cloudLibraryTab:'cloudLibrary',cloudGenerationTab:'cloudGeneration',cloudWritingTab:'cloudWriting',preparationTab:'preparationView',publishedTab:'preparationView',cloudHistoryTab:'cloudHistory',cloudResearchTab:'cloudResearch',cloudSettings:'cloudSite',cloudRosterTab:'cloudRoster',desktopTab:'cloudDesktop',workersButton:'cloudWorkersDialog',schedulerButton:'cloudScheduler'};
const navToggle=q('cloudNavToggle'),primaryNav=q('cloudPrimaryNav');
function navOpen(open){navToggle.setAttribute('aria-expanded',String(open));primaryNav.dataset.open=String(open);}
navToggle.onclick=()=>navOpen(navToggle.getAttribute('aria-expanded')!=='true');
primaryNav.addEventListener('click',event=>{if(event.target.closest('button'))navOpen(false);});
document.addEventListener('keydown',event=>{if(event.key==='Escape'&&navToggle.getAttribute('aria-expanded')==='true'){navOpen(false);navToggle.focus();}});
document.addEventListener('pointerdown',event=>{if(!event.target.closest('.cloud-nav'))navOpen(false);});
const studioNav=document.querySelector('.cloud-nav');
if(globalThis.ResizeObserver)new ResizeObserver(()=>document.documentElement.style.setProperty('--studio-nav-height',studioNav.getBoundingClientRect().height+'px')).observe(studioNav);
function view(tab){
 if(prep&&!prep.canLeave())throw Error('Wait for the current song save to finish before opening another recording.');
 desktop.close();review?.close();generation.close();library.close();bench.close();research?.close();prep?.close();historyEditor?.close();
 q('cloudResearchLabTab').removeAttribute('aria-current');
 for(const [id,element] of Object.entries(tabViews)){
  q(element).hidden=true;q(id).removeAttribute('aria-current');
 }
 q(tabViews[tab]).hidden=false;q(tab).setAttribute('aria-current','page');navState?.write({tab});navToggle.textContent=q(tab).textContent.trim()+' ▾';navOpen(false);window.scrollTo(0,0);
}
async function showPreparation(options={}){
 const preferences=browserState('releases',session);
 const explicit=!!(options.published||options.library||options.recording||options.mode);
 const published=explicit?Boolean(options.published||options.library||options.mode==='published'):(!can('prepare')||preferences.read().mode==='published'&&can('edit_published'));
 if(!can(published?'edit_published':'prepare'))throw Error('This account cannot edit this recording.');
 view('preparationTab');preferences.write({mode:published?'published':'drafts'});
 prep||=initPreparation({api,toast,access:staff()?null:session.permissions,unified:true,preferences,
   onSwitchMode:mode=>showPreparation({mode,library:mode==='published'}),
   onEditWriting:staff()?async identity=>{view('cloudWritingTab');await generation.openWriting();await generation.openSong(identity);}:null});
 await prep.open({...options,library:published});
}
async function showReview(){
 view('cloudReviewTab');
 if(!review){const {initCloudReview}=await import('/cloud-review.js');review||=initCloudReview({send,api});}
 if(!q('cloudReview').hidden)await review.open(session);
}
async function showGeneration(){
 if(!can('generate'))throw Error('This account cannot queue generation.');
 view('cloudGenerationTab');const saved=navState?.read().generationPanel;await generationPanel(staff()&&['overview','studio','bench'].includes(saved)?saved:staff()?'overview':'studio');
}
async function clearOffline(){
 localStorage.removeItem('gbr-cloud-offline-access');localStorage.removeItem('gbr-cloud-offline-recordings');
 await globalThis.caches?.delete('gbr-cloud-offline-v1');
}
function lockSession(){
 session=null;void clearOffline();location.reload();
}
function paintAccess(){
 q('cloudLogin').hidden=true;navToggle.hidden=false;q('cloudReviewTab').hidden=false;
 q('cloudLibraryTab').hidden=!staff();q('cloudGenerationTab').hidden=!can('generate');q('cloudResearchLabTab').hidden=!staff();q('generationBench').hidden=!staff();q('cloudWritingTab').hidden=!staff();
 q('preparationTab').hidden=!can('prepare')&&!can('edit_published');q('publishedTab').hidden=true;
 q('cloudSettings').hidden=false;q('cloudAccountName').textContent=session.username;
 for(const id of ['desktopTab','cloudHistoryTab','cloudResearchTab','cloudRosterTab','cloudOfflineDownload','cloudDictionary'])q(id).hidden=!staff();
 q('cloudTeamButton').hidden=session.role!=='owner';q('schedulerButton').hidden=!staff();
 q('cloudStoryInputs').hidden=session.role!=='owner';
 const syncRepair=q('cloudSyncRepair');
 if(syncRepair)syncRepair.hidden=session.role!=='owner';
 q('cloudWorkerTabs').querySelector('[aria-controls=cloudWorkerSetup]').hidden=session.role!=='owner';
 workerStatus.enable(staff());activity.enable(can('prepare')||can('edit_published')||can('publish'));
 network();
}
async function show(account){
 session=account;navState=browserState('navigation',account);generation.setAccount(account);cloudWorkers.setPreferences(browserState('workers',account));
 if(staff())localStorage.setItem('gbr-cloud-offline-access','1');
 else await clearOffline();
 paintAccess();
 const saved=navState.read().tab;
 // An offline launch may only use downloaded Releases. Do not restore
 // inaccessible pages after a role change or override an explicit deep link.
 if(location.hash==='#generation'&&can('generate'))await showGeneration();
 else if(!account.offline&&Object.hasOwn(tabViews,saved)&&!q(saved).hidden&&typeof q(saved).onclick==='function')await q(saved).onclick();
 else if(staff()||can('prepare')||can('edit_published'))await showPreparation();
 else await showReview();
 await flush();
}
const activity=initActivity({api,toast,navigate:()=>showPreparation({mode:'drafts'}).catch(e=>toast(e.message)),openMaster:options=>can('prepare')?showPreparation(options):showReview()});
const desktop=initDesktop({send,toast});
const team=initTeam({send,toast});
async function openResearchRecording(record){
 if(!staff())return;view('cloudResearchTab');
 if(!research){const {initResearch}=await import('/research.js');research||=initResearch({root:q('cloudResearch'),send,toast});}
 await research.openRecording(session,record);
}
const generation=initHostedGeneration({send,toast,openResearch:openResearchRecording});
const library=initLibrary({send,toast,openPreparation:showPreparation,openResearch:openResearchRecording,remix:async data=>{
 if(!generation.canLoadRecording())return;
 view('cloudGenerationTab');await generationPanel('studio');await generation.loadRecordings(data);
}});
const bench=initBench({send,toast,push:async(kind,meta,trial)=>{view('cloudWritingTab');await generation.openWriting();await generation.benchDraft(kind,meta,trial);}});
async function generationPanel(panel){
 if(panel==='bench'&&!staff())return;
 generation.close();bench.close();
 q('generationDeck').dataset.panel=panel;navState?.write({generationPanel:panel});
 q('generationDeck').classList.toggle('scoped-generation',!staff());
 q('generationStudio').hidden=panel==='studio';q('generationBench').hidden=panel==='bench'||!staff();
 q('cloudGenerationStudio').hidden=panel!=='studio';q('generationBenchContent').hidden=panel!=='bench';
 for(const [id,key] of [['generationStudio','studio'],['generationBench','bench']])q(id).setAttribute('aria-expanded',String(panel===key));
 for(const button of document.querySelectorAll('[data-generation-overview]'))button.hidden=!staff();
 if(panel==='bench')await bench.open();else if(panel==='studio'){generation.setCampaignMode('batch');await generation.open(session);q('hostedCampaignFields').hidden=!staff();}
}
q('cloudResearchLabTab').onclick=async()=>{try{view('cloudGenerationTab');await generationPanel('studio');generation.setCampaignMode('research');q('cloudGenerationTab').removeAttribute('aria-current');q('cloudResearchLabTab').setAttribute('aria-current','page');navToggle.textContent='Research Lab ▾';}catch(e){toast(e.message);}};
q('generationStudio').onclick=()=>generationPanel('studio').catch(e=>toast(e.message));
q('generationBench').onclick=()=>generationPanel('bench').catch(e=>toast(e.message));
for(const button of document.querySelectorAll('[data-generation-overview]'))button.onclick=()=>generationPanel('overview');
q('generationManageJobs').onclick=()=>q('schedulerButton').click();
q('cloudLibraryTab').onclick=async()=>{try{view('cloudLibraryTab');await library.open(session);}catch(e){toast(e.message);}};

const workerTabs=[...q('cloudWorkerTabs').querySelectorAll('button')];
function workerTab(id){
 if(!workerTabs.some(b=>b.getAttribute('aria-controls')===id&&!b.hidden))id='cloudWorkerOverview';
 navState?.write({workerTab:id});
 for(const tab of workerTabs){const panel=tab.getAttribute('aria-controls'),active=panel===id;tab.setAttribute('aria-selected',String(active));q(panel).hidden=!active&&!(id==='cloudWorkerJobs'&&panel==='cloudWorkerOverview');}
 if(id==='cloudWorkerSetup')devices().catch(error=>toast(error.message));
}
workerTabs.forEach(tab=>{tab.onclick=()=>workerTab(tab.getAttribute('aria-controls'));});
const cloudWorkers=initWorkerWorkspace({
 reorder:changes=>send('/cloud/tasks/bulk/reorder',changes),overview:q('cloudWorkerOverview'),jobsPanel:q('cloudWorkerJobs'),toast,
 showJobs:()=>showScheduler('active'),
 async load(automatic){
  if(!q('cloudLegacyWorkers').checked)return loadWorkerSources({cloud:cloudWorkerQueue(send)});
  const desktopWorkerQueue=send('/controller/status').then(async ({online,snapshot})=>{
   if(!online||!snapshot.worker_queue_supported)return {workers:(snapshot.workers||[]).map(w=>({...w,name:w.label,online:online&&w.online})),jobs:[],
    note:online?'Update desktop Studio to assign or list its local jobs.':'Desktop is offline. Hosted jobs can still run on paired workers.'};
   const first=await desktop.command('worker_queue',{offset:0}),jobs=[...first.jobs];let offset=first.next_offset;
   while(offset!=null){const page=await desktop.command('worker_queue',{offset});jobs.push(...page.jobs);offset=page.next_offset;}
   return {...first,jobs};
  });
  const result=await loadWorkerSources({generation:desktopWorkerQueue,cloud:cloudWorkerQueue(send)});
  if(result.sources.generation?.local_processing)result.sources.local=result.sources.generation.local_processing;
  else if(result.failed.includes('generation'))result.failed.push('local');
  return result;
 },
 liveOnly:true, autoRefresh:()=>!q('cloudWorkersDialog').hidden||!q('cloudScheduler').hidden,
 agentConfig:(worker,changes)=>send('/cloud/devices/'+encodeURIComponent(worker.id)+'/agent-settings',changes),
 policy:(worker,changes)=>send('/cloud/devices/'+encodeURIComponent(worker.id)+'/policy',changes),
 cancel:(job)=>job.source==='cloud'?send('/cloud/tasks/'+encodeURIComponent(job.id)+'/cancel',{}):
   desktop.command('generation_cancel',{job_id:job.id}),
 submit:(source,id,changes)=>source==='cloud'?send('/cloud/tasks/'+encodeURIComponent(id)+'/schedule',changes):
  desktop.command(source==='generation'?'generation_schedule':'local_processing_schedule',{job_id:id,change:changes}),
});
const workerStatus=initWorkerStatus({button:q('workersButton'),getWorkers:async()=>{
  return (await send('/cloud/devices')).devices;
 },open:async()=>{view('workersButton');workerTab(navState?.read().workerTab||'cloudWorkerOverview');await cloudWorkers.refresh();}});
let schedulerMode='active',repeatLoading=false;
async function refreshRepeatPlans(){
 if(repeatLoading||q('cloudScheduler').hidden||document.hidden)return;
 repeatLoading=true;const repeat=q('cloudRepeatPlans');
 try{
  const [{plans:legacy},{plans:campaigns},roster]=await Promise.all([send('/cloud-generation/pair-plans'),send('/cloud-generation/campaigns'),send('/cloud-generation/batches')]);const plans=[...campaigns,...legacy];
  const heading=document.createElement('h2');heading.textContent='Repeat tasks';
  const grid=document.createElement('div');grid.className='repeat-plan-grid';
  for(const plan of plans.filter(p=>schedulerMode==='active'?p.state==='active':p.state!=='active')){
   const row=document.createElement('article');row.className='cloud-device';
   const title=document.createElement('strong');title.textContent=(plan.purpose?(plan.purpose==='research'?'Research · ':'Durable · ')+plan.name:'Untested pairs')+' · '+new Date(plan.created_at).toLocaleString()+' · '+plan.state;
   const summary=document.createElement('p');summary.textContent=[['Candidates',plan.total],['Completed',plan.completed],['Already tested',plan.skipped],['Pending',plan.pending],['Active',plan.active],['Failed',plan.failed]].map(([k,v])=>k+': '+(v??0)).join(' · ');row.append(title,summary);if(plan.error){const error=document.createElement('p');error.className='subtle';error.textContent=plan.error;row.append(error);}
   if(plan.purpose&&plan.state==='active'){
    const workers=document.createElement('select');workers.multiple=true;workers.size=4;workers.setAttribute('aria-label','Allowed workers');const assigned=new Set(JSON.parse(plan.worker_ids||'[]'));
    for(const w of roster.workers.filter(w=>w.workflow_sha256===plan.workflow_sha256))workers.add(new Option(w.name+' · '+(w.online?'online':'offline'),w.id,false,assigned.has(w.id)));
    const apply=document.createElement('button');apply.textContent='Update allowed workers';apply.onclick=async()=>{try{await send('/cloud-generation/campaigns/'+plan.id+'/workers',{workers:[...workers.selectedOptions].map(o=>o.value)});toast('Allowed workers updated');await refreshRepeatPlans();}catch(e){toast(e.message);}};row.append(workers,apply);
   }
   if(plan.state==='active'){const stop=document.createElement('button');stop.textContent='Stop plan';stop.onclick=async()=>{if(!confirm('Stop this plan and cancel its active or queued generations?'))return;try{await send('/cloud-generation/'+(plan.purpose?'campaigns':'pair-plans')+'/'+plan.id+'/cancel',{});await Promise.all([refreshRepeatPlans(),cloudWorkers.refresh()]);}catch(e){toast(e.message);}};row.append(stop);}grid.append(row);
  }
  if(!grid.children.length)grid.textContent=schedulerMode==='active'?'No active repeat tasks.':'No historical repeat tasks.';
  repeat.replaceChildren(heading,grid);
 }catch(e){repeat.textContent='Repeat tasks: '+e.message;}finally{repeatLoading=false;}
}
async function showScheduler(mode='active'){
 view('schedulerButton');schedulerMode=mode;navState?.write({schedulerMode:mode});
 const panel=q('cloudWorkerJobs');q('cloudScheduler').append(panel);panel.hidden=false;
 for(const b of q('cloudScheduler').querySelectorAll('[data-scheduler]'))b.setAttribute('aria-pressed',String(b.dataset.scheduler===mode));
 const filter=panel.querySelector('select[aria-label="Job status"]');if(filter){filter.value=mode==='active'?'active':'history';filter.dispatchEvent(new Event('change'));}
 await Promise.all([refreshRepeatPlans(),cloudWorkers.refresh()]);
}
setInterval(refreshRepeatPlans,15000);
q('schedulerButton').onclick=()=>showScheduler(navState?.read().schedulerMode==='history'?'history':'active').catch(e=>toast(e.message));
for(const b of q('cloudScheduler').querySelectorAll('[data-scheduler]'))b.onclick=()=>showScheduler(b.dataset.scheduler).catch(e=>toast(e.message));
q('loginForm').onsubmit=async event=>{
 event.preventDefault();
 const button=q('loginForm').querySelector('button[type=submit]');
 if(button.disabled)return;button.disabled=true;q('loginMessage').textContent='Signing in…';
 try{
  const account=await send('/cloud/login',{username:q('loginUsername').value,password:q('loginPassword').value});
  q('loginPassword').value='';q('loginMessage').textContent='';await show(account);
 }catch(error){if(session)toast(error.message);else q('loginMessage').textContent=error.message;}
 finally{button.disabled=false;}
};
const setupForm=q('accountSetupForm'),invite=new URLSearchParams(location.hash.slice(1));
if(invite.has('setup')&&invite.has('code')){
 setupForm.elements.username.value=invite.get('setup');setupForm.elements.code.value=invite.get('code');
 q('accountSetup').open=true;history.replaceState(null,'',location.pathname+location.search);
}
setupForm.onsubmit=async event=>{
 event.preventDefault();
 try{
  const {username,code,password}=Object.fromEntries(new FormData(setupForm));
  await send('/cloud/setup-account',{username,code:code.trim(),password});
  setupForm.reset();q('accountSetup').open=false;q('loginUsername').value=username;
  q('loginMessage').textContent='Password set. Sign in to Studio.';q('loginPassword').focus();
 }catch(error){q('accountSetupMessage').textContent=error.message;}
};
q('cloudTeamButton').onclick=()=>{void team.open();};
q('cloudStoryInputs').onclick=async event=>{
 const button=event.currentTarget,status=q('cloudStoryStatus');button.disabled=true;status.textContent='Publishing…';
 try{const result=await send('/cloud/admin/stories/publish',{});status.textContent=`Updated ${result.updated} releases. ${result.remaining} await their source recording.`;}
 catch(error){status.textContent=error.message;}
 finally{button.disabled=false;}
};
q('cloudReviewTab').onclick=()=>showReview().catch(e=>toast(e.message));
q('cloudWritingTab').onclick=async()=>{try{view('cloudWritingTab');await generation.openWriting();}catch(e){toast(e.message);}};
q('cloudGenerationTab').onclick=()=>showGeneration().catch(e=>toast(e.message));
q('cloudRosterTab').onclick=async()=>{
 try {
  view('cloudRosterTab');
  const {initRosterWorkspace}=await import('/static/roster-workspace.js');
  rosterEditor||=initRosterWorkspace({root:q('cloudRoster'),api,preferences:browserState('roster',session)});
  if(!q('cloudRoster').hidden)await rosterEditor.open();
 } catch(error) { toast(error.message); }
};
q('cloudResearchTab').onclick=async()=>{try{if(!staff())return;view('cloudResearchTab');if(!research){const {initResearch}=await import('/research.js');research||=initResearch({root:q('cloudResearch'),send,toast});}if(!q('cloudResearch').hidden)await research.open(session);}catch(error){toast(error.message);}};
q('captionAuditRun').onclick=async()=>{
 const status=q('captionAuditStatus'),results=q('captionAuditResults');results.replaceChildren();status.textContent='Checking caption names and roots…';q('captionAuditRun').disabled=true;
 try{const data=await send('/writing/caption-audit');status.textContent=data.official+' official · '+data.custom+' custom · '+data.issues.length+' to review';
 for(const item of data.issues){const line=document.createElement('p');line.textContent=item.name+' · '+item.root+' · '+item.issues.join('; ');results.append(line);}}catch(error){status.textContent=error.message;}finally{q('captionAuditRun').disabled=false;}
};
const site=q('cloudSite');
site.innerHTML='<header class="library-heading"><h1>Site / Storage</h1><div class="actions"><button id="siteRefresh">Refresh</button><button id="siteScan">Scan R2 buckets</button><button id="siteOptimise">Queue eligible archives</button></div></header><div id="siteSummary" class="site-summary"></div><div class="site-grid"><section><h2>Registered media</h2><div id="siteCategories"></div></section><section><h2>Archive jobs</h2><div id="siteJobs"></div><p id="siteStatus" role="status"></p></section></div><section><h2>R2 object inventory</h2><p class="subtle">Includes unregistered objects, manifests and public media. Scan to calculate actual stored bytes.</p><div id="siteInventory" class="site-grid"></div></section><section><h2>Traffic</h2><p class="subtle">Cloudflare traffic analytics are not connected. Storage scans do not measure visits or bandwidth.</p></section>';
const siteContent=document.createElement('section');siteContent.id='settingsStorage';siteContent.append(...site.childNodes);
const general=q('cloudDeviceDialog');general.hidden=false;
const settingsParams=document.createElement('section');settingsParams.id='settingsParams';settingsParams.hidden=true;
const performancePanel=document.createElement('section');performancePanel.id='settingsPerformance';performancePanel.hidden=true;
const settingsHeader=document.createElement('div');settingsHeader.className='worker-global-tabs';settingsHeader.innerHTML='<button data-settings="general">General</button><button data-settings="storage">Site & storage</button><button data-settings="parameters">Worker Parameters</button><button data-settings="performance">Performance</button>';
site.append(settingsHeader,general,siteContent,settingsParams,performancePanel);
let parameterState=null,parametersDirty=false;
async function settingsTab(name){
 if(!['general','storage','parameters','performance'].includes(name)||(!staff()&&name!=='general'))name='general';
 navState?.write({settingsTab:name});
 for(const b of settingsHeader.querySelectorAll('button')){b.hidden=b.dataset.settings!=='general'&&!staff();b.setAttribute('aria-selected',String(b.dataset.settings===name));}
 general.hidden=name!=='general';siteContent.hidden=name!=='storage';settingsParams.hidden=name!=='parameters';performancePanel.hidden=name!=='performance';if(name==='performance')profiler.render(performancePanel);
 if(name==='storage')await siteRefresh();
 if(name==='parameters'&&!parameterState)await loadParameters();
}
async function loadParameters(){
 parameterState=await send('/cloud/worker-parameters');parametersDirty=false;paintParameters();
}
function paintParameters(){
 const {jobs,labels,roles,editable_models}=parameterState,owner=session.role==='owner';
 settingsParams.innerHTML='<header class="library-heading"><h1>Worker Parameters</h1><div class="actions"><button data-reload>Reload</button><button data-save class="primary">Save parameters</button></div></header><p class="subtle">Defaults apply to newly queued jobs. Model filenames and aliases describe permitted compatible models; workers still need the files and workflow installed.</p><div class="worker-parameter-grid"></div><output role="status"></output>';
 const grid=settingsParams.querySelector('.worker-parameter-grid'),status=settingsParams.querySelector('output');
 const dirty=()=>{parametersDirty=true;status.textContent='Unsaved changes';};
 for(const [kind,job] of Object.entries(jobs)){
  const card=document.createElement('article');card.className='worker-parameter-card';card.innerHTML='<header><h2></h2><label>Default priority <select><option value="-1">Low</option><option value="0">Normal</option><option value="1">High</option><option value="2">Urgent</option></select></label></header><table><thead><tr><th>Role</th><th>Model filename</th><th>Aliases</th><th>GB</th><th></th></tr></thead><tbody></tbody></table><button data-add>Add model</button>';
  card.querySelector('h2').textContent=labels[kind];const priority=card.querySelector('select');priority.value=job.priority;priority.disabled=!owner||kind==='archive_optimisation';priority.onchange=()=>{job.priority=Number(priority.value);dirty();};
  const setting=document.createElement('div');setting.className='actions';setting.innerHTML='<strong>Job settings</strong>';const priorityLabel=card.querySelector('header label');setting.append(priorityLabel);card.querySelector('header').after(setting);
  if(kind==='music_generation'){
   priorityLabel.firstChild.textContent='Studio priority ';
   const lab=priorityLabel.cloneNode(true),select=lab.querySelector('select');lab.firstChild.textContent='Lab / Test Bench priority ';select.value=job.lab_priority??1;select.disabled=!owner;
   select.onchange=()=>{job.lab_priority=Number(select.value);dirty();};setting.append(lab);
  }
  if(kind==='music_generation'){const label=document.createElement('label');label.textContent='Maximum takes per submission ';const input=document.createElement('input');input.type='number';input.min=1;input.max=10000;input.value=job.max_submission??500;input.disabled=!owner;input.onchange=()=>{job.max_submission=Number(input.value);dirty();};label.append(input);setting.append(label);}
  const editable=owner&&editable_models.includes(kind),tbody=card.querySelector('tbody');
  for(const [i,model] of job.models.entries()){
   const tr=document.createElement('tr');const role=document.createElement('select');role.append(...roles[kind].map(r=>new Option(r.replaceAll('_',' '),r)));role.value=model.role;
   const filename=document.createElement('input');filename.value=model.filename;filename.setAttribute('aria-label','Model filename');
   const aliases=document.createElement('input');aliases.value=model.aliases.join(', ');aliases.setAttribute('aria-label','Aliases');
   const size=document.createElement('input');size.type='number';size.min='.001';size.step='any';size.value=model.size_gb??'';size.setAttribute('aria-label','Model size GB');
   for(const input of [role,filename,aliases,size]){input.disabled=!editable;const td=document.createElement('td');td.append(input);tr.append(td);}
   const td=document.createElement('td'),remove=document.createElement('button');remove.textContent='Remove';remove.disabled=!editable;remove.onclick=()=>{job.models.splice(i,1);paintParameters();dirty();};td.append(remove);tr.append(td);tbody.append(tr);
   role.onchange=()=>{model.role=role.value;dirty();};filename.oninput=()=>{model.filename=filename.value;dirty();};aliases.oninput=()=>{model.aliases=aliases.value.split(',').map(s=>s.trim()).filter(Boolean);dirty();};size.oninput=()=>{model.size_gb=size.value===''?null:Number(size.value);dirty();};
  }
  const add=card.querySelector('[data-add]');add.hidden=!editable;add.onclick=()=>{job.models.push({role:roles[kind][0],filename:'',aliases:[],size_gb:null});paintParameters();dirty();};
  if(!job.models.length){const tr=document.createElement('tr'),td=document.createElement('td');td.colSpan=5;td.textContent=kind==='archive_optimisation'?'Separate background archive queue; fixed normal priority.':editable_models.includes(kind)?'No models configured.':'Built-in tools; no checkpoints required.';tr.append(td);tbody.append(tr);}
  grid.append(card);
 }
 const save=settingsParams.querySelector('[data-save]');save.hidden=!owner;save.onclick=async()=>{save.disabled=true;try{const r=await send('/cloud/admin/worker-parameters',{revision:parameterState.revision,jobs});parameterState={...parameterState,...r};parametersDirty=false;paintParameters();settingsParams.querySelector('output').textContent='Parameters saved';}catch(e){status.textContent=e.message;}finally{save.disabled=false;}};
 settingsParams.querySelector('[data-reload]').onclick=()=>{if(!parametersDirty||confirm('Discard unsaved worker parameters?'))loadParameters().catch(e=>toast(e.message));};
 if(parametersDirty)status.textContent='Unsaved changes';
}
settingsHeader.onclick=e=>{const b=e.target.closest('[data-settings]');if(b&&!b.hidden)settingsTab(b.dataset.settings).catch(e=>toast(e.message));};
const bytes=n=>n>=1e9?(n/1e9).toFixed(2)+' GB':n>=1e6?(n/1e6).toFixed(1)+' MB':n>=1000?(n/1000).toFixed(1)+' KB':n+' B';
function siteRow(container,label,count,size,total){const line=document.createElement('div');line.className='site-storage-row';const name=document.createElement('strong');name.textContent=label;const info=document.createElement('span');info.textContent=count+' objects · '+bytes(size);const meter=document.createElement('div');meter.className='site-meter';const fill=document.createElement('i');fill.style.width=(total?100*size/total:0)+'%';meter.append(fill);line.append(name,info,meter);container.append(line);}
async function siteRefresh(){
 const data=await send('/site/storage'),total=data.categories.reduce((sum,r)=>sum+Number(r.bytes||0),0);
 q('siteSummary').replaceChildren();
 for(const [label,value] of [['Registered storage',bytes(total)],['Opus references',data.archive.recordings],['Original bytes represented',bytes(data.archive.original_bytes)],['Opus stored bytes',bytes(data.archive.compressed_bytes)],['R2 bytes reclaimed',bytes(data.reclaimed_bytes)]]){
  const tile=document.createElement('div');const caption=document.createElement('span');caption.textContent=label;const number=document.createElement('strong');number.textContent=value;tile.append(caption,number);q('siteSummary').append(tile);
 }
 q('siteCategories').replaceChildren();for(const r of data.categories)siteRow(q('siteCategories'),r.category,r.objects,r.bytes,total);
 q('siteJobs').replaceChildren();for(const r of data.jobs){const line=document.createElement('p');line.textContent=r.state+' · '+r.count;q('siteJobs').append(line);}
 if(!data.jobs.length)q('siteJobs').textContent='No archive jobs yet.';
 for(const r of data.recent||[]){const line=document.createElement('div');line.className='site-job';const name=document.createElement('strong');name.textContent=r.title;const detail=document.createElement('span');detail.textContent=[r.state,r.worker,r.error].filter(Boolean).join(' · ');line.append(name,detail);q('siteJobs').append(line);}
}
let scanning=false;
q('siteScan').onclick=async()=>{
 if(scanning)return;scanning=true;q('siteScan').disabled=true;q('siteInventory').replaceChildren();
 try{for(const bucket of ['private','public']){
  const section=document.createElement('section');const heading=document.createElement('h3');heading.textContent=bucket==='private'?'Studio private bucket':'Public website bucket';section.append(heading);q('siteInventory').append(section);
  let cursor='',groups={},pages=0;
  do{q('siteStatus').textContent='Scanning '+bucket+' — '+(++pages)+' pages';const result=await send('/site/storage-inventory?bucket='+bucket+'&cursor='+encodeURIComponent(cursor));for(const [name,item] of Object.entries(result.groups)){const total=groups[name]??={bytes:0,objects:0};total.bytes+=item.bytes;total.objects+=item.objects;}const next=result.cursor;if(next&&next===cursor)throw Error('Inventory cursor did not advance');cursor=next||'';}while(cursor);
  const total=Object.values(groups).reduce((sum,row)=>sum+row.bytes,0);heading.textContent+=' · '+bytes(total);
  for(const [name,r] of Object.entries(groups).sort((a,b)=>b[1].bytes-a[1].bytes))siteRow(section,name,r.objects,r.bytes,total);
 }q('siteStatus').textContent='R2 inventory complete.';}catch(e){q('siteStatus').textContent=e.message;}finally{scanning=false;q('siteScan').disabled=false;}
};
q('siteRefresh').onclick=()=>siteRefresh().catch(e=>toast(e.message));
q('siteOptimise').onclick=async()=>{if(!confirm('Queue fully reviewed, unprotected FLAC references eligible for Opus conversion? The verified originals will be retired only after conversion.'))return;try{const r=await send('/site/archive-optimisation',{});q('siteStatus').textContent=r.queued+' archive jobs queued';await siteRefresh();}catch(e){toast(e.message);}};
q('cloudSettings').onclick=async()=>{try{view('cloudSettings');await settingsTab(navState?.read().settingsTab||'general');}catch(e){toast(e.message);}};

q('cloudHistoryTab').onclick=async()=>{
 try {
  view('cloudHistoryTab');
  const {initHistoryEditor}=await import('/static/history-editor.js');
  historyEditor||=initHistoryEditor(q('cloudHistory'),api,browserState('history',session));
  if(!q('cloudHistory').hidden)await historyEditor.open();
 } catch(error) { toast(error.message); }
};
q('desktopTab').onclick=()=>{try{view('desktopTab');desktop.open();}catch(error){toast(error.message);}};
q('preparationTab').onclick=()=>showPreparation().catch(e=>toast(e.message));
q('publishedTab').onclick=()=>showPreparation({library:true}).catch(e=>toast(e.message));
async function devices(){
 const value=await send('/cloud/devices');
 paintDevices(value.devices);workerStatus.refresh();
}
function isPod(d){return /runpod|\bpod\b/i.test(d.name||'')||Boolean(d.generation_seen&&!d.last_seen&&!d.source_seen);}
function paintDevices(rows){
 q('cloudDevices').innerHTML=rows.filter(d=>d.online||!isPod(d)).map(d=>`<article class="cloud-device"><strong>${esc(d.name)}</strong><p>${d.online?(d.busy?'Processing':'Ready'):'Offline'} · ${esc((d.capabilities||[]).join(', ')||'Awaiting capability report')}${d.fallback_only?' · Fallback only':''}</p><button data-revoke="${esc(d.id)}">Revoke access</button></article>`).join('')||'<p>No paired machines.</p>';
 for(const button of q('cloudDevices').querySelectorAll('[data-revoke]'))button.onclick=async()=>{await send('/cloud/admin/devices/'+button.dataset.revoke+'/revoke',{});await devices();};
}

q('cloudDeviceDialog').querySelector('[data-close]').onclick=()=>showReview().catch(e=>toast(e.message));
//
q('cloudLegacyWorkers').onchange=()=>cloudWorkers.refresh();
q('cloudWorkersRefresh').onclick=()=>cloudWorkers.refresh();
q('cloudWorkerTimings').onclick=async()=>{
 const status=q('cloudWorkerTimingsStatus');
 try{
  const report=await send('/cloud/worker-timings');
  if(!report.timings.length){status.textContent='Processing times appear after a worker finishes a job.';return;}
  const url=URL.createObjectURL(new Blob([JSON.stringify(report,null,2)],{type:'application/json'}));
  const link=document.createElement('a');link.href=url;link.download='gbr-worker-timings.json';link.click();
  setTimeout(()=>URL.revokeObjectURL(url),1000);status.textContent='';
 }catch(error){status.textContent=error.message;}
};

q('cloudOfflineDownload').onclick=()=>{q('offlineDownload').click();};
q('cloudPair').onclick=async()=>{try{const value=await send('/cloud/admin/pair',{});q('cloudPairCode').textContent='Pairing code: '+value.code+' · expires in 10 minutes';q('cloudPairCommand').textContent=`Windows (desktop):\npy -3 _97_app/run_gbr.py cloud-connect "${location.origin}" --code ${value.code} --render\npy -3 _97_app/run_gbr.py cloud-agent install\npy -3 _97_app/run_gbr.py cloud-agent start\n\nOR Linux (RunPod, from its own GBR checkout):\npython3 _97_app/run_gbr.py cloud-connect "${location.origin}" --code ${value.code} --name RunPod-\$RUNPOD_POD_ID\npython3 _97_app/run_gbr.py cloud-generation-worker --comfy-url http://127.0.0.1:8188`; }catch(error){toast(error.message);}};
q('cloudLogout').onclick=async()=>{try{await send('/cloud/logout',{});session=null;await clearOffline();location.reload();}catch(error){toast(error.message);}};
q('offlineDownload').onclick=async()=>{
 const gid=q('prepProject')?.value;if(!gid)return toast('Choose a recording first.');
 const button=q('offlineDownload');button.disabled=true;
 try{
  if(!('serviceWorker'in navigator))throw Error('Offline editing needs a browser with installed app support.');
  await navigator.serviceWorker.ready;await navigator.storage?.persist?.();const cache=await caches.open('gbr-cloud-offline-v1');
  const value=await send('/cloud/projects/'+gid+'/assets');
  const paths=['/api/releases/library/settings','/api/preparation/effects','/api/preparation/references','/api/preparation/sounds','/api/censorship/runtime',
   '/api/releases/projects/'+gid+'/display-name',
   ...['song-project','waveform','yaml','editorial','identity','release-metadata'].map(s=>'/api/preparation/projects/'+gid+'/'+s),'/api/preparation/audio/'+gid,
   ...value.assets.filter(a=>a.kind!=='source_audio').map(a=>'/api/preparation/artifacts/'+encodeURIComponent(a.id)),
   ...value.assets.filter(a=>a.kind==='sound_clip').map(a=>'/api/preparation/sounds/'+encodeURIComponent(a.id)+'/audio')];
  for(const isPublished of [false,true])paths.push(offlineReleasePath(gid,isPublished));
  let done=0;for(const path of paths){button.textContent=`Downloading ${++done}/${paths.length}`;const response=await fetch(path);if(!response.ok)throw Error('A required file could not be downloaded');await cache.put(path,response);}
  localStorage.setItem('gbr-cloud-offline-recordings',JSON.stringify([...new Set([...offlineRecordings(),gid])]));
  toast('Recording downloaded for offline editing on this device.');
 }catch(error){toast(error.message);}finally{button.disabled=false;button.textContent='Download for offline';}
};
function network(){q('cloudNetwork').textContent=navigator.onLine?'':staff()?'Offline · edits stay on this device':'Offline · reconnect to access Studio';}
let reconnecting=false;
async function reconnect(){
 network();
 if(!session?.offline){await flush();return;}
 if(reconnecting)return;
 reconnecting=true;
 try{
  const account=await send('/cloud/session');
  if(account.role!=='owner'&&account.role!=='studio'){lockSession();return;}
  session=account;paintAccess();await flush();
 }catch(error){
  if(!error.status||error.status>=500){clearTimeout(syncRetry);syncRetry=setTimeout(reconnect,15000);}
  else if(error.status!==401)toast(error.message);
 }
 finally{reconnecting=false;}
}
window.addEventListener('online',reconnect);window.addEventListener('offline',network);network();
window.addEventListener('focus',reconnect);document.addEventListener('visibilitychange',()=>{if(!document.hidden)reconnect();});
if('serviceWorker'in navigator)navigator.serviceWorker.register('/sw.js').catch(e=>toast(e.message));
q('cloudDictionary').onclick=async()=>{try{const {openCensorship}=await import('/static/censorship.js');await openCensorship({api,toast});}catch(error){toast(error.message);}};
try{
 const account=await send('/cloud/session');
 if(account.signed_in&&!invite.has('setup'))await show(account);
}catch(error){
 if(!navigator.onLine&&localStorage.getItem('gbr-cloud-offline-access'))await show({username:'Offline Studio',role:'studio',permissions:[],offline:true}).catch(e=>toast(e.message));
 else if(error.status!==401)q('loginMessage').textContent=error.message;
}

q('cloudRunpodToken').onclick=async()=>{if(!confirm('Generate a new RunPod enrolment token? The previous token will stop enrolling new pods. Running pods are unaffected.'))return;try{const value=await send('/cloud/admin/runpod-token',{});q('cloudRunpodTokenValue').textContent='GBR_STUDIO_URL='+location.origin+'\nGBR_RUNPOD_TOKEN='+value.token;}catch(error){toast(error.message);}};
q('cloudRunpodRevoke').onclick=async()=>{if(!confirm('Disable enrolment for new pods? Running pods remain paired.'))return;try{await send('/cloud/admin/runpod-token',{revoke:true});q('cloudRunpodTokenValue').textContent='New pod enrolment disabled.';}catch(error){toast(error.message);}};

