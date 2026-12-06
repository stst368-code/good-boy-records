// Shared by local Studio and its hosted Preparation view.
export function processingKind(path,body){
 if(/\/projects\/[^/]+\/jobs$/.test(path))return body.kind;
 if(/\/(?:projects\/[^/]+\/finish|library\/recordings\/[^/]+\/prepare)$/.test(path))return 'release_prepare';
 if(/\/video\/render$/.test(path))return body.zone_id?'video_export':body.preview?'video_preview':'video_render';
 if(/\/video\/generate$/.test(path))return 'video_clip';
 if(/\/video\/zones\/[^/]+\/import$/.test(path))return 'video_import';
 return null;
}

export async function uploadCloudFile(file){
 async function request(path,body,part=false){
  const response=await fetch('/api/cloud/uploads'+path,{method:part?'PUT':'POST',headers:{'X-GBR-Request':'1','Content-Type':part?'application/octet-stream':'application/json'},body:part?body:JSON.stringify(body)});
  const value=await response.json();if(!response.ok)throw Error(value.detail||'Upload failed');return value;
 }
 const upload=await request('',{size:file.size,mime:file.type||'application/octet-stream'});
 const chunk=8*1024**2;let part=0;
 for(let at=0;at<file.size;at+=chunk)await request('/'+upload.id+'/'+(++part),file.slice(at,at+chunk),true);
 return await request('/'+upload.id+'/complete',{});
}

export async function renderChoice(api,path,body){
 const gid=path.match(/\/(?:projects|recordings)\/([^/]+)/)?.[1];
 const advice=await api('/preparation/projects/'+gid+'/render-advice?'+new URLSearchParams({kind:body.kind}));
 if(advice.devices.some(d=>d.online&&!d.busy&&d.assessment.eligible&&!d.assessment.low_power))return {pickup:'automatic',allow_low_power:false};
 const dialog=document.createElement('dialog');dialog.className='studio-activity';
 const title=document.createElement('h2');title.textContent='Choose when to process';dialog.append(title);
 const explanation=document.createElement('p');explanation.textContent=advice.devices.some(d=>d.online&&d.assessment.eligible&&!d.assessment.low_power)?'A suitable machine is online. You can also defer this request.':'No suitable machine is ready. Save the request for automatic pickup later, or require a manual start.';dialog.append(explanation);
 for(const device of advice.devices){
  const row=document.createElement('p');row.textContent=device.name+' · '+(device.online?'online':'offline')+
   [...device.assessment.reasons,...device.assessment.warnings].map(t=>' · '+t).join('')+
   (device.assessment.estimated_seconds!=null?' · estimated '+Math.ceil(device.assessment.estimated_seconds/60)+' min':'');dialog.append(row);
 }
 const label=document.createElement('label'),allow=document.createElement('input');allow.type='checkbox';label.append(allow,' Allow a low-power or battery-powered machine after this warning');dialog.append(label);
 const actions=document.createElement('div');actions.className='settings-actions';dialog.append(actions);document.body.append(dialog);
 return await new Promise(resolve=>{
  const finish=value=>{dialog.close();dialog.remove();resolve(value);};
 for(const [text,mode] of [['Queue · automatic pickup on a suitable machine','automatic'],['Defer · manual start','manual'],['Cancel',null]]){
   const button=document.createElement('button');button.type='button';button.textContent=text;button.onclick=()=>finish(mode?{pickup:mode,allow_low_power:allow.checked}:null);actions.append(button);
  }
  dialog.addEventListener('cancel',event=>{event.preventDefault();finish(null);});dialog.showModal();
 });
}

export function initCloudConnection(api,toast){
 const parent=document.getElementById('hostSettings');if(!parent)return;
 const section=document.createElement('section');section.className='prep-card';
 section.innerHTML='<h3>Cloud Studio</h3><p>Preparation versions and media sync to D1/R2. Generation, writing and reviews still use this machine’s local database; keep it in place.</p><label>Studio URL<input data-cloud-url type="url" placeholder="https://gbr-studio.…workers.dev"></label><label>Pairing code<input data-cloud-code inputmode="numeric" maxlength="6" autocomplete="one-time-code"></label><label><input data-cloud-render type="checkbox"> Allow this machine to pick up automatic CPU renders</label><button data-cloud-connect type="button">Connect this installation</button><button data-cloud-sync type="button">Sync ready recordings</button><a data-cloud-open target="_blank" rel="noopener" hidden>Open hosted Studio</a><p data-cloud-status role="status"></p>';
 parent.append(section);const q=selector=>section.querySelector(selector);
 async function refresh(){try{const data=await api('/cloud-connection');q('[data-cloud-url]').value=data.url||'';q('[data-cloud-render]').checked=!!data.render;q('[data-cloud-status]').textContent=data.error||(data.syncing?'Uploading '+data.syncing.slice(0,12):data.last_sync?'Last synced '+new Date(data.last_sync).toLocaleString():data.configured?'Connected · Preparation uses Cloud Studio':'Not connected');if(data.url){q('[data-cloud-open]').href=data.url;q('[data-cloud-open]').hidden=false;}}catch(error){q('[data-cloud-status]').textContent=error.message;}}
 q('[data-cloud-connect]').onclick=async()=>{try{await api('/cloud-connection',{url:q('[data-cloud-url]').value,code:q('[data-cloud-code]').value,render:q('[data-cloud-render]').checked});q('[data-cloud-code]').value='';await refresh();toast('Connected. Reload Studio to use cloud Preparation.');}catch(error){toast(error.message);}};
 q('[data-cloud-sync]').onclick=async()=>{try{await api('/cloud-connection/sync',{});toast('Sync requested. Ready reviewed recordings upload in the background.');}catch(error){toast(error.message);}};
 q('[data-cloud-render]').onchange=async()=>{try{const status=await api('/cloud-connection');if(status.configured)await api('/cloud-connection/processing',{enabled:q('[data-cloud-render]').checked});}catch(error){toast(error.message);}};
 document.getElementById('settingsDialog')?.addEventListener('toggle',()=>refresh());refresh();
 return {refresh};
}
