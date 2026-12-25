// Account-scoped, opt-in UI preferences. Never persist private audio, credentials,
// edits, or bulk-action selections across sign-in sessions.
export function browserState(scope,account){
 const key='gbr:browse:v1:'+encodeURIComponent(account?.username||account?.login||'')+':'+scope;
 const read=()=>{try{return JSON.parse(localStorage.getItem(key)||'{}')||{};}catch{return {};}};
 const write=value=>{try{localStorage.setItem(key,JSON.stringify({...read(),...value}));}catch{}};
 function saveFields(ids,get){
  const fields={};for(const id of ids){const input=get(id);if(input)fields[id]=input.type==='checkbox'?input.checked:input.value;}
  write({fields});
 }
 function restoreFields(ids,get){
  const fields=read().fields||{};
  for(const id of ids){const input=get(id);if(!input)continue;const value=fields[id];
   if(value===undefined){if(input.type==='checkbox')input.checked=input.defaultChecked;else if(input.tagName==='SELECT')input.selectedIndex=Math.max(0,Array.from(input.options).findIndex(o=>o.defaultSelected));else input.value=input.defaultValue;continue;}
   if(input.type==='checkbox'){if(typeof value==='boolean')input.checked=value;}
   else if(typeof value==='string'){
    if(input.tagName==='SELECT'&&!Array.from(input.options).some(o=>o.value===value))input.add(new Option(value,value));
    input.value=value;
   }
  }
 }
 return {read,write,saveFields,restoreFields};
}
