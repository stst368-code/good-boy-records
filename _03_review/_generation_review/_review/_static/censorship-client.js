// One snapshot and the same matcher used by the public player. No per-word requests.
let pending=null,snapshot=null,engine=null,script=null;
export const escape=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export function currentDictionary(){return snapshot;}
export function dictionaryEngine(){return engine;}
function matcherScript(){
 if(globalThis.GBRCensor)return Promise.resolve();
 return script||=(new Promise((resolve,reject)=>{const el=document.createElement('script');el.src='/api/censorship/matcher.js';el.onload=resolve;el.onerror=()=>{script=null;el.remove();reject(Error('Censorship matcher could not load. Reload the dictionary.'));};document.head.append(el);}));
}
export function installDictionary(data){
 if(engine&&snapshot?.revision===data.revision){snapshot=data;return data;}
 engine=globalThis.GBRCensor.compile(data);snapshot=data;
 window.dispatchEvent(new CustomEvent('gbr:censorship',{detail:{revision:data.revision}}));return data;
}
export async function loadDictionary(api,refresh=false){
 if(pending)return pending;if(snapshot&&!refresh)return snapshot;
 pending=Promise.all([matcherScript(),api('/censorship')]).then(([,data])=>installDictionary(data)).finally(()=>{pending=null;});return pending;
}
export async function classifyLyricPhrase(api,text,mode){
 if(!['profanity','corporate'].includes(mode))throw Error('Choose Profanity or Corporate.');
 const term=text.trim().replace(/\s+/gu,' ').toLowerCase();
 if(!term||term.length>200)throw Error('Select a word or phrase of up to 200 characters.');
 // Use the existing revision-checked dictionary mutation, including baseline overrides.
 // Refresh before editing so an open timeline does not overwrite a manager edit.
 const data=await loadDictionary(api,true),normal=globalThis.GBRCensor.normalise(term);
 if(!normal||normal.split(' ').length>12)throw Error('Select a phrase of up to 12 tokens.');
 const existing=data.entries.find(e=>e.normalised===normal);
 const item={...(existing||{}),term,enabled:true,modes:mode==='profanity'?['profanity','corporate']:['corporate'],
  categories:existing?.categories||[mode==='profanity'?'profanity':'workplace','custom'],
  sources:existing?.sources||[{id:'custom',origin:'lyric-editor'}]};
 const saved=await api('/censorship',{revision:data.revision,entries:[item]});
 installDictionary(saved);return {term,dictionary:saved};
}
export function previewText(text){
 const words=[...text.matchAll(/\S+/gu)].map(m=>({text:m[0],offset:m.index,end_offset:m.index+m[0].length}));
 const modes={};for(const mode of ['none','profanity','corporate']){
  const result=engine.analyse(words,mode),marked=new Set(result.matched);let at=0,masked='',removed='';
  for(let i=0;i<words.length;i++){const w=words[i],gap=text.slice(at,w.offset);masked+=gap;removed+=gap;masked+=marked.has(i)?w.text.replace(/\p{L}/gu,'#'):w.text;if(!marked.has(i))removed+=w.text;at=w.end_offset;}
  modes[mode]={...result,text:masked+text.slice(at),removed:(removed+text.slice(at)).trim().replace(/\s+/gu,' ')};
 }return {words,modes};
}
let trackPhrases=null,trackMatcher=null;
export function applyTrackCensorship(words,phrases){
 if(!phrases.length||!globalThis.GBRCensor)return words;
 if(trackPhrases!==phrases){
  trackMatcher=globalThis.GBRCensor.compile({entries:phrases.map(term=>({
   id:term,term,enabled:true,modes:['profanity','corporate']
  }))});
  trackPhrases=phrases;
 }
 const matched=new Set(trackMatcher.analyse(words,'profanity').matched);
 return words.map((word,i)=>matched.has(i)&&(!word.censor_override||word.censor_override==='auto')
  ?{...word,censor_override:'always'}:word);
}
export function wordCensorship(words){
 if(!engine)return null;
 const annotations=words.map(()=>({modes:[],automaticModes:[],matches:[]}));
 const automatic=words.map(w=>({...w,censor_override:'auto'}));
 for(const mode of ['profanity','corporate']){
  const result=engine.analyse(words,mode);for(const i of result.matched)annotations[i].modes.push(mode);
  const auto=engine.analyse(automatic,mode);for(const i of auto.matched)annotations[i].automaticModes.push(mode);
  for(const hit of auto.matches)for(const i of hit.indices)annotations[i].matches.push({...hit,mode,entry:hit.entry_id?engine.byId.get(hit.entry_id):null});
 }return new Map(words.map((w,i)=>[w.id,annotations[i]]));
}
