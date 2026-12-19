const root='/api/cloud/admin/sync-repair';
const q=id=>document.getElementById(id);
const status=q('status');
const controls=[q('refresh'),q('next'),q('recordings'),q('stage'),...document.querySelectorAll('form button')];
let items=[], cursor=null, detail=null, picked=null, busy=false;

async function request(path='',data){
  const options=data===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)};
  const response=await fetch(root+path,{...options,cache:'no-store'});
  const result=await response.json();
  if(!response.ok)throw Error(result.detail||'Studio could not finish the repair request');
  return result;
}
async function action(run){
  if(busy)return;
  busy=true;
  for(const control of controls)control.disabled=true;
  status.textContent='Working…';
  try{await run();}
  catch(error){status.textContent=error.message;}
  finally{
    busy=false;
    for(const control of controls)control.disabled=false;
  }
}
function reasons(item){
  const list=[];
  if(item.conflicting_audio)list.push('Identical audio is filed under different songs');
  if(item.mismatched_link)list.push('Review assignment differs from cloud recording metadata');
  if(item.missing_object_record)list.push('Cloud audio reference is missing its storage record');
  if(item.upload_state==='failed')list.push(item.error||'Private upload failed');
  if(['queued','running'].includes(item.upload_state)&&!item.live_worker)list.push('Upload is waiting for its paired worker');
  if(item.worker_error)list.push(item.worker_error);
  return list;
}
async function load(before=null){
  const result=await request(before===null?'':'?before='+before);
  items=result.items;cursor=result.before;picked=null;detail=null;
  q('detail').hidden=true;
  q('audio').removeAttribute('src');q('audio').load();
  q('recordings').replaceChildren(...items.map(row=>new Option(row.title+' · '+reasons(row)[0],row.generation_id)));
  q('recordings').selectedIndex=-1;
  q('next').hidden=cursor===null;
  q('unregistered').hidden=!result.unregistered?.length;
  q('unregisteredList').replaceChildren(...(result.unregistered||[]).map(row=>{
    const li=document.createElement('li');
    li.textContent=row.name+' · '+row.phase+' · '+row.generation_id.slice(0,12)+' · '+row.error;
    return li;
  }));
  status.textContent=items.length?items.length+' issues on this page. Select a recording.':'No issues matched this check.';
}
async function inspect(item){
  q('detail').hidden=true;
  const info=await request('/'+encodeURIComponent(item.generation_id));
  picked=item;detail=info;
  q('title').textContent=item.title;
  q('filename').textContent=info.filename+' · Review assignment '+info.song_key;
  q('problems').replaceChildren(...[...reasons(item),info.problem].filter(Boolean).map(reason=>{
    const li=document.createElement('li');li.textContent=reason;return li;
  }));
  q('audio').src='/api/collaboration/takes/'+encodeURIComponent(item.generation_id)+'/audio';
  q('restriction').textContent=info.writable?'':'Use Preparation for changes to shared, selected or published recordings.';
  const choices=info.aliases.filter(row=>row.song_key!==info.song_key);
  q('assignTo').replaceChildren(...choices.map(row=>new Option(row.title+' · '+row.song_key,row.song_key)));
  q('assignment').hidden=!info.writable||!choices.length;
  const meta=info.yaml.metadata||{};
  q('editTitle').value=meta.title||'';
  q('editCluster').value=meta.cluster||'';
  q('editStyle').value=meta.style_primary||meta.style||'';
  q('yamlFields').hidden=!info.writable||!info.yaml.sha256;
  q('yamlView').hidden=!info.yaml.yaml;
  q('yaml').value=info.yaml.yaml||'';
  q('detail').hidden=false;
  status.textContent='';
}
q('refresh').onclick=()=>action(()=>load());
q('next').onclick=()=>action(()=>load(cursor));
q('recordings').onchange=()=>action(()=>inspect(items.find(row=>row.generation_id===q('recordings').value)));
q('stage').onclick=()=>action(async()=>{
  const result=await request('/'+picked.generation_id+'/stage',{});
  status.textContent=result.state==='ready'?'Private copy and Preparation are ready.':'Private upload '+result.state+'.';
});
q('assignment').onsubmit=event=>{
  event.preventDefault();
  return action(async()=>{
    await request('/'+picked.generation_id+'/assignment',{expected_song_key:detail.song_key,song_key:q('assignTo').value});
    await load();
    status.textContent='Review assignment saved. Original generation and ratings retained.';
  });
};
q('yamlFields').onsubmit=event=>{
  event.preventDefault();
  return action(async()=>{
    const old=detail.yaml.metadata||{};
    const fields={title:q('editTitle').value,cluster:q('editCluster').value,style:q('editStyle').value};
    for(const key of Object.keys(fields)){
      if(fields[key]===(key==='style'?(old.style_primary||old.style||''):(old[key]||'')))delete fields[key];
    }
    if(!Object.keys(fields).length){status.textContent='No metadata changes to save.';return;}
    detail.yaml=await request('/'+picked.generation_id+'/yaml',{expected_sha256:detail.yaml.sha256,fields});
    q('yaml').value=detail.yaml.yaml;
    q('title').textContent=detail.yaml.metadata.title||picked.title;
    status.textContent='Saved a new Preparation metadata revision.';
  });
};
action(()=>load());
