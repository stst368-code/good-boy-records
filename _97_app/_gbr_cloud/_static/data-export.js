// Typed, dependency-free CSV and Parquet export. All encoding happens locally:
// no upload, new database service, CDN dependency or worker/GPU task.
const encoder=new TextEncoder();
const bytes=s=>encoder.encode(s);
const join=parts=>{const out=new Uint8Array(parts.reduce((n,p)=>n+p.length,0));let i=0;for(const p of parts){out.set(p,i);i+=p.length;}return out;};
const le32=n=>{const b=new Uint8Array(4);new DataView(b.buffer).setUint32(0,n,true);return b;};
const vint=n=>{let v=BigInt(n),a=[];while(v>=128n){a.push(Number(v&127n)|128);v>>=7n;}a.push(Number(v));return Uint8Array.from(a);};
const zig=n=>{const v=BigInt(n);return vint(v<0n?-2n*v-1n:2n*v);};
// Apache Thrift compact protocol: only the field types required by Parquet.
const I32=5,I64=6,BINARY=8,LIST=9,STRUCT=12;
const str=s=>{const b=bytes(s);return join([vint(b.length),b]);};
const list=(type,items)=>join([Uint8Array.of((Math.min(15,items.length)<<4)|type),...(items.length>=15?[vint(items.length)]:[]),...items]);
const struct=fields=>{const parts=[];let last=0;for(const [id,type,value] of fields){const d=id-last;parts.push(d>0&&d<=15?Uint8Array.of((d<<4)|type):join([Uint8Array.of(type),zig(id)]),value);last=id;}parts.push(Uint8Array.of(0));return join(parts);};
const i=(id,n)=>[id,I32,zig(n)],l=(id,n)=>[id,I64,zig(n)],s=(id,v)=>[id,BINARY,str(v)],a=(id,t,vs)=>[id,LIST,list(t,vs)],o=(id,v)=>[id,STRUCT,v];
const scalar=v=>v==null||typeof v==='number'&&!Number.isFinite(v)?null:typeof v==='object'?JSON.stringify(v):v;
export function flattenRows(rows){
 return rows.map(row=>{const out=Object.create(null);function visit(value,path){if(value&&typeof value==='object'&&!Array.isArray(value)){for(const [k,v] of Object.entries(value))visit(v,path?path+'.'+k:k);}else out[path]=scalar(value);}visit(row,'');return out;});
}
const columns=rows=>[...new Set(rows.flatMap(Object.keys))];
export function encodeCSV(rows,fields=columns(rows)){
 // Prevent spreadsheet formula execution on text fields, while preserving numeric negatives.
 const cell=v=>{let t=v==null?'':String(v);if(typeof v==='string'&&/^[\s]*[=+\-@]/.test(t))t="'"+t;return '"'+t.replaceAll('"','""')+'"';};
 return '\uFEFF'+[fields.map(cell).join(','),...rows.map(r=>fields.map(k=>cell(r[k])).join(','))].join('\r\n')+'\r\n';
}
function columnType(values){const vs=values.filter(v=>v!=null);return vs.length&&vs.every(v=>typeof v==='boolean')?0:vs.length&&vs.every(v=>typeof v==='number'&&Number.isSafeInteger(v))?2:vs.length&&vs.every(v=>typeof v==='number'&&Number.isFinite(v))?5:6;}
function plain(type,values){
 if(type===0){const b=new Uint8Array(Math.ceil(values.length/8));values.forEach((v,i)=>{if(v)b[i>>3]|=1<<(i&7);});return b;}
 if(type===2||type===5){const b=new Uint8Array(values.length*8),d=new DataView(b.buffer);values.forEach((v,i)=>type===2?d.setBigInt64(i*8,BigInt(v),true):d.setFloat64(i*8,v,true));return b;}
 return join(values.map(v=>{const b=bytes(String(v));return join([le32(b.length),b]);}));
}
// Optional flat fields: definition levels encoded using RLE, no repetition
// levels. PLAIN data pages, uncompressed. UTF8 logical strings, INT64, DOUBLE,
// BOOLEAN; absent cells are genuine Parquet nulls, not empty strings.
export function encodeParquet(rows,fields=columns(rows)){
 if(!fields.length)throw Error('No columns to export');
 const schema=[struct([s(4,'schema'),i(5,fields.length)])],chunks=[],metadata=[];let offset=4;
 for(const key of fields){
  const values=rows.map(r=>scalar(r[key])),type=columnType(values);
  schema.push(struct([i(1,type),i(3,1),s(4,key),...(type===6?[i(6,0)]:[])]));
  const levels=[];for(let start=0;start<values.length;){const present=values[start]!=null;let end=start+1;while(end<values.length&&(values[end]!=null)===present)end++;levels.push(vint((end-start)*2),Uint8Array.of(Number(present)));start=end;}
  const levelBytes=join(levels),data=join([le32(levelBytes.length),levelBytes,plain(type,values.filter(v=>v!=null))]);
  const header=struct([i(1,0),i(2,data.length),i(3,data.length),o(5,struct([i(1,values.length),i(2,0),i(3,3),i(4,3)]))]);
  const length=header.length+data.length;chunks.push(header,data);
  const meta=struct([i(1,type),a(2,I32,[zig(0),zig(3)]),a(3,BINARY,[str(key)]),i(4,0),l(5,values.length),l(6,length),l(7,length),l(9,offset)]);
  metadata.push(struct([l(2,offset),o(3,meta)]));offset+=length;
 }
 const rowGroup=struct([a(1,STRUCT,metadata),l(2,offset-4),l(3,rows.length),l(6,offset-4)]);
 const footer=struct([i(1,1),a(2,STRUCT,schema),l(3,rows.length),a(4,STRUCT,[rowGroup]),s(6,'GBR Studio export')]);
 return join([bytes('PAR1'),...chunks,footer,le32(footer.length),bytes('PAR1')]);
}
export function exportDialog({title='Export data',datasets,toast}){
 const dialog=document.createElement('dialog');dialog.className='gbr-export-dialog';
 const heading=document.createElement('h2');heading.textContent=title;
 const choose=document.createElement('select');choose.setAttribute('aria-label','Dataset');
 for(const item of datasets)choose.add(new Option(item.label,item.id));
 const format=document.createElement('select');format.setAttribute('aria-label','Export format');format.add(new Option('CSV (.csv)','csv'));format.add(new Option('Parquet (.parquet)','parquet'));
 const message=document.createElement('p');message.setAttribute('role','status');message.textContent='Exports all matching data, not just the visible rows.';
 const fieldset=document.createElement('fieldset');fieldset.className='export-fields';const selected=new Map();
 function renderFields(){const item=datasets.find(d=>d.id===choose.value);fieldset.replaceChildren();fieldset.hidden=!item.fields;if(!item.fields)return;const legend=document.createElement('legend');legend.textContent='Include fields';fieldset.append(legend);const options=selected.get(item.id)||new Set(item.fields.filter(f=>f.default!==false).map(f=>f.key));selected.set(item.id,options);const all=document.createElement('button');all.type='button';all.textContent='Select all';all.onclick=()=>{for(const f of item.fields)options.add(f.key);renderFields();};const none=document.createElement('button');none.type='button';none.textContent='Clear all';none.onclick=()=>{options.clear();renderFields();};fieldset.append(all,none);for(const f of item.fields){const input=document.createElement('input');input.type='checkbox';input.checked=options.has(f.key);input.onchange=()=>{if(input.checked)options.add(f.key);else options.delete(f.key);};const label=document.createElement('label');label.append(input,document.createTextNode(f.label));fieldset.append(label);}}
 choose.onchange=renderFields;renderFields();
 const actions=document.createElement('div');actions.className='actions';const download=document.createElement('button'),cancel=document.createElement('button');download.textContent='Export';download.className='primary';cancel.textContent='Cancel';
 const label=(name,input)=>{const l=document.createElement('label');l.append(name,input);return l;};
 actions.append(download,cancel);dialog.append(heading,label('Dataset',choose),label('Format',format),fieldset,message,actions);document.body.append(dialog);
 let cancelled=false,busy=false;cancel.onclick=()=>{cancelled=true;dialog.close();};dialog.addEventListener('cancel',()=>{cancelled=true;});dialog.addEventListener('close',()=>dialog.remove(),{once:true});
 download.onclick=async()=>{if(busy)return;busy=true;download.disabled=choose.disabled=format.disabled=fieldset.disabled=true;
  try{const item=datasets.find(d=>d.id===choose.value),fields=item.fields?.filter(f=>selected.get(item.id).has(f.key)).map(f=>f.key);if(fields&&!fields.length)throw Error('Select at least one field.');const rows=await item.rows(n=>{message.textContent='Reading '+n+' rows…';},()=>cancelled,fields);if(cancelled)return;
   if(!rows.length)throw Error('No matching rows to export.');
   message.textContent='Encoding '+rows.length+' rows…';await new Promise(r=>setTimeout(r,0));if(cancelled)return;
   const flat=flattenRows(rows),ext=format.value,content=ext==='csv'?encodeCSV(flat,fields):encodeParquet(flat,fields);
   const name='gbr-'+item.id+'-'+new Date().toISOString().slice(0,10)+'.'+ext,url=URL.createObjectURL(new Blob([content],{type:ext==='csv'?'text/csv;charset=utf-8':'application/vnd.apache.parquet'}));
   const link=document.createElement('a');link.href=url;link.download=name;document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),30000);toast('Exported '+rows.length+' rows');dialog.close();
  }catch(e){if(!cancelled)message.textContent=e.message;}finally{busy=false;download.disabled=choose.disabled=format.disabled=fieldset.disabled=false;}
 };dialog.showModal();return dialog;
}
