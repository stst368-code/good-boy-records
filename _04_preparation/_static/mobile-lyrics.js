// A focused view of the existing editor, not a second project or audio player.
export function createMobileLyrics({root,getProject,getWords,getSelection,isPlaying,getTime,focus,layout,select,playLine}){
 const doc=root.ownerDocument,query=selector=>root.querySelector(selector);
 const media=matchMedia('(max-width:760px), (pointer:coarse) and (max-width:1079px)');
 let workspace=null,index=0,all=false,mode='lyrics',signature='',currentIds=[],lastSelection=null;
 const controls=doc.createElement('section');controls.className='song-mobile-navigation';controls.setAttribute('aria-label','Mobile lyric editing');
 controls.innerHTML=`<div class="song-mobile-modes" role="group" aria-label="Editor view"><button id="songMobileLyrics" type="button" aria-pressed="true">Lyrics</button><button id="songMobileTimeline" type="button" aria-pressed="false">Full timeline</button></div><div class="song-mobile-lines"><button id="songPreviousLine" type="button" aria-label="Previous lyric line">‹</button><output id="songMobileLine" aria-live="polite"></output><button id="songNextLine" type="button" aria-label="Next lyric line">›</button><button id="songMobileBrowse" type="button" aria-pressed="false">All lines</button></div>`;
 const actions=doc.createElement('div');actions.className='song-mobile-word-actions';actions.setAttribute('role','group');actions.setAttribute('aria-label','Lyric line controls');
 actions.innerHTML='<button id="songMobilePlayLine" type="button">▶ Play line</button><button id="songMobileEarlier" type="button" aria-label="Move selected words earlier by 50 milliseconds">−50ms</button><button id="songMobileLater" type="button" aria-label="Move selected words later by 50 milliseconds">+50ms</button><button id="songMobileEdit" type="button">Edit word</button>';
 const transport=doc.createElement('div');transport.className='song-mobile-transport';transport.setAttribute('role','group');transport.setAttribute('aria-label','Playback and save');
 const moved=[],metadata=[];
 const focused=()=>media.matches&&mode==='lyrics';
 const lines=()=>[...query('#songLyricText').children];
 function occurrences(line){
  const ids=new Set([...line?.querySelectorAll('[data-source-word]')||[]].map(b=>b.dataset.sourceWord));
  const words=getWords().filter(w=>ids.has(w.source_id));
  // A source word can occur in repeated music sections. Edit the occurrence
  // nearest the current playhead rather than zooming out across every repeat.
  const nearest=words.reduce((best,w)=>!best||Math.abs(w.start-getTime())<Math.abs(best.start-getTime())?w:best,null);
  return nearest?words.filter(w=>w.segment_id===nearest.segment_id):[];
 }
 function show(next,refocus=true){
  const items=lines();index=Math.max(0,Math.min(next,items.length-1));
  const line=items[index],words=occurrences(line);
  currentIds=words.map(w=>w.source_id);
  for(const [i,node] of items.entries())node.classList.toggle('mobile-current-line',i===index);
  const backing=words.length&&words.every(w=>w.backing),mixed=words.some(w=>w.backing)&&!backing;
  query('#songMobileLine').textContent=items.length?`Line ${index+1} / ${items.length} · ${mixed?'Lead + backing':backing?'Backing':'Lead'}`:'No timed lyrics yet';
  query('#songPreviousLine').disabled=!index;query('#songNextLine').disabled=index>=items.length-1;
  query('#songMobilePlayLine').disabled=!words.length;
  if(refocus&&focused()&&words.length)focus(words);
 }
 function browse(value){
  all=value;root.classList.toggle('song-mobile-browse',all);query('#songMobileBrowse').setAttribute('aria-pressed',String(all));
  query('#songMobileBrowse').textContent=all?'Current line':'All lines';
 }
 function apply(){
  if(!workspace)return;
  const active=media.matches,compact=focused();root.classList.toggle('song-mobile-active',active);root.classList.toggle('song-mobile-focus',compact);
  controls.hidden=!active;actions.hidden=!compact;transport.hidden=!active;
  for(const [node,placeholder] of moved){if(active)transport.append(node);else placeholder.after(node);}
  for(const [node,placeholder] of metadata){if(active)query('#workbenchPane-details').prepend(node);else placeholder.after(node);}
  if(compact){workspace.dock.before(workspace.rail);workspace.rail.append(actions);query('#songTouchMode').value='edit';}
  else workspace.stage.before(workspace.rail);
  layout(compact);show(index,compact);
  fitTransport();
 }
 function fitTransport(){
  // Mobile keyboards can shrink only the visual viewport. Keep playback above
  // the keyboard while entering a word instead of fixing it behind the keys.
  const viewport=globalThis.visualViewport;
  transport.style.bottom=Math.max(0,viewport?innerHeight-viewport.height-viewport.offsetTop:0)+'px';
 }
 function setMode(value){
  mode=value;for(const [id,name] of [['songMobileLyrics','lyrics'],['songMobileTimeline','timeline']])query('#'+id).setAttribute('aria-pressed',String(mode===name));
  apply();
 }
 controls.querySelector('#songMobileLyrics').onclick=()=>setMode('lyrics');
 controls.querySelector('#songMobileTimeline').onclick=()=>setMode('timeline');
 for(const [id,delta] of [['songPreviousLine',-1],['songNextLine',1]])controls.querySelector('#'+id).onclick=()=>{
  show(index+delta);const word=occurrences(lines()[index])[0];if(word)select(word);browse(false);
 };
 controls.querySelector('#songMobileBrowse').onclick=()=>browse(!all);
 actions.querySelector('#songMobilePlayLine').onclick=()=>playLine(occurrences(lines()[index]));
 for(const [id,target] of [['songMobileEarlier','songTouchLeft'],['songMobileLater','songTouchRight'],['songMobileEdit','songTouchEdit']])actions.querySelector('#'+id).onclick=()=>query('#'+target).click();
 media.addEventListener('change',apply);
 globalThis.visualViewport?.addEventListener('resize',fitTransport);
 globalThis.visualViewport?.addEventListener('scroll',fitTransport);
 return {
  mount(value){
   workspace=value;workspace.stage.prepend(controls);workspace.rail.append(actions);query('#prepWorkspace').append(transport);
   for(const node of [query('#songPlay'),query('#songFollow'),query('#songBack'),query('#songClock'),query('#songSpeed').closest('label'),query('#songSave')]){
    const placeholder=doc.createComment('desktop control');node.before(placeholder);moved.push([node,placeholder]);
   }
   for(const node of [query('.song-heading .recording-display-form'),query('.song-heading .prep-header-actions')].filter(Boolean)){
    const placeholder=doc.createComment('desktop recording details');node.before(placeholder);metadata.push([node,placeholder]);
   }
   apply();
   root.addEventListener('preppanechange',event=>{
    if(!media.matches)return;
    if(event.detail==='lyrics')setMode('lyrics');
    else if(['sounds','effects','video'].includes(event.detail))setMode('timeline');
   });
  },
  refresh(){
   if(!workspace||!focused())return;
   const key=JSON.stringify(getProject()?.words.map(w=>[w.id,w.text,w.line,w.backing,w.omitted]));
   if(key!==signature){signature=key;lastSelection=null;show(index);}
   const selected=getSelection();
   if(selected&&selected!==lastSelection){
    lastSelection=selected;const next=lines().findIndex(line=>[...line.querySelectorAll('[data-source-word]')].some(b=>b.dataset.sourceWord===selected));
    if(next>=0&&next!==index)show(next);
   }
  },
  tick(){
   if(!focused()||!isPlaying()||query('#songFollow')?.getAttribute('aria-pressed')!=='true')return;
   const time=getTime(),active=getWords().find(w=>time>=w.start&&time<w.end&&!w.backing)||getWords().find(w=>time>=w.start&&time<w.end);
   if(!active||currentIds.includes(active.source_id))return;
   const next=lines().findIndex(line=>[...line.querySelectorAll('[data-source-word]')].some(b=>b.dataset.sourceWord===active.source_id));
   if(next>=0)show(next);
  },
  focusSelection(id){
   if(!focused())return;
   lastSelection=id;const next=lines().findIndex(line=>[...line.querySelectorAll('[data-source-word]')].some(b=>b.dataset.sourceWord===id));
   if(next>=0)show(next);
  },
  close(){media.removeEventListener('change',apply);globalThis.visualViewport?.removeEventListener('resize',fitTransport);globalThis.visualViewport?.removeEventListener('scroll',fitTransport);}
 };
}
