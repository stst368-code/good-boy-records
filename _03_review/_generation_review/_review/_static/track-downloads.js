const sizes=new Intl.NumberFormat(undefined,{maximumFractionDigits:1});
function sizeLabel(bytes){
 if(bytes==null)return 'Size unavailable';
 const units=['B','KB','MB','GB'];
 let unit=0;
 while(bytes>=1024&&unit<units.length-1){bytes/=1024;unit++;}
 return sizes.format(bytes)+' '+units[unit];
}

export async function showDownloads(generationId){
 if(!generationId)return;
 const url='/api/collaboration/takes/'+encodeURIComponent(generationId)+'/downloads';
 const dialog=document.createElement('dialog');
 dialog.innerHTML='<div class="dialog-heading"><h2>Download track assets</h2><form method="dialog"><button aria-label="Close" class="close">×</button></form></div><p role="status">Loading linked files…</p><label hidden><input type="checkbox"> Select all available files</label><fieldset hidden><legend>Linked files</legend></fieldset><div class="prep-actions"><a class="secondary" hidden>Download selected</a></div>';
 const status=dialog.querySelector('[role=status]'),entries=dialog.querySelector('fieldset'),all=dialog.querySelector('label input'),download=dialog.querySelector('a');
 dialog.addEventListener('close',()=>dialog.remove(),{once:true});document.body.append(dialog);dialog.showModal();
 try{
  const response=await fetch(url);
  if(!response.ok)throw Error('Downloads are unavailable for this recording.');
  const {assets}=await response.json();
  if(!dialog.open)return;
  status.textContent=assets.length?'':'This recording has no linked files.';
  all.closest('label').hidden=!assets.some(asset=>asset.available);
  entries.hidden=!assets.length;
  assets.sort((a,b)=>Number(!a.mime.startsWith('audio/'))-Number(!b.mime.startsWith('audio/'))||Number(a.kind!=='original')-Number(b.kind!=='original'));
  for(const asset of assets){
   const label=document.createElement('label'),choice=document.createElement('input'),text=document.createElement('span');
   choice.type='checkbox';choice.value=asset.id;choice.disabled=!asset.available;
   const name=document.createElement(asset.available?'a':'span');name.textContent=(asset.kind==='original'?'Original audio · ':'')+asset.name;
   if(asset.available)name.href=url+'/file/'+encodeURIComponent(asset.id);
   text.textContent=' · '+sizeLabel(asset.size)+(asset.available?'':' · Temporarily unavailable');
   label.style.display='block';label.append(choice,' ',name,text);entries.append(label);
  }
  const choices=[...entries.querySelectorAll('input:not(:disabled)')];
  const update=()=>{
   const selected=choices.filter(choice=>choice.checked);
   all.checked=selected.length>0&&selected.length===choices.length;
   all.indeterminate=selected.length>0&&!all.checked;
   download.hidden=!selected.length;
   download.textContent=selected.length===1?'Download file':'Download ZIP ('+selected.length+')';
   if(!selected.length)download.removeAttribute('href');
   else if(selected.length===1)download.href=url+'/file/'+encodeURIComponent(selected[0].value);
   else download.href=url+'/zip?'+new URLSearchParams(selected.map(choice=>['file',choice.value]));
  };
  entries.onchange=update;
  all.onchange=()=>{for(const choice of choices)choice.checked=all.checked;update();};
 }catch(error){status.textContent=error.message;}
}
