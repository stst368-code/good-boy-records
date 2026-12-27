// Account-scoped, opt-in UI preferences. Never persist private audio, credentials,
// edits, or bulk-action selections across sign-in sessions.
export function browserState(scope,account){
 const identity=account?.username||account?.login;
 const key=identity?'gbr:browse:v1:'+encodeURIComponent(identity)+':'+scope:null;
 const object=value=>value&&typeof value==='object'&&!Array.isArray(value)?value:{};
 const read=()=>{try{return key?object(JSON.parse(localStorage.getItem(key)||'{}')):{};}catch{return {};}};
 const write=value=>{try{if(key)localStorage.setItem(key,JSON.stringify({...read(),...value}));}catch{}};
 function captureFields(ids,get){
  const fields={};for(const id of ids){const input=get(id);if(input)fields[id]=input.type==='checkbox'?input.checked:input.value;}
  return fields;
 }
 function saveFields(ids,get){write({fields:captureFields(ids,get)});}
 function restoreFields(ids,get,{fields=read().fields||{},dynamic=true}={}){
  for(const id of ids){const input=get(id);if(!input)continue;const value=fields[id];
   const reset=()=>{if(input.type==='checkbox')input.checked=input.defaultChecked;else if(input.tagName==='SELECT')input.selectedIndex=Math.max(0,Array.from(input.options).findIndex(o=>o.defaultSelected));else input.value=input.defaultValue;};
   if(input.type==='checkbox'){if(typeof value==='boolean')input.checked=value;else reset();}
   else if(typeof value==='string'){
    if(input.tagName==='SELECT'&&!Array.from(input.options).some(o=>o.value===value)){
     if(!(dynamic===true||Array.isArray(dynamic)&&dynamic.includes(id))){reset();continue;}input.add(new Option(value,value));
    }
    input.value=value;
   }else reset();
  }
 }
 function bindFields(ids,get){
  const save=()=>saveFields(ids,get);
  const nodes=ids.map(get).filter(Boolean);
  for(const node of nodes){node.addEventListener('input',save);node.addEventListener('change',save);}
  return ()=>{for(const node of nodes){node.removeEventListener('input',save);node.removeEventListener('change',save);}};
 }
 function saveScroll(id,node){
  if(!node||!node.getClientRects().length)return;
  write({positions:{...object(read().positions),[id]:Math.max(0,node.scrollTop)}});
 }
 function restoreScroll(id,node){
  const top=Number(read().positions?.[id]);
  if(node&&node.getClientRects().length&&Number.isFinite(top)&&top>=0)node.scrollTop=top;
 }
 return {read,write,captureFields,saveFields,restoreFields,bindFields,saveScroll,restoreScroll};
}
