import {initCapture} from '/static/capture.js';

const q = id => document.getElementById(id);
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));

export function initDesktop({send, toast}) {
  const panel=q('cloudDesktop'), mobileAudio=q('desktopAudio');
  let online=false, track=null, commandsBusy=false, refreshTimer, heartbeatTimer;
  const pending=new Map();
  for(const input of q('desktopReview').querySelectorAll('.desktop-ratings select')){
    input.add(new Option('Choose rating',''));
    for(let score=0;score<=5;score++)input.add(new Option(String(score),String(score)));
  }

  async function command(action, payload={}, {waitForResult=true}={}) {
    const fingerprint=JSON.stringify([action,payload]);
    const identifier=pending.get(fingerprint) || crypto.randomUUID().replaceAll('-','');
    pending.set(fingerprint,identifier);
    let row=await send('/controller/commands',{id:identifier,action,payload});
    if (!waitForResult) {
      pending.delete(fingerprint);
      return row;
    }
    for (let attempt=0; !['done','failed'].includes(row.state) && attempt<22; attempt++) {
      q('desktopMessage').textContent=online?'Waiting for the desktop…':'Queued. The request will run when the desktop reconnects.';
      await wait(1300);
      row=await send('/controller/commands/'+identifier);
    }
    if (row.state==='failed') {
      pending.delete(fingerprint);
      throw Error(row.error || 'Desktop request failed');
    }
    if (row.state!=='done') throw Error('The request is queued. Retry here to check the same request.');
    pending.delete(fingerprint);
    return {id:identifier,...row.result};
  }

  function choices(id,rows,empty) {
    const input=q(id), current=input.value;
    const keys=rows.map(([value,label])=>value+'\n'+label).join('\n');
    if (input.dataset.options===keys) return;
    input.dataset.options=keys;
    input.replaceChildren(new Option(empty,''), ...rows.map(([value,label])=>new Option(label,value)));
    if (rows.some(([value])=>value===current)) input.value=current;
  }

  async function refresh() {
    const reply=await send('/controller/status');
    online=reply.online;
    q('desktopOnline').textContent=online?'Desktop online':'Desktop offline';
    const snapshot=reply.snapshot;
    choices('desktopSong',(snapshot.inputs||[]).map(row=>[row.file,`${row.title} · ${row.version}`]),'Choose a track');
    choices('desktopWorker',[['auto','Any available'],...(snapshot.workers||[]).map(row=>[row.id,`${row.label}${row.busy?' · Busy':row.online===false?' · Offline':''}`])],'Choose a worker');
    const endpoint=q('desktopHostedComfy');
    if(endpoint.value===(endpoint.dataset.saved||'') && document.activeElement!==endpoint) endpoint.value=snapshot.hosted_comfy_url||'';
    endpoint.dataset.saved=snapshot.hosted_comfy_url||'';
    choices('desktopComfy',(snapshot.workers||[]).filter(row=>row.local_comfy).map(row=>[row.id,row.label]),'Choose a local launcher');
    choices('desktopRecent',(snapshot.recent||[]).map(row=>[row.id,row.title]),'Choose a recent take');
    const runs=q('desktopRuns');
    runs.replaceChildren(...(snapshot.jobs||[]).slice(0,6).map(job=>{
      const line=document.createElement('li');
      const status=Object.entries(job.runs||{}).map(([state,count])=>`${count} ${state}`).join(', ');
      line.textContent=`${job.id.slice(0,8)} · ${job.status} · ${status || `${job.checked}/${job.total} checked`}`;
      return line;
    }));
    const active=reply.commands.filter(row=>['running','waiting'].includes(row.state));
    q('desktopPending').textContent=active.length?`${active.length} desktop request${active.length===1?'':'s'} pending`:'';
    q('desktopRequests').replaceChildren(...reply.commands.filter(row=>row.action==='generate' && row.state==='failed').slice(0,3).map(row=>{
      const line=document.createElement('li');line.textContent=`Generation request failed. ${row.error || ''}`;return line;
    }));
  }

  function action(work) {
    return async event=>{
      event?.preventDefault();
      if (commandsBusy) return;
      commandsBusy=true;
      try { await work(event); }
      catch (error) { q('desktopMessage').textContent=error.message; }
      finally { commandsBusy=false; }
    };
  }

  function clearReview() {
    track=null;
    mobileAudio.pause(); mobileAudio.removeAttribute('src'); mobileAudio.load();
    q('desktopReview').hidden=true;
  }

  async function openReview(actionName,generation_id) {
    const record=await command(actionName,generation_id?{generation_id}:{});
    if (!record.track) {
      clearReview(); q('desktopMessage').textContent='No recordings are available in your review queue.'; return;
    }
    track=record.track;
    const review=q('desktopReview'); review.reset(); review.hidden=false;
    q('desktopReviewTitle').textContent=track.title;
    q('desktopReviewGenre').textContent=track.genre;
    review.elements.distribution.checked=track.flags.distribution;
    review.elements.bookmarked.checked=track.flags.bookmarked;
    mobileAudio.src=`/api/controller/audio/${record.id}`;
    q('desktopMessage').textContent='';
  }

  q('desktopGenerate').onsubmit=action(async event=>{
    const form=event.target;
    const payload={file:form.elements.file.value,worker_id:form.elements.worker_id.value,repetitions:form.elements.repetitions.valueAsNumber,
      cloud_review:form.elements.cloud_review.checked};
    const row=await command('generate',payload,{waitForResult:false});
    q('desktopMessage').textContent=online?`Generation request ${row.id.slice(0,8)} queued.`:'Generation queued. The desktop is offline.';
    await refresh();
  });
  q('desktopNext').onclick=action(()=>openReview('review_next'));
  q('desktopOpen').onclick=action(()=>{const gid=q('desktopRecent').value;if(gid)return openReview('review_open',gid);});
  q('desktopSkip').onclick=action(async ()=>{
    if(!track)return;
    await command('review_skip',{generation_id:track.id});
    clearReview(); await openReview('review_next');
  });
  q('desktopReview').onsubmit=action(async event=>{
    if(!track)return;
    const fields=event.target.elements, review={};
    for(const field of ['audio_quality','composition','consistency','realism'])review[field]=Number(fields[field].value);
    review.reason=fields.reason.value; review.distribution=fields.distribution.checked; review.bookmarked=fields.bookmarked.checked;
    review.expected_publishing_status=track.flags.publishing_status;
    await command('review_save',{generation_id:track.id,review});
    clearReview();
    q('desktopMessage').textContent=review.distribution?'Review saved. The desktop will prepare the flagged recording.':'Review saved.';
  });
  q('desktopSaveComfy').onclick=action(async()=>{
    const endpoint=q('desktopHostedComfy');
    const result=await command('configure_comfy',{url:endpoint.value});
    endpoint.value=endpoint.dataset.saved=result.url;
    q('desktopMessage').textContent='Local ComfyUI endpoint saved. The worker will probe it automatically.';
    await refresh();
  });
  for (const [id,name] of [['desktopStart','start_comfy'],['desktopRestart','restart_comfy']]) {
    q(id).onclick=action(async ()=>{
      const worker_id=q('desktopComfy').value;
      if(!worker_id)throw Error('Choose a configured local ComfyUI launcher.');
      await command(name,{worker_id});
      q('desktopMessage').textContent='ComfyUI is ready on the desktop.';
      await refresh();
    });
  }

  async function captureApi(path,body) {
    if(path==='/capture/bookmarks')return command('capture_import',body);
    if(path==='/capture/recordings')return (await command('capture_list')).recordings;
    const [, , ,generation_id,operation,clip_id]=path.split('/');
    if(operation==='process')return command('capture_process',{generation_id,cpu:body.cpu});
    if(operation==='clips')return command('capture_review',{generation_id,clip_id,review:body});
    if(operation==='upload')return command('capture_upload',{generation_id});
    if(body!==undefined)return command('capture_mark',{generation_id});
    return command('capture_details',{generation_id});
  }
  initCapture({api:captureApi,current:()=>track?.id,pauseMain:()=>mobileAudio.pause(),
    audioUrl:async (generation_id,clip_id,trim)=>`/api/controller/audio/${(await command('capture_audio',{generation_id,clip_id,...trim})).id}`});

  return {
    command,
    open() {
      panel.hidden=false;
      refresh().catch(e=>toast(e.message));
      clearInterval(refreshTimer);clearInterval(heartbeatTimer);
      refreshTimer=setInterval(()=>refresh().catch(()=>{online=false;q('desktopOnline').textContent='Desktop status unavailable';}),4500);
      heartbeatTimer=setInterval(()=>{
        if(track && online && !commandsBusy)command('review_heartbeat',{generation_id:track.id},{waitForResult:false}).catch(()=>{});
      },30000);
    },
    close() { panel.hidden=true; mobileAudio.pause(); clearInterval(refreshTimer);clearInterval(heartbeatTimer); }
  };
}
