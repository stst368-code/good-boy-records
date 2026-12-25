// Collect real response metadata from this browser's own requests only.
// No telemetry uploads, extra database reads or fabricated zero usage.
export function d1Profiler(){
 let rows=new Map(),started=new Date(),missing=0;
 const route=path=>path.split('?')[0].split('/').map((s,i)=>i>2&&(/^[a-f0-9]{16,}$/i.test(s)||/^\d+$/.test(s)||s.length>38)?':id':s).join('/');
 const parse=header=>{
  const metrics={};for(const part of (header||'').split(',')){const [name,...values]=part.trim().split(';');if(!name.startsWith('d1'))continue;
   for(const field of values){const [k,v]=field.trim().split('=');if(k==='dur'||k==='desc'){const n=Number(v?.replace(/^"|"$/g,''));if(Number.isFinite(n)&&n>=0)metrics[name]=n;}}
  }return metrics;
 };
 function record(path,header,status){
  const m=parse(header);if(!Object.hasOwn(m,'d1-calls')){missing++;return;}
  const key=route(path),r=rows.get(key)||{route:key,requests:0,failed:0,calls:0,statements:0,ms:0,reads:0,writes:0,rowCoverage:0,dbErrors:0};
  r.requests++;r.failed+=status>=400?1:0;r.calls+=m['d1-calls'];r.statements+=m['d1-statements']||0;r.ms+=m.d1||0;r.dbErrors+=m['d1-errors']||0;
  if(Object.hasOwn(m,'d1-rows-read')&&Object.hasOwn(m,'d1-rows-written')){r.rowCoverage++;r.reads+=m['d1-rows-read'];r.writes+=m['d1-rows-written'];}
  rows.set(key,r);
 }
 function snapshot(){return {started:started.toISOString(),missing,rows:[...rows.values()].sort((a,b)=>b.reads-a.reads||b.ms-a.ms)};}
 function clear(){rows=new Map();missing=0;started=new Date();}
 function render(root){
  root.replaceChildren();const data=snapshot(),h=document.createElement('h2'),summary=document.createElement('p');h.textContent='D1 performance';summary.textContent='Current browser session · '+data.rows.reduce((n,r)=>n+r.requests,0)+' measured requests · '+data.missing+' responses without metadata. Row counts are reported only when the server supplies them.';root.append(h,summary);
  const buttons=document.createElement('div');buttons.className='actions';
  for(const [label,fn] of [['Refresh',()=>render(root)],['Reset measurements',()=>{clear();render(root);}],['Copy measurements',()=>navigator.clipboard.writeText(JSON.stringify(snapshot(),null,2))]]){const b=document.createElement('button');b.type='button';b.textContent=label;b.onclick=fn;buttons.append(b);}root.append(buttons);
  const scroll=document.createElement('div');scroll.style.overflowX='auto';const table=document.createElement('table');table.className='catalogue-table';const head=document.createElement('thead'),tr=document.createElement('tr');for(const v of ['Endpoint','Requests','Calls','Statements','Read rows','Written rows','D1 ms','Errors','Row coverage']){const t=document.createElement('th');t.textContent=v;tr.append(t);}head.append(tr);table.append(head);
  const body=document.createElement('tbody');for(const r of data.rows){const tr=document.createElement('tr');for(const v of [r.route,r.requests,r.calls,r.statements,r.rowCoverage?r.reads:'—',r.rowCoverage?r.writes:'—',r.ms.toFixed(1),r.failed+' HTTP / '+r.dbErrors+' D1',r.rowCoverage+'/'+r.requests]){const td=document.createElement('td');td.textContent=String(v);tr.append(td);}body.append(tr);}table.append(body);scroll.append(table);root.append(scroll);
 }
 return {record,snapshot,clear,render};
}
