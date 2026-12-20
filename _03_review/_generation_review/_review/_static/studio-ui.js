const el=(tag,text,cls)=>{const node=document.createElement(tag);if(text!=null)node.textContent=text;if(cls)node.className=cls;return node;};
export function initActivity({api,toast,navigate,openMaster}){
  const button=document.getElementById('activityButton'),badge=document.getElementById('activityCount'),dialog=el('dialog',null,'studio-activity'),header=el('div',null,'activity-heading'),close=el('button','×'),list=el('div'),status=el('p','Loading activity…');
  dialog.id='activityDialog';dialog.setAttribute('aria-label','Studio activity');close.type='button';close.setAttribute('aria-label','Close activity');header.append(el('h2','Activity'),close);dialog.append(header,status,list);document.body.append(dialog);
  let timer=null,pending=false,enabled=false;
  const time=value=>value?new Date(value).toLocaleString():'';
  async function refresh(){
    if(!enabled||pending||document.hidden)return;pending=true;
    try{
      const data=await api('/releases/activity'),active=data.running+(data.cloud?data.waiting||0:0);badge.textContent=data.issues?'! '+data.issues:active?String(active):'';
      button.classList.toggle('activity-problem',data.issues>0);button.title=data.issues?data.issues+' activities need attention':data.running+' queued or running';
      if(!dialog.open)return;
      status.textContent=data.cloud?`${data.running} running · ${data.waiting} waiting · ${data.issues} need attention`:`${data.running} queued / running · ${data.issues} need attention`;list.replaceChildren();
      for(const group of data.groups){
        const row=el('article',null,'activity-row'),title=el('strong','Generation · '+group.id.slice(0,8)),progress=el('progress');
        progress.max=group.total;progress.value=group.completed;progress.setAttribute('aria-label','Generation batch progress');
        const open=el('button','Open queue');open.type='button';open.onclick=()=>{dialog.close();navigate('generation');};
        row.append(title,el('p',`${group.completed}/${group.total} tracks complete · ${group.running} running · ${group.waiting} waiting${group.failed?' · '+group.failed+' failed':''}`),progress,open);list.append(row);
      }
      for(const task of data.tasks){
        const row=el('article',null,'activity-row '+(['failed','interrupted'].includes(task.status)?'activity-error':'')),progress=task.progress||{};
        row.append(el('strong',(task.title||'Recording')+' · '+task.kind.replaceAll('_',' ')+' · '+task.status),
          el('p',progress.message||progress.phase||''),el('small',[task.started_at&&'Started '+time(task.started_at),task.completed_at&&'Finished '+time(task.completed_at)].filter(Boolean).join(' · ')));
        if(task.error)row.append(el('p',task.error,'error'));
        if(task.status==='running'&&Number.isFinite(progress.fraction)){const bar=el('progress');bar.max=1;bar.value=Math.max(0,Math.min(1,progress.fraction));bar.setAttribute('aria-label','Processing progress');row.append(bar);}
        if(task.pickup&&task.status==='waiting'){
          const start=el('button','Start when a suitable machine is online'),hold=el('button','Keep deferred · manual start');
          start.onclick=async()=>{try{await api('/cloud/tasks/'+task.id+'/start',{});await refresh();}catch(error){toast(error.message);}};
          hold.onclick=async()=>{try{await api('/cloud/tasks/'+task.id+'/defer',{pickup:'manual'});await refresh();}catch(error){toast(error.message);}};
          row.append(start,hold);
        }
        if(task.pickup&&['waiting','running'].includes(task.status)){
          const cancel=el('button','Cancel request');cancel.onclick=async()=>{try{await api('/cloud/tasks/'+task.id+'/cancel',{});await refresh();}catch(error){toast(error.message);}};row.append(cancel);
        }
        if(task.retry){const retry=el('button','Retry');retry.type='button';retry.onclick=async()=>{retry.disabled=true;try{await api('/releases/activity/'+task.id+'/retry',{});await refresh();}catch(e){toast(e.message);}finally{retry.disabled=false;}};row.append(retry);}
        if(task.master_id&&openMaster){
          const open=el('button','Open master');open.type='button';
          open.onclick=async()=>{
            open.disabled=true;dialog.close();
            try{await openMaster({recording:task.generation_id,master_id:task.master_id});}
            catch(error){toast(error.message);}
            finally{open.disabled=false;}
          };
          row.append(open);
        }
        if(task.can_return){const edit=el('button','Edit preparation');edit.type='button';edit.onclick=async()=>{edit.disabled=true;try{await api('/releases/'+task.prepared_id+'/discard',{});dialog.close();navigate('preparation');}catch(e){toast(e.message);}finally{edit.disabled=false;}};row.append(edit);}
        list.append(row);
      }
      const migration=data.vocal_backfill;
      if(migration?.completed_at||migration?.status==='attention')list.append(el('p',`Vocal lane backfill: ${migration.tasks||0} saved revisions and ${migration.files||0} timing files updated${migration.status==='attention'?' · '+(migration.error||'some source JSON needs attention'):''}. No audio processing.`,'subtle small'));
      if(!data.groups.length&&!data.tasks.length)list.prepend(el('p','Everything is up to date.'));
    }catch(e){if(dialog.open)status.textContent=e.message;}finally{pending=false;}
  }
  button.onclick=()=>{dialog.showModal();refresh();};close.onclick=()=>dialog.close();
  document.addEventListener('gbr-activity',()=>{if(enabled){dialog.showModal();refresh();}});
  return {enable(value){enabled=Boolean(value);button.hidden=!enabled;clearInterval(timer);if(enabled){refresh();timer=setInterval(refresh,15000);}}};
}

export function recordingNameControl({root,api,toast}){
  const form=el('div',null,'recording-display-form'),label=el('label','Recording display name'),input=el('input'),save=el('button','Save name'),parent=el('small'),status=el('output');
  input.maxLength=200;input.setAttribute('aria-label','Recording display name');save.type='button';label.append(input);form.append(label,save,parent,status);root.append(form);
  let gid='',value=null,ticket=0;
  async function load(id){
    const sequence=++ticket;gid=id;value=null;input.disabled=save.disabled=true;
    try{const data=await api('/releases/projects/'+id+'/display-name');if(sequence!==ticket)return;value=data;input.value=data.display_name;input.placeholder=data.parent_title;
      parent.textContent=`Parent: ${data.parent_title} · song ${data.song_id||'?'} / variant ${data.variant_id||'?'}`;status.textContent='';
    }catch(e){if(sequence===ticket)status.textContent=e.message;}
    finally{if(sequence===ticket){input.disabled=false;save.disabled=!value;}}
  }
  save.onclick=async()=>{
    if(!value)return;const id=gid,sequence=ticket;save.disabled=true;
    try{const data=await api('/releases/projects/'+id+'/display-name',{parent_id:value.id,display_name:input.value});
      if(sequence!==ticket)return;value=data;status.textContent=data.publication_id?'Name saved · website update queued':'Name saved';
      document.dispatchEvent(new CustomEvent('recording-name-change',{detail:{generation_id:id,display_name:data.display_name}}));
    }catch(e){toast(e.message);}finally{if(sequence===ticket)save.disabled=false;}
  };
  return {load};
}
