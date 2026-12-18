export function initRoster({api,onChange}){
 const dialog=document.createElement('dialog');
 dialog.className='writing-source-dialog';
 dialog.setAttribute('aria-label','Labels and artists');
 dialog.innerHTML=`<div class="writing-heading"><h2>Labels &amp; artists</h2><button type="button" data-close>Close</button></div>
  <form><label>Label<select name="label"></select></label>
  <label>Profile<select name="artist"></select></label>
  <label>Display name<input name="name" maxlength="120" required></label>
  <label>Caption<textarea name="caption" rows="4" maxlength="5000"></textarea></label>
  <img alt="Current profile image" hidden width="100" height="100">
  <label>Profile image<input name="image" type="file" accept="image/png,image/jpeg,image/webp"></label>
  <div class="actions"><button type="submit" class="primary">Save profile</button><button type="button" data-publish>Publish profiles</button></div>
  <p role="status"></p></form>`;
 document.body.append(dialog);
 const form=dialog.querySelector('form'),fields=form.elements,preview=dialog.querySelector('img'),status=dialog.querySelector('[role=status]');
 let labels=[];
 const label=()=>labels.find(row=>row.id===fields.label.value);
 const artist=()=>label()?.artists.find(row=>row.id===fields.artist.value);
 function profile(){
  const current=artist()||label(),adding=!label()||fields.artist.value==='__new__';
  fields.name.value=adding?'':current?.name||'';fields.image.value='';
  fields.caption.value=adding?'':current?.caption||'';
  preview.hidden=adding||!current?.image;
  if(!preview.hidden)preview.src='/api/writing/roster/image/'+encodeURIComponent(current.image);
 }
 function selectLabel(artistId=''){
  fields.artist.replaceChildren(new Option('Label profile',''));
  if(label())fields.artist.append(...label().artists.map(row=>new Option(row.name,row.id)),new Option('New artist','__new__'));
  fields.artist.value=artistId;profile();
 }
 function options(labelId='',artistId=''){
  fields.label.replaceChildren(new Option('New label',''),...labels.map(row=>new Option(row.name,row.id)));
  fields.label.value=labelId;selectLabel(artistId);
 }
 dialog.querySelector('[data-close]').onclick=()=>dialog.close();
 fields.label.onchange=()=>selectLabel();fields.artist.onchange=profile;
 form.onsubmit=async event=>{
  event.preventDefault();const button=event.submitter;button.disabled=true;
  try{
   const labelId=label()?.id||fields.name.value.trim(),artistId=fields.artist.value==='__new__'?fields.name.value.trim():fields.artist.value;
   const file=fields.image.files[0];
   if(file?.size>8*1024**2)throw Error('Choose a profile image up to 8 MiB.');
   const image=file?await new Promise((resolve,reject)=>{
    const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(',')[1]);
    reader.onerror=()=>reject(Error('Could not read the profile image.'));reader.readAsDataURL(file);
   }):'';
   const adding=!label()||fields.artist.value==='__new__';
   const name=adding?undefined:fields.name.value.trim();
   const result=await api('/writing/roster',{label:labelId,artist:artistId,name,caption:fields.caption.value,image});
   labels=result.labels;onChange(labels);
   options(labelId.toLowerCase().replace(/\s+/g,' '),artistId.toLowerCase().replace(/\s+/g,' '));
   status.textContent='Profile saved.';
  }catch(error){status.textContent=error.message;}
  finally{button.disabled=false;}
 };
 dialog.querySelector('[data-publish]').onclick=async event=>{
  const button=event.currentTarget;button.disabled=true;status.textContent='Publishing profiles…';
  try{await api('/releases/roster/publish',{});status.textContent='Profiles published.';}
  catch(error){status.textContent=error.message;}
  finally{button.disabled=false;}
 };
 return {async open(){
  dialog.showModal();status.textContent='Loading profiles…';
  try{labels=(await api('/writing/roster')).labels;options(labels[0]?.id||'');status.textContent='';}
  catch(error){status.textContent=error.message;}
 }};
}
