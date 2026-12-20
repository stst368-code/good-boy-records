import {loadDictionary,installDictionary,dictionaryEngine,classifyLyricPhrase} from '/static/censorship-client.js';
export function writingCensorship(input,panel,{api,toast,changed}){
 let ignored=[],busy=false,loaded=false;
 panel.innerHTML='<h2>Censorship</h2><div class="censor-legend"><span data-mode="profanity">Profanity</span><span data-mode="corporate">Corporate</span><span data-mode="both">Both</span></div><div class="censor-add"><input type="text" placeholder="Word or phrase" aria-label="Dictionary word or phrase"><button type="button" data-select>Use selection</button><button type="button" data-add="profanity">Add profanity</button><button type="button" data-add="corporate">Add corporate</button></div><p role="status"></p><div class="censor-hits"></div>';
 const term=panel.querySelector('input'),status=panel.querySelector('[role=status]'),hits=panel.querySelector('.censor-hits');
 const wrap=document.createElement('div');wrap.className='censor-editor-wrap';
 const mirror=document.createElement('pre');mirror.className='censor-mirror';mirror.setAttribute('aria-hidden','true');
 input.before(wrap);wrap.append(mirror,input);
 const text=(tag,value)=>{const e=document.createElement(tag);e.textContent=value;return e;};
 const button=(label,fn)=>{const e=text('button',label);e.type='button';e.onclick=fn;return e;};
 term.addEventListener('keydown',event=>{if(event.key==='Enter')event.preventDefault();});
 const normal=s=>globalThis.GBRCensor?.normalise(s)||s;
 function sync(){mirror.scrollTop=input.scrollTop;mirror.scrollLeft=input.scrollLeft;mirror.style.width=input.clientWidth+'px';}
 function paint(){
  const engine=dictionaryEngine();if(!engine)return;const source=input.value;
  const words=[...source.matchAll(/\S+/gu)].map(m=>({text:m[0],offset:m.index,end:m.index+m[0].length}));
  const modes=words.map(()=>new Set()),found=new Map();
  for(const mode of ['profanity','corporate'])for(const hit of engine.analyse(words.map(({text})=>({text})),mode).matches){
   const entry=engine.byId.get(hit.entry_id);if(!entry)continue;
   const key=entry.normalised||normal(entry.term);if(!found.has(key))found.set(key,{entry,modes:new Set(),count:0,start:words[hit.indices[0]].offset,end:words[hit.indices.at(-1)].end});
   const info=found.get(key);info.modes.add(mode);if(mode==='corporate'||!entry.modes.includes('corporate'))info.count++;
   if(!ignored.includes(key))for(const i of hit.indices)modes[i].add(mode);
  }
  const fragment=document.createDocumentFragment();let at=0;
  for(const [i,w] of words.entries()){fragment.append(source.slice(at,w.offset));if(modes[i].size){const mark=text('mark',w.text);mark.dataset.mode=modes[i].size===2?'both':[...modes[i]][0];fragment.append(mark);}else fragment.append(w.text);at=w.end;}
  fragment.append(source.slice(at)+'\n');mirror.replaceChildren(fragment);sync();
  const rows=document.createDocumentFragment();
  for(const [key,hit] of found){const line=document.createElement('div');line.className='censor-hit';const disabled=ignored.includes(key);line.dataset.ignored=String(disabled);
   const title=button(hit.entry.term+' · '+hit.count,()=>{input.focus();input.setSelectionRange(hit.start,hit.end);});title.dataset.mode=hit.modes.size===2?'both':[...hit.modes][0];line.append(title);
   line.append(button(disabled?'Restore':'Ignore in variant',()=>{ignored=disabled?ignored.filter(t=>t!==key):[...ignored,key];changed();paint();}));
   line.append(button('Remove from filter',()=>mutate(async()=>{if(!confirm('Disable this term in the shared censorship dictionary?'))return;const data=await loadDictionary(api,true);installDictionary(await api('/censorship',{revision:data.revision,action:'bulk',ids:[hit.entry.id],patch:{enabled:false}}));})));rows.append(line);
  }
  for(const key of ignored.filter(k=>!found.has(k))){const line=document.createElement('div');line.className='censor-hit';line.append(text('span',key+' · ignored'),button('Restore',()=>{ignored=ignored.filter(t=>t!==key);changed();paint();}));rows.append(line);}
  hits.replaceChildren(rows);status.textContent=found.size?found.size+' matching words or phrases':'No matching censorship terms';
 }
 async function mutate(fn){if(busy)return;busy=true;try{await fn();paint();}catch(e){status.textContent=e.message;toast(e.message);}finally{busy=false;}}
 panel.querySelector('[data-select]').onclick=()=>{term.value=input.value.slice(input.selectionStart,input.selectionEnd);};
 for(const b of panel.querySelectorAll('[data-add]'))b.onclick=()=>mutate(async()=>{await classifyLyricPhrase(api,term.value,b.dataset.add);term.value='';});
 input.addEventListener('input',paint);input.addEventListener('scroll',sync);window.addEventListener('gbr:censorship',paint);if(globalThis.ResizeObserver)new ResizeObserver(sync).observe(input);
 return {ignores:()=>[...ignored],setIgnores:value=>{ignored=[...value];paint();},refresh:async()=>{try{await loadDictionary(api,!loaded);loaded=true;paint();}catch(e){status.textContent=e.message;}}};
}
