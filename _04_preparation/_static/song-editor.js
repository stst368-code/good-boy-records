import {uid,clone,size,spans,duration,sounds,words,warp,split,insertGap,gesture,duplicate,remove,move} from './song-model.js';
import {createSongPreview} from './song-preview.js';
import {createMobileLyrics} from './mobile-lyrics.js';
import {createSongPlayer} from './song-player.js';
import {loadDictionary,wordCensorship,currentDictionary,classifyLyricPhrase} from '/static/censorship-client.js';
import {snapWordTiming} from './waveform-tools.js';
import {recordingNameControl} from '/static/studio-ui.js';
import {shiftWordTiming} from './timeline.js';
import {sourceTime,selectedWords,censorPhrase,checked,nudgeWords,resizeWords,packWords,pauseWord,wordParts,movePartBoundary,insertWords,copyWords,pasteWords,followStart,lyricBlocks,editLyricBlocks,fitWordEnd} from './lyric-tools.js';
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const stamp=seconds=>`${Math.floor(Math.max(0,seconds)/60)}:${(Math.max(0,seconds)%60).toFixed(2).padStart(5,'0')}`;
const clamp=(value,low,high)=>Math.max(low,Math.min(high,value));
let lyricClipboard=null;
const clipboardType='application/x-gbr-lyrics+json';
const clipboardText=clip=>clip.words.map(w=>w.text).join(' ');

export function initSongEditor({root,api,toast,getMix,setMix,getArtwork,setArtwork,getStems}){
 let timelineHeight=580,leadTop=220,backingTop=350,lyricBottom=474,wordHeight=48,mobileFocus=false,mobile=null;
 const host=globalThis.document.createElement('section');host.className='song-editor prep-card';host.setAttribute('aria-label','Song timeline editor');
 host.innerHTML=`
 <header class="song-heading"><div><span class="song-eyebrow">SONG STUDIO</span><h2 id="songTitle">Your song, one timeline</h2></div><div class="song-save"><span id="songSaveState" role="status">Loading…</span><button id="songUndo" class="secondary" title="Undo · Ctrl Z">↶</button><button id="songRedo" class="secondary" title="Redo · Ctrl Shift Z">↷</button><button id="songSave">Save version</button></div></header>
 <div class="song-transport"><button id="songPlay" class="song-play" aria-label="Play song">▶ Play</button><button id="songBack" class="secondary" aria-label="Back two seconds">−2s</button><output id="songClock">0:00 / 0:00</output><label>Listen to<select id="songListen"><option value="draft">Arrangement · edits + clips</option><option value="processed" disabled>Processed preview</option></select></label><label class="prep-checkbox"><input id="songLoop" type="checkbox">Loop range</label><label>Speed<select id="songSpeed"><option value=".25">0.25×</option><option value=".5">0.5×</option><option value=".75">0.75×</option><option value="1" selected>1×</option></select></label><div class="song-zoom"><button id="songZoomOut" class="secondary" aria-label="Zoom out">−</button><output id="songZoomLabel">Fit</output><button id="songZoomIn" class="secondary" aria-label="Zoom in">+</button><button id="songFit" class="secondary">Fit</button></div></div>
 <div id="songEditingTools" class="song-tools" role="toolbar" aria-label="Song editing tools"><button id="songSplit" class="secondary">Split at playhead</button><button id="songBreak" class="secondary">＋ Silence</button><button id="songNeedle" class="secondary">Needle break</button><label>Selected range<select id="songGesture"><option value="">Record gesture…</option><option value="scratch">Vinyl scratch</option><option value="stop">Record stop</option><option value="start">Record start</option><option value="stutter">Stutter / repeat</option><option value="reverse">Reverse</option><option value="mute">Mute music</option><option value="normal">Normal playback</option></select></label><button id="songAddLight" class="secondary">＋ Light cue</button></div>
 <div class="song-touch-tools" role="group" aria-label="Touch timeline controls"><label>Touch tool<select id="songTouchMode"><option value="edit">Edit / move</option><option value="pan">Pan</option><option value="range">Select range</option><option value="select">Select words</option></select></label><button id="songTouchEdit" type="button" class="secondary">Edit word</button><button id="songTouchLeft" type="button" class="secondary" aria-label="Nudge selected words earlier by 50 milliseconds">−50ms</button><button id="songTouchRight" type="button" class="secondary" aria-label="Nudge selected words later by 50 milliseconds">＋50ms</button><button id="songTouchInspector" type="button" class="secondary">Selection ↓</button><p id="songTouchHint">Drag words to move them. Pinch to zoom. Drag empty space to pan.</p></div>
 <div class="song-canvas-wrap"><canvas id="songTimeline" height="580" tabindex="0" role="application" aria-label="Song timeline. Click a line marker to select its display block. Drag words or edges to adjust timing. Ctrl-drag snaps to nearby waveform attacks and quiet boundaries. Alt-drag trims a neighbour. Ctrl-click adds words; Shift-click selects a range. Double-click a word to extend and edit it; double-click empty lyric space to add words."></canvas><textarea id="songInlineWords" rows="2" hidden spellcheck="false" aria-label="Edit timeline lyrics" placeholder="Type lyrics · Enter to save · Escape to cancel"></textarea></div>
 <div class="song-word-ribbon" id="songWordRibbon" role="group" aria-label="Readable timeline lyrics"></div>
 <div class="song-view"><input id="songScroll" type="range" min="0" max="0" step=".01" value="0" aria-label="Timeline view start"><label>Range<input id="songRangeStart" type="number" step=".01" min="0" value="0" aria-label="Range start in seconds"></label><span>→</span><input id="songRangeEnd" type="number" step=".01" min="0" value="0" aria-label="Range end in seconds"><button id="songSelection" class="secondary">Play range</button></div>
 <p id="songHint" class="song-hint">Drag the ruler to select a range. Music sections carry their lyrics and attached clips when moved.</p>
 <div class="song-bottom"><section class="song-library" aria-label="Reusable sound library"><div class="song-library-heading"><h3>Sound library <span id="songSoundCount"></span></h3><label class="song-import">＋ Import audio<input id="songImport" type="file" accept="audio/*,.wav,.flac,.mp3,.ogg,.m4a,.aiff" multiple></label></div><input id="songSoundSearch" type="search" placeholder="Search your sounds…" aria-label="Search sound library"><p class="song-hint" id="songImportStatus" role="status">Drop clips onto the timeline, or add at the playhead. Imports stay in your library.</p><div id="songSoundList"></div></section><section class="song-inspector" aria-label="Selected timeline object"><h3 id="songInspectorTitle">Selection</h3><select id="songObjectPick" aria-label="Select a timeline object"></select><div id="songInspector"></div></section></div>
 <details class="song-lyrics"><summary>Lyrics · <span id="songLyricState">not approved</span></summary><div class="song-lyric-toolbar"><button id="songAlign" class="secondary">Run lyric alignment</button><button id="songRefine" class="secondary">Refine around corrections</button><button id="songLoadAlignment" class="secondary">Load latest alignment</button><button id="songAddWords" class="secondary">＋ Words at playhead</button><button id="songCopyWords" class="secondary" title="Copy selected lyrics · Ctrl+C">Copy lyrics</button><button id="songPasteWords" class="secondary" title="Paste at the playhead · Ctrl+V; overlapping words move right">Paste lyrics</button><output id="songClipboardStatus" role="status"></output><button id="songApprove">Approve lyrics</button><label>Languages<input id="songLanguage" maxlength="500" value="en" placeholder="en, ro"></label><label>Light sensitivity<input id="songSensitivity" type="number" min=".25" max="3" step=".05" value="1"></label><output id="songAlignmentStatus" role="status"></output></div><div id="songLyricText"></div><p class="song-hint">Click a line marker to select the display block. Split or join lines in Selection. Commas, full stops, ! and ? end a display line; the player hides commas and full stops. Backing vocals are italic. Ctrl-click words to add to a selection; Shift-click selects first to last. ← / → nudges, Shift nudges further, Alt resizes. Space pauses and selects a nearby word. Checked timings stay fixed during refinement. Language markers: {en}, {ro}.</p></details>
 <footer class="song-render"><div><strong>Ready to hear the full mix?</strong><p class="song-hint">Draft playback auditions edits and clips. Render to hear mastering effects and automation.</p></div><button id="songPreview">Render range preview</button><button id="songMaster" class="primary">Render master</button><select id="songMasterChoice" aria-label="Release master"><option value="">Choose release master…</option></select><output id="songRenderState" role="status"></output></footer>
 <details class="song-versions"><summary>Saved versions</summary><div class="prep-actions"><select id="songVersions" aria-label="Saved song version"></select><button id="songRestore" class="secondary">Restore as draft</button><button id="songReload" class="secondary">Reload latest saved</button></div></details>`;
 root.querySelector('#prepWorkspace').prepend(host);
 const q=id=>root.querySelector('#'+id),canvas=q('songTimeline'),ctx=canvas.getContext('2d');
 canvas.dataset.logicalHeight=timelineHeight;
 const snapStatus=globalThis.document.createElement('output');snapStatus.id='songSnapStatus';snapStatus.textContent='Ctrl-drag · snap to waveform';q('songScroll').parentElement.append(snapStatus);
 const recordingName=recordingNameControl({root:host.querySelector('.song-heading'),api,toast});
 let gid='',data=null,document=null,row=null,wave=null,library=[],selected=null,revision=null,dirty=false,canvasOnscreen=true;
 let viewStart=0,viewSpan=1,range={start:0,end:0},undo=[],redo=[],hits=[],drag=null,ticket=0,frame=null,lastDraw=0;
 let sourceChanged=async()=>{},releaseMaster='',renderPending='',renderBusy=false;
 let restoreMix=false,knownVersions='',alignmentId='',lyricProjection=[],lastPreview='',masterSignature='';
 let alignmentLoading=false,alignmentSequence=0,alignmentFailure=null,requestedAlignment=null;
 let processingItems=new Map();
 let wordSelection=new Set(),wordAnchor=null,inlineEdit=null,ribbonSignature='';
 let wordClick=null;
 let railSignature='',railButtons=new Map(),railPlaying=new Set();
 const sessionDrafts=new Map();
 let censorAnnotations=new Map();
 let censorSaving=false;
 const refreshCensor=()=>{censorAnnotations=document?wordCensorship(document.words)||new Map():new Map();};
 globalThis.addEventListener('gbr:censorship',()=>{if(document){refreshCensor();inspect();draw();}});
 loadDictionary(api).catch(error=>toast(error.message));
 let loadingProject=false,localDraftStored=true;
 const endpoint=(suffix='')=>'/preparation/projects/'+encodeURIComponent(gid)+suffix;
 const sourceUrl=()=>'/api/preparation/audio/'+encodeURIComponent(gid)+(data?.source_artifact_id?'?'+new URLSearchParams({artifact:data.source_artifact_id}):'');
 const player=createSongPlayer({getProject:()=>document,sourceUrl,toast,onTick:()=>clock()});
 const preview=createSongPreview({host,getWords:()=>lyricProjection,getTime:()=>player.time(),getDuration:()=>duration(document),getMetadata:()=>row});
 const follow=globalThis.document.createElement('button');follow.id='songFollow';follow.className='secondary';follow.textContent='Follow';follow.setAttribute('aria-label','Follow playhead');follow.setAttribute('aria-pressed','true');follow.title='Move the timeline with the playhead';q('songPlay').after(follow);
 try{follow.setAttribute('aria-pressed',String(localStorage.getItem('gbr-song-follow')!=='false'));}catch{}
 follow.onclick=()=>{const enabled=follow.getAttribute('aria-pressed')!=='true';follow.setAttribute('aria-pressed',String(enabled));try{localStorage.setItem('gbr-song-follow',String(enabled));}catch{}if(enabled&&document){viewStart=followStart(player.time(),viewStart,viewSpan,duration(document));rangeInputs();draw();}};
 const touchMode=q('songTouchMode');
 const toolToggle=globalThis.document.createElement('button');toolToggle.id='songToolsToggle';toolToggle.type='button';toolToggle.className='secondary';toolToggle.textContent='Editing tools';toolToggle.setAttribute('aria-controls','songEditingTools');toolToggle.setAttribute('aria-expanded','false');q('songPlay').parentElement.append(toolToggle);
 toolToggle.onclick=()=>{const open=toolToggle.getAttribute('aria-expanded')!=='true';toolToggle.setAttribute('aria-expanded',String(open));host.dataset.toolsOpen=String(open);};
 touchMode.onchange=()=>{q('songTouchHint').textContent={edit:'Drag words to move them. Pinch to zoom. Drag empty space to pan.',pan:'Drag to pan without moving words. Pinch to zoom.',range:'Drag across the timeline to select a range or a group of words.',select:'Tap words to add or remove them from the selection.'}[touchMode.value];};
 const selectionEvent=event=>touchMode.value==='select'&&touchMode.offsetParent!==null?{shiftKey:event.shiftKey,ctrlKey:true,metaKey:event.metaKey}:event;
 q('songTouchEdit').onclick=()=>{if(selected?.kind==='word')openWordEntry(wordOccurrence(selected.id));else openWordEntry(null,player.time());};
 for(const [id,delta] of [['songTouchLeft',-.05],['songTouchRight',.05]])q(id).onclick=()=>mutate(()=>nudgeWords(document,wordIds(),delta,data.source_duration));
 q('songTouchInspector').onclick=()=>q('songInspectorTitle').scrollIntoView({block:'center',behavior:globalThis.matchMedia('(prefers-reduced-motion:reduce)').matches?'instant':'smooth'});
 const pointers=new Map();let pinch=null;
 const audition=new Audio();audition.preload='none';
 function resetPlayback(close=false){
  if(close)player.close();else player.reset();
  audition.pause();lastPreview='';q('songListen').value='draft';q('songListen').options[1].disabled=true;
  q('songLoop').checked=false;q('songSpeed').value='1';
 }
 const guard=fn=>async(...args)=>{try{await fn(...args);}catch(error){toast(error.message);q('songSaveState').textContent=error.message;}};
 const snapshot=()=>clone(document);
 function cache(){
  if(!gid||!document||!data||loadingProject)return;
  const draft={revision_id:revision,source_sha256:data.source_sha256,project:clone(document),dirty,
   undo:undo.slice(),redo:redo.slice(),viewStart,viewSpan,range:{...range},releaseMaster};
  sessionDrafts.set(gid,draft);
  try{
   if(dirty)localStorage.setItem('gbr-song-draft:'+gid,JSON.stringify({revision_id:revision,source_sha256:data.source_sha256,project:document,dirty:true}));
   else localStorage.removeItem('gbr-song-draft:'+gid);
   localDraftStored=true;
  }catch{localDraftStored=false;}
 }
 function equivalentDraft(left,right){
  // Unsaved originals get a fresh section UUID from the server. Ignore only
  // those object identities and mix schema bookkeeping when reading old drafts.
  const normalize=value=>{
   const result=clone(value),ids=new Map(result.segments.map((s,i)=>[s.id,i]));
   result.segments=result.segments.map(({id,...segment})=>segment);
   result.sounds=result.sounds.map(({id,...clip})=>({...clip,segment_id:clip.segment_id==null?null:ids.get(clip.segment_id)}));
   result.lighting.cues=result.lighting.cues.map(cue=>({...cue,segment_id:cue.segment_id==null?null:ids.get(cue.segment_id)}));
   delete result.mix.version;result.mix.effects||=[];result.stem_task_id||=null;
   const ordered=v=>Array.isArray(v)?v.map(ordered):v&&typeof v==='object'?Object.fromEntries(Object.keys(v).sort().map(k=>[k,ordered(v[k])])):v;
   return JSON.stringify(ordered(result));
  };
  return normalize(left)===normalize(right);
 }
 function state(){
  q('songSaveState').textContent=dirty?(localDraftStored?'Unsaved edits · local draft':'Unsaved edits · kept in this session; save a version'):revision?'Saved · '+revision.slice(0,8):'Original audio · ready to edit';
  q('songUndo').disabled=!undo.length;q('songRedo').disabled=!redo.length;q('songSave').disabled=renderBusy||(!dirty&&!!revision);
  q('songLyricState').textContent=document?.approved?'approved':'not approved';q('songApprove').textContent=document?.approved?'Lyrics approved ✓':'Approve lyrics';q('songApprove').setAttribute('aria-pressed',String(Boolean(document?.approved)));
 }
 function changed(before){
  if(JSON.stringify(before)===JSON.stringify(document))return;
  undo.push(before);if(undo.length>60)undo.shift();redo=[];dirty=true;
  const musicChanged=JSON.stringify([before.segments,before.sounds])!==JSON.stringify([document.segments,document.sounds]);
  const audioChanged=musicChanged||JSON.stringify(before.mix)!==JSON.stringify(document.mix)||before.stem_task_id!==document.stem_task_id;
  if(audioChanged){player.invalidate(musicChanged);q('songListen').value='draft';q('songListen').options[1].disabled=true;lastPreview='';}
  lyricProjection=words(document);viewSpan=Math.min(Math.max(.25,viewSpan),duration(document));viewStart=clamp(viewStart,0,Math.max(0,duration(document)-viewSpan));
  range.start=clamp(range.start,0,duration(document));range.end=clamp(range.end,range.start,duration(document));
  rangeInputs();cache();state();draw();inspect();lyricText();renders();
 }
 function mutate(fn){if(!document)return;const before=snapshot();try{fn();changed(before);}catch(error){document=before;toast(error.message);draw();inspect();}}
 function syncMix(){restoreMix=true;setMix(document.mix,document.stem_task_id);setArtwork(document.artwork_id||'');q('songLanguage').value=document.language;q('songSensitivity').value=document.lighting.sensitivity;restoreMix=false;}
 function history(backwards){
  const from=backwards?undo:redo,to=backwards?redo:undo;if(!from.length)return;
  const before=snapshot();to.push(before);document=from.pop();dirty=true;
  const musicChanged=JSON.stringify([before.segments,before.sounds])!==JSON.stringify([document.segments,document.sounds]);
  if(musicChanged||JSON.stringify(before.mix)!==JSON.stringify(document.mix)||before.stem_task_id!==document.stem_task_id){player.invalidate(musicChanged);q('songListen').value='draft';q('songListen').options[1].disabled=true;lastPreview='';}
  syncMix();lyricProjection=words(document);cache();rangeInputs();state();draw();inspect();lyricText();renders();
 }
 async function save(label='Song edit'){
  if(!document)throw Error('Choose a song first');if(renderBusy)throw Error('Wait for this version to finish saving');
  renderBusy=true;q('songSave').disabled=true;q('songSaveState').textContent='Saving song version…';
  const current=ticket,before=JSON.stringify(document);
  try{
   const saved=await api(endpoint('/song-project'),{parent_revision_id:revision,source_sha256:data.source_sha256,input_artifact_id:data.source_artifact_id||null,project:document,label});
   if(current!==ticket)return saved;data=saved;revision=saved.revision_id;
   if(JSON.stringify(document)===before){document=clone(saved.project);dirty=false;}
   if(saved.reused_master_id){releaseMaster=saved.reused_master_id;await sourceChanged(releaseMaster);}
   cache();versions(saved.versions);state();renders();return saved;
  }finally{renderBusy=false;state();renders();}
 }
 function versions(items){
  const signature=JSON.stringify(items);if(signature===knownVersions)return;knownVersions=signature;
  q('songVersions').replaceChildren(...items.map((v,i)=>new Option(`${i===0?'Latest · ':''}${new Date(v.created_at).toLocaleString()} · ${v.label||'Song edit'}`,v.id)));q('songRestore').disabled=!items.length;
 }
 window.addEventListener('gbr:cloud-saved',event=>{
  const value=event.detail;
  if(!data||value.generation_id!==gid||value.result.source_sha256!==data.source_sha256)return;
  if(revision!==value.parent_revision_id&&revision!==value.result.revision_id)return;
  const unchanged=JSON.stringify(document)===JSON.stringify(value.submitted);
  data=value.result;revision=data.revision_id;
  if(unchanged){document=clone(data.project);dirty=false;}else dirty=true;
  lyricProjection=words(document);cache();versions(data.versions);state();draw();
  if(unchanged&&!root.contains(globalThis.document.activeElement?.closest('input,textarea,select')))inspect();
  lyricText();renders();
 });
 function rangeInputs(){
  q('songRangeStart').value=range.start.toFixed(2);q('songRangeEnd').value=range.end.toFixed(2);q('songScroll').max=Math.max(0,duration(document)-viewSpan);q('songScroll').value=viewStart;q('songZoomLabel').value=viewSpan>=duration(document)-.01?'Fit':stamp(viewSpan);
 }
 const X=time=>90+(time-viewStart)/viewSpan*(canvas.clientWidth-100);
 const T=x=>clamp(viewStart+(x-90)/(canvas.clientWidth-100)*viewSpan,0,duration(document));
 function label(text,x,y,maxWidth,color='#dce5eb'){if(maxWidth<=0)return;ctx.fillStyle=color;ctx.fillText(text,x,y,maxWidth);}
 function box(x,y,w,h,fill,stroke,object){
  if(x+w<90||x>canvas.clientWidth-10)return;const left=Math.max(90,x),right=Math.min(canvas.clientWidth-10,x+w);
  ctx.fillStyle=fill;ctx.fillRect(left,y,Math.max(1,right-left),h);ctx.strokeStyle=stroke;ctx.strokeRect(left+.5,y+.5,Math.max(1,right-left)-1,h-1);
  if(object)hits.push({x:left,y,w:Math.max(5,right-left),h,...object});
 }
 function draw(){
  if(!document||!canvas.clientWidth)return;
  const dpr=Math.min(2,window.devicePixelRatio||1),w=canvas.clientWidth,h=timelineHeight;
  if(canvas.width!==Math.round(w*dpr)||canvas.height!==h*dpr){canvas.width=Math.round(w*dpr);canvas.height=h*dpr;}
  ctx.setTransform(dpr,0,0,dpr,0,0);ctx.clearRect(0,0,w,h);ctx.fillStyle='#0a1118';ctx.fillRect(0,0,w,h);hits=[];ctx.font='11px ui-monospace,monospace';
  const lanes=mobileFocus?[['MUSIC',32,70],['LEAD',leadTop,90],['BACKING',backingTop,90]]:[['MUSIC',32,116],['SOUNDS',153,61],['LEAD',leadTop,124],['BACKING',backingTop,124],['EFFECTS',480,42],['LIGHTS',532,38]];
  for(const [text,y,height] of lanes){
   ctx.fillStyle='#0d1822';ctx.fillRect(0,y,w,height);if(text!=='LEAD'&&text!=='BACKING')label(text,10,y+20,75,'#8ba3b6');
  }
  ctx.save();ctx.beginPath();ctx.rect(90,0,w-100,h);ctx.clip();
  const divisions=Math.max(2,Math.min(6,Math.floor((w-100)/92)));
  for(let i=0;i<=divisions;i++){const x=90+(w-100)*i/divisions;ctx.strokeStyle='#22313c';ctx.beginPath();ctx.moveTo(x,25);ctx.lineTo(x,h);ctx.stroke();label(stamp(viewStart+viewSpan*i/divisions),x+4,18,75,'#8ba3b6');}
  for(const segment of spans(document)){
   if(segment.until<viewStart||segment.at>viewStart+viewSpan)continue;
   const left=X(segment.at),width=X(segment.until)-left,chosen=selected?.kind==='music'&&selected.id===segment.id;
   box(left,37,width,mobileFocus?60:105,segment.kind==='gap'?'#1c2730':'#203844',chosen?'#f0bd67':'#395763',{kind:'music',id:segment.id});
   if(segment.kind==='audio'&&segment.mode!=='mute'&&wave){
    const pieces=warp(segment);ctx.strokeStyle='#78c4c6';ctx.beginPath();
    for(let x=Math.max(90,Math.ceil(left));x<Math.min(w-10,left+width);x++){
     const local=T(x)-segment.at,piece=pieces.find(p=>local>=p[0]&&local<=p[1]);if(!piece)continue;
     const source=piece[2]+(local-piece[0])/(piece[1]-piece[0])*(piece[3]-piece[2]),index=clamp(Math.floor(source/(wave.peak_step||data.source_duration/wave.peaks.length)),0,wave.peaks.length-1);
     const peak=wave.peaks[index]?.[0]||[0,0],mid=mobileFocus?68:93,amplitude=mobileFocus?24:40;ctx.moveTo(x,mid+peak[0]*amplitude);ctx.lineTo(x,mid+peak[1]*amplitude);
    }ctx.stroke();
   }
   label(segment.kind==='gap'?(segment.label||'Silence'):(segment.label||'Music')+(segment.mode!=='normal'?' · '+segment.mode:''),Math.max(94,left+8),56,width-12,chosen?'#f4c77d':'#d3e5eb');
   if(width>65&&!mobileFocus)label(stamp(size(segment)),Math.max(94,left+8),133,width-12,'#839baa');
  }
  let soundLane=0;for(const sound of mobileFocus?[]:sounds(document)){
   const x=X(sound.position),width=X(sound.position+sound.duration)-x,y=158+(soundLane++%2)*25;
   box(x,y,width,23,'#3c3150',selected?.id===sound.id?'#f0bd67':'#8b6dab',{kind:'sound',id:sound.id});label(sound.label||'Sound',Math.max(93,x+5),y+15,width-8,'#e3c8f4');
  }
  let dragGuide=null;
  const guidedWord=drag?.mode==='word'&&!drag.touchSelect&&drag.wordSegment?.mode==='normal'?wordOccurrence(drag.hit.id):null;
  for(const [backing,base] of [[false,leadTop],[true,backingTop]]){
   for(const [index,block] of lyricBlocks(lyricProjection.filter(w=>Boolean(w.backing)===backing)).entries()){
    const start=block[0].start,end=Math.max(...block.map(w=>w.end)),x=X(start),right=X(end);
    box(x,base-2,right-x,16,'#243c4a','#698da1',{kind:'block',id:block[0].id});
    ctx.font='11px system-ui';label('↳ '+(index+1)+' · '+block.map(w=>w.text).join(' '),Math.max(94,x+3),base+10,right-Math.max(94,x+3)-2,'#a9c8d9');
   }
   const occupied=[-Infinity,-Infinity];
   for(const word of lyricProjection.filter(w=>Boolean(w.backing)===backing)){
    if(word.end<viewStart||word.start>viewStart+viewSpan)continue;
    const x=X(word.start),right=X(word.end),index=occupied.findIndex(end=>end<=x+.01),lane=index<0?0:index;occupied[lane]=right;
    const y=base+18+(mobileFocus?0:lane*50),width=Math.max(3,right-x),chosen=wordSelection.has(word.source_id),playing=player.time()>=word.start&&player.time()<word.end;
    if(word===guidedWord)dragGuide={x,y};
    box(x,y,width,wordHeight,playing?'#8c6a2c':backing?'#3e3154':word.confirmed?'#214536':'#4e4128',chosen?'#ffd079':censorAnnotations.get(word.source_id||word.id)?.modes.length?'#c87566':'#6b6653',{kind:'word',id:word.id,left:x,right});
    if(width>=18){
     ctx.fillStyle=chosen?'#ffd07966':'#d2c4a333';
     for(const edge of [x+1,right-10]){ctx.fillRect(edge,y+wordHeight-9,9,8);ctx.fillStyle=chosen?'#ffe3af':'#d4cab6';ctx.fillRect(edge+4,y+wordHeight-7,1,4);ctx.fillStyle=chosen?'#ffd07966':'#d2c4a333';}
    }
    if(width>18){
     const inset=4;
     ctx.save();ctx.beginPath();ctx.rect(Math.max(91,x+inset),y,Math.max(0,Math.min(right-inset,w-10)-Math.max(91,x+inset)),wordHeight);ctx.clip();
     ctx.font=(backing?'italic ':'')+'16px system-ui,sans-serif';ctx.fillStyle='#f7efdd';ctx.fillText(word.text,Math.max(93,x+inset),y+22);ctx.restore();
    }
    if(word.parts?.length>1&&word.parts.map(p=>p.text).join('')===word.text){
     const section=spans(document).find(s=>s.id===word.segment_id),editable=section?.mode==='normal';
     word.parts.forEach((part,i)=>{
      const left=x+(right-x)*part.start,end=x+(right-x)*part.end,top=y+wordHeight-17;
      ctx.fillStyle=i%2?'#5d9fa65c':'#cfa96e4d';ctx.fillRect(left,top,Math.max(0,end-left),16);
      ctx.font='10px system-ui';label(part.text,left+3,top+12,end-left-5,'#e9e5d9');
      if(i===word.parts.length-1||!editable||end<90||end>canvas.clientWidth-10)return;
      ctx.fillStyle='#8ae5d7';ctx.fillRect(end-1,top,2,17);ctx.beginPath();ctx.moveTo(end-4,top);ctx.lineTo(end+4,top);ctx.lineTo(end,top+5);ctx.fill();
      hits.push({kind:'part',id:word.id,index:i,x:end-6,y:top-2,w:12,h:19});
     });
    }
   }
  }
  for(const [index,effect] of (mobileFocus?[]:document.mix.effects||[]).entries()){
   if(effect.bypassed)continue;const start=effect.range?.start||0,end=effect.range?.end||duration(document),left=X(start),right=X(end),y=485+(index%2)*16;
   box(left,y,right-left,14,'#243b3b','#467476',{kind:'effect',id:index});label(effect.preset.replaceAll('_',' '),Math.max(94,left+4),y+10,right-left-8,'#b6d7d0');
   if(effect.automation?.length){ctx.strokeStyle='#b4e4c0';ctx.beginPath();effect.automation.forEach((p,i)=>{const x=X(p.time),py=y+13-p.value/100*12;i?ctx.lineTo(x,py):ctx.moveTo(x,py);});ctx.stroke();}
  }
  const offsets=new Map(spans(document).map(s=>[s.id,s.at]));
  if(!mobileFocus)document.lighting.cues.forEach((cue,index)=>{const at=cue.segment_id?(offsets.get(cue.segment_id)||0)+cue.offset:cue.at;box(X(at),539,X(at+cue.duration)-X(at),23,'#3c3924','#9e9255',{kind:'light',id:index});label('✦ '+(cue.label||'Cue'),X(at)+4,555,X(at+cue.duration)-X(at)-8,'#f2d88b');});
  if(range.end>range.start){ctx.fillStyle='#e5b56513';ctx.fillRect(X(range.start),25,X(range.end)-X(range.start),h-25);ctx.strokeStyle='#c79e5b';ctx.strokeRect(X(range.start),25,X(range.end)-X(range.start),h-25);}
  if(dragGuide){ctx.save();ctx.strokeStyle='#ffd079';ctx.lineWidth=1;ctx.beginPath();ctx.moveTo(dragGuide.x,dragGuide.y);ctx.lineTo(dragGuide.x,32);ctx.stroke();ctx.restore();}
  if(drag?.snap){const x=X(drag.snap.timeline);ctx.save();ctx.strokeStyle='#80e3d4';ctx.setLineDash([4,3]);ctx.beginPath();ctx.moveTo(x,26);ctx.lineTo(x,h);ctx.stroke();ctx.restore();label('Snap '+stamp(drag.snap.timeline),Math.min(w-110,Math.max(94,x+5)),34,105,'#a5f5e9');}
  const playhead=X(player.time());ctx.strokeStyle='#f9ebd1';ctx.lineWidth=1.5;ctx.beginPath();ctx.moveTo(playhead,24);ctx.lineTo(playhead,h);ctx.stroke();ctx.lineWidth=1;ctx.restore();ribbon();preview.update();railPlayback();
 }
 function clock(){if(player.active()&&!frame&&!root.hidden&&!globalThis.document.hidden)frame=requestAnimationFrame(tick);q('songClock').dataset.time=String(player.time());q('songClock').value=stamp(player.time())+' / '+stamp(duration(document));q('songPlay').textContent=player.active()?'Ⅱ Pause':'▶ Play';q('songPlay').setAttribute('aria-label',player.active()?'Pause song':'Play song');}
 function tick(time){
  frame=null;if(root.hidden||globalThis.document.hidden)return;
  if(time-lastDraw>45){lastDraw=time;mobile?.tick();if(document&&player.active()&&!drag&&!inlineEdit&&follow.getAttribute('aria-pressed')==='true'){const next=followStart(player.time(),viewStart,viewSpan,duration(document));if(next!==viewStart){viewStart=next;rangeInputs();}}clock();if(canvasOnscreen)draw();else {preview.update();railPlayback();}}
  if(player.active()&&!frame)frame=requestAnimationFrame(tick);
 }
 globalThis.document.addEventListener('visibilitychange',()=>{if(globalThis.document.hidden){if(player.scrubbing())canvas.onpointercancel();}else if(!root.hidden){clock();draw();}});

 function refreshPlaybackLoop(){player.setLoop(q('songLoop').checked&&range.end>range.start?range:null);}
 const input=(label,key,value,min,max,step='.01')=>`<label>${esc(label)}<input data-key="${key}" type="number" step="${step}" min="${min}" max="${max}" value="${Number.isFinite(value)?Math.round(value*1000)/1000:value}"></label>`;
 function wordOccurrence(id){
  const visible=lyricProjection.find(w=>w.id===id);if(visible)return visible;
  const source=id?.startsWith('source_')?document.words.find(w=>w.id===id.slice(7)):null;
  return source?(lyricProjection.find(w=>w.source_id===source.id)||{...source,id:'source_'+source.id,source_id:source.id,outside:true}):null;
 }
 function wordIds(){
  if(selected?.kind!=='word')return new Set();
  if(!wordSelection.size){const word=wordOccurrence(selected.id);if(word)wordSelection.add(word.source_id);}
  return wordSelection;
 }
 function selectWord(occurrence,event={}){
  if(!occurrence)return;
  event=selectionEvent(event);
  const id=occurrence.source_id;
  if(event.shiftKey&&wordAnchor){
   const ordered=document.words.filter(w=>!w.omitted&&w.start!=null).map(w=>w.id),a=ordered.indexOf(wordAnchor),b=ordered.indexOf(id);
   if(a>=0&&b>=0)wordSelection=new Set(ordered.slice(Math.min(a,b),Math.max(a,b)+1));
   else wordSelection.add(id);
  }else if(event.ctrlKey||event.metaKey){
   if(wordSelection.has(id))wordSelection.delete(id);else wordSelection.add(id);
   if(!wordAnchor)wordAnchor=id;
  }else{if(!wordSelection.has(id))wordSelection=new Set([id]);wordAnchor=id;}
  if(wordSelection.has(id))selected={kind:'word',id:occurrence.id};
  else if(wordSelection.size)selected={kind:'word',id:'source_'+[...wordSelection][0]};
  else selected=null;
  ribbonSignature='';inspect();draw();lyricSelection();
 }
 function lyricSelection(){
  for(const button of q('songLyricText').querySelectorAll('[data-source-word]')){
   const chosen=wordSelection.has(button.dataset.sourceWord);button.classList.toggle('selected',chosen);button.setAttribute('aria-pressed',String(chosen));
  }
 }
 function railPlayback(){
  const time=player.time(),active=lyricProjection.filter(w=>time>=w.start&&time<w.end),ids=new Set(active.map(w=>w.source_id));
  for(const id of railPlaying)if(!ids.has(id)){const button=railButtons.get(id);button?.classList.remove('playing');button?.removeAttribute('aria-current');}
  for(const id of ids)if(!railPlaying.has(id)){const button=railButtons.get(id);button?.classList.add('playing');button?.setAttribute('aria-current','true');}
  if(player.active()&&follow.getAttribute('aria-pressed')==='true'&&[...ids].some(id=>!railPlaying.has(id))){
   const current=active.find(w=>!w.backing)||active[0],button=railButtons.get(current?.source_id),rail=button?.closest('.song-lyric-rail');
   if(rail&&!button.closest('p').hidden){const rect=rail.getBoundingClientRect(),b=button.getBoundingClientRect(),top=rect.top+rail.querySelector('header').offsetHeight+8;if(b.top<top)rail.scrollTop+=b.top-top;else if(b.bottom>rect.bottom-12)rail.scrollTop+=b.bottom-rect.bottom+12;}
  }
  railPlaying=ids;
 }
 function ribbon(){
  if(q('songWordRibbon').hidden)return;
  const current=lyricProjection.find(w=>player.time()>=w.start&&player.time()<w.end)||lyricProjection.find(w=>w.start>=player.time())||lyricProjection.at(-1);
  const active=!player.active()&&selected?.kind==='word'?wordOccurrence(selected.id):current;
  const group=active?.id.includes(':')?active.id.slice(0,active.id.lastIndexOf(':')):null;
  const items=active?lyricProjection.filter(w=>w.line===active.line&&(!group||w.id.slice(0,w.id.lastIndexOf(':'))===group)):[];
  const byId=new Map(items.map(w=>[w.id,w]));
  const signature=JSON.stringify([items.map(w=>[w.id,w.text,w.start,w.end,w.parts]),[...wordSelection]]);
  if(signature!==ribbonSignature){
   ribbonSignature=signature;q('songWordRibbon').innerHTML=items.map(w=>`<button type="button" class="secondary ${wordSelection.has(w.source_id)?'selected':''}" data-ribbon-word="${esc(w.id)}" style="font-style:${w.backing?'italic':'normal'}" aria-pressed="${wordSelection.has(w.source_id)}" title="${esc(stamp(w.start)+' → '+stamp(w.end)+(w.estimated?' · estimated timing':w.confirmed?' · checked':''))}">${w.parts?.length?w.parts.map((part,i)=>`<span class="song-highlight-part" data-ribbon-part="${i}">${esc(part.text)}</span>`).join(''):esc(w.text)}</button>`).join('')||'<span>Double-click the lyric lane to add words.</span>';
  }
  for(const button of q('songWordRibbon').querySelectorAll('[data-ribbon-word]')){
   const item=byId.get(button.dataset.ribbonWord),playing=item&&player.time()>=item.start&&player.time()<item.end;
   const newlyPlaying=playing&&!button.classList.contains('playing');
   button.classList.toggle('playing',Boolean(playing));if(playing)button.setAttribute('aria-current','true');else button.removeAttribute('aria-current');
   if(newlyPlaying&&player.active()&&follow.getAttribute('aria-pressed')==='true'){const strip=q('songWordRibbon');strip.scrollTo({left:button.offsetLeft-strip.offsetLeft-strip.clientWidth/2+button.offsetWidth/2,behavior:'smooth'});}
   if(item?.parts?.length)for(const piece of button.querySelectorAll('[data-ribbon-part]')){
    const part=item.parts[Number(piece.dataset.ribbonPart)],position=(player.time()-item.start)/(item.end-item.start);
    piece.style.setProperty('--part-progress',(clamp((position-part.start)/(part.end-part.start),0,1)*100).toFixed(1)+'%');
   }
  }
 }
 function selectTextWord(event,occurrence,seek=true){
  if(occurrence&&(!wordClick||wordClick.id!==occurrence.source_id||event.detail!==2))wordClick={id:occurrence.source_id,time:player.time(),stamp:performance.now()};
  event=selectionEvent(event);
  // Text/ribbon clicks choose one word; preserve a group only for a body drag.
  if(!event.ctrlKey&&!event.metaKey&&!event.shiftKey)wordSelection.clear();
  selectWord(occurrence,event);
  if(occurrence&&!event.ctrlKey&&!event.metaKey&&!event.shiftKey&&seek&&!occurrence.outside){
   player.seek(occurrence.start);viewSpan=Math.min(viewSpan,10);viewStart=clamp(occurrence.start-viewSpan/3,0,Math.max(0,duration(document)-viewSpan));
   rangeInputs();draw();
  }
  canvas.focus({preventScroll:true});
  mobile?.focusSelection(occurrence?.source_id);
 }
 q('songWordRibbon').onclick=event=>{const id=event.target.closest('[data-ribbon-word]')?.dataset.ribbonWord;if(id)selectTextWord(event,wordOccurrence(id));};
 function inspect(){
  if(!document)return;refreshCensor();const panel=q('songInspector');panel.parentElement.dataset.empty=String(!selected);q('songInspectorTitle').textContent='Selection';
  const options=[...spans(document).map(s=>({value:'music|'+s.id,label:stamp(s.at)+' · '+(s.label||(s.kind==='gap'?'Silence':'Music'))})),
   ...sounds(document).map(s=>({value:'sound|'+s.id,label:stamp(s.position)+' · '+s.label})),
   ...(document.mix.effects||[]).map((s,i)=>({value:'effect|'+i,label:'Effect · '+s.preset.replaceAll('_',' ')})),
   ...document.lighting.cues.map((s,i)=>({value:'light|'+i,label:'Light · '+(s.label||'Cue')}))];
  if(selected?.kind==='word')options.push({value:'word|'+selected.id,label:'Selected lyric word'});
  q('songObjectPick').innerHTML='<option value="">Select an object…</option>'+options.map(o=>`<option value="${esc(o.value)}">${esc(o.label)}</option>`).join('');
  q('songObjectPick').hidden=selected?.kind==='word';
  q('songObjectPick').value=selected?selected.kind+'|'+selected.id:'';
  if(!selected){panel.innerHTML='<p class="song-hint">Select a music section, sound clip, lyric word or light cue to edit it here.</p><p><strong>Needle break</strong> lifts the record, pauses the song and resumes with a needle drop.</p>'+input('New break length / seconds','break',2,.1,120);return;}
  if(selected.kind==='music'){
   const object=document.segments.find(s=>s.id===selected.id);if(!object){selected=null;return inspect();}
   q('songInspectorTitle').textContent=object.kind==='gap'?'Silence / break':'Music section';
   panel.innerHTML=`<label>Name<input data-key="label" value="${esc(object.label)}"></label><div class="song-fields">${object.kind==='gap'?input('Length / s','duration',object.duration,.01,120):input('Source in / s','start',object.start,0,data.source_duration)+input('Source out / s','end',object.end,0,data.source_duration)+input('Gain / dB','gain_db',object.gain_db||0,-60,12,.5)}</div>${object.kind==='audio'?`<label>Playback<select data-key="mode">${['normal','mute','scratch','stop','start','stutter','reverse'].map(mode=>`<option ${object.mode===mode?'selected':''}>${mode}</option>`).join('')}</select></label><button data-object="attachEffects" class="secondary">Attach effect rack to this section</button><p class="song-hint">${object.effects?.length||0} attached effects follow this section when moved or repeated.</p>`:''}<div class="prep-actions"><button data-object="left" class="secondary">← Move</button><button data-object="right" class="secondary">Move →</button><button data-object="duplicate" class="secondary">Repeat</button><button data-object="remove" class="secondary">Delete</button></div>`;
  }else if(selected.kind==='sound'){
   const object=document.sounds.find(s=>s.id===selected.id);if(!object){selected=null;return inspect();}
   const absolute=sounds(document).find(s=>s.id===object.id).position,clip=library.find(c=>c.id===object.clip_id);
   q('songInspectorTitle').textContent=clip?.name||object.label||'Sound clip';
   panel.innerHTML=`<label>Name<input data-key="label" value="${esc(object.label)}"></label><div class="song-fields">${input('Timeline start / s','position',absolute,0,duration(document))+input('Clip trim in / s','trim',object.trim,0,clip?.duration||120)+input('Length / s','duration',object.duration,.01,clip?.duration||120)+input('Volume / dB','gain_db',object.gain_db,-60,12,.5)+input('Fade in / s','fade_in',object.fade_in,0,object.duration)+input('Fade out / s','fade_out',object.fade_out,0,object.duration)+input('Duck music / dB','duck_db',object.duck_db,-36,0,.5)+input('Pan · L −1 / R +1','pan',object.pan,-1,1,.1)}</div><label class="prep-checkbox"><input type="checkbox" data-key="anchor" ${object.segment_id?'checked':''}>Follow the music section underneath</label><div class="prep-actions"><button data-object="duplicateSound" class="secondary">Duplicate</button><button data-object="remove" class="secondary">Remove</button></div>`;
  }else if(selected.kind==='word'){
   const occurrence=wordOccurrence(selected.id),word=document.words.find(w=>w.id===occurrence?.source_id);if(!word){selected=null;return inspect();}
   const count=wordIds().size,annotation=censorAnnotations.get(word.id),dictionary=currentDictionary();
   q('songInspectorTitle').textContent=count>1?count+' words · '+word.text:'Fine tune · '+word.text;
   let phrase='',phraseError='';try{phrase=censorPhrase(document,wordIds());}catch(error){phraseError=error.message;}
   const matches=[...new Map((annotation?.matches||[]).map(h=>[h.entry_id||'override',h])).values()];
   panel.innerHTML=`
    <fieldset class="song-word-timing"><legend>Word & timing</legend>
     <label>Word<input data-key="text" value="${esc(word.text)}"></label>
     <div class="song-fields">${input('Start / seconds','start',word.start??0,0,data.source_duration)}${input('End / seconds','end',word.end??.1,0,data.source_duration)}</div>
     <div class="song-checks"><label><input type="checkbox" data-key="confirmed" ${word.confirmed?'checked':''}>Checked by me</label><label><input type="checkbox" data-key="omitted" ${word.omitted?'checked':''}>Not sung</label><label><input type="checkbox" data-key="backing" ${word.backing?'checked':''}>Backing vocals</label></div>
     <button data-object="listenWord" class="secondary" ${occurrence.outside?'disabled':''}>Play this word</button>
     <p class="song-hint">${occurrence.outside?'Outside the arrangement.':'Timeline '+stamp(occurrence.start)+' → '+stamp(occurrence.end)} · edits follow every occurrence.</p>
    </fieldset>
    <fieldset class="song-word-selection"><legend>Selection & display lines</legend>
     <div class="song-word-actions"><button data-object="packWords" class="secondary">Lay selected end to end</button><button data-object="omitWords" class="secondary">Mark selected not sung</button><label>Shared length / seconds<input data-word-length type="number" min=".02" step=".01" value="${((word.end??.2)-(word.start??0)).toFixed(2)}"></label><button data-object="sameWordLength" class="secondary">Apply length to selected</button></div>
     <div class="song-line-actions" role="group" aria-label="Lyric display markers"><button type="button" data-object="lineSplit">New line before selection</button><button type="button" data-object="lineJoin">Join with previous line</button><button type="button" data-object="lineIsolate">Selection as one line</button></div>
     <label>Word language${count>1?' · all selected':''}<input data-key="language" value="${esc(word.language||document.language.split(',')[0].trim())}" maxlength="8" placeholder="en"></label>
    </fieldset>
    <fieldset class="song-emphasis"><legend>Highlight parts / emphasis</legend>
     <label><span class="song-part-label">Split spelling with <button type="button" data-insert-split class="secondary" aria-label="Insert emphasis separator" title="Insert | at the text cursor">|</button></span><input data-word-parts value="${esc(word.parts?.map(p=>p.text).join('|')||word.text)}" aria-label="Word highlight parts"></label><button data-object="splitParts" class="secondary">Set parts</button>
     <div class="song-part-lengths">${(word.parts||[]).map((part,i)=>`<label>${esc(part.text)} · share<input data-part-weight="${i}" type="number" min=".001" step=".1" value="${((part.end-part.start)*100).toFixed(2)}"></label>`).join('')}</div>
     ${word.parts?.length?'<button data-object="weightParts" class="secondary">Apply part lengths</button><button data-object="clearParts" class="secondary">Use whole word</button>':''}
     <p class="song-hint">Drag the dividers inside this word on the timeline. Ctrl snaps a divider to the waveform. Example: b|uil|t.</p>
    </fieldset>
    <fieldset class="song-word-censor"><legend>Censorship</legend>
     <label>This track<select data-key="censor_override"><option value="auto" ${!word.censor_override||word.censor_override==='auto'?'selected':''}>Automatic · global book</option><option value="always" ${word.censor_override==='always'?'selected':''}>Always censor this word</option><option value="never" ${word.censor_override==='never'?'selected':''}>Allow in this context</option></select></label>
     <section class="song-censor-info" aria-label="Censorship matches"><strong>${annotation?.modes.length?annotation.modes.map(m=>m==='profanity'?'Profanity':'Corporate').join(' + '):dictionary?'Allowed in both modes':'Loading dictionary…'}</strong><p>${word.censor_override&&word.censor_override!=='auto'?'Manual override: '+esc(word.censor_override)+' · takes priority when censorship is enabled.':'Automatic · current global dictionary.'}</p>${matches.length?'<ul>'+matches.map(h=>`<li>${esc(h.phrase)}${h.indices.length>1?' · phrase: '+esc(h.indices.map(i=>document.words[i].text).join(' ')):''}${h.entry?' · '+esc(h.entry.categories.join(', '))+' · sources: '+esc(h.entry.sources.map(s=>s.id).join(', ')):''}${h.entry?` <button type="button" data-censor-edit="${esc(h.entry_id)}">Edit entry</button>`:''}</li>`).join('')+'</ul>':''}</section>
     <section class="song-censor-classify" aria-label="Add lyrics to global censor book"><strong>Global censor book</strong><p>${phrase?'<q>'+esc(phrase)+'</q>':esc(phraseError)}</p><div class="prep-actions"><button type="button" data-censor-classify="profanity" ${!phrase||censorSaving?'disabled':''}>Add as Profanity</button><button type="button" data-censor-classify="corporate" ${!phrase||censorSaving?'disabled':''}>Add as Corporate</button></div><p class="song-hint">Profanity includes Corporate. Track overrides take priority.</p></section>
     <div class="prep-actions"><button type="button" data-censor-add>Add selection to dictionary</button><button type="button" data-censor-open>Open dictionary</button></div>
    </fieldset>`;
  }else if(selected.kind==='light'){
   const cue=document.lighting.cues[selected.id];if(!cue){selected=null;return inspect();}q('songInspectorTitle').textContent='Light cue';
   const at=cue.segment_id?(spans(document).find(s=>s.id===cue.segment_id)?.at||0)+cue.offset:cue.at;
   panel.innerHTML=`<label>Name<input data-key="label" value="${esc(cue.label)}"></label><div class="song-fields">${input('Timeline start / s','at',at,0,duration(document))+input('Length / s','duration',cue.duration,.01,120)+input('Boost','boost',cue.boost,0,3,.1)}</div><button data-object="removeLight" class="secondary">Remove cue</button>`;
  }else{
   const effect=document.mix.effects?.[selected.id];q('songInspectorTitle').textContent='Effect · '+effect?.preset.replaceAll('_',' ');
   panel.innerHTML='<p>Adjust strength, range and automation in the effect rack below. Effect times share this song timeline.</p>'+input('Point strength / %','pointStrength',100,0,100,1)+'<div class="prep-actions"><button data-object="addPoint" class="secondary">Add point at playhead</button><button data-object="revealEffect" class="secondary">Open effect controls ↓</button></div>';
  }
  if(selected?.kind==='music'){
   const section=document.segments.find(s=>s.id===selected.id);
   if(section.effects?.length)panel.insertAdjacentHTML('beforeend','<div class="song-fields">'+section.effects.map((e,i)=>input(e.preset.replaceAll('_',' ')+' / %','attached_'+i,e.strength,0,100,1)).join('')+'</div><button data-object="clearEffects" class="secondary">Remove attached effects</button>');
  }
 }
 q('songObjectPick').onchange=()=>{const [kind,id]=q('songObjectPick').value.split('|');selected=kind?{kind,id:['effect','light'].includes(kind)?Number(id):id}:null;inspect();draw();};
 function anchorAt(object,at){
  const section=spans(document).find(s=>at>=s.at&&at<s.until)||spans(document).at(-1);
  object.segment_id=section?.id||null;object.offset=at-(section?.at||0);object.at=at;
 }
 function addSound(clip,at=player.time(),anchor=true){
  if(document.sounds.length>=128)throw Error('Use up to 128 clips in a song');
  const object={id:uid(),clip_id:clip.id,segment_id:null,at:clamp(at,0,duration(document)),offset:0,trim:0,duration:clip.duration,gain_db:-6,fade_in:Math.min(.02,clip.duration/4),fade_out:Math.min(.02,clip.duration/4),duck_db:0,pan:0,label:clip.name};
  if(anchor)anchorAt(object,object.at);document.sounds.push(object);selected={kind:'sound',id:object.id};
 }
 q('songInspector').onchange=event=>{
  const field=event.target,key=field.dataset.key;if(!key||!selected||key==='break')return;
  mutate(()=>{
   if(key==='pointStrength')return;
   let object;if(selected.kind==='music')object=document.segments.find(s=>s.id===selected.id);
   if(selected.kind==='sound')object=document.sounds.find(s=>s.id===selected.id);
   if(selected.kind==='word')object=document.words.find(s=>s.id===wordOccurrence(selected.id)?.source_id);
   if(selected.kind==='light')object=document.lighting.cues[selected.id];if(!object)return;
   const value=field.type==='checkbox'?field.checked:field.type==='number'?Number(field.value):field.value;
   if(field.type==='number'&&(!Number.isFinite(value)||value<Number(field.min)||value>Number(field.max)))throw Error('Enter a value inside the displayed range');
   if(selected.kind==='word'){
    selected.id='source_'+object.id;
    if(key==='start'&&object.start!=null){nudgeWords(document,wordIds(),value-object.start,data.source_duration);return;}
    if(key==='end'&&object.start!=null){if(value<=object.start)throw Error('Word end must follow its start');resizeWords(document,wordIds(),value-object.start,data.source_duration);return;}
    if(key==='text'&&value!==object.text)object.parts=null;
    if(key==='censor_override'){for(const word of document.words)if(wordIds().has(word.id)){word.censor_override=value;}return;}

    if(key==='language'){
     if(!/^[a-z]{2,3}(?:-[a-z]{2,8})?$/.test(value))throw Error('Use one language code, e.g. en or ro');
     for(const word of document.words)if(wordIds().has(word.id))word.language=value;
     document.language=[...new Set([...document.language.split(',').map(s=>s.trim()),value])].join(', ');q('songLanguage').value=document.language;document.approved=false;return;
    }
    if(key==='confirmed'||key==='omitted'||key==='backing'){for(const word of document.words)if(wordIds().has(word.id)){word[key]=value;if(key==='backing'){word.vocal_override=true;word.vocal_lane=value?'secondary':'primary';}}if(key!=='backing')document.approved=false;return;}
   }
   if(key.startsWith('attached_')){object.effects[Number(key.slice(9))].strength=value;return;}
   if(key==='position'){object.segment_id?anchorAt(object,value):object.at=value;}
   else if(key==='anchor'){const at=sounds(document).find(s=>s.id===object.id).position;if(value)anchorAt(object,at);else{object.at=at;object.segment_id=null;object.offset=0;}}
   else{
    if(selected.kind==='music'&&key==='start')object.effect_offset=Math.max(0,(object.effect_offset||0)+value-object.start);
    if(selected.kind==='light'&&key==='at'){object.segment_id=null;object.offset=0;}object[key]=value;
   }
   if(selected.kind==='word'){if(object.start>=object.end)throw Error('Word end must be after its start');object.estimated=false;document.approved=false;selected.id='source_'+object.id;}
   if(selected.kind==='music'&&object.kind==='audio'){
    if(size(object)<.01)throw Error('Music sections need a start before their end');
    if(['scratch','stop','start','stutter'].includes(object.mode)&&size(object)>30)throw Error('Select up to 30 seconds for a record gesture');document.approved=false;
   }
   if(selected.kind==='sound'){
    const clip=library.find(c=>c.id===object.clip_id);if(object.trim+object.duration>(clip?.duration||120)+.001)throw Error('Trim and length must fit inside the clip');
    if(object.fade_in+object.fade_out>object.duration)throw Error('Fades must fit inside the clip');
   }
  });
 };
 q('songInspector').onpointerdown=event=>{if(event.target.closest('[data-insert-split]'))event.preventDefault();};
 q('songInspector').onclick=guard(async event=>{
  if(event.target.closest('[data-insert-split]')){
   event.preventDefault();const input=q('songInspector').querySelector('[data-word-parts]');if(!input)return;
   input.setRangeText('|',input.selectionStart??input.value.length,input.selectionEnd??input.value.length,'end');input.focus({preventScroll:true});input.dispatchEvent(new Event('input',{bubbles:true}));return;
  }
  const classify=event.target.closest('[data-censor-classify]');
  if(classify){
   if(censorSaving)return;const text=censorPhrase(document,wordIds()),mode=classify.dataset.censorClassify;
   censorSaving=true;inspect();
   try{const saved=await classifyLyricPhrase(api,text,mode);toast('Saved “'+saved.term+'” to the global censor book · '+(mode==='profanity'?'Profanity + Corporate':'Corporate only'));}
   finally{censorSaving=false;inspect();}
   return;
  }
  const censorButton=event.target.closest('[data-censor-edit],[data-censor-add],[data-censor-open]');
  if(censorButton){
   const {openCensorship}=await import('/static/censorship.js');
   const text=selectedWords(document,wordIds()).map(w=>w.text.replace(/[()[\],.，。]/g,'')).join(' ');
   await openCensorship({api,toast,term:censorButton.hasAttribute('data-censor-add')?text:'',entryId:censorButton.dataset.censorEdit||''});return;
  }

  const action=event.target.closest('[data-object]')?.dataset.object;if(!action||!selected)return;
  if(action==='listenWord'){const word=wordOccurrence(selected.id);if(!word||word.outside)throw Error('This word is outside the song arrangement');player.pause();player.seek(word.start);player.setStop(word.end);await player.play();return;}
  if(action==='revealEffect'){root.querySelector('#prepEffectChain').children[selected.id]?.scrollIntoView({behavior:'smooth',block:'center'});return;}
  mutate(()=>{
   if(action==='lineSplit')editLyricBlocks(document,wordIds(),'split');
   if(action==='lineJoin')editLyricBlocks(document,wordIds(),'join');
   if(action==='lineIsolate')editLyricBlocks(document,wordIds(),'isolate');
   if(action==='packWords')packWords(document,wordIds(),data.source_duration);
   if(action==='sameWordLength')resizeWords(document,wordIds(),Number(q('songInspector').querySelector('[data-word-length]').value),data.source_duration);
   if(action==='omitWords'){for(const word of document.words)if(wordIds().has(word.id))word.omitted=true;document.approved=false;}
   if(['splitParts','weightParts','clearParts'].includes(action)){
    const word=document.words.find(w=>w.id===wordOccurrence(selected.id)?.source_id);
    if(action==='clearParts')word.parts=null;
    else word.parts=wordParts(word.text,q('songInspector').querySelector('[data-word-parts]').value,action==='weightParts'?[...q('songInspector').querySelectorAll('[data-part-weight]')].map(n=>Number(n.value)):null);
    document.approved=false;
   }
   if(action==='duplicate')selected.id=duplicate(document,selected.id);
   if(action==='remove'){remove(document,selected.id);selected=null;}
   if(action==='left'||action==='right')move(document,selected.id,action==='left'?-1:1);
   if(action==='duplicateSound'){const sound=clone(document.sounds.find(s=>s.id===selected.id));sound.id=uid();document.sounds.push(sound);selected.id=sound.id;}
   if(action==='removeLight'){document.lighting.cues.splice(selected.id,1);selected=null;}
   if(action==='clearEffects')document.segments.find(s=>s.id===selected.id).effects=[];
   if(action==='addPoint'){
    const effect=document.mix.effects[selected.id];effect.automation||=[];
    if(effect.automation.length>=32)throw Error('Use up to 32 automation points');
    const time=Math.round(player.time()*100)/100,value=Number(q('songInspector').querySelector('[data-key=pointStrength]').value);
    effect.automation=effect.automation.filter(p=>Math.abs(p.time-time)>.005);effect.automation.push({time,value});effect.automation.sort((a,b)=>a.time-b.time);syncMix();
   }
   if(action==='attachEffects'){
    const section=document.segments.find(s=>s.id===selected.id),at=spans(document).find(s=>s.id===section.id).at;
    section.effects=clone(document.mix.effects||[]);
    for(const effect of section.effects){
     if(effect.range){effect.range.start=Math.max(0,effect.range.start-at);effect.range.end=Math.max(effect.range.start+.01,effect.range.end-at);effect.range.fade_in=Math.min(effect.range.fade_in,(effect.range.end-effect.range.start)/2);effect.range.fade_out=Math.min(effect.range.fade_out,(effect.range.end-effect.range.start)/2);}
     if(effect.automation)effect.automation=effect.automation.map(p=>({...p,time:Math.max(0,p.time-at)})).filter((p,i,list)=>!i||p.time>list[i-1].time);
    }
    section.effect_offset=0;document.mix.effects=[];syncMix();
   }
  });
 });
 function libraryList(){
  const query=q('songSoundSearch').value.trim().toLowerCase(),items=library.filter(c=>(c.name+' '+c.category).toLowerCase().includes(query));
  q('songSoundCount').textContent=library.length;
  q('songSoundList').innerHTML=items.map(c=>`<div class="song-sample" draggable="true" data-clip="${esc(c.id)}"><button data-audition="${esc(c.id)}" class="song-sample-play secondary" aria-label="Audition ${esc(c.name)}">▶</button><div><strong>${esc(c.name)}</strong><span>${esc(c.category)} · ${stamp(c.duration)}</span></div><button data-add="${esc(c.id)}" class="secondary" aria-label="Add ${esc(c.name)}">＋</button></div>`).join('')||'<p class="song-hint">No matching clips. Import your audio above.</p>';
  for(const item of q('songSoundList').querySelectorAll('[data-clip]'))item.ondragstart=event=>{event.dataTransfer.setData('application/x-gbr-sound',item.dataset.clip);event.dataTransfer.effectAllowed='copy';};
 }
 q('songSoundSearch').oninput=libraryList;
 q('songSoundList').onclick=guard(async event=>{
  const add=event.target.closest('[data-add]')?.dataset.add,id=event.target.closest('[data-audition]')?.dataset.audition;
  if(add)mutate(()=>addSound(library.find(c=>c.id===add)));
  if(id){globalThis.document.getElementById('audio')?.pause();player.pause();audition.pause();audition.src='/api/preparation/sounds/'+encodeURIComponent(id)+'/audio';await audition.play();}
 });
 q('songImport').onchange=guard(async()=>{
  const files=[...q('songImport').files];q('songImport').disabled=true;
  try{
   for(let i=0;i<files.length;i++){
    const file=files[i];if(file.size>32*1024**2)throw Error(file.name+' is larger than 32 MiB');
    q('songImportStatus').textContent=`Importing ${i+1} / ${files.length} · ${file.name}`;
    const response=await fetch('/api/preparation/sounds/import?'+new URLSearchParams({name:file.name.replace(/\.[^.]+$/,'')}),{method:'POST',headers:{'X-GBR-Request':'1','Content-Type':'application/octet-stream'},body:file});
    const result=await response.json();if(!response.ok)throw Error(result.detail||'Clip import failed');
    library=library.filter(c=>c.id!==result.id);library.unshift(result);libraryList();
   }
   q('songImportStatus').textContent=`${files.length} clip${files.length===1?'':'s'} added. Available for every song.`;
  }finally{q('songImport').value='';q('songImport').disabled=false;}
 });
 canvas.ondragover=event=>{if(event.dataTransfer.types.includes('application/x-gbr-sound')){event.preventDefault();event.dataTransfer.dropEffect='copy';}};
 canvas.ondrop=event=>{const clip=library.find(c=>c.id===event.dataTransfer.getData('application/x-gbr-sound'));if(!clip)return;event.preventDefault();mutate(()=>addSound(clip,T(event.clientX-canvas.getBoundingClientRect().left)));};
 function wordEdge(hit,x,touch=false){
  if(!hit||hit.kind!=='word')return 'move';
  const width=hit.right-hit.left,grip=Math.min(touch?14:10,(width-6)/2),left=x-hit.left,right=hit.right-x;
  if(width<(touch?24:18))return 'move';
  if(hit.left>=90&&left>=0&&left<grip)return 'start';
  if(hit.right<=canvas.clientWidth-10&&right>=0&&right<grip)return 'end';
  return 'move';
 }
 function clearSnap(){delete canvas.dataset.snapTime;delete canvas.dataset.snapEdge;snapStatus.textContent='Ctrl-drag · snap to waveform';}
 canvas.onpointerdown=event=>{
  if(event.button!==0||!document)return;canvas.focus({preventScroll:true});clearSnap();const rect=canvas.getBoundingClientRect(),x=event.clientX-rect.left,y=(event.clientY-rect.top)*timelineHeight/rect.height;
  const hit=y<30?null:[...hits].reverse().find(h=>x>=h.x&&x<=h.x+h.w&&y>=h.y&&y<=h.y+h.h);
  if(event.pointerType==='touch'){pointers.set(event.pointerId,{x:event.clientX,y:event.clientY});if(pointers.size===2){endScrub();if(drag){document=drag.before;lyricProjection=words(document);drag=null;}const [a,b]=[...pointers.values()],middle=(a.x+b.x)/2-rect.left;pinch={distance:Math.hypot(a.x-b.x,a.y-b.y),span:viewSpan,anchor:T(middle),fraction:clamp((middle-90)/(canvas.clientWidth-100),0,1)};canvas.setPointerCapture(event.pointerId);return;}}
  const tool=event.pointerType==='touch'?touchMode.value:'edit';
  const waveform=x>=90&&y>=32&&y<=(mobileFocus?103:148);
  const mode=event.shiftKey||tool==='range'?'range':tool==='pan'?'pan':waveform&&!event.altKey?'scrub':hit?.kind==='block'?'block':hit?.kind==='part'?'part':hit?.kind==='word'?'word':hit?.kind==='sound'?'sound':'pan';
  const selectionBefore={selected:clone(selected),ids:[...wordSelection],anchor:wordAnchor};
  if(mode==='block'){const word=wordOccurrence(hit.id);wordSelection=new Set(lyricProjection.filter(w=>w.line===word.line).map(w=>w.source_id));selected={kind:'word',id:word.id};wordAnchor=word.source_id;inspect();}
  if(mode==='word')selectWord(wordOccurrence(hit.id),event.ctrlKey||event.metaKey?{}:event);
  if(mode==='part'){wordSelection.clear();wordAnchor=null;selectWord(wordOccurrence(hit.id));}
  else if(mode==='sound'){selected={kind:hit.kind,id:hit.id};wordSelection.clear();wordAnchor=null;inspect();}
  drag={x:event.clientX,time:T(x),y,viewStart,mode,hit,before:snapshot(),moved:false,original:null,edge:null,selectionBefore,toggle:mode==='word'&&(event.ctrlKey||event.metaKey),touchSelect:mode==='word'&&tool==='select'};
  if(mode==='scrub'){
   const current=drag;audition.pause();q('songListen').value='draft';canvas.dataset.scrubbing='true';canvas.dataset.scrubRate='0';
   player.scrubStart(current.time,event.timeStamp).catch(error=>{if(drag===current){endScrub();toast(error.message);}});clock();
  }
  if(hit?.kind==='sound')drag.original=clone(sounds(document).find(s=>s.id===hit.id));
  if(mode==='word'||mode==='part'){
   const occurrence=lyricProjection.find(w=>w.id===hit.id);drag.wordSegment=spans(document).find(s=>s.id===occurrence.segment_id);drag.original=clone(document.words.find(w=>w.id===occurrence.source_id));
   drag.edge=wordEdge(hit,x,event.pointerType==='touch');drag.occurrence=clone(occurrence);
  }
  canvas.setPointerCapture(event.pointerId);draw();
 };
 canvas.onpointermove=event=>{
  if(pointers.has(event.pointerId))pointers.set(event.pointerId,{x:event.clientX,y:event.clientY});
  if(pinch&&pointers.size===2){const [a,b]=[...pointers.values()];viewSpan=clamp(pinch.span*pinch.distance/Math.max(10,Math.hypot(a.x-b.x,a.y-b.y)),.25,duration(document));viewStart=clamp(pinch.anchor-pinch.fraction*viewSpan,0,Math.max(0,duration(document)-viewSpan));rangeInputs();draw();return;}
  if(!drag){
   const rect=canvas.getBoundingClientRect(),x=event.clientX-rect.left,y=(event.clientY-rect.top)*timelineHeight/rect.height;
   const hit=[...hits].reverse().find(h=>['word','part'].includes(h.kind)&&x>=h.x&&x<=h.x+h.w&&y>=h.y&&y<=h.y+h.h),word=hit&&wordOccurrence(hit.id);
   if(hit?.kind==='part'){canvas.style.cursor='ew-resize';canvas.title='Drag highlight divider · '+word.parts[hit.index].text+' | '+word.parts[hit.index+1].text+' · Ctrl snaps to waveform';return;}
   canvas.style.cursor=word?(wordEdge(hit,x,event.pointerType==='touch')==='move'?'grab':'ew-resize'):'grab';
   canvas.title=word?word.text+' · '+stamp(word.start)+' → '+stamp(word.end)+' · Ctrl-drag snaps to waveform · Alt-drag trims neighbours':'Drag the waveform to hear it at your drag speed · Drag empty lanes to pan · Wheel to zoom · Shift-drag to select';return;
  }
  if(drag.mode==='scrub'){
   drag.moved||=Math.abs(event.clientX-drag.x)>.25;
   const at=T(event.clientX-canvas.getBoundingClientRect().left),rate=player.scrubTo(at,event.timeStamp);
   canvas.dataset.scrubRate=rate.toFixed(3);canvas.style.cursor='ew-resize';snapStatus.textContent='Scrub · '+stamp(at)+(rate?' · '+Math.abs(rate).toFixed(2)+'×'+(rate<0?' reverse':''):'');draw();return;
  }
  if(drag.touchSelect)return;const delta=(event.clientX-drag.x)/(canvas.clientWidth-100)*viewSpan;
  if(Math.abs(event.clientX-drag.x)>4)drag.moved=true;if(!drag.moved)return;
  if(drag.mode==='pan'){
   viewStart=clamp(drag.viewStart-delta,0,Math.max(0,duration(document)-viewSpan));follow.setAttribute('aria-pressed','false');canvas.style.cursor='grabbing';rangeInputs();
  }else if(drag.mode==='range'){
   range={start:Math.min(drag.time,clamp(drag.time+delta,0,duration(document))),end:Math.max(drag.time,clamp(drag.time+delta,0,duration(document)))};rangeInputs();
  }else if(drag.mode==='sound'){
   const object=document.sounds.find(s=>s.id===drag.hit.id),at=clamp(drag.original.position+delta,0,duration(document));object.segment_id?anchorAt(object,at):object.at=at;
  }else if(drag.mode==='part'&&drag.wordSegment?.mode==='normal'){
   const word=document.words.find(w=>w.id===drag.original.id),occurrence=drag.occurrence,length=occurrence.end-occurrence.start;
   word.parts=clone(drag.original.parts);
   let at=occurrence.start+length*drag.original.parts[drag.hit.index].end+delta;
   const source=drag.wordSegment.start+at-drag.wordSegment.at;
   const candidate=event.ctrlKey||event.metaKey?snapWordTiming(wave,{start:source,end:source},'start',0,Math.min(.08,10*viewSpan/(canvas.clientWidth-100))):null;
   if(candidate)at=drag.wordSegment.at+candidate.time-drag.wordSegment.start;
   const fraction=movePartBoundary(word,drag.hit.index,(at-occurrence.start)/length),actual=occurrence.start+length*fraction;
   document.approved=false;lyricProjection=words(document);clearSnap();
   drag.snap=candidate&&Math.abs(actual-at)<1e-5?{...candidate,timeline:actual}:null;
   if(drag.snap){canvas.dataset.snapTime=drag.snap.time;canvas.dataset.snapEdge='part';snapStatus.textContent='Highlight snap · '+stamp(actual);}
   else snapStatus.textContent='Highlight divider · '+stamp(actual);
  }else if(drag.mode==='word'&&drag.wordSegment?.mode==='normal'){
   document.words=clone(drag.before.words);
   const snapping=event.ctrlKey||event.metaKey,candidate=snapping?snapWordTiming(wave,drag.original,drag.edge,delta,Math.min(.08,10*viewSpan/(canvas.clientWidth-100))):null;
   const amount=candidate?.delta??delta;
   if(drag.edge==='move')nudgeWords(document,wordIds(),amount,data.source_duration,event.altKey?'trim':'push');
   else{const timing=shiftWordTiming(drag.original,drag.edge,amount,data.source_duration);resizeWords(document,wordIds(),timing.end-timing.start,data.source_duration,drag.original.id,drag.edge==='start'?timing.start:null);}
   const active=document.words.find(w=>w.id===drag.original.id);
   drag.snap=candidate&&Math.abs(active[candidate.edge]-candidate.time)<1e-5?{...candidate,timeline:drag.wordSegment.at+candidate.time-drag.wordSegment.start}:null;
   clearSnap();
   if(drag.snap){canvas.dataset.snapTime=drag.snap.time;canvas.dataset.snapEdge=drag.snap.edge;snapStatus.textContent='Waveform snap · '+stamp(drag.snap.timeline)+' · '+drag.snap.edge;}
   else if(snapping)snapStatus.textContent=wave?'No nearby waveform boundary · free drag':'Waveform loading · free drag';
   lyricProjection=words(document);
  }draw();
 };
 canvas.onpointerup=event=>{
  pointers.delete(event.pointerId);if(pinch){if(!pointers.size)pinch=null;if(canvas.hasPointerCapture(event.pointerId))canvas.releasePointerCapture(event.pointerId);cache();return;}
  if(!drag)return;const current=drag;drag=null;if(canvas.hasPointerCapture(event.pointerId))canvas.releasePointerCapture(event.pointerId);
  canvas.style.cursor='';clearSnap();
  if(current.mode==='scrub'){endScrub();cache();draw();return;}
  if(!current.moved&&current.toggle){selected=current.selectionBefore.selected;wordSelection=new Set(current.selectionBefore.ids);wordAnchor=current.selectionBefore.anchor;selectWord(wordOccurrence(current.hit.id),{ctrlKey:true});}
  if(!current.moved&&current.mode==='pan'){
   selected=current.hit?{kind:current.hit.kind,id:current.hit.id}:null;wordSelection.clear();wordAnchor=null;
   player.seek(current.time);range={start:current.time,end:current.time};rangeInputs();
  }
  if(current.moved&&current.mode==='range'&&current.y>=leadTop&&current.y<=lyricBottom){
   const inside=lyricProjection.filter(w=>w.end>range.start&&w.start<range.end&&Boolean(w.backing)===(current.y>=backingTop));wordSelection=new Set(inside.map(w=>w.source_id));
   if(inside.length){selected={kind:'word',id:inside[0].id};wordAnchor=inside[0].source_id;}
  }
  changed(current.before);refreshPlaybackLoop();inspect();draw();
 };
 function endScrub(){player.scrubEnd();delete canvas.dataset.scrubbing;delete canvas.dataset.scrubRate;clock();}
 canvas.onpointercancel=()=>{endScrub();pointers.clear();pinch=null;clearSnap();if(drag){document=drag.before;viewStart=drag.viewStart;drag=null;canvas.style.cursor='';lyricProjection=words(document);rangeInputs();draw();}};
 canvas.onlostpointercapture=()=>{if(drag)canvas.onpointercancel();};
 globalThis.addEventListener('blur',()=>{if(player.scrubbing())canvas.onpointercancel();});
 canvas.onkeydown=guard(async event=>{
  if(event.key==='Enter'){event.preventDefault();openWordEntry(selected?.kind==='word'?wordOccurrence(selected.id):null,player.time());return;}
  if(['ArrowLeft','ArrowRight'].includes(event.key)){
   event.preventDefault();
   if(selected?.kind==='word')mutate(()=>{const source=document.words.find(w=>w.id===wordOccurrence(selected.id)?.source_id),delta=(event.key==='ArrowLeft'?-1:1)*(event.shiftKey?.25:.05);if(source?.start!=null){if(event.altKey)resizeWords(document,wordIds(),source.end-source.start+delta,data.source_duration);else nudgeWords(document,wordIds(),delta,data.source_duration);}});
   else player.seek(player.time()+(event.key==='ArrowLeft'?-1:1)*(event.shiftKey?1:.1));
  }
  if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='z'){event.preventDefault();history(!event.shiftKey);}
 });
 root.addEventListener('keydown',guard(async event=>{
  if(event.defaultPrevented||event.repeat||event.ctrlKey||event.metaKey||event.altKey||event.code!=='Space'||!document||loadingProject)return;
  if(event.target.closest('input,textarea,select,[contenteditable="true"]')||event.target.closest('button')&&!event.target.closest('[data-source-word],[data-ribbon-word]'))return;
  event.preventDefault();event.stopPropagation();const playing=player.active(),time=player.time();
  await toggle();
  if(playing&&(selected?.kind==='word'||q('workbenchTab-lyrics')?.getAttribute('aria-selected')==='true')){
   const current=wordOccurrence(selected?.id),lane=current?Boolean(current.backing):false;
   const word=pauseWord(lyricProjection.filter(w=>Boolean(w.backing)===lane),time);if(word){wordSelection.clear();selectWord(word);canvas.focus({preventScroll:true});}
  }
 }));
 async function toggle(){
  audition.pause();if(player.active())player.pause();else{player.setStop(null);q('songHint').textContent='Loading audio…';await player.play();q('songHint').textContent=q('songListen').value==='draft'?'Playing edits and clips · render to hear the complete mastering chain':'Playing processed range preview';}
 }
 q('songPlay').onclick=guard(toggle);q('songBack').onclick=()=>player.seek(Math.max(0,player.time()-2));q('songListen').onchange=()=>{player.setMode(q('songListen').value);clock();};q('songLoop').onchange=refreshPlaybackLoop;
 q('songSpeed').onchange=()=>player.setSpeed(Number(q('songSpeed').value));
 q('songScroll').oninput=()=>{viewStart=Number(q('songScroll').value);draw();};
 for(const id of ['songRangeStart','songRangeEnd'])q(id).onchange=()=>{
  range={start:clamp(Number(q('songRangeStart').value)||0,0,duration(document)),end:clamp(Number(q('songRangeEnd').value)||0,0,duration(document))};
  if(range.start>range.end)[range.start,range.end]=[range.end,range.start];rangeInputs();refreshPlaybackLoop();draw();
 };
 function zoom(factor){const word=selected?.kind==='word'?wordOccurrence(selected.id):null,center=player.active()?player.time():word&&!word.outside?(word.start+word.end)/2:viewStart+viewSpan/2;viewSpan=clamp(viewSpan*factor,.25,duration(document));viewStart=clamp(center-viewSpan/2,0,duration(document)-viewSpan);rangeInputs();draw();}
 canvas.addEventListener('wheel',event=>{
  if(!document||!event.deltaY)return;event.preventDefault();
  const rect=canvas.getBoundingClientRect(),fraction=clamp((event.clientX-rect.left-90)/(canvas.clientWidth-100),0,1),anchor=viewStart+fraction*viewSpan;
  const unit=event.deltaMode===1?16:event.deltaMode===2?canvas.clientHeight:1;
  viewSpan=clamp(viewSpan*Math.exp(clamp(event.deltaY*unit*.002,-1,1)),.25,duration(document));
  viewStart=clamp(anchor-fraction*viewSpan,0,Math.max(0,duration(document)-viewSpan));rangeInputs();draw();cache();
 },{passive:false});
 q('songZoomIn').onclick=()=>zoom(.5);q('songZoomOut').onclick=()=>zoom(2);q('songFit').onclick=()=>{viewStart=0;viewSpan=duration(document);rangeInputs();draw();};
 q('songSelection').onclick=guard(async()=>{if(range.end<=range.start)throw Error('Select a range first');player.pause();player.seek(range.start);player.setStop(q('songLoop').checked?null:range.end);refreshPlaybackLoop();await player.play();});
 q('songSplit').onclick=()=>mutate(()=>{const id=split(document,player.time());if(id)selected={kind:'music',id};});
 const breakLength=()=>clamp(Number(q('songInspector').querySelector('[data-key="break"]')?.value)||2,.1,120);
 q('songBreak').onclick=()=>mutate(()=>{const id=insertGap(document,player.time(),breakLength());selected={kind:'music',id};document.approved=false;});
 q('songNeedle').onclick=()=>mutate(()=>{
  const at=player.time(),length=breakLength(),id=insertGap(document,at,length,'Needle break');document.approved=false;
  const lift=library.find(c=>c.preset==='lift'),drop=library.find(c=>c.preset==='drop');
  if(lift){addSound(lift,at);const sound=document.sounds.at(-1);sound.segment_id=id;sound.offset=0;sound.duration=Math.min(sound.duration,length/3);}
  if(drop){addSound(drop,at+length-Math.min(drop.duration,length/3));const sound=document.sounds.at(-1);sound.segment_id=id;sound.offset=length-Math.min(drop.duration,length/3);sound.duration=Math.min(drop.duration,length/3);}
  selected={kind:'music',id};range={start:Math.max(0,at-.5),end:Math.min(duration(document),at+length+1)};
 });
 q('songGesture').onchange=()=>{const mode=q('songGesture').value;if(mode)mutate(()=>gesture(document,range.start,range.end,mode));q('songGesture').value='';};
 q('songAddLight').onclick=()=>mutate(()=>{document.lighting.cues.push({segment_id:null,at:player.time(),offset:0,duration:Math.max(.1,Math.min(2,duration(document)-player.time())),boost:1,label:'Light cue'});selected={kind:'light',id:document.lighting.cues.length-1};});
 q('songUndo').onclick=()=>history(true);q('songRedo').onclick=()=>history(false);q('songSave').onclick=guard(()=>save());
 q('songLanguage').onchange=()=>mutate(()=>{document.language=q('songLanguage').value;document.approved=false;});
 q('songSensitivity').onchange=()=>mutate(()=>{const value=Number(q('songSensitivity').value);if(!Number.isFinite(value)||value<.25||value>3)throw Error('Use sensitivity from 0.25 to 3');document.lighting.sensitivity=value;});
 q('songApprove').onclick=guard(async()=>{mutate(()=>{document.approved=true;});await save('Lyric approval');});
 function lyricText(){
  const signature=JSON.stringify(document.words.map(w=>[w.id,w.text,w.backing,w.omitted,w.section,w.line,w.break_before]));
  if(signature===railSignature){lyricSelection();railPlayback();mobile?.refresh();return;}railSignature=signature;
  q('songLyricText').innerHTML=lyricBlocks(document.words,{includeOmitted:true}).map((line,i)=>'<p class="song-display-line"><small>Line '+(i+1)+'</small>'+line.map(word=>`<button data-source-word="${esc(word.id)}" style="font-style:${word.backing?'italic':'normal'}" class="secondary ${word.omitted?'omitted':''}">${esc(word.text)}</button>`).join(' ')+'</p>').join('');lyricSelection();
  railButtons=new Map([...q('songLyricText').querySelectorAll('[data-source-word]')].map(button=>[button.dataset.sourceWord,button]));railPlaying.clear();railPlayback();
  mobile?.refresh();
 }
 q('songLyricText').onclick=event=>{
  const id=event.target.closest('[data-source-word]')?.dataset.sourceWord;if(!id)return;const occurrence=lyricProjection.find(w=>w.source_id===id);
  selectTextWord(event,occurrence||wordOccurrence('source_'+id));
 };
 function openWordEntry(occurrence=null,time=player.time(),extend=false,backing=Boolean(occurrence?.backing)){
  if(!document)return;
  player.pause();
  const source=occurrence?document.words.find(w=>w.id===occurrence.source_id):null;
  const at=occurrence?.start??time;
  let start=source?.start??sourceTime(document,time);
  if(start==null){toast('Choose a normal music section for source lyric timing.');return;}
  const next=lyricProjection.find(w=>w.start>at+.001&&w.source_id!==source?.id&&Boolean(w.backing)===backing);
  const section=spans(document).find(s=>s.kind==='audio'&&s.mode==='normal'&&at>=s.at-.001&&at<=s.until+.001);
  if(!section){toast('Edit words in a normal music section before applying record gestures.');return;}
  if(source&&extend){
   const end=fitWordEnd({start,at,sectionEnd:section.end,next:next?.start,cursor:time});
   if(end!=null)mutate(()=>{source.end=end;checked(source);document.approved=false;});
  }
  const end=source?.end??Math.min(section.end,start+.5);
  inlineEdit={backing,id:source?.id||null,start,end,reference:source||document.words.find(w=>w.id===next?.source_id)};
  const input=q('songInlineWords');input.value=source?.text||'';input.hidden=false;
  input.style.left=clamp(X(at),5,Math.max(5,canvas.clientWidth-280))+'px';input.style.top=((backing?backingTop:leadTop)/timelineHeight*canvas.clientHeight)+'px';
  input.focus();input.select();
 }
 function closeWordEntry(focus=true){inlineEdit=null;q('songInlineWords').hidden=true;if(focus)canvas.focus({preventScroll:true});}
 function commitWordEntry(focus=true){
  if(!inlineEdit)return;
  const before=snapshot(),value=q('songInlineWords').value;
  if(!value.trim()){closeWordEntry(focus);return;}
  try{
   const made=insertWords(document,value,inlineEdit.start,inlineEdit.end,inlineEdit.reference,document.language,inlineEdit.id);
   for(const word of made){word.backing=inlineEdit.backing;word.vocal_lane=inlineEdit.backing?'secondary':'primary';word.vocal_override=true;}
   q('songLanguage').value=document.language;wordSelection=new Set(made.map(w=>w.id));wordAnchor=made[0].id;selected={kind:'word',id:'source_'+made[0].id};
   closeWordEntry(focus);changed(before);
  }catch(error){document=before;toast(error.message);if(!focus)closeWordEntry(false);}
 }
 globalThis.document.addEventListener('pointerdown',event=>{
  if(!inlineEdit||q('songInlineWords').contains(event.target))return;
  const target=event.target.closest('[data-source-word],[data-ribbon-word]');
  commitWordEntry(false);
  // Committing refreshes the word strips. Preserve the click that dismissed
  // the editor even if its original button was replaced in that refresh.
  if(target&&!target.isConnected){
   event.preventDefault();
   const occurrence=target.dataset.sourceWord?wordOccurrence('source_'+target.dataset.sourceWord):wordOccurrence(target.dataset.ribbonWord);
   selectTextWord(event,occurrence);canvas.focus({preventScroll:true});
  }
 },true);
 q('songInlineWords').onblur=()=>{if(inlineEdit)commitWordEntry(false);};
 q('songInlineWords').onkeydown=event=>{
  event.stopPropagation();
  if(event.key==='Escape'){event.preventDefault();closeWordEntry();return;}
  if(event.key==='Enter'&&!event.shiftKey){
   event.preventDefault();commitWordEntry();
  }
 };
 canvas.ondblclick=event=>{
  if(!document)return;const rect=canvas.getBoundingClientRect(),x=event.clientX-rect.left,y=(event.clientY-rect.top)*timelineHeight/rect.height;
  if(y<leadTop||y>lyricBottom)return;event.preventDefault();
  const hit=[...hits].reverse().find(h=>h.kind==='word'&&x>=h.x&&x<=h.x+h.w&&y>=h.y&&y<=h.y+h.h);
  const occurrence=hit?wordOccurrence(hit.id):null;if(occurrence){wordSelection.clear();selectWord(occurrence);}
  openWordEntry(occurrence,occurrence?player.time():T(x),true,y>=backingTop);
 };
 function editAtCursor(occurrence){const time=wordClick?.id===occurrence?.source_id&&performance.now()-wordClick.stamp<800?wordClick.time:player.time();openWordEntry(occurrence,time,true);}
 q('songWordRibbon').ondblclick=event=>{const id=event.target.closest('[data-ribbon-word]')?.dataset.ribbonWord;if(id)editAtCursor(wordOccurrence(id));};
 q('songLyricText').ondblclick=event=>{const id=event.target.closest('[data-source-word]')?.dataset.sourceWord;if(id)editAtCursor(wordOccurrence('source_'+id));};
 q('songAddWords').onclick=()=>openWordEntry();
 function copiedLyrics(){
  if(!document||loadingProject)throw Error('Choose a recording first.');
  lyricClipboard=copyWords(document,wordIds());
  q('songClipboardStatus').textContent=lyricClipboard.words.length+' words copied · paste at the playhead';
  return lyricClipboard;
 }
 function pastedLyrics(clip){
  if(!document||loadingProject)throw Error('Choose a recording first.');
  const time=player.time();
  const section=spans(document).find(s=>s.kind==='audio'&&s.mode==='normal'&&time>=s.at&&time<s.until);
  const at=section?section.start+time-section.at:null;
  if(at==null||!section)throw Error('Place the playhead in a normal music section to paste lyrics.');
  if(clip?.words?.some(word=>at+word.end>section.end+1e-8))throw Error('The copied lyrics will not fit in this music section. Choose an earlier playhead point.');
  const before=snapshot(),made=pasteWords(document,clip,at,data.source_duration);
  wordSelection=new Set(made.map(w=>w.id));wordAnchor=made[0].id;selected={kind:'word',id:'source_'+made[0].id};
  changed(before);canvas.focus({preventScroll:true});q('songClipboardStatus').textContent=made.length+' words pasted at '+stamp(time)+' · undo with Ctrl+Z';
 }
 const editingText=event=>event.target.closest('input,textarea,select,[contenteditable="true"]')||globalThis.getSelection()?.toString();
 host.addEventListener('copy',event=>{
  if(editingText(event)||!document||!selectedWords(document,wordIds()).length)return;
  const clip=copiedLyrics();event.preventDefault();event.clipboardData.setData(clipboardType,JSON.stringify(clip));event.clipboardData.setData('text/plain',clipboardText(clip));
 });
 host.addEventListener('paste',event=>{
  if(editingText(event)||!document)return;
  const raw=event.clipboardData.getData(clipboardType),text=event.clipboardData.getData('text/plain');
  let clip;
  try{clip=raw?JSON.parse(raw):lyricClipboard&&text===clipboardText(lyricClipboard)?lyricClipboard:null;}catch{toast('The copied lyric data is invalid. Copy the words again.');event.preventDefault();return;}
  if(!clip)return;
  event.preventDefault();try{pastedLyrics(clip);}catch(error){toast(error.message);}
 });
 q('songCopyWords').onclick=guard(async()=>{
  const clip=copiedLyrics();try{await navigator.clipboard.writeText(clipboardText(clip));}catch{q('songClipboardStatus').textContent+=' · use Paste lyrics in this Studio';}
 });
 q('songPasteWords').onclick=guard(()=>pastedLyrics(lyricClipboard));
 async function runAlignment(device='auto',refine=false){
  const request=ticket;
  q('songAlignmentStatus').textContent=refine?'Saving lyrics for refinement…':'Saving lyrics for alignment…';
  if(dirty||!revision)await save(refine?'Before lyric refinement':'Before lyric alignment');
  if(request!==ticket)return;
  if(dirty||JSON.stringify(document.words)!==JSON.stringify(data.project.words))throw Error('Lyrics changed while the alignment was being queued. Save and run it again.');
  const language=document.language,words=JSON.stringify(document.words);
  const result=await api(endpoint('/jobs'),{kind:'lyric_alignment',input_artifact_id:data.source_artifact_id||null,song_project_id:revision,language,force:true,device,refine});
  if(request!==ticket)return;
  requestedAlignment={id:result.id,language,words};alignmentFailure=null;
  q('songAlignmentStatus').textContent=(refine?'Refinement ':'Alignment ')+result.status+' · checked timings stay fixed; other timings load unless you edit the words.';
 }
 q('songAlign').onclick=guard(()=>runAlignment());
 q('songRefine').onclick=guard(()=>runAlignment('auto',true));
 const cpuButton=globalThis.document.createElement('button');cpuButton.id='songAlignCpu';cpuButton.className='secondary';
 cpuButton.textContent='Run here on CPU';cpuButton.onclick=guard(()=>runAlignment('cpu'));q('songAlign').after(cpuButton);
 function currentAlignment(){
  return row?.tasks?.find(task=>task.kind==='lyric_alignment'&&task.input_sha256===data?.source_sha256&&
   (task.recipe.input_artifact_id||null)===(data?.source_artifact_id||null)&&task.recipe.language===document?.language&&
   (!task.recipe.lyrics_sha256||task.recipe.lyrics_sha256===data?.lyrics_sha256));
 }
 function canLoadAlignmentAutomatically(){
  // A background completion may fill estimates, never saved timing corrections.
  if(!document||renderBusy)return false;
  const current=JSON.stringify(document.words);
  if(requestedAlignment?.id===currentAlignment()?.id&&requestedAlignment.language===document.language&&requestedAlignment.words===current)return true;
  return !document.approved&&current===JSON.stringify(data.project.words)&&
   document.words.every(word=>word.omitted||word.estimated||word.start==null);
 }
 async function loadAlignment(automatic=false){
  if(!document||!data||loadingProject)return;
  const request=ticket,sequence=++alignmentSequence,before=JSON.stringify(document.words),language=document.language;
  alignmentLoading=true;q('songLoadAlignment').disabled=true;
  try{
   // Validate against the current draft's checks, not only the anchors the worker received.
   const result=await api(endpoint('/alignment-preview'),{language,words:clone(document.words),
    source_sha256:data.source_sha256,input_artifact_id:data.source_artifact_id||null,task_id:currentAlignment()?.id||null});
   if(request!==ticket||sequence!==alignmentSequence)return;
   if(JSON.stringify(document.words)!==before||document.language!==language){
    if(automatic)return;
    throw Error('Lyrics changed while the alignment was loading. Load it again to apply the timings.');
   }
   if(automatic&&!canLoadAlignmentAutomatically())return;
   if(result.source_sha256!==data.source_sha256)throw Error('The alignment belongs to different audio. Reload this recording.');
   if(!result.lyric_task_id)throw Error('No completed alignment is available for this audio and language. Check the processing queue.');
   const matches=result.words.length===document.words.length&&result.words.every((word,index)=>
    word.id===document.words[index].id&&(word.source_text||word.text)===(document.words[index].source_text||document.words[index].text));
   if(!matches)throw Error('Source lyrics changed. This alignment was not applied to your edited words.');
   mutate(()=>{
    document.words=document.words.map((word,index)=>{if(word.confirmed||word.omitted)return word;const aligned=result.words[index];return {...word,
     start:aligned.start,end:aligned.end,confidence:aligned.confidence,estimated:Boolean(aligned.estimated),confirmed:false};});
    document.approved=false;
   });
   alignmentId=result.lyric_task_id;alignmentFailure=null;
   q('songAlignmentStatus').textContent=`${result.timed_words} / ${result.words.length} words aligned · loaded into the timeline`+(result.alignment_warnings?.length?' · '+result.alignment_warnings.join('; '):'');
  }catch(error){
   if(request!==ticket||sequence!==alignmentSequence)return;
   alignmentFailure={id:currentAlignment()?.id,message:error.message};
   q('songAlignmentStatus').textContent=error.message;
   if(!automatic)toast(error.message);
  }finally{
   if(request===ticket&&sequence===alignmentSequence){alignmentLoading=false;q('songLoadAlignment').disabled=false;}
  }
 }
 function updateAlignment(){
  const alignment=currentAlignment();
  if(!alignment||alignmentLoading)return;
  const live=processingItems.get(alignment.id),status=live?.status||alignment.status,progress=live?.progress||alignment.telemetry||{};
  if(alignmentFailure?.id===alignment.id){q('songAlignmentStatus').textContent=alignmentFailure.message;return;}
  if(status==='done'){
   if(alignment.id!==alignmentId){
    if(canLoadAlignmentAutomatically())loadAlignment(true);
    else q('songAlignmentStatus').textContent='Alignment done · newer alignment available. Load it to replace timings while keeping your lyric text.';
   }else if(!q('songAlignmentStatus').textContent)q('songAlignmentStatus').textContent=document.words.filter(word=>!word.estimated&&word.start!=null).length+' / '+document.words.length+' words aligned';
  }else{
   const reason=live?.reason||alignment.error||progress.message;
   const detail=['failed','interrupted'].includes(status)?' · Open Processing queue for the error and retry':reason?' · '+reason:'';
   q('songAlignmentStatus').textContent=(progress.remote?.name?'Alignment on '+progress.remote.name+' · ':'Alignment ')+status+detail;
  }
 }
 q('songLoadAlignment').onclick=()=>loadAlignment();
 async function render(kind){
  const request=ticket;
  const saved=dirty||!revision?await save('Before '+(kind==='mix_master'?'master':'preview')+' render'):data;
  if(request!==ticket)return;
  const start=range.end>range.start?range.start:player.time(),seconds=Math.max(1,Math.min(60,Math.ceil(range.end>range.start?range.end-range.start:30)));
  const result=await api(endpoint('/jobs'),{kind,song_project_id:saved.revision_id,input_artifact_id:saved.source_artifact_id||null,start:Math.min(start,duration(document)-.01),seconds});
  if(request!==ticket)return;
  renderPending=result.id;q('songRenderState').textContent=(kind==='mix_master'?'Master':'Preview')+' '+result.status+'…';renders();
 }
 q('songPreview').onclick=guard(()=>render('mix_preview'));q('songMaster').onclick=guard(()=>render('mix_master'));
 async function chooseMaster(id){
  const request=ticket;
  if(id&&!revision&&!dirty){
   const task=(row?.tasks||[]).find(t=>t.artifacts.some(a=>a.id===id));
   if(!task?.recipe.song_project_id){
    const value=await api(endpoint('/song-project')+'?'+new URLSearchParams({artifact:id}));
    if(request!==ticket)return;
    data=value;document=clone(value.project);revision=value.revision_id;resetPlayback();syncMix();lyricProjection=words(document);viewSpan=duration(document);rangeInputs();state();inspect();lyricText();
    const result=await api(endpoint('/waveform')+'?'+new URLSearchParams({artifact:id}));
    if(request!==ticket)return;
    wave=result;draw();
   }
  }
  releaseMaster=id||'';q('songMasterChoice').value=releaseMaster;await sourceChanged(releaseMaster);renders();
 }
 q('songMasterChoice').onchange=guard(()=>chooseMaster(q('songMasterChoice').value));
 function renders(){
  if(!row||!document)return;const tasks=(row.tasks||[]).filter(t=>t.recipe.song_project_id===revision);
  const active=tasks.filter(t=>['queued','running'].includes(t.status)),pending=tasks.find(t=>t.id===renderPending)||active[0];
  q('songMaster').disabled=renderBusy||active.some(t=>t.kind==='mix_master');q('songPreview').disabled=renderBusy||active.some(t=>t.kind==='mix_preview');
  const preview=tasks.find(t=>t.kind==='mix_preview'&&t.status==='done'&&t.artifacts.some(a=>a.kind==='preview_audio'&&a.available));
  if(preview&&!dirty&&preview.id!==lastPreview){
   lastPreview=preview.id;player.preview('/api/preparation/artifacts/'+encodeURIComponent(preview.artifacts.find(a=>a.kind==='preview_audio').id),preview.recipe.start,preview.recipe.seconds);q('songListen').options[1].disabled=false;
  }
  const masters=(row.tasks||[]).filter(t=>t.kind==='mix_master'&&t.status==='done').flatMap(t=>t.artifacts.filter(a=>a.kind==='master_candidate'&&a.available).map(a=>({id:a.id,current:t.recipe.song_project_id===revision,time:t.completed_at,task:t.id})));
  if(data.reused_master_id&&!masters.some(m=>m.id===data.reused_master_id))masters.unshift({id:data.reused_master_id,current:true,time:data.versions[0]?.created_at});
  const signature=JSON.stringify([masters,releaseMaster,revision]);if(signature!==masterSignature){
   masterSignature=signature;q('songMasterChoice').replaceChildren(new Option('Choose release master…',''),...masters.map(m=>new Option((m.current?'✓ Current timeline':'Earlier render')+' · '+new Date(m.time).toLocaleTimeString(),m.id)));q('songMasterChoice').value=releaseMaster;
  }
  if(pending?.status==='failed')q('songRenderState').textContent=pending.error;
  else if(active.length)q('songRenderState').textContent=active.map(t=>(t.kind==='mix_master'?'Master':'Preview')+' '+t.status).join(' · ')+'…';
  else{
   const latest=masters.find(m=>m.current),chosen=masters.find(m=>m.id===releaseMaster);
   if(latest&&!dirty&&(!releaseMaster||latest.task===renderPending)){releaseMaster=latest.id;q('songMasterChoice').value=releaseMaster;renderPending='';sourceChanged(releaseMaster).catch(error=>toast(error.message));}
   q('songRenderState').textContent=dirty?'Save and render to include these edits.':(chosen?.current||latest?.id===releaseMaster)?'Current timeline master selected for release.':latest?'Current timeline master ready. Choose it for release.':revision?'Render a master of this timeline before finishing preparation.':'';
  }
 }
 q('songRestore').onclick=guard(async()=>{const request=ticket;const value=await api(endpoint('/song-project')+'?'+new URLSearchParams({revision:q('songVersions').value}));if(request!==ticket)return;mutate(()=>{document=clone(value.project);syncMix();});});
 q('songReload').onclick=guard(async()=>{
  const request=ticket,value=await api(endpoint('/song-project'));if(request!==ticket)return;resetPlayback();data=value;revision=value.revision_id;document=clone(value.project);dirty=false;undo=[];redo=[];selected=null;syncMix();lyricProjection=words(document);versions(value.versions);cache();rangeInputs();state();draw();inspect();lyricText();renders();
 });
 const resize=new ResizeObserver(()=>draw());resize.observe(canvas);
 const visibility=new IntersectionObserver(([entry])=>{canvasOnscreen=entry.isIntersecting;if(canvasOnscreen)draw();});visibility.observe(canvas);
 mobile=createMobileLyrics({root,getProject:()=>document,getWords:()=>lyricProjection,getSelection:()=>selected?.kind==='word'?wordOccurrence(selected.id)?.source_id:null,isPlaying:player.active,getTime:player.time,
  layout(compact){
   if(mobileFocus===compact)return;mobileFocus=compact;
   [timelineHeight,leadTop,backingTop,lyricBottom,wordHeight]=compact?[320,114,214,314,58]:[580,220,350,474,48];
   canvas.dataset.logicalHeight=timelineHeight;preview.layout({height:timelineHeight,lead:leadTop,backing:backingTop});
   if(document&&!compact){viewSpan=duration(document);viewStart=0;rangeInputs();}draw();
  },
  focus(items){
   if(!document||!items.length||drag||inlineEdit)return;
   const first=Math.min(...items.map(w=>w.start)),last=Math.max(...items.map(w=>w.end)),total=duration(document);
   viewSpan=Math.min(total,Math.max(2,Math.min(8,last-first+.8)));
   const target=selected?.kind==='word'?items.find(w=>w.id===selected.id):null;
   const anchor=player.active()?player.time():target?.start??first;
   viewStart=clamp(anchor>first+viewSpan-.8?anchor-viewSpan/3:first-.4,0,Math.max(0,total-viewSpan));
   canvas.dataset.focusStart=String(viewStart);canvas.dataset.focusSpan=String(viewSpan);rangeInputs();draw();
  },
  select:occurrence=>selectTextWord({},occurrence),
  playLine:guard(async items=>{if(!items.length)return;player.pause();const start=Math.min(...items.map(w=>w.start)),end=Math.max(...items.map(w=>w.end));player.seek(start);player.setStop(end);await player.play();clock();})
 });
 return {
  mobileWorkspace:workspace=>mobile.mount(workspace),
  processingStatus(status){processingItems=new Map((status.items||[]).map(item=>[item.id,item]));updateAlignment();},
  artifact:()=>releaseMaster,chooseSource:chooseMaster,onSourceChange:fn=>sourceChanged=fn,canSwitch:()=>!renderBusy,
  releaseReady(){if(!document||!data||dirty||renderBusy||loadingProject)throw Error('Save the song timeline before finishing preparation');if(revision&&releaseMaster!==data.reused_master_id&&!row?.tasks.some(t=>t.kind==='mix_master'&&t.status==='done'&&t.recipe.song_project_id===revision&&t.artifacts.some(a=>a.id===releaseMaster&&a.available)))throw Error('Render and select a master of the latest saved song timeline before finishing');},
  time:player.time,play:player.play,pause:()=>{player.pause();audition.pause();},seek:player.seek,isPlaying:player.active,
  range:()=>{if(range.end<=range.start)throw Error('Select a range on the song timeline first');const fade=Math.min(.1,(range.end-range.start)/4);return {...range,fade_in:fade,fade_out:fade};},
  duration:()=>duration(document),source:()=>data?.source_artifact_id||null,
  mixChanged(){if(!document||restoreMix)return;mutate(()=>{document.mix=clone(getMix());document.stem_task_id=getStems?.()||null;});},
  artworkChanged(){if(!document||restoreMix)return;mutate(()=>{document.artwork_id=getArtwork()||null;});},
  async update(project){
   row=project;if(!project?.ready)return;
   globalThis.document.getElementById('audio')?.pause();
   if(project.generation_id===gid&&document){
    renders();if(!frame&&!root.hidden)frame=requestAnimationFrame(tick);updateAlignment();return;
   }
   cache();
   const request=++ticket;loadingProject=true;host.inert=true;resetPlayback();gid=project.generation_id;document=null;data=null;dirty=false;wave=null;canvas.dataset.waveform='loading';selected=null;wordSelection.clear();wordAnchor=null;inlineEdit=null;q('songInlineWords').hidden=true;ribbonSignature='';q('songWordRibbon').replaceChildren();undo=[];redo=[];releaseMaster='';masterSignature='';knownVersions='';renderPending='';
   alignmentLoading=false;alignmentFailure=null;requestedAlignment=null;q('songLoadAlignment').disabled=false;q('songAlignmentStatus').textContent='';
   recordingName.load(project.generation_id);
   q('songTitle').textContent=project.title;q('songSaveState').textContent='Loading song…';
   try{
   const value=await api(endpoint('/song-project'));if(request!==ticket)return;data=value;revision=value.revision_id;document=clone(value.project);alignmentId=value.lyric_task_id;
   const remembered=sessionDrafts.get(gid);
   let draft=remembered;
   if(!draft){try{draft=JSON.parse(localStorage.getItem('gbr-song-draft:'+gid)||'null');}catch{}}
   if(draft?.source_sha256===value.source_sha256){
    if(draft.dirty===true||(draft.dirty===undefined&&draft.revision_id===revision&&!equivalentDraft(draft.project,document))){document=clone(draft.project);dirty=true;revision=draft.revision_id;undo=draft.undo||[];redo=draft.redo||[];}
    if(draft.revision_id===revision)releaseMaster=draft.releaseMaster||'';
   }
   if(!revision&&!dirty){document.mix=clone(getMix());document.stem_task_id=getStems?.()||null;document.artwork_id=getArtwork()||null;}
   syncMix();lyricProjection=words(document);viewSpan=Math.min(remembered?.viewSpan||duration(document),duration(document));viewStart=clamp(remembered?.viewStart||0,0,Math.max(0,duration(document)-viewSpan));range=remembered?.range||{start:0,end:Math.min(30,viewSpan)};versions(value.versions);rangeInputs();state();draw();inspect();lyricText();renders();
   loadingProject=false;host.inert=false;cache();
   updateAlignment();
   if(!frame&&!root.hidden)frame=requestAnimationFrame(tick);
   if(!library.length){try{const result=await api('/preparation/sounds');if(request!==ticket)return;library=result.sounds;libraryList();}catch(error){if(request===ticket)q('songImportStatus').textContent=error.message;}}
   if(request!==ticket)return;
   api(endpoint('/waveform')+(value.source_artifact_id?'?'+new URLSearchParams({artifact:value.source_artifact_id}):'')).then(result=>{if(request===ticket){wave=result;canvas.dataset.waveform='ready';draw();}}).catch(error=>{if(request===ticket){canvas.dataset.waveform='failed';toast(error.message);}});
   }catch(error){if(request!==ticket)return;document=null;data=null;loadingProject=false;q('songSaveState').textContent=error.message;draw();throw error;}
  },
  close(){cache();++ticket;loadingProject=false;inlineEdit=null;q('songInlineWords').hidden=true;resetPlayback(true);if(frame)cancelAnimationFrame(frame);frame=null;}
 };
}
