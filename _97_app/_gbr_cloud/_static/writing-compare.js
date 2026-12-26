// Compare saved text, never edit a writing document or its identity.
export function comparisonLines(value,ignoreBlank=true){
 const lines=value.replace(/\r\n?/g,'\n').split('\n').map(line=>line.trimEnd());
 return ignoreBlank?lines.filter(line=>line.trim()!==''):lines;
}
export function pairAlignment(base,other){
 const cells=Array(base.length).fill(null),gaps=Array.from({length:base.length+1},()=>[]);
 let start=0,end=0;
 while(start<base.length&&start<other.length&&base[start]===other[start]){cells[start]=other[start];start++;}
 while(end<base.length-start&&end<other.length-start&&base[base.length-1-end]===other[other.length-1-end]){
  cells[base.length-1-end]=other[other.length-1-end];end++;
 }
 const a=base.slice(start,base.length-end),b=other.slice(start,other.length-end),w=b.length+1;
 // Bound memory for unusually large documents; show their unmatched middle as a change.
 const dp=(a.length+1)*w<=4000000?new Uint32Array((a.length+1)*w):null;
 if(dp)for(let i=a.length-1;i>=0;i--)for(let j=b.length-1;j>=0;j--)
  dp[i*w+j]=a[i]===b[j]?1+dp[(i+1)*w+j+1]:Math.max(dp[(i+1)*w+j],dp[i*w+j+1]);
 let i=0,j=0;
 while(i<a.length||j<b.length){
  if(dp&&i<a.length&&j<b.length&&a[i]===b[j]){cells[start+i]=b[j];i++;j++;continue;}
  if(i<a.length&&(j===b.length||!dp||dp[(i+1)*w+j]>=dp[i*w+j+1])){i++;continue;}
  gaps[start+i].push(b[j++]);
 }
 return {cells,gaps};
}
export function alignComparison(documents,ignoreBlank=true){
 if(!documents.length)return {rows:[],identical:[]};
 const lines=documents.map(value=>comparisonLines(value,ignoreBlank)),base=lines[0];
 const pairs=lines.slice(1).map(other=>pairAlignment(base,other));
 const rows=[];
 for(let i=0;i<=base.length;i++){
  const count=Math.max(0,...pairs.map(p=>p.gaps[i].length));
  for(let j=0;j<count;j++)rows.push({changed:true,cells:[{text:null,state:'empty'},...pairs.map(p=>({text:p.gaps[i][j]??null,state:j<p.gaps[i].length?'added':'empty'}))]});
  if(i<base.length){
   const changed=pairs.some(p=>p.cells[i]===null);
   rows.push({changed,cells:[{text:base[i],state:changed?'removed':'same'},...pairs.map(p=>({text:p.cells[i],state:p.cells[i]===null?'empty':'same'}))]});
  }
 }
 return {rows,identical:lines.map(other=>other.length===base.length&&other.every((line,i)=>line===base[i]))};
}
const element=(tag,className,content)=>{
 const node=document.createElement(tag);if(className)node.className=className;if(content!==undefined)node.textContent=content;return node;
};
const button=(label,action)=>{const b=element('button','',label);b.type='button';b.onclick=action;return b;};
const disabled=row=>row.enabled===false||row.enabled===0;
const key=row=>JSON.stringify([row.id,row.revision]);
const csvCell=value=>{const raw=String(value??'');return '"'+(/^[=+@\-\t\r]/.test(raw)?"'"+raw:raw).replaceAll('"','""')+'"';};
function downloadCsv(filename,rows){
 const url=URL.createObjectURL(new Blob(['\ufeff'+rows.map(row=>row.map(csvCell).join(',')).join('\r\n')],{type:'text/csv;charset=utf-8'}));
 const a=element('a');a.href=url;a.download=filename;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
}
export function initWritingCompare({send}){
 let kind='lyrics',catalogue=[],selected=new Map(),history=new Map(),expanded=new Set(),documents=[],epoch=0,resultEpoch=0;
 const dlg=element('dialog','writing-compare-dialog');dlg.setAttribute('aria-labelledby','writing-compare-title');
 const header=element('header','writing-compare-header'),title=element('h2','','Compare lyrics');title.id='writing-compare-title';
 header.append(title,button('Close',()=>dlg.close()));
 const controls=element('div','writing-compare-controls'),search=element('input');search.type='search';search.placeholder='Search title, version or ID';search.setAttribute('aria-label','Search saved items');
 function checkbox(label,checked,callback){
  const wrap=element('label','matrix-check'),input=element('input');input.type='checkbox';input.checked=checked;input.onchange=callback;wrap.append(input,document.createTextNode(label));return {wrap,input};
 }
 const includeDisabled=checkbox('Include disabled',true,()=>paintList()),selectedOnly=checkbox('Selected only',false,()=>paintList());
 controls.append(search,includeDisabled.wrap,selectedOnly.wrap);
 const list=element('div','writing-compare-list'),status=element('p','subtle');status.setAttribute('role','status');
 const actions=element('div','writing-compare-controls'),count=element('output'),compare=button('Compare selected',()=>void runCompare()),clear=button('Clear selection',()=>{selected.clear();invalidate();paintList();});
 compare.className='primary';actions.append(count,compare,clear);
 const result=element('section','writing-compare-result');result.hidden=true;
 const resultControls=element('div','writing-compare-controls'),baseline=element('select');baseline.setAttribute('aria-label','Reference version');
 const referenceLabel=element('label','','Reference ');referenceLabel.append(baseline);
 const blanks=checkbox('Ignore blank lines',true,()=>paintDiff()),differences=checkbox('Differences only',false,()=>paintDiff());
 const exportIds=button('Export selected IDs',()=>exportSelection());
 const draft=button('Export exact duplicate merge draft',()=>exportDraft());
 resultControls.append(referenceLabel,blanks.wrap,differences.wrap,exportIds,draft);
 const summary=element('p','subtle'),tableWrap=element('div','writing-compare-table-scroll');
 result.append(resultControls,summary,tableWrap);dlg.append(header,controls,list,actions,status,result);document.body.append(dlg);
 search.oninput=paintList;baseline.onchange=paintDiff;
 function invalidate(){resultEpoch++;documents=[];result.hidden=true;status.textContent='';}
 function label(row){return kind==='lyrics'?row.title+' · '+(row.version_name||row.variant_key||'Original'):row.style+' · '+(row.version||row.cluster);}
 function choose(row,checked){
  if(checked)selected.set(key(row),row);else selected.delete(key(row));
  invalidate();if(selectedOnly.input.checked)paintList();else updateCount();
 }
 function selector(row,description){
  const holder=element('label','writing-compare-item'),input=element('input');input.type='checkbox';input.checked=selected.has(key(row));input.onchange=()=>choose(row,input.checked);
  const text=element('span');text.append(element('strong','',description),element('small','',kind==='lyrics'?'Song: '+row.song_key+' · Variant: '+row.variant_key+' · Revision: '+row.revision:'Caption: '+row.id+' · Revision: '+row.revision));
  holder.append(input,text);return holder;
 }
 function paintList(){
  const query=search.value.trim().toLowerCase().replaceAll('-',' ');list.replaceChildren();
  for(const row of catalogue){
   if(!includeDisabled.input.checked&&disabled(row))continue;
   if(query&&!([label(row),row.id,row.song_key,row.variant_key,row.cluster].join(' ').toLowerCase().replaceAll('-',' ').includes(query)))continue;
   const versions=history.get(row.id)||[];
   if(selectedOnly.input.checked&&!selected.has(key(row))&&!versions.some(r=>selected.has(key(r))))continue;
   const block=element('div','writing-compare-entry'),head=element('div','writing-compare-entry-header');
   head.append(selector(row,label(row)+(disabled(row)?' · Disabled':'')+' · Current'));
   const revisions=button(expanded.has(row.id)?'Hide revisions':'Revisions',()=>void toggleHistory(row));
   revisions.setAttribute('aria-expanded',String(expanded.has(row.id)));head.append(revisions);block.append(head);
   if(expanded.has(row.id)||selectedOnly.input.checked){
    const nested=element('div','writing-compare-history');
    if(!history.has(row.id))nested.append(element('span','subtle','Loading revisions…'));
    else if(!versions.length)nested.append(element('span','subtle','No earlier revisions.'));
    for(const version of versions)if(!selectedOnly.input.checked||selected.has(key(version)))nested.append(selector(version,'Revision '+version.revision+(version.date?' · '+version.date:'')));
    block.append(nested);
   }
   list.append(block);
  }
  if(!list.childElementCount)list.append(element('p','subtle','No matching saved items.'));
  updateCount();
 }
 function updateCount(){count.textContent=selected.size+' selected (across all searches)';compare.disabled=!selected.size;}
 async function toggleHistory(row){
  if(expanded.has(row.id)){expanded.delete(row.id);paintList();return;}
  expanded.add(row.id);paintList();if(history.has(row.id))return;
  const token=epoch,mode=kind;
  try{
   const id=encodeURIComponent(row.id);
   const data=await send(mode==='lyrics'?'/cloud-generation/inputs/'+id+'/versions':'/writing/caption-library/'+id);
   if(token!==epoch)return;
   history.set(row.id,data.versions.filter(v=>String(v.revision??v.id)!==String(row.revision)).map(v=>({...row,revision:v.revision??v.id,historical:true,date:String(v.created_at??'')})));
   paintList();
  }catch(error){if(token===epoch){expanded.delete(row.id);paintList();status.textContent='Could not load revisions: '+error.message;}}
 }
 async function runCompare(){
  const token=++resultEpoch,mode=kind,items=[...selected.values()];compare.disabled=true;result.hidden=true;status.textContent='Loading exact saved revisions…';
  try{
   const loaded=[];
   for(let i=0;i<items.length;i+=4)loaded.push(...await Promise.all(items.slice(i,i+4).map(async row=>{
    const id=encodeURIComponent(row.id),revision=encodeURIComponent(row.revision);
    const data=await send(mode==='lyrics'?'/cloud-generation/inputs/'+id+'/versions/'+revision:'/writing/caption-library/'+id+'?revision='+revision);
    const text=mode==='lyrics'?(data.metadata?.lyrics??data.lyrics):data.caption;
    if(typeof text!=='string')throw Error('Missing text for '+label(row)+' ('+row.revision+')');
    return {...row,text,historical:row.historical||String(mode==='lyrics'?data.revision:data.current)!==String(row.revision)};
   })));
   if(token!==resultEpoch)return;documents=loaded;baseline.replaceChildren(...documents.map((row,i)=>{const opt=element('option','',label(row)+' · '+row.revision);opt.value=i;return opt;}));
   result.hidden=false;status.textContent='';paintDiff();result.scrollIntoView({block:'nearest'});
  }catch(error){if(token===resultEpoch)status.textContent='Comparison failed: '+error.message;}
  finally{if(token===resultEpoch)compare.disabled=!selected.size;}
 }
 function ordered(){const ref=documents[Number(baseline.value)||0];return ref?[ref,...documents.filter(row=>row!==ref)]:[];}
 function paintDiff(){
  const docs=ordered();if(!docs.length)return;
  const aligned=alignComparison(docs.map(row=>row.text),blanks.input.checked);
  const table=element('table','writing-compare-table'),thead=element('thead'),head=element('tr');
  for(const [i,row] of docs.entries()){
   const th=element('th');th.scope='col';th.append(element('strong','',label(row)+(i===0?' · Reference':'')),element('small','',kind==='lyrics'?'Song '+row.song_key+' · Variant '+row.variant_key:'Caption '+row.id),element('small','','Revision '+row.revision+(row.historical?' · Historical':' · Current')+(disabled(row)?' · Disabled':'')),element('span',i&&aligned.identical[i]?'writing-compare-match':'subtle',i?(aligned.identical[i]?'Identical text':'Different text'):'Reference text'));head.append(th);
  }
  thead.append(head);const tbody=element('tbody');
  for(const row of aligned.rows){if(differences.input.checked&&!row.changed)continue;const tr=element('tr');
   for(const cell of row.cells){const td=element('td','diff-'+cell.state,cell.text??'');if(cell.state==='empty')td.setAttribute('aria-label','No corresponding line');tr.append(td);}tbody.append(tr);
  }
  table.append(thead,tbody);tableWrap.replaceChildren(table);
  summary.textContent=docs.length===1?'One saved revision selected.':(aligned.identical.slice(1).every(Boolean)?'All selected texts are identical.':aligned.identical.slice(1).filter(Boolean).length+' of '+(docs.length-1)+' match the reference exactly.')+' Comparison includes punctuation, case, line order and section markers; trailing whitespace is ignored.';
  if(differences.input.checked&&!tbody.childElementCount)summary.textContent+=' No differing lines.';
  draft.hidden=kind!=='lyrics';draft.disabled=!draftRows().length;draft.title='Draft only: review differing historical revisions before approving a merge.';
 }
 function draftRows(){
  const docs=ordered(),ref=docs[0];if(kind!=='lyrics'||!ref||ref.historical)return [];
  // Never propose a merge just because a historical revision matches, or because blank lines are visible.
  const exact=alignComparison(docs.map(row=>row.text),true).identical;
  return docs.slice(1).filter((row,i)=>exact[i+1]&&!row.historical&&row.id!==ref.id).map(row=>[row.song_key,row.variant_key,ref.song_key,ref.variant_key,'MERGE',row.revision,ref.revision,'REVIEW HISTORY']);
 }
 function exportDraft(){
  const rows=draftRows();if(!rows.length)return;
  downloadCsv('lyric-merge-draft.csv',[['source_song_id','source_variant_id','target_song_id','target_variant_id','action','source_revision','target_revision','notes'],...rows]);
 }
 function exportSelection(){
  downloadCsv('writing-'+kind+'-comparison.csv',[['kind','title','song_id','variant_id','input_or_caption_id','revision','historical','enabled'],...ordered().map(row=>[kind,label(row),row.song_key,row.variant_key,row.id,row.revision,!!row.historical,!disabled(row)])]);
 }
 function reset(){epoch++;invalidate();catalogue=[];selected.clear();history.clear();expanded.clear();search.value='';includeDisabled.input.checked=true;selectedOnly.input.checked=false;blanks.input.checked=true;differences.input.checked=false;paintList();if(dlg.open)dlg.close();}
 async function open(mode){
  reset();kind=mode;title.textContent=mode==='lyrics'?'Compare lyrics':'Compare captions';dlg.showModal();const token=epoch;status.textContent='Loading saved items…';
  try{const data=await send(mode==='lyrics'?'/cloud-generation/inputs':'/writing/caption-library');if(token!==epoch)return;catalogue=(mode==='lyrics'?data.inputs:data.captions);paintList();status.textContent='Select current items or expand revisions. Selection is retained across searches.';}
  catch(error){if(token===epoch)status.textContent='Could not load saved items: '+error.message;}
 }
 dlg.addEventListener('close',()=>{epoch++;invalidate();});
 return {open,reset};
}
