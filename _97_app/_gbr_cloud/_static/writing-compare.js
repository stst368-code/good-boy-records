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

export function initWritingCompare({send,kind,root,editor,trigger,refreshSelection}){
 const selected=new Map();let documents=[],epoch=0;
 const panel=element('section','writing-compare-result');panel.hidden=true;
 const controls=element('div','writing-compare-controls'),back=button('Back to library',close),baseline=element('select');baseline.setAttribute('aria-label','Reference version');
 const referenceLabel=element('label','','Reference ');referenceLabel.append(baseline);
 function checkbox(label,checked,callback){
  const wrap=element('label','matrix-check'),input=element('input');input.type='checkbox';input.checked=checked;input.onchange=callback;wrap.append(input,document.createTextNode(label));return {wrap,input};
 }
 const blanks=checkbox('Ignore blank lines',true,paintDiff),differences=checkbox('Differences only',false,paintDiff);
 controls.append(back,referenceLabel,blanks.wrap,differences.wrap);
 const summary=element('p','subtle'),tableWrap=element('div','writing-compare-table-scroll');summary.setAttribute('role','status');
 panel.append(controls,summary,tableWrap);root.append(panel);baseline.onchange=paintDiff;
 const label=row=>kind==='lyrics'?row.title+' · '+(row.version_name||'Variant '+row.variant_key):row.style+' · '+(row.version||row.cluster);
 function update(){trigger.textContent='Compare'+(selected.size?' ('+selected.size+')':'');trigger.disabled=selected.size<2;}
 function syncChecks(){for(const input of root.querySelectorAll('.writing-compare-check')){const rows=input.compareRows||[];const n=rows.filter(r=>selected.has(r.id)).length;input.checked=n>0&&n===rows.length;input.indeterminate=n>0&&n<rows.length;}}
 function select(rows,checked){for(const row of rows)if(checked)selected.set(row.id,row);else selected.delete(row.id);update();syncChecks();}
 function selector(row){
  const input=element('input','writing-compare-check');input.type='checkbox';input.compareRows=[row];input.checked=selected.has(row.id);if(input.checked)selected.set(row.id,row);input.setAttribute('aria-label','Select '+label(row)+' for comparison');
  input.onchange=()=>select([row],input.checked);return input;
 }
 function groupSelector(rows,name){
  const input=element('input','writing-compare-check');input.type='checkbox';input.compareRows=rows;const n=rows.filter(r=>selected.has(r.id)).length;input.checked=n===rows.length;input.indeterminate=n>0&&n<rows.length;input.setAttribute('aria-label','Select all visible variants of '+name+' for comparison');
  input.onchange=()=>select(rows,input.checked);return input;
 }
 function close(){epoch++;panel.hidden=true;editor.hidden=false;documents=[];tableWrap.replaceChildren();}
 function reset(){selected.clear();close();update();refreshSelection?.();}
 async function open(){
  if(selected.size<2)return;
  const token=++epoch,items=[...selected.values()];documents=[];editor.hidden=true;panel.hidden=false;tableWrap.replaceChildren();summary.textContent='Loading saved text…';
  try{
   const loaded=[];
   for(let i=0;i<items.length;i+=4){
    const batch=await Promise.all(items.slice(i,i+4).map(async row=>{
     const id=encodeURIComponent(row.id),revision=encodeURIComponent(row.revision);
     const data=await send(kind==='lyrics'?'/cloud-generation/inputs/'+id+'/versions/'+revision:'/writing/caption-library/'+id+'?revision='+revision);
     const text=kind==='lyrics'?(data.metadata?.lyrics??data.lyrics):data.caption;
     if(typeof text!=='string')throw Error('Missing saved text for '+label(row));return {...row,text};
    }));
    if(token!==epoch)return;loaded.push(...batch);
   }
   documents=loaded;baseline.replaceChildren(...documents.map((row,i)=>{const opt=element('option','',label(row));opt.value=i;return opt;}));paintDiff();
  }catch(error){if(token===epoch)summary.textContent='Comparison failed: '+error.message;}
 }
 function paintDiff(){
  const ref=documents[Number(baseline.value)||0];if(!ref)return;
  const docs=[ref,...documents.filter(row=>row!==ref)],aligned=alignComparison(docs.map(row=>row.text),blanks.input.checked);
  const table=element('table','writing-compare-table');table.style.minWidth=(docs.length*260)+'px';const thead=element('thead'),head=element('tr');
  for(const [i,row] of docs.entries()){
   const th=element('th');th.scope='col';th.append(element('strong','',label(row)),element('small','',kind==='lyrics'?'Song '+row.song_key+' · Variant '+row.variant_key+' · Revision '+row.revision:'Caption '+row.id+' · Revision '+row.revision),element('span',i&&aligned.identical[i]?'writing-compare-match':'subtle',i?(aligned.identical[i]?'Identical text':'Different text'):'Reference text'));head.append(th);
  }
  thead.append(head);const tbody=element('tbody');
  for(const row of aligned.rows){if(differences.input.checked&&!row.changed)continue;const tr=element('tr');for(const cell of row.cells){const td=element('td','diff-'+cell.state,cell.text??'');if(cell.state==='empty')td.setAttribute('aria-label','No corresponding line');tr.append(td);}tbody.append(tr);}
  table.append(thead,tbody);tableWrap.replaceChildren(table);
  summary.textContent=aligned.identical.slice(1).every(Boolean)?'All selected texts are identical.':aligned.identical.slice(1).filter(Boolean).length+' of '+(docs.length-1)+' match the reference exactly.';
 }
 trigger.onclick=()=>void open();update();
 return {selector,groupSelector,reset,close};
}
