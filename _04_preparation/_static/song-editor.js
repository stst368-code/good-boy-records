import {planLyricConfiguration} from './lyric-configuration.js';
import {uid,clone,size,spans,duration,sounds,words,warp,split,insertGap,gesture,duplicate,remove,move,cutRange,setJoinFade,sourceRanges,addVocalCuts,restoreVocalCut,projectedVocalCuts} from './song-model.js';
import {createSongPreview} from './song-preview.js';
import {createLightPreview,timelineCues,waveformFade} from './song-light-preview.js';
import {createSongPlayer} from './song-player.js';
import {initReleaseTempo,fitTempoSections,releaseTempoClock} from './song-tempo.js';
import {loadDictionary,wordCensorship,currentDictionary,classifyLyricPhrase,applyTrackCensorship} from '/static/censorship-client.js';
import {snapWordTiming,waveformPeak,waveformDetailStep} from './waveform-tools.js';
import {recordingNameControl} from '/static/studio-ui.js';
import {shiftWordTiming} from './timeline.js';
import {sourceTime,selectedWords,censorPhrase,nudgeWords,resizeWords,pauseWord,wordParts,movePartBoundary,insertWords,copyWords,pasteWords,followStart,lyricBlocks,editLyricBlocks,partShares,setPartShare,percentageShares} from './lyric-tools.js';
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const stamp=seconds=>`${Math.floor(Math.max(0,seconds)/60)}:${(Math.max(0,seconds)%60).toFixed(2).padStart(5,'0')}`;
const clamp=(value,low,high)=>Math.max(low,Math.min(high,value));
let lyricClipboard=null;
const clipboardType='application/x-gbr-lyrics+json';
const clipboardText=clip=>clip.words.map(w=>w.text).join(' ');

export function initSongEditor({root,api,toast,scoped=false,getMix,setMix,getArtwork,setArtwork,setArtworkLayers,getStems}){
 let timelineHeight=360,leadTop=120,backingTop=196,lyricBottom=270,wordHeight=25,wordPitch=27,laneGeometry=[];
 const transport=(suffix='')=>`<div class="song-transport song-playback" role="group" aria-label="${suffix?'Playback below timeline':'Playback above timeline'}"><output id="songClock${suffix}" class="song-clock">0:00 / 0:00</output><button id="songPlay${suffix}" class="song-play" aria-label="Play song${suffix?' (below timeline)':''}">▶ Play</button><button id="songFollow${suffix}" class="secondary song-follow" aria-label="Follow playhead${suffix?' (below timeline)':''}" aria-pressed="true">Follow</button><label class="song-speed"><span>Speed <output id="songSpeedValue${suffix}">100%</output></span><div class="song-speed-track"><input id="songSpeed${suffix}" type="range" min="0" max="160" step="1" value="80" aria-label="Playback speed${suffix?' (below timeline)':''}" aria-valuetext="100%"><div class="song-speed-ticks" aria-hidden="true"><span>20%</span><span>100%</span><span>150%</span></div></div></label><div class="song-history"><button id="songUndo${suffix}" class="secondary" title="Undo entire edit · Ctrl+Z" aria-label="Undo${suffix?' (below timeline)':''}">↶ Undo</button><button id="songRedo${suffix}" class="secondary" title="Redo entire edit · Ctrl+Shift+Z" aria-label="Redo${suffix?' (below timeline)':''}">↷ Redo</button></div></div>`;
 const host=globalThis.document.createElement('section');host.className='song-editor prep-card';host.setAttribute('aria-label','Song timeline editor');
 host.innerHTML=`
 <header class="song-heading"><div><span class="song-eyebrow">SONG STUDIO</span><h2 id="songTitle">Your song, one timeline</h2></div><div class="song-save"><span id="songSaveState" role="status">Loading…</span><button id="songSave">Save version</button></div></header>
 <div class="song-preview-row"></div>
 ${transport()}
 <div class="song-timeline-tools"><label>Listen to<select id="songListen"><option value="draft">Arrangement · edits + clips</option><option value="processed" disabled>Processed preview</option></select></label><div class="song-zoom"><button id="songZoomOut" class="secondary" aria-label="Zoom out">−</button><output id="songZoomLabel">Fit</output><button id="songZoomIn" class="secondary" aria-label="Zoom in">+</button><button id="songFit" class="secondary">Fit</button></div><label class="song-detail-control">Waveform<select id="songWaveformDetail" aria-label="Waveform resolution"><option value="auto">Auto detail</option><option value="overview">Overview</option><option value="50">50 ms</option><option value="10">10 ms</option><option value="fine">Finest</option></select></label><output id="songWaveformResolution"></output><div class="song-cut-tools" role="group" aria-label="Music cutting"><button id="songQuickSplit" class="secondary" title="Split music at playhead">Split</button><button id="songCutRange" class="secondary" title="Ripple-delete selected music and crossfade the join">Cut range</button><label>Join<select id="songJoinFade" aria-label="Cut join crossfade"><option value="0">Hard cut</option><option value=".01">10 ms</option><option value=".025" selected>25 ms</option><option value=".05">50 ms</option><option value=".1">100 ms</option><option value=".25">250 ms</option></select></label><button id="songMuteVocalRange" class="secondary" title="Remove isolated vocals in selected range, preserving music">Mute vocals</button></div><span id="songTimelineRange" class="song-hint"></span><button type="button" id="songSetPoi" class="secondary">Set POI here</button><button type="button" id="songPreviewPoi" class="secondary" disabled>Play from POI</button><output id="songSnapStatus">Ctrl-drag · snap to waveform</output></div>
 <div id="songEditingTools" class="song-tools" role="toolbar" aria-label="Song editing tools"><button id="songSplit" class="secondary">Split at playhead</button><button id="songBreak" class="secondary">＋ Silence</button><button id="songNeedle" class="secondary">Needle break</button><label>Selected range<select id="songGesture"><option value="">Record gesture…</option><option value="scratch">Vinyl scratch</option><option value="stop">Record stop</option><option value="start">Record start</option><option value="stutter">Stutter / repeat</option><option value="reverse">Reverse</option><option value="mute">Mute music</option><option value="normal">Normal playback</option></select></label></div>
 <div class="song-touch-tools" role="group" aria-label="Touch timeline controls"><label>Touch tool<select id="songTouchMode"><option value="edit">Edit / move</option><option value="pan">Pan</option><option value="range">Select range</option><option value="select">Select words</option></select></label><button id="songTouchEdit" type="button" class="secondary">Edit word</button><button id="songTouchLeft" type="button" class="secondary" aria-label="Nudge selected words earlier by 50 milliseconds">−50ms</button><button id="songTouchRight" type="button" class="secondary" aria-label="Nudge selected words later by 50 milliseconds">＋50ms</button><button id="songTouchInspector" type="button" class="secondary">Selection ↓</button><p id="songTouchHint">Drag words to move them. Pinch to zoom. Drag empty space to pan.</p></div>
 <div class="song-canvas-wrap"><canvas id="songTimeline" height="360" tabindex="0" role="application" aria-label="Song timeline. Click a line marker to select its display block. Drag words or edges to adjust timing. Ctrl-drag snaps to nearby waveform attacks and quiet boundaries. Alt-drag trims a neighbour. Ctrl-click adds words; Shift-click selects a range. Press Enter to focus the word editor below."></canvas></div>
 ${transport("Bottom")}
 <p id="songHint" class="song-hint">Drag the ruler to select a range. Music sections carry their lyrics and attached clips when moved.</p>
 <div class="song-bottom"><section class="song-library" aria-label="Reusable sound library"><div class="song-library-heading"><h3>Sound library <span id="songSoundCount"></span></h3><label class="song-import">＋ Import audio<input id="songImport" type="file" accept="audio/*,.wav,.flac,.mp3,.ogg,.m4a,.aiff" multiple></label></div><input id="songSoundSearch" type="search" placeholder="Search your sounds…" aria-label="Search sound library"><p class="song-hint" id="songImportStatus" role="status">Drop clips onto the timeline, or add at the playhead. Imports stay in your library.</p><div id="songSoundList"></div></section><section class="song-inspector" aria-label="Selected timeline object"><h3 id="songInspectorTitle">Selection</h3><select id="songObjectPick" aria-label="Select a timeline object"></select><div id="songInspector"></div></section></div>
 <details class="song-lyrics"><summary>Lyrics · <span id="songLyricState">not approved</span></summary><div class="song-lyric-toolbar"><button id="songAlign" class="secondary">Run lyric alignment</button><button id="songRefine" class="secondary">Fine-tune unchecked words</button><button id="songSyllables" class="secondary">Split unsplit words</button><button id="songLoadAlignment" class="secondary">Load latest alignment</button><label>Alignment window<select id="songAlignmentWindow"><option value="6">6 seconds</option><option value="12">12 seconds</option><option value="24" selected>24 seconds</option><option value="36">36 seconds</option></select></label><button id="songExportAlignment" class="secondary">Export alignment comparison</button><button id="songSeparateVocals" class="secondary">Separate vocals (Demucs)</button><output id="songVocalStatus" role="status"></output><button id="songClearChecks" class="secondary" title="Let a later alignment change selected timings">Clear selected timing checks</button><button id="songAddWords" class="secondary">＋ Words at playhead</button><button id="songCopyWords" class="secondary" title="Copy selected lyrics · Ctrl+C">Copy lyrics</button><button id="songPasteWords" class="secondary" title="Paste at the playhead · Ctrl+V; overlapping words move right">Paste lyrics</button><output id="songClipboardStatus" role="status"></output><button id="songUnplaced" class="secondary" hidden>Unplaced words</button><button id="songUncertain" class="secondary" hidden>Review uncertain timings</button><button id="songApprove">Approve lyrics</button><label>Languages<input id="songLanguage" maxlength="500" value="en" placeholder="en, ro"></label><output id="songAlignmentStatus" role="status"></output></div></details>
 <footer class="song-render"><div><strong>Ready to hear the full mix?</strong><p class="song-hint">Draft playback auditions edits and clips. Render to hear mastering effects and automation.</p></div><button id="songPreview">Render range preview</button><button id="songMaster" class="primary">Render master</button><select id="songMasterChoice" aria-label="Release master"><option value="">Choose release master…</option></select><output id="songRenderState" role="status"></output></footer>
 <details class="song-versions"><summary>Saved versions</summary><div class="prep-actions"><select id="songVersions" aria-label="Saved song version"></select><button id="songRestore" class="secondary">Restore as draft</button><button id="songReload" class="secondary">Reload latest saved</button></div></details>`;
 root.querySelector('#prepWorkspace').prepend(host);
 const q=id=>root.querySelector('#'+id),canvas=q('songTimeline'),ctx=canvas.getContext('2d');
 canvas.dataset.logicalHeight=timelineHeight;
 const snapStatus=q('songSnapStatus');
 const recordingName=recordingNameControl({root:host.querySelector('.song-heading'),api,toast});
 let gid='',data=null,document=null,row=null,wave=null,library=[],selected=null,revision=null,dirty=false,canvasOnscreen=true;
 let viewStart=0,viewSpan=1,range={start:0,end:0},undo=[],redo=[],hits=[],drag=null,ticket=0,frame=null,lastDraw=0;
 let sourceChanged=async()=>{},releaseMaster='',renderPending='',renderBusy=false;
 let restoreMix=false,knownVersions='',alignmentId='',lyricProjection=[],lastPreview='',masterSignature='';
 let alignmentLoading=false,alignmentSequence=0,alignmentFailure=null,requestedAlignment=null,changedAlignment=new Set();
 let processingItems=new Map(),pendingVocalCuts=new Map(),stemOnlyTasks=new Set();
 let wordSelection=new Set(),wordAnchor=null;
 let playbackSpeed=100,detailLoading=false,detailFailed=false;
 const sessionDrafts=new Map();
 let censorAnnotations=new Map();
 let censorSaving=false;
 let trackPhrases=[],trackRulesStatus='loading',trackCensorSaving=false,trackCensorIds=new Set(),nextTrackRulesRead=0;
 let previewCensorCache=null;
 function refreshCensor(){
  const original=document?.words||[],effective=applyTrackCensorship(original,trackPhrases);
  trackCensorIds=new Set(effective.filter((word,i)=>word!==original[i]).map(word=>word.id));
  censorAnnotations=wordCensorship(effective)||new Map();
 }
 function previewCensoredWords(){
  const matcher=globalThis.GBRCensor;
  if(!previewCensorCache||previewCensorCache.input!==lyricProjection||previewCensorCache.phrases!==trackPhrases||previewCensorCache.matcher!==matcher){
   previewCensorCache={input:lyricProjection,phrases:trackPhrases,matcher,words:applyTrackCensorship(lyricProjection,trackPhrases)};
  }
  return previewCensorCache.words;
 }
 globalThis.addEventListener('gbr:censorship',()=>{if(document){refreshCensor();inspect();draw();}});
 loadDictionary(api).catch(error=>toast(error.message));
 let loadingProject=false,localDraftStored=true;
 const endpoint=(suffix='')=>'/preparation/projects/'+encodeURIComponent(gid)+suffix;
 const sourceUrl=()=>'/api/preparation/audio/'+encodeURIComponent(gid)+(data?.source_artifact_id?'?'+new URLSearchParams({artifact:data.source_artifact_id}):'');
 try{q('songWaveformDetail').value=localStorage.getItem('gbr-waveform-detail')||'auto';}catch{}
 const clipUrl=scoped?id=>'/api/preparation/sounds/'+encodeURIComponent(id)+'/audio?'+new URLSearchParams({recording:gid}):undefined;
 const player=createSongPlayer({getProject:()=>document,sourceUrl,clipUrl,getStemAssets:id=>{const task=row?.tasks?.find(t=>t.id===id),assets=task?.artifacts||[];const vocal=assets.find(a=>a.kind==='stem_vocals'&&a.available),backing=assets.find(a=>a.kind==='stem_accompaniment'&&a.available);return vocal&&backing?{vocals:'/api/preparation/artifacts/'+encodeURIComponent(vocal.id),accompaniment:'/api/preparation/artifacts/'+encodeURIComponent(backing.id)}:null;},toast,onTick:()=>clock()});
 let contrastInput={valueAsNumber:1};
 const preview=createSongPreview({host,getWords:previewCensoredWords,getTime:()=>player.time(),getDuration:()=>duration(document),getMetadata:()=>row,getContrast:()=>contrastInput.valueAsNumber});
 preview.section.querySelector('header').insertAdjacentHTML('beforeend','<label>Lyric contrast <input id="songLyricContrast" type="range" min="0" max="2" step=".01" value="1"><output id="songLyricContrastValue">1.00×</output></label>');
 contrastInput=q('songLyricContrast');
 const paintContrast=()=>{q('songLyricContrastValue').value=contrastInput.valueAsNumber.toFixed(2)+'×';preview.update();};
 contrastInput.oninput=paintContrast;
 contrastInput.onchange=()=>mutate(()=>{document.lyric_contrast=contrastInput.valueAsNumber;});
 const lights=createLightPreview(host);
 host.querySelector('.song-preview-row').append(preview.section,lights.panel);
 const follow=q('songFollow'),suffixes=['','Bottom'];
 function setFollow(enabled,persist=true){
  for(const suffix of suffixes)q('songFollow'+suffix).setAttribute('aria-pressed',String(enabled));
  if(persist)try{localStorage.setItem('gbr-song-follow',String(enabled));}catch{}
  if(enabled&&document){viewStart=followStart(player.time(),viewStart,viewSpan,duration(document));rangeInputs();draw();}
 }
 try{setFollow(localStorage.getItem('gbr-song-follow')!=='false',false);}catch{}
 for(const suffix of suffixes)q('songFollow'+suffix).onclick=()=>setFollow(follow.getAttribute('aria-pressed')!=='true');
 function sliderPosition(percent){return percent<=100?percent-20:80+Math.round((percent-100)*80/50);}
 function sliderPercent(position){return position<=80?position+20:100+Math.round((position-80)*50/80);}
 function setPlaybackSpeed(percent,apply=true){
  percent=clamp(Math.round(percent),20,150);const changed=percent!==playbackSpeed;playbackSpeed=percent;
  for(const suffix of suffixes){
   const slider=q('songSpeed'+suffix);slider.value=sliderPosition(percent);slider.setAttribute('aria-valuetext',percent+'%');q('songSpeedValue'+suffix).value=percent+'%';
  }
  if(changed&&apply)player.setSpeed(percent/100);
 }
 for(const suffix of suffixes){
  const slider=q('songSpeed'+suffix);
  slider.oninput=()=>setPlaybackSpeed(sliderPercent(Number(slider.value)));
  slider.addEventListener('wheel',event=>{if(event.deltaY){event.preventDefault();setPlaybackSpeed(playbackSpeed+(event.deltaY<0?1:-1));}},{passive:false});
  slider.onkeydown=event=>{
   const next={ArrowLeft:playbackSpeed-1,ArrowDown:playbackSpeed-1,ArrowRight:playbackSpeed+1,ArrowUp:playbackSpeed+1,Home:20,End:150,PageUp:playbackSpeed+10,PageDown:playbackSpeed-10}[event.key];
   if(next!==undefined){event.preventDefault();setPlaybackSpeed(next);}
  };
  slider.ondblclick=()=>setPlaybackSpeed(100);
 }
 const touchMode=q('songTouchMode');
 touchMode.onchange=()=>{q('songTouchHint').textContent={edit:'Drag words to move them. Pinch to zoom. Drag empty space to pan.',pan:'Drag to pan without moving words. Pinch to zoom.',range:'Drag across the timeline to select a range or a group of words.',select:'Tap words to add or remove them from the selection.'}[touchMode.value];};
 const selectionEvent=event=>touchMode.value==='select'&&touchMode.offsetParent!==null?{shiftKey:event.shiftKey,ctrlKey:true,metaKey:event.metaKey}:event;
 q('songTouchEdit').onclick=()=>focusWordEditor();
 for(const [id,delta] of [['songTouchLeft',-.05],['songTouchRight',.05]])q(id).onclick=()=>mutate(()=>nudgeWords(document,wordIds(),delta,data.source_duration));
 q('songTouchInspector').onclick=()=>q('songInspectorTitle').scrollIntoView({block:'center',behavior:globalThis.matchMedia('(prefers-reduced-motion:reduce)').matches?'instant':'smooth'});
 const pointers=new Map();let pinch=null;
 const audition=new Audio();audition.preload='none';
 function resetPlayback(close=false){
  if(close)player.close();else player.reset();
  audition.pause();chooseSpeedPreview=false;lastPreview='';q('songListen').value='draft';q('songListen').options[1].disabled=true;
  setPlaybackSpeed(100,false);
 }
 const guard=fn=>async(...args)=>{try{await fn(...args);}catch(error){toast(error.message);q('songSaveState').textContent=error.message;}};
 let chooseSpeedPreview=false;
 const tempoPanel=initReleaseTempo({
  mount:root.querySelector('.prep-effect-rack h3'),toast,
  getRange:()=>{if(range.end-range.start<.02)throw Error('Select a range of at least 0.02 seconds on the timeline.');return range;},
  apply:tempo=>mutate(()=>{
   if(tempo.percent!==100||tempo.sections.length)document.tempo=tempo;
   else delete document.tempo;
  }),
  seekRange:section=>{range={start:section.start,end:section.end};player.seek(section.start);rangeInputs();draw();},
  preview:guard(()=>render('mix_preview',{selectOnReady:true}))
 });
 const snapshot=()=>clone(document);
 function cache(){
  if(!gid||!document||!data||loadingProject)return;
  const draft={revision_id:revision,source_sha256:data.source_sha256,project:clone(document),dirty,
   undo:undo.slice(),redo:redo.slice(),viewStart,viewSpan,range:{...range},releaseMaster,alignmentChanges:[...changedAlignment]};
  sessionDrafts.set(gid,draft);
  try{
   if(!scoped){
    if(dirty)localStorage.setItem('gbr-song-draft:'+gid,JSON.stringify({revision_id:revision,source_sha256:data.source_sha256,project:document,dirty:true}));
    else localStorage.removeItem('gbr-song-draft:'+gid);
   }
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
 const uncertainWords=()=>document?.words.filter(w=>!w.omitted&&!w.confirmed&&(w.estimated||w.start==null||w.end==null||(typeof w.confidence==='number'&&w.confidence<.5)))||[];
 function state(){
  if(document)tempoPanel.show(document.tempo,duration(document));
  q('songSaveState').textContent=dirty?(localDraftStored?'Unsaved edits · local draft':'Unsaved edits · kept in this session; save a version'):revision?'Saved · '+revision.slice(0,8):'Original audio · ready to edit';
  for(const suffix of suffixes){q('songUndo'+suffix).disabled=!undo.length;q('songRedo'+suffix).disabled=!redo.length;}q('songSave').disabled=renderBusy||(!dirty&&!!revision&&!pendingWordField());
  const unplaced=document?.words.filter(w=>!w.omitted&&w.start==null)||[];
  q('songUnplaced').hidden=!unplaced.length;q('songUnplaced').textContent=unplaced.length+' unplaced · select next';
  const uncertain=uncertainWords();q('songUncertain').hidden=!uncertain.length;q('songUncertain').textContent=uncertain.length+' uncertain · select next';q('songUncertain').title='Unconfirmed estimated, unplaced or confidence below 0.5; checked words are excluded.';
  q('songLyricState').textContent=document?.approved?'approved':'not approved';q('songApprove').textContent=document?.approved?'Lyrics approved ✓':'Approve lyrics';q('songApprove').setAttribute('aria-pressed',String(Boolean(document?.approved)));root.dispatchEvent(new Event('gbr-release-readiness'));
 }
 function changed(before,{inspectSelection=true}={}){
  if(document.poi!=null)document.poi=Math.min(document.poi,Math.max(0,duration(document)-.001));
  if(duration(document)<duration(before))fitTempoSections(document.tempo,duration(document));
  if(JSON.stringify(before)===JSON.stringify(document))return;
  undo.push(before);if(undo.length>60)undo.shift();redo=[];dirty=true;
  const musicChanged=JSON.stringify([before.segments,before.sounds,before.vocal_cuts||[]])!==JSON.stringify([document.segments,document.sounds,document.vocal_cuts||[]]);
  const audioChanged=musicChanged||JSON.stringify(before.mix)!==JSON.stringify(document.mix)||before.stem_task_id!==document.stem_task_id||JSON.stringify(before.tempo)!==JSON.stringify(document.tempo);
  if(audioChanged){player.invalidate(musicChanged);q('songListen').value='draft';q('songListen').options[1].disabled=true;lastPreview='';}
  lyricProjection=words(document);viewSpan=Math.min(Math.max(.25,viewSpan),duration(document));viewStart=clamp(viewStart,0,Math.max(0,duration(document)-viewSpan));
  range.start=clamp(range.start,0,duration(document));range.end=clamp(range.end,range.start,duration(document));
  rangeInputs();cache();state();draw();if(inspectSelection)inspect();renders();
 }
 function mutate(fn,options){if(!document)return;const before=snapshot();try{fn();changed(before,options);}catch(error){document=before;lyricProjection=words(document);toast(error.message);draw();inspect();}}
 function syncMix(){
  restoreMix=true;setMix(document.mix,document.stem_task_id);setArtwork(document.artwork_id||'');
  setArtworkLayers?.(document.artwork_layers||{},Boolean(data?.artwork_layers_supported));
  q('songAlignmentWindow').closest('label').hidden=q('songExportAlignment').hidden=!data?.alignment_study_supported;
  q('songLanguage').value=document.language;q('songSensitivity').value=document.lighting.sensitivity;contrastInput.value=document.lyric_contrast??1;paintContrast();restoreMix=false;
 }
 function history(backwards){
  const from=backwards?undo:redo,to=backwards?redo:undo;if(!from.length)return;
  const before=snapshot();to.push(before);document=from.pop();dirty=true;
  const musicChanged=JSON.stringify([before.segments,before.sounds,before.vocal_cuts||[]])!==JSON.stringify([document.segments,document.sounds,document.vocal_cuts||[]]);
  if(musicChanged||JSON.stringify(before.mix)!==JSON.stringify(document.mix)||before.stem_task_id!==document.stem_task_id||JSON.stringify(before.tempo)!==JSON.stringify(document.tempo)){player.invalidate(musicChanged);q('songListen').value='draft';q('songListen').options[1].disabled=true;lastPreview='';}
  syncMix();lyricProjection=words(document);viewSpan=clamp(viewSpan,.25,Math.max(.25,duration(document)));viewStart=clamp(viewStart,0,Math.max(0,duration(document)-viewSpan));cache();rangeInputs();state();draw();inspect();renders();
 }
 function requireAudioEditSupport(){
  if(!data?.timeline_audio_edits)throw Error('Update the hosted Cloud Studio to save or process these edits. Your changes are kept in this browser’s draft.');
 }
 async function save(label='Song edit'){
  if(!document)throw Error('Choose a song first');if(renderBusy)throw Error('Wait for this version to finish saving');
  const field=pendingWordField();if(field)applyWordEditor(field);
  if(document.tempo&&!data?.release_tempo_supported)throw Error('Update Studio to save release speed effects.');
  if(document.vocal_cuts?.length||document.segments.some(segment=>segment.crossfade_in>0)||
     document.words.some(word=>word.parts?.some(part=>part.emphasis!=null&&part.emphasis!==100)))requireAudioEditSupport();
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
  renders();
 });
 function rangeInputs(){
  const total=duration(document);
  Object.assign(canvas.dataset,{viewStart:String(viewStart),viewSpan:String(viewSpan),rangeStart:String(range.start),rangeEnd:String(range.end),totalDuration:String(total)});
  q('songZoomLabel').value=viewSpan>=total-.01?'Fit':stamp(viewSpan);
  q('songTimelineRange').textContent=range.end>range.start+.005?'Selected '+stamp(range.end-range.start):'';
  q('songCutRange').disabled=range.end-range.start<.02;q('songMuteVocalRange').disabled=range.end-range.start<.01;
 }
 async function ensureWaveDetail(){
  const mode=q('songWaveformDetail').value;
  if(!wave||wave.detail_peaks||detailLoading||detailFailed||mode==='overview'||mode==='auto'&&viewSpan/Math.max(1,canvas.clientWidth-100)>=wave.peak_step/2)return;
  const request=ticket,sourceWave=wave;detailLoading=true;q('songWaveformResolution').value='Loading detail…';
  try{const detail=await player.waveformDetail();if(request===ticket&&wave===sourceWave){wave={...wave,detail_peaks:detail};draw();}}
  catch(error){if(request===ticket){detailFailed=true;q('songWaveformResolution').value='Overview only';toast('Fine waveform unavailable: '+error.message);}}
  finally{if(request===ticket){detailLoading=false;draw();}}
 }
 q('songWaveformDetail').onchange=()=>{try{localStorage.setItem('gbr-waveform-detail',q('songWaveformDetail').value);}catch{}draw();ensureWaveDetail();};
 function timelineLayout(){
  const height=Math.max(320,Math.round(canvas.clientHeight));
  if(!laneGeometry.length||timelineHeight!==height){
   timelineHeight=height;const top=30,gap=4,space=height-top-5*gap-2;
   let y=top;
   laneGeometry=[['MUSIC',.24],['SOUNDS',.10],['PRIMARY',.25],['SECONDARY',.25],['EFFECTS',.08],['LIGHTS',.08]].map(([name,share])=>{const lane={name,y,height:space*share};y+=lane.height+gap;return lane;});
   leadTop=laneGeometry[2].y;backingTop=laneGeometry[3].y;lyricBottom=backingTop+laneGeometry[3].height;
   preview.layout({height,lead:leadTop,backing:backingTop});
  }
  // Most lyric lanes have no overlaps. Give their words the full usable
  // height, only reserving a second row when simultaneous words need it.
  let overlap=false;const last=[-Infinity,-Infinity];
  for(const word of lyricProjection){
   if(word.end<=viewStart||word.start>=viewStart+viewSpan)continue;
   const lane=word.backing?1:0;if(word.start<last[lane]-1e-7)overlap=true;
   last[lane]=Math.max(last[lane],word.end);
  }
  wordHeight=clamp(Math.floor((laneGeometry[2].height-19)/(overlap?2:1))-1,18,46);wordPitch=wordHeight+2;
  Object.assign(canvas.dataset,{logicalHeight:height,leadTop,backingTop,lyricBottom,wordHeight,wordPitch,soundTop:laneGeometry[1].y,musicBottom:laneGeometry[0].y+laneGeometry[0].height,lightTop:laneGeometry[5].y,lightHeight:laneGeometry[5].height});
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
  if(!document||!canvas.clientWidth||!canvas.clientHeight)return;timelineLayout();
  const autoEvents=lights.update(document,wave,player.time()),resolution=q('songWaveformDetail').value,pixelSeconds=viewSpan/Math.max(1,canvas.clientWidth-100);
  if(wave&&!detailLoading){const step=waveformDetailStep(wave,resolution,pixelSeconds);q('songWaveformResolution').value=step?(Math.round(step*10000)/10)+' ms':'';q('songWaveformResolution').title=wave.detail_peaks?'Actual decoded audio extrema':'Overview cache; zoom in or choose fine detail';}
  const dpr=Math.min(2,window.devicePixelRatio||1),w=canvas.clientWidth,h=timelineHeight;
  if(canvas.width!==Math.round(w*dpr)||canvas.height!==h*dpr){canvas.width=Math.round(w*dpr);canvas.height=h*dpr;}
  ctx.setTransform(dpr,0,0,dpr,0,0);ctx.clearRect(0,0,w,h);ctx.fillStyle='#0a1118';ctx.fillRect(0,0,w,h);hits=[];ctx.font='11px ui-monospace,monospace';
  const [musicLane,soundTrack,primaryLane,secondaryLane,effectLane,lightLane]=laneGeometry;
  q('songPreviewPoi').disabled=document.poi==null;
  for(const lane of laneGeometry){
   ctx.fillStyle='#0d1822';ctx.fillRect(0,lane.y,w,lane.height);
   if(!['PRIMARY','SECONDARY'].includes(lane.name))label(lane.name,9,lane.y+Math.min(16,lane.height-2),78,'#8ba3b6');
  }
  ctx.save();ctx.beginPath();ctx.rect(90,0,w-100,h);ctx.clip();
  const divisions=Math.max(2,Math.min(6,Math.floor((w-100)/92)));
  for(let i=0;i<=divisions;i++){const x=90+(w-100)*i/divisions;ctx.strokeStyle='#22313c';ctx.beginPath();ctx.moveTo(x,25);ctx.lineTo(x,h);ctx.stroke();label(stamp(viewStart+viewSpan*i/divisions),x+4,18,75,'#8ba3b6');}
  for(const segment of spans(document)){
   if(segment.until<viewStart||segment.at>viewStart+viewSpan)continue;
   const left=X(segment.at),width=X(segment.until)-left,chosen=selected?.kind==='music'&&selected.id===segment.id;
   box(left,musicLane.y+3,width,musicLane.height-6,segment.kind==='gap'?'#1c2730':'#203844',chosen?'#f0bd67':'#395763',{kind:'music',id:segment.id});
   if(segment.kind==='audio'&&segment.mode!=='mute'&&wave){
    const pieces=warp(segment);ctx.strokeStyle='#78c4c6';ctx.beginPath();
    for(let x=Math.max(90,Math.ceil(left));x<Math.min(w-10,left+width);x++){
     const local=T(x)-segment.at,piece=pieces.find(p=>local>=p[0]&&local<=p[1]);if(!piece)continue;
     const source=piece[2]+(local-piece[0])/(piece[1]-piece[0])*(piece[3]-piece[2]);
     const peak=waveformPeak(wave,source,resolution,pixelSeconds*Math.abs((piece[3]-piece[2])/(piece[1]-piece[0]))),mid=musicLane.y+musicLane.height*.56,amplitude=musicLane.height*.33;ctx.moveTo(x,mid+peak[0]*amplitude);ctx.lineTo(x,mid+peak[1]*amplitude);
    }ctx.stroke();
   }
   label(segment.kind==='gap'?(segment.label||'Silence'):(segment.label||'Music')+(segment.mode!=='normal'?' · '+segment.mode:''),Math.max(94,left+8),musicLane.y+15,width-12,chosen?'#f4c77d':'#d3e5eb');
   if(width>65&&musicLane.height>53)label(stamp(size(segment)),Math.max(94,left+8),musicLane.y+musicLane.height-5,width-12,'#839baa');
  }
  for(const section of spans(document).filter(s=>s.overlap>0)){
   const x=X(section.at),right=X(section.at+section.overlap);
   ctx.fillStyle='#d4bc7159';ctx.fillRect(x,musicLane.y+3,Math.max(3,right-x),musicLane.height-6);
   ctx.strokeStyle='#e0c182';ctx.beginPath();ctx.moveTo(x,musicLane.y+musicLane.height-4);ctx.lineTo(right,musicLane.y+4);ctx.moveTo(x,musicLane.y+4);ctx.lineTo(right,musicLane.y+musicLane.height-4);ctx.stroke();
  }
  for(const cut of projectedVocalCuts(document)){
   const left=X(cut.position),right=X(cut.until),y=musicLane.y+musicLane.height-14;
   box(left,y,right-left,11,'#733b3a','#d98b7f',{kind:'vocal-cut',id:cut.id,left,right});
   label('Vocal muted',Math.max(93,left+3),y+9,right-left-6,'#ffc2b3');
  }
  let soundLane=0;for(const sound of sounds(document)){
   const x=X(sound.position),width=X(sound.position+sound.duration)-x,sh=Math.max(8,(soundTrack.height-5)/2),y=soundTrack.y+2+(soundLane++%2)*(sh+1);
   box(x,y,width,sh,'#3c3150',selected?.id===sound.id?'#f0bd67':'#8b6dab',{kind:'sound',id:sound.id});label(sound.label||'Sound',Math.max(93,x+5),y+Math.min(12,sh-1),width-8,'#e3c8f4');
  }
  let dragGuide=null;
  const guidedWord=drag?.mode==='word'&&!drag.touchSelect&&drag.wordSegment?.mode==='normal'?wordOccurrence(drag.hit.id):null;
  for(const [backing,base] of [[false,leadTop],[true,backingTop]]){
   for(const [index,block] of lyricBlocks(lyricProjection.filter(w=>Boolean(w.backing)===backing)).entries()){
    const start=block[0].start,end=Math.max(...block.map(w=>w.end)),x=X(start),right=X(end);
    box(x,base+1,right-x,14,'#243c4a','#698da1',{kind:'block',id:block[0].id});
    ctx.font='11px system-ui';label('↳ '+(index+1)+' · '+block.map(w=>w.text).join(' '),Math.max(94,x+3),base+11,right-Math.max(94,x+3)-2,'#a9c8d9');
   }
   const occupied=[-Infinity,-Infinity];
   for(const word of lyricProjection.filter(w=>Boolean(w.backing)===backing)){
    if(word.end<viewStart||word.start>viewStart+viewSpan)continue;
    const x=X(word.start),right=X(word.end),index=occupied.findIndex(end=>end<=x+.01),lane=index<0?0:index;occupied[lane]=right;
    const y=base+16+lane*wordPitch,width=Math.max(3,right-x),chosen=wordSelection.has(word.source_id),playing=player.time()>=word.start&&player.time()<word.end;
    if(word===guidedWord)dragGuide={x,right,y};
    box(x,y,width,wordHeight,playing?'#8c6a2c':changedAlignment.has(word.source_id||word.id)&&!word.confirmed?'#22546D':backing?'#3e3154':word.confirmed?'#214536':'#4e4128',chosen?'#ffd079':censorAnnotations.get(word.source_id||word.id)?.modes.length?'#c87566':changedAlignment.has(word.source_id||word.id)&&!word.confirmed?'#69CEEF':'#6b6653',{kind:'word',id:word.id,left:x,right});
    if(width>=18){
     ctx.fillStyle=chosen?'#ffd07966':'#d2c4a333';
     for(const edge of [x+1,right-10]){ctx.fillRect(edge,y+wordHeight-9,9,8);ctx.fillStyle=chosen?'#ffe3af':'#d4cab6';ctx.fillRect(edge+4,y+wordHeight-7,1,4);ctx.fillStyle=chosen?'#ffd07966':'#d2c4a333';}
    }
    if(width>18){
     const inset=4;
     ctx.save();ctx.beginPath();ctx.rect(Math.max(91,x+inset),y,Math.max(0,Math.min(right-inset,w-10)-Math.max(91,x+inset)),wordHeight);ctx.clip();
     ctx.font=(backing?'italic ':'')+(wordHeight>=33?16:13)+'px system-ui,sans-serif';ctx.fillStyle='#f7efdd';ctx.fillText(word.text,Math.max(93,x+inset),y+(word.parts?.length>1?Math.min(20,wordHeight*.49):Math.min(21,wordHeight-5)));ctx.restore();
    }
    if(word.parts?.length>1&&word.parts.map(p=>p.text).join('')===word.text){
     const section=spans(document).find(s=>s.id===word.segment_id),editable=section?.mode==='normal';
     word.parts.forEach((part,i)=>{
      const left=x+(right-x)*part.start,end=x+(right-x)*part.end,top=y+wordHeight-Math.min(16,wordHeight*.46);
      ctx.fillStyle=i%2?'#5d9fa65c':'#cfa96e4d';ctx.fillRect(left,top,Math.max(0,end-left),wordHeight-(top-y));
      if(wordHeight>=30){ctx.font='10px system-ui';label(part.text,left+3,top+12,end-left-5,'#e9e5d9');}
      if(i===word.parts.length-1||!editable||end<90||end>canvas.clientWidth-10)return;
      ctx.fillStyle='#8ae5d7';ctx.fillRect(end-1,top,2,wordHeight-(top-y));ctx.beginPath();ctx.moveTo(end-4,top);ctx.lineTo(end+4,top);ctx.lineTo(end,top+5);ctx.fill();
      hits.push({kind:'part',id:word.id,index:i,x:end-6,y:top-2,w:12,h:wordHeight-(top-y)+2});
     });
    }
   }
  }
  for(const [index,effect] of (document.mix.effects||[]).entries()){
   if(effect.bypassed)continue;const start=effect.range?.start||0,end=effect.range?.end||duration(document),left=X(start),right=X(end),eh=Math.max(8,(effectLane.height-5)/2),y=effectLane.y+2+(index%2)*(eh+1);
   box(left,y,right-left,eh,'#243b3b','#467476',{kind:'effect',id:index});label(effect.preset.replaceAll('_',' '),Math.max(94,left+4),y+Math.min(11,eh-1),right-left-8,'#b6d7d0');
   if(effect.automation?.length){ctx.strokeStyle='#b4e4c0';ctx.beginPath();effect.automation.forEach((p,i)=>{const x=X(p.time),py=y+eh-1-p.value/100*(eh-2);i?ctx.lineTo(x,py):ctx.moveTo(x,py);});ctx.stroke();}
  }
  // Teal energy-rise envelope stays independent of gold hand-placed cues.
  ctx.fillStyle='#65b9bf70';
  for(const event of autoEvents){
   if(event.time<viewStart-.8||event.time>viewStart+viewSpan)continue;
   const x=X(event.time),height=Math.max(2,(lightLane.height-3)*event.strength*.7);
   ctx.fillRect(x,lightLane.y+lightLane.height-height,Math.max(2,X(event.time+event.duration)-x),height);
  }
  for(const cue of timelineCues(document)){
   const left=X(cue.start),right=X(cue.end),y=lightLane.y+2,ch=lightLane.height-4;
   box(left,y,right-left,ch,'#51442a','#d1b473',{kind:'light',id:cue.index,left,right});
   if(right-left>=16){
    ctx.fillStyle='#efd29a';for(const x of [left+1,right-3])ctx.fillRect(x,y+3,2,Math.max(3,ch-6));
    label('✦ '+(cue.label||'Cue'),Math.max(94,left+6),y+Math.min(14,ch-2),right-Math.max(94,left+6)-5,'#f2d88b');
   }
   if(selected?.kind==='light'&&selected.id===cue.index){
    dragGuide={x:left,right,y};
    if(cue.fade){
     const length=cue.end-cue.start,marker=X(cue.start+cue.fade.start);
     ctx.strokeStyle='#a8f0d9';ctx.beginPath();ctx.moveTo(marker,y+ch);ctx.lineTo(marker,musicLane.y+1);ctx.stroke();
     hits.push({kind:'light-fade',id:cue.index,x:marker-5,y,w:10,h:ch});
     ctx.beginPath();
     for(let i=0;i<=64;i++){
      const t=length*i/64,point=X(cue.start+t),height=y+ch-GBRLighting.fadeAt(cue.fade,Math.min(t,length-.001),length)*(ch-2);
      i?ctx.lineTo(point,height):ctx.moveTo(point,height);
     }
     ctx.stroke();
    }
   }
  }
  if(range.end>range.start){ctx.fillStyle='#e5b56513';ctx.fillRect(X(range.start),25,X(range.end)-X(range.start),h-25);ctx.strokeStyle='#c79e5b';ctx.strokeRect(X(range.start),25,X(range.end)-X(range.start),h-25);}
  if(dragGuide){
   const pixel=x=>(Math.floor(x*dpr)+.5)/dpr, left=pixel(dragGuide.x), top=musicLane.y+1;
   ctx.save();ctx.strokeStyle='#ffd079';ctx.lineWidth=1;ctx.beginPath();
   ctx.moveTo(left,dragGuide.y);ctx.lineTo(left,top);
   if(dragGuide.right!=null){const right=pixel(dragGuide.right);ctx.lineTo(right,top);ctx.lineTo(right,dragGuide.y);}
   ctx.stroke();ctx.restore();
  }
  if(drag?.snap){const x=X(drag.snap.timeline);ctx.save();ctx.strokeStyle='#80e3d4';ctx.setLineDash([4,3]);ctx.beginPath();ctx.moveTo(x,26);ctx.lineTo(x,h);ctx.stroke();ctx.restore();label('Snap '+stamp(drag.snap.timeline),Math.min(w-110,Math.max(94,x+5)),34,105,'#a5f5e9');}
  if(document.poi!=null){
   const x=X(document.poi);
   if(x>=90&&x<=w-10){
    ctx.strokeStyle='#55dded';ctx.beginPath();ctx.moveTo(x,22);ctx.lineTo(x,h);ctx.stroke();
    ctx.fillStyle='#55dded';ctx.fillRect(x-3,23,6,12);label('POI',x+6,34,40,'#55dded');
    hits.push({kind:'poi',x:x-7,y:23,w:14,h:19});
   }
  }
  const playhead=X(player.time());ctx.strokeStyle='#f9ebd1';ctx.lineWidth=1.5;ctx.beginPath();ctx.moveTo(playhead,24);ctx.lineTo(playhead,h);ctx.stroke();ctx.lineWidth=1;ctx.restore();preview.update();
 }
 function clock(){
  if(player.active()&&!frame&&!root.hidden&&!globalThis.document.hidden)frame=requestAnimationFrame(tick);
  for(const suffix of suffixes){
   q('songClock'+suffix).dataset.time=String(player.time());q('songClock'+suffix).value=stamp(player.time())+' / '+stamp(duration(document));
   const button=q('songPlay'+suffix);button.textContent=player.active()?'Ⅱ Pause':'▶ Play';button.setAttribute('aria-label',(player.active()?'Pause song':'Play song')+(suffix?' (below timeline)':''));
  }
 }
 function tick(time){
  frame=null;if(root.hidden||globalThis.document.hidden)return;
  if(time-lastDraw>45){lastDraw=time;if(document&&player.active()&&!drag&&follow.getAttribute('aria-pressed')==='true'){const next=followStart(player.time(),viewStart,viewSpan,duration(document));if(next!==viewStart){viewStart=next;rangeInputs();}}clock();if(canvasOnscreen)draw();else {preview.update();lights.update(document,wave,player.time());}}
  if(player.active()&&!frame)frame=requestAnimationFrame(tick);
 }
 globalThis.document.addEventListener('visibilitychange',()=>{if(globalThis.document.hidden){if(player.scrubbing())canvas.onpointercancel();}else if(!root.hidden){clock();draw();}});


 const input=(label,key,value,min,max,step='.01')=>`<label>${esc(label)}<input data-key="${key}" type="number" step="${step}" min="${min}" max="${max}" value="${Number.isFinite(value)?Math.round(value*1000)/1000:value}"></label>`;
 function wordOccurrence(id){
  const visible=lyricProjection.find(w=>w.id===id);if(visible)return visible;
  const source=typeof id==='string'&&id.startsWith('source_')?document.words.find(w=>w.id===id.slice(7)):null;
  return source?(lyricProjection.find(w=>w.source_id===source.id)||{...source,id:'source_'+source.id,source_id:source.id,outside:true}):null;
 }
 function wordIds(){
  if(selected?.kind!=='word')return new Set();
  if(!wordSelection.size){const word=wordOccurrence(selected.id);if(word)wordSelection.add(word.source_id);}
  return wordSelection;
 }
 function selectedCueWord(){
  const word=selected?.kind==='word'?wordOccurrence(selected.id):null;
  if(!word||word.outside||!Number.isFinite(word.start)||!Number.isFinite(word.end))return null;
  const length=word.end-word.start;
  return length>=.01-1e-8&&length<=120?word:null;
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
  inspect();draw();
 }
 function inspect(){
  if(!document)return;refreshCensor();const panel=q('songInspector'),field=pendingWordField();
  if(field&&field===globalThis.document.activeElement)return;
  panel.parentElement.dataset.empty=String(!selected);q('songInspectorTitle').textContent='Selection';
  const options=[...spans(document).map(s=>({value:'music|'+s.id,label:stamp(s.at)+' · '+(s.label||(s.kind==='gap'?'Silence':'Music'))})),
   ...sounds(document).map(s=>({value:'sound|'+s.id,label:stamp(s.position)+' · '+s.label})),
   ...(document.mix.effects||[]).map((s,i)=>({value:'effect|'+i,label:'Effect · '+s.preset.replaceAll('_',' ')})),
   ...document.lighting.cues.map((s,i)=>({value:'light|'+i,label:'Light · '+(s.label||'Cue')})),...(document.vocal_cuts||[]).map(c=>({value:'vocal-cut|'+c.id,label:stamp(c.start)+' · Muted vocal'}))];
  if(selected?.kind==='word')options.push({value:'word|'+selected.id,label:'Selected lyric word'});
  q('songObjectPick').innerHTML='<option value="">Select an object…</option>'+options.map(o=>`<option value="${esc(o.value)}">${esc(o.label)}</option>`).join('');
  q('songObjectPick').hidden=['word','new-words'].includes(selected?.kind);
  q('songObjectPick').value=selected?selected.kind+'|'+selected.id:'';
  if(!selected){panel.innerHTML='<p class="song-hint">Select a music section, sound clip, lyric word or light cue to edit it here.</p><p><strong>Needle break</strong> lifts the record, pauses the song and resumes with a needle drop.</p>'+input('New break length / seconds','break',2,.1,120);return;}
  if(selected.kind==='new-words'){
   q('songInspectorTitle').textContent=(selected.backing?'Insert secondary lyrics at ':'Insert primary lyrics at ')+stamp(selected.at);
   panel.innerHTML=`<fieldset class="song-emphasis"><legend>Word editor</legend><div class="song-part-edit"><input data-word-parts="" aria-label="New lyrics" spellcheck="false" enterkeyhint="done"><button type="button" data-apply-words>Insert</button><button type="button" data-cancel-words class="secondary">Cancel</button></div><output class="song-part-status" aria-live="polite"></output></fieldset>`;
  }else if(selected.kind==='music'){
   const index=document.segments.findIndex(s=>s.id===selected.id),object=document.segments[index];if(!object){selected=null;return inspect();}
   q('songInspectorTitle').textContent=object.kind==='gap'?'Silence / break':'Music section';
   panel.innerHTML=`<label>Name<input data-key="label" value="${esc(object.label)}"></label><div class="song-fields">${object.kind==='gap'?input('Length / s','duration',object.duration,.01,120):input('Source in / s','start',object.start,0,data.source_duration)+input('Source out / s','end',object.end,0,data.source_duration)+input('Gain / dB','gain_db',object.gain_db||0,-60,12,.5)+(index>0&&document.segments[index-1].kind==='audio'?input('Join crossfade / s','crossfade_in',object.crossfade_in||0,0,Math.min(.5,size(object)/2,size(document.segments[index-1])/2),.005):'')}</div>${object.kind==='audio'?`<label>Playback<select data-key="mode">${['normal','mute','scratch','stop','start','stutter','reverse'].map(mode=>`<option ${object.mode===mode?'selected':''}>${mode}</option>`).join('')}</select></label><button data-object="attachEffects" class="secondary">Attach effect rack to this section</button><p class="song-hint">${object.effects?.length||0} attached effects follow this section when moved or repeated.</p>`:''}<div class="prep-actions"><button data-object="left" class="secondary">← Move</button><button data-object="right" class="secondary">Move →</button><button data-object="duplicate" class="secondary">Repeat</button><button data-object="remove" class="secondary">Delete segment</button></div>`;
  }else if(selected.kind==='sound'){
   const object=document.sounds.find(s=>s.id===selected.id);if(!object){selected=null;return inspect();}
   const absolute=sounds(document).find(s=>s.id===object.id).position,clip=library.find(c=>c.id===object.clip_id);
   q('songInspectorTitle').textContent=clip?.name||object.label||'Sound clip';
   panel.innerHTML=`<label>Name<input data-key="label" value="${esc(object.label)}"></label><div class="song-fields">${input('Timeline start / s','position',absolute,0,duration(document))+input('Clip trim in / s','trim',object.trim,0,clip?.duration||120)+input('Length / s','duration',object.duration,.01,clip?.duration||120)+input('Volume / dB','gain_db',object.gain_db,-60,12,.5)+input('Fade in / s','fade_in',object.fade_in,0,object.duration)+input('Fade out / s','fade_out',object.fade_out,0,object.duration)+input('Duck music / dB','duck_db',object.duck_db,-36,0,.5)+input('Pan · L −1 / R +1','pan',object.pan,-1,1,.1)}</div><label class="prep-checkbox"><input type="checkbox" data-key="anchor" ${object.segment_id?'checked':''}>Follow the music section underneath</label><div class="prep-actions"><button data-object="duplicateSound" class="secondary">Duplicate</button><button data-object="remove" class="secondary">Remove</button></div>`;
  }else if(selected.kind==='word'){
   const occurrence=wordOccurrence(selected.id),word=document.words.find(w=>w.id===occurrence?.source_id);if(!word){selected=null;wordSelection.clear();wordAnchor=null;return inspect();}
   const chosen=document.words.filter(w=>wordIds().has(w.id)),allApproved=chosen.every(w=>w.confirmed);
   const count=wordIds().size,annotation=censorAnnotations.get(word.id),dictionary=currentDictionary();
   q('songInspectorTitle').textContent=count>1?count+' words · '+word.text:'Fine tune · '+word.text;
   let phrase='',phraseError='';try{phrase=censorPhrase(document,wordIds());}catch(error){phraseError=error.message;}
   const trackTerm=globalThis.GBRCensor?.normalise(phrase)||'';
   const hasTrackRule=trackPhrases.includes(trackTerm);
   const censorSource=word.censor_override&&word.censor_override!=='auto'?'This generation · '+(word.censor_override==='never'?'allow':'censor')
      :trackCensorIds.has(word.id)?'Censored by a track rule across takes.':'Automatic · current global dictionary.';
   const matches=[...new Map((annotation?.matches||[]).map(h=>[h.entry_id||'override',h])).values()];
   panel.innerHTML=`
    <fieldset class="song-word-selection"><legend>Selection &amp; lines</legend>
     <div class="song-line-actions" role="group" aria-label="Lyric display markers">
      <button type="button" data-object="deleteWords">Delete text only</button><button type="button" data-object="switchLane">Switch to ${word.backing?'Primary':'Secondary'}</button>
      <button type="button" data-object="lineSplit">Break before selection</button><button type="button" data-object="lineJoin">Join previous line</button>
      <button type="button" data-object="lineSplitAfter">Break after selection</button><button type="button" data-object="lineJoinNext">Join next line</button><button type="button" data-object="muteWords">Remove vocal audio</button>
      <button id="songWordLight" type="button" data-object="wordLight" ${selectedCueWord()?'':'disabled'}>Add light cue for word</button>
      <button type="button" data-object="applyConfiguration">Apply configuration to all</button>
      <button type="button" data-object="wordApprove" aria-pressed="${allApproved}" ${!allApproved&&chosen.some(w=>w.omitted||w.start==null||w.end==null)?'disabled':''}>${allApproved?'Unapprove timing':'Approve timing'}</button>
     </div>
     ${word.start==null?'<button type="button" data-object="placeWord">Place selected word at playhead</button>':''}
     <label>Language${count>1?' · all selected':''}<input data-key="language" value="${esc(word.language||document.language.split(',')[0].trim())}" maxlength="8" placeholder="en"></label>
    </fieldset>
    <fieldset class="song-emphasis"><legend>Word editor</legend>
     <div class="song-part-edit"><input data-word-parts="${esc(word.id)}" value="${esc(word.parts?.map(p=>p.text).join('|')||word.text)}" aria-label="Word text and emphasis splits" aria-describedby="songWordEditorHint" spellcheck="false" enterkeyhint="done"><button type="button" data-insert-split class="secondary" aria-label="Insert emphasis separator" title="Insert | at the text cursor">|</button></div>
     <p id="songWordEditorHint" class="song-hint">Edit the text or use | to split emphasis. Press Enter to apply.</p>
     <div class="song-part-lengths">${(word.parts?.length?word.parts:[{text:word.text,start:0,end:1,emphasis:100}]).map((part,i)=>`<label>${esc(part.text)}<span class="song-percent-input"><input data-part-weight="${i}" type="number" min="1" max="${101-(word.parts?.length||1)}" step="1" value="${word.parts?.length?partShares(word.parts)[i]:100}" ${word.parts?.length>1?'':'disabled'} aria-label="${esc(part.text)} share percent"><span>%</span></span><span class="song-part-emphasis-label">Emphasis</span><span class="song-percent-input"><input data-part-emphasis="${i}" type="number" min="0" max="200" step="1" value="${Math.round(part.emphasis??100)}" aria-label="${esc(part.text)} emphasis percent"><span>%</span></span></label>`).join('')}</div>
     ${word.parts?.length>1?'<button data-object="clearParts" class="secondary">Whole word</button>':''}
     <output class="song-part-status" aria-live="polite"></output>
    </fieldset>
    <fieldset class="song-word-censor"><legend>Censorship</legend>
     <label>This generation<select data-key="censor_override"><option value="auto" ${!word.censor_override||word.censor_override==='auto'?'selected':''}>Automatic · track and global rules</option><option value="always" ${word.censor_override==='always'?'selected':''}>Censor for this gen only</option><option value="never" ${word.censor_override==='never'?'selected':''}>Allow for this gen only</option></select></label>
     <section class="song-censor-info" aria-label="Censorship matches"><strong>${annotation?.modes.length?annotation.modes.map(m=>m==='profanity'?'Profanity':'Corporate').join(' + '):dictionary?'Allowed in both modes':'Loading dictionary…'}</strong><p>${censorSource}</p>${matches.length?'<ul>'+matches.map(h=>`<li>${esc(h.phrase)}${h.indices.length>1?' · phrase: '+esc(h.indices.map(i=>document.words[i].text).join(' ')):''}${h.entry?' · '+esc(h.entry.categories.join(', '))+' · sources: '+esc(h.entry.sources.map(s=>s.id).join(', ')):''}${h.entry?` <button type="button" data-censor-edit="${esc(h.entry_id)}">Edit entry</button>`:''}</li>`).join('')+'</ul>':''}</section>
     <section class="song-censor-classify" aria-label="Censor across takes of this track"><strong>This track · all takes</strong><div class="prep-actions"><button type="button" data-track-censor="${hasTrackRule?'remove':'add'}" ${!trackTerm||trackRulesStatus!=='ready'||trackCensorSaving?'disabled':''}>${hasTrackRule?'Remove track rule':'Censor for track'}</button></div><p class="song-hint">${trackRulesStatus==='unavailable'?'Track rules are unavailable on this Studio connection.':!phrase?esc(phraseError):'Applies to matching lyrics across takes. This generation’s override takes priority.'}</p></section>
     ${scoped?'':`<section class="song-censor-classify" aria-label="Add lyrics to global censor book"><strong>Global censor book</strong><p>${phrase?'<q>'+esc(phrase)+'</q>':esc(phraseError)}</p><div class="prep-actions"><button type="button" data-censor-classify="profanity" ${!phrase||censorSaving?'disabled':''}>Add as Profanity</button><button type="button" data-censor-classify="corporate" ${!phrase||censorSaving?'disabled':''}>Add as Corporate</button></div><p class="song-hint">Profanity includes Corporate.</p></section>
     <div class="prep-actions"><button type="button" data-censor-add>Add selection to dictionary</button><button type="button" data-censor-open>Open dictionary</button></div>`}
    </fieldset>`;
   if(scoped)for(const button of panel.querySelectorAll('[data-censor-edit]'))button.remove();
  }else if(selected.kind==='vocal-cut'){
   const cut=document.vocal_cuts?.find(c=>c.id===selected.id);if(!cut){selected=null;return inspect();}
   q('songInspectorTitle').textContent='Vocal audio removed';
   panel.innerHTML=`<p class="song-hint">Source ${stamp(cut.start)} → ${stamp(cut.end)} · accompaniment and duration preserved</p><button data-object="restoreVocal" class="secondary">Restore vocal audio &amp; lyrics</button>`;
  }else if(selected.kind==='light'){
   const cue=document.lighting.cues[selected.id];if(!cue){selected=null;return inspect();}q('songInspectorTitle').textContent='Light cue';
   const at=cue.segment_id?(spans(document).find(s=>s.id===cue.segment_id)?.at||0)+cue.offset:cue.at;
   panel.innerHTML=`<label>Name<input data-key="label" value="${esc(cue.label)}"></label><div class="song-fields">${input('Timeline start / s','at',at,0,duration(document))+input('Length / s','duration',cue.duration,.01,120)+input('Whole-sky intensity','boost',cue.boost,0,3,.1)}</div><button data-object="removeLight" class="secondary">Remove cue</button>`;
   const pattern=cue.pattern||{mode:'bloom',rate:1,direction:'clockwise',width:.25,trail:true,fill:false};
   panel.insertAdjacentHTML('beforeend',`<fieldset><legend>Light pattern</legend><div class="song-fields"><label>Mode<select data-pattern="mode">${Object.entries({bloom:'Whole galaxy',strobe:'Strobe',random:'Random stars',loop:'Orbit / chase'}).map(([k,v])=>`<option value="${k}" ${pattern.mode===k?'selected':''}>${v}</option>`).join('')}</select></label>
   ${pattern.mode!=='bloom'?input('Cycles / second','pattern_rate',pattern.rate,.1,2,.1):''}
   ${['random','loop'].includes(pattern.mode)?input(pattern.mode==='loop'?'Chase width (fraction)':'Star density (fraction)','pattern_width',pattern.width,.05,1,.05):''}
   ${pattern.mode==='loop'?'<label>Direction<select data-pattern="direction"><option value="clockwise" '+(pattern.direction==='clockwise'?'selected':'')+'>Clockwise</option><option value="counterclockwise" '+(pattern.direction==='counterclockwise'?'selected':'')+'>Counterclockwise</option></select></label>':''}</div>
   ${['loop','random'].includes(pattern.mode)?`<label class="prep-checkbox"><input type="checkbox" data-pattern="trail" ${pattern.trail?'checked':''}>Soft trail / fade</label>`:''}
   ${pattern.mode==='loop'?`<label class="prep-checkbox"><input type="checkbox" data-pattern="fill" ${pattern.fill?'checked':''}>Keep stars illuminated after sweep</label>`:''}</fieldset>`);
   const fade=cue.fade||defaultFade(cue);
   panel.insertAdjacentHTML('beforeend',`<fieldset><legend>Fade</legend>
    <label class="prep-checkbox"><input type="checkbox" data-fade="enabled" ${cue.fade?'checked':''}>Custom fade</label>
    ${cue.fade?`<div class="song-fields">${input('Fade start / s into cue','fade_start',fade.start,0,cue.duration)}
     ${input('Fade strength','fade_strength',fade.strength,0,1)}
     <label>Curve<select data-fade="curve">${['linear','exponential','logarithmic'].map(value=>`<option ${fade.curve===value?'selected':''}>${value}</option>`).join('')}${fade.curve==='waveform'?'<option selected value="waveform">Waveform guided</option>':''}</select></label></div>
     <label class="prep-checkbox"><input type="checkbox" data-fade="guide" ${fade.curve==='waveform'?'checked':''}>Waveform Guide</label>
     ${fade.curve==='waveform'?`<div class="song-fields"><label>Audio source<select data-fade="source">${Object.entries({mix:'Full mix',vocals:'Vocal stem',accompaniment:'Instrumental stem'}).map(([value,label])=>`<option value="${value}" ${fade.source===value?'selected':''}>${label}</option>`).join('')}</select></label>
     ${input('Smoothing / s','fade_smoothing',fade.smoothing,.03,2)}
     ${input('Sensitivity','fade_sensitivity',fade.sensitivity,.1,3)}</div>
     <label class="prep-checkbox"><input type="checkbox" data-fade="fade_only" ${fade.fade_only?'checked':''}>Fade only</label><button data-object="regenerateLight" class="secondary">Regenerate envelope</button>`:''}`:''}</fieldset>`);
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
 function defaultFade(cue){
  return {start:Math.max(0,cue.duration-.35),strength:1,curve:'linear',source:'mix',smoothing:.25,sensitivity:1,fade_only:true};
 }
 async function regenerateLight(index){
  const project=document,cue=timelineCues(project).find(item=>item.index===index),version=ticket;
  if(!cue||cue.fade?.curve!=='waveform')return;
  const signature=JSON.stringify(cue),stem=project.stem_task_id||matchingStems()?.id;
  const audio=await player.lightAudio(cue.fade.source,stem);
  if(version!==ticket||signature!==JSON.stringify(timelineCues(document).find(item=>item.index===index)))return;
  const envelope=waveformFade(document,cue,audio);
  mutate(()=>{document.lighting.cues[index].fade.envelope=envelope;});
 }
 q('songInspector').onchange=event=>{
  const field=event.target,key=field.dataset.key;
  if(selected?.kind==='word'&&field.hasAttribute('data-part-emphasis')){
   mutate(()=>{const word=document.words.find(w=>w.id===wordOccurrence(selected.id)?.source_id),value=Number(field.value);
    word.parts||=[{text:word.text,start:0,end:1,emphasis:100}];const part=word.parts[Number(field.dataset.partEmphasis)];
    if(!part||!Number.isFinite(value)||value<0||value>200)throw Error('Use emphasis from 0 to 200 percent');
    part.emphasis=Math.round(value);word.edited=true;document.approved=false;});return;
  }
  if(selected?.kind==='word'&&field.hasAttribute('data-part-weight')){
   mutate(()=>{const word=document.words.find(w=>w.id===wordOccurrence(selected.id)?.source_id);setPartShare(word,Number(field.dataset.partWeight),Number(field.value));document.approved=false;});return;
  }
  if(selected?.kind==='light'&&(field.dataset.pattern||key?.startsWith('pattern_'))){
   mutate(()=>{const cue=document.lighting.cues[selected.id],property=field.dataset.pattern||key.slice(8);
    cue.pattern||={mode:'bloom',rate:1,direction:'clockwise',width:.25,trail:true,fill:false};
    if(field.type==='number'&&(!field.checkValidity()||!Number.isFinite(field.valueAsNumber)))throw Error('Enter a value inside the displayed range');
    cue.pattern[property]=field.type==='checkbox'?field.checked:field.type==='number'?field.valueAsNumber:field.value;
   });return;
  }
  if(selected?.kind==='light'&&(field.dataset.fade||key?.startsWith('fade_'))){
   const index=selected.id,property=field.dataset.fade||key.slice(5);
   mutate(()=>{
    const cue=document.lighting.cues[index];
    if(property==='enabled'){if(field.checked)cue.fade=defaultFade(cue);else delete cue.fade;return;}
    const fade=cue.fade;
    if(property==='guide')fade.curve=field.checked?'waveform':'linear';
    else if(field.type==='number'){
     if(!field.checkValidity()||!Number.isFinite(field.valueAsNumber))throw Error('Enter a value inside the displayed range');
     fade[property]=field.valueAsNumber;
    }else fade[property]=field.type==='checkbox'?field.checked:field.value;
   });
   if(document.lighting.cues[index].fade?.curve==='waveform')void regenerateLight(index).catch(error=>toast(error.message));
   return;
  }
  if(!key||!selected||key==='break')return;
  mutate(()=>{
   if(key==='pointStrength')return;
   if(selected.kind==='music'&&key==='crossfade_in'){setJoinFade(document,selected.id,Number(field.value));syncMix();return;}
   let object;if(selected.kind==='music')object=document.segments.find(s=>s.id===selected.id);
   if(selected.kind==='sound')object=document.sounds.find(s=>s.id===selected.id);
   if(selected.kind==='word')object=document.words.find(s=>s.id===wordOccurrence(selected.id)?.source_id);
   if(selected.kind==='light')object=document.lighting.cues[selected.id];if(!object)return;
   const value=field.type==='checkbox'?field.checked:field.type==='number'?Number(field.value):field.value;
   if(field.type==='number'&&(!Number.isFinite(value)||value<Number(field.min)||value>Number(field.max)))throw Error('Enter a value inside the displayed range');
   if(selected.kind==='word'){
    selected.id='source_'+object.id;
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
    if(selected.kind==='light'&&object.fade)object.fade.start=Math.min(object.fade.start,object.duration);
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
  if(selected?.kind==='light'&&['at','duration'].includes(key)&&document.lighting.cues[selected.id]?.fade?.curve==='waveform'){
   void regenerateLight(selected.id).catch(error=>toast(error.message));
  }
 };
 const inspector=q('songInspector'),wordField=()=>inspector.querySelector('[data-word-parts]');
 const editorWordId=()=>selected?.kind==='new-words'?'':selected?.kind==='word'?wordOccurrence(selected.id)?.source_id:null;
 function pendingWordField(){
  const field=wordField();return field&&field.dataset.wordParts===editorWordId()&&field.value!==field.defaultValue?field:null;
 }
 function applyWordEditor(field,refresh=true){
  if(field!==pendingWordField())return;
  const value=field.value.trim(),labels=value.split('|').map(label=>label.trim()),text=labels.join('');
  const word=document.words.find(w=>w.id===field.dataset.wordParts),before=snapshot();
  if(!value||labels.some(label=>!label))throw Error('Enter a word with text on both sides of each |.');
  if(value.includes('|')&&(!word||/\s/.test(text)))throw Error('Use | to split emphasis within one existing word.');
  if(!word||/\s/.test(text)){
   const target=word||selected;
   const made=insertWords(document,value,target.start,target.end,word||selected.reference,document.language,word?.id);
   for(const item of made){item.backing=Boolean(word?.backing??selected.backing);item.vocal_lane=item.backing?'secondary':'primary';item.vocal_override=true;}
   q('songLanguage').value=document.language;wordSelection=new Set(made.map(w=>w.id));wordAnchor=made[0].id;selected={kind:'word',id:'source_'+made[0].id};
  }else{
   if(text.length>200)throw Error('Use up to 200 characters per word.');
   const previous=word.parts;
   // Rewording the same parts keeps the exact timing and brightness of each part.
   word.parts=labels.length===1?(previous?.length?[{text,start:0,end:1,emphasis:Math.round(previous.reduce((sum,p)=>sum+(p.end-p.start)*(p.emphasis??100),0))}]:null):text!==word.text&&labels.length===previous?.length
    ?previous.map((part,i)=>({...part,text:labels[i]}))
    :wordParts(text,labels.join('|'),percentageShares(labels.map(label=>Array.from(label).length)),previous);
   word.text=text;word.edited=true;document.approved=false;
  }
  field.value=field.defaultValue=labels.join('|');setWordFieldStatus(field,'');
  changed(before,{inspectSelection:refresh});
 }
 function setWordFieldStatus(field,message){
  if(message)field.setAttribute('aria-invalid','true');else field.removeAttribute('aria-invalid');
  field.closest('fieldset').querySelector('.song-part-status').textContent=message;
 }
 function submitWordField(field,refresh=true){
  try{applyWordEditor(field,refresh);return true;}catch(error){setWordFieldStatus(field,error.message);return false;}
 }
 let refreshWordInspector=false;
 inspector.oninput=event=>{
  const field=event.target;if(event.isComposing||field!==wordField())return;
  setWordFieldStatus(field,'');state();
  const word=document?.words.find(w=>w.id===field.dataset.wordParts);
  const labels=field.value.split('|');
  if(!word||labels.some(label=>!label)||labels.join('')!==word.text||!pendingWordField())return;
  const start=field.selectionStart,end=field.selectionEnd;
  if(submitWordField(field)){const updated=wordField();updated.focus({preventScroll:true});updated.setSelectionRange(start,end);}
 };
 inspector.addEventListener('focusout',event=>{
  const field=event.target,within=inspector.contains(event.relatedTarget);
  if(field===pendingWordField()&&field.dataset.wordParts){
   if(!submitWordField(field,!within)){toast(field.closest('fieldset').querySelector('.song-part-status').textContent);field.value=field.defaultValue;setWordFieldStatus(field,'');state();}
   else if(within)refreshWordInspector=true;
  }
  if(!within&&refreshWordInspector){refreshWordInspector=false;inspect();}
 });
 inspector.onkeydown=event=>{
  const field=event.target;if(field!==wordField()||event.isComposing)return;
  if(event.key==='Enter'){
   event.preventDefault();if(submitWordField(field))canvas.focus({preventScroll:true});
  }
  if(event.key==='Escape'){
   event.preventDefault();field.value=field.defaultValue;setWordFieldStatus(field,'');state();
   if(selected?.kind==='new-words'){selected=null;inspect();}canvas.focus({preventScroll:true});
  }
 };
 inspector.onpointerdown=event=>{if(event.target.closest('[data-insert-split]'))event.preventDefault();};
 inspector.onclick=guard(async event=>{
  if(event.target.closest('[data-object=regenerateLight]')){await regenerateLight(selected.id);return;}
  if(event.target.closest('[data-apply-words]')){if(submitWordField(wordField()))canvas.focus({preventScroll:true});return;}
  if(event.target.closest('[data-cancel-words]')){selected=null;inspect();state();canvas.focus({preventScroll:true});return;}
  if(event.target.closest('[data-insert-split]')){
   event.preventDefault();const input=q('songInspector').querySelector('[data-word-parts]');if(!input)return;
   input.setRangeText('|',input.selectionStart??input.value.length,input.selectionEnd??input.value.length,'end');input.focus({preventScroll:true});input.dispatchEvent(new Event('input',{bubbles:true}));return;
  }
  const scopedButton=event.target.closest('[data-track-censor]');
  if(scopedButton){
   if(trackCensorSaving||trackRulesStatus!=='ready')return;
   const phrase=censorPhrase(document,wordIds()),request=ticket;
   const action=trackPhrases.includes(globalThis.GBRCensor?.normalise(phrase))?'remove':'add';
   trackCensorSaving=true;
   inspect();
   try{
    const result=await api(endpoint('/track-censorship'),{action,phrase});
    if(request!==ticket)return;
    trackPhrases=result.phrases;
    toast(action==='add'?'Track censorship saved across takes.':'Track censorship rule removed.');
   }finally{
    if(request===ticket){trackCensorSaving=false;inspect();draw();}
   }
   return;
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
  if(action==='muteWords'){await requestVocalCuts(selectedWords(document,wordIds()).map(w=>({start:w.start,end:w.end,word_ids:[w.id]})));return;}
  if(action==='applyConfiguration'){
   if(pendingWordField()&&!submitWordField(wordField()))return;
   const plan=planLyricConfiguration(document,wordIds(),selected.id);
   if(!plan.count&&!plan.occurrences){toast('No other matching word or phrase.');return;}
   if(!confirm('Apply splits, emphasis and lighting to '+Math.max(plan.count,plan.occurrences)+' matching occurrences? Existing contained light cues will be replaced. Word timing stays unchanged.'))return;
   mutate(()=>{plan.apply();});toast('Configuration applied · undo available');return;
  }
  if(action==='wordLight'){
   const word=selectedCueWord();
   if(word)mutate(()=>addLightCue(word.start,Math.max(.01,word.end-word.start)));
   return;
  }
  if(action==='listenWord'){const word=wordOccurrence(selected.id);if(!word||word.outside)throw Error('This word is outside the song arrangement');player.pause();player.seek(word.start);player.setStop(word.end);await player.play();return;}
  if(action==='revealEffect'){root.querySelector('#prepEffectChain').children[selected.id]?.scrollIntoView({behavior:'smooth',block:'center'});return;}
  mutate(()=>{
   if(action==='placeWord'){
    const word=document.words.find(w=>w.id===wordOccurrence(selected.id)?.source_id),start=sourceTime(document,player.time());
    if(start==null||start>=data.source_duration-.01)throw Error('Move the playhead into an uncut music section.');
    const end=Math.min(data.source_duration,start+.25);
    if(document.words.some(w=>w.id!==word.id&&!w.omitted&&w.start!=null&&Boolean(w.backing)===Boolean(word.backing)&&w.start<end&&w.end>start))throw Error('Choose a free interval in this lyric lane.');
    Object.assign(word,{start,end,estimated:true,confirmed:false});document.approved=false;
   }
   if(action==='wordApprove'){
    const words=document.words.filter(w=>wordIds().has(w.id)),approve=!words.every(w=>w.confirmed);
    if(approve&&words.some(w=>w.omitted||w.start==null||w.end==null||w.end<=w.start))throw Error('Set a valid word timing before approving.');
    for(const word of words){word.confirmed=approve;if(approve)word.estimated=false;}
    document.approved=false;
   }
   if(action==='lineSplit')editLyricBlocks(document,wordIds(),'split');
   if(action==='lineJoin')editLyricBlocks(document,wordIds(),'join');
   if(action==='lineSplitAfter')editLyricBlocks(document,wordIds(),'splitAfter');
   if(action==='lineJoinNext')editLyricBlocks(document,wordIds(),'joinNext');
   if(action==='deleteWords'){
    for(const word of document.words)if(wordIds().has(word.id))word.omitted=true;
    document.approved=false;selected=null;wordSelection.clear();wordAnchor=null;
   }
   if(action==='switchLane'){
    const word=document.words.find(w=>w.id===wordOccurrence(selected.id)?.source_id),backing=!word.backing;
    for(const item of document.words)if(wordIds().has(item.id)){item.backing=backing;item.vocal_override=true;item.vocal_lane=backing?'secondary':'primary';}
    document.approved=false;selected.id='source_'+word.id;
   }
   if(action==='clearParts'){const word=document.words.find(w=>w.id===wordOccurrence(selected.id)?.source_id);word.parts=[{text:word.text,start:0,end:1,emphasis:Math.round(word.parts.reduce((sum,p)=>sum+(p.end-p.start)*(p.emphasis??100),0))}];word.edited=true;document.approved=false;}
   if(action==='duplicate')selected.id=duplicate(document,selected.id);
   if(action==='remove'){
    const result=remove(document,selected.id,Number(q('songJoinFade').value));
    if(result){selected=result.id?{kind:'music',id:result.id}:null;range={start:result.time,end:result.time};syncMix();player.seek(result.time);}
    else selected=null;
   }
   if(action==='restoreVocal'){restoreVocalCut(document,selected.id);selected=null;syncMix();}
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
  if(!hit||!['word','light'].includes(hit.kind))return 'move';
  const width=hit.right-hit.left,grip=Math.min(touch?14:10,(width-6)/2),left=x-hit.left,right=hit.right-x;
  if(width<(touch?24:18))return 'move';
  if(hit.left>=90&&left>=0&&left<grip)return 'start';
  if(hit.right<=canvas.clientWidth-10&&right>=0&&right<grip)return 'end';
  return 'move';
 }
 function clearSnap(){delete canvas.dataset.snapTime;delete canvas.dataset.snapEdge;snapStatus.textContent='Ctrl-drag · snap to waveform';}
 canvas.onpointerdown=event=>{
  if(event.button!==0||!document)return;canvas.focus({preventScroll:true});clearSnap();const rect=canvas.getBoundingClientRect(),x=event.clientX-rect.left,y=(event.clientY-rect.top)*timelineHeight/rect.height;
  const hit=y<23?null:[...hits].reverse().find(h=>x>=h.x&&x<=h.x+h.w&&y>=h.y&&y<=h.y+h.h);
  if(event.pointerType==='touch'){pointers.set(event.pointerId,{x:event.clientX,y:event.clientY});if(pointers.size===2){endScrub();if(drag){document=drag.before;lyricProjection=words(document);drag=null;}const [a,b]=[...pointers.values()],middle=(a.x+b.x)/2-rect.left;pinch={distance:Math.hypot(a.x-b.x,a.y-b.y),span:viewSpan,anchor:T(middle),fraction:clamp((middle-90)/(canvas.clientWidth-100),0,1)};canvas.setPointerCapture(event.pointerId);return;}}
  const tool=event.pointerType==='touch'?touchMode.value:'edit';
  const waveform=x>=90&&y>=laneGeometry[0].y+18&&y<=laneGeometry[0].y+laneGeometry[0].height&&hit?.kind!=='vocal-cut';
  const mode=event.shiftKey||tool==='range'?'range':tool==='pan'?'pan':hit?.kind==='poi'?'poi':hit?.kind==='light-fade'?'light-fade':waveform&&!event.altKey?'scrub':hit?.kind==='block'?'block':hit?.kind==='part'?'part':hit?.kind==='word'?'word':hit?.kind==='sound'?'sound':hit?.kind==='light'?'light':'pan';
  const selectionBefore={selected:clone(selected),ids:[...wordSelection],anchor:wordAnchor};
  if(mode==='block'){const word=wordOccurrence(hit.id),block=lyricBlocks(lyricProjection.filter(w=>Boolean(w.backing)===Boolean(word.backing))).find(b=>b.some(w=>w.id===word.id))||[word];wordSelection=new Set(block.map(w=>w.source_id));selected={kind:'word',id:word.id};wordAnchor=word.source_id;inspect();}
  if(mode==='word')selectWord(wordOccurrence(hit.id),event.ctrlKey||event.metaKey?{}:event);
  if(mode==='part'){wordSelection.clear();wordAnchor=null;selectWord(wordOccurrence(hit.id));}
  else if(mode==='sound'||mode==='light'||mode==='light-fade'){selected={kind:mode==='sound'?'sound':'light',id:hit.id};wordSelection.clear();wordAnchor=null;inspect();}
  drag={x:event.clientX,time:T(x),y,viewStart,mode,hit,tool,before:snapshot(),moved:false,original:null,edge:null,selectionBefore,toggle:mode==='word'&&(event.ctrlKey||event.metaKey),touchSelect:mode==='word'&&tool==='select'};
  if(mode==='scrub'){
   const current=drag;audition.pause();q('songListen').value='draft';canvas.dataset.scrubbing='true';canvas.dataset.scrubRate='0';
   player.scrubStart(current.time,event.timeStamp).catch(error=>{if(drag===current){endScrub();toast(error.message);}});clock();
  }
  if(hit?.kind==='sound')drag.original=clone(sounds(document).find(s=>s.id===hit.id));
  if(mode==='light-fade')drag.original=timelineCues(document).find(c=>c.index===hit.id).fade.start;
  if(mode==='light'){drag.original=clone(timelineCues(document).find(c=>c.index===hit.id));drag.edge=wordEdge(hit,x,event.pointerType==='touch');}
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
   const hit=[...hits].reverse().find(h=>['word','part','light'].includes(h.kind)&&x>=h.x&&x<=h.x+h.w&&y>=h.y&&y<=h.y+h.h),word=hit&&wordOccurrence(hit.id);
   if(hit?.kind==='light'){canvas.style.cursor=wordEdge(hit,x,event.pointerType==='touch')==='move'?'grab':'ew-resize';canvas.title='Move cue or drag either edge to resize its whole-sky bloom';return;}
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
   viewStart=clamp(drag.viewStart-delta,0,Math.max(0,duration(document)-viewSpan));setFollow(false,false);canvas.style.cursor='grabbing';rangeInputs();
  }else if(drag.mode==='range'){
   range={start:Math.min(drag.time,clamp(drag.time+delta,0,duration(document))),end:Math.max(drag.time,clamp(drag.time+delta,0,duration(document)))};rangeInputs();
  }else if(drag.mode==='sound'){
   const object=document.sounds.find(s=>s.id===drag.hit.id),at=clamp(drag.original.position+delta,0,duration(document));object.segment_id?anchorAt(object,at):object.at=at;
  }else if(drag.mode==='poi'){
   document.poi=clamp(drag.before.poi+delta,0,Math.max(0,duration(document)-.001));
  }else if(drag.mode==='light-fade'){
   const cue=document.lighting.cues[drag.hit.id];
   cue.fade.start=clamp(drag.original+delta,0,cue.duration);
  }else if(drag.mode==='light'){
   const original=drag.original,cue=document.lighting.cues[drag.hit.id],total=duration(document),limit=Math.min(120,total);
   let start=original.start,end=original.end;
   if(drag.edge==='start')start=clamp(start+delta,Math.max(0,end-limit),end-.01);
   else if(drag.edge==='end')end=clamp(end+delta,start+.01,Math.min(total,start+limit));
   else {start=clamp(start+delta,0,Math.max(0,total-(end-start)));end=start+(original.end-original.start);}
   if(original.segment_id)anchorAt(cue,start);else {cue.at=start;cue.segment_id=null;cue.offset=0;}
   cue.duration=end-start;
   if(cue.fade)cue.fade.start=clamp(original.fade.start+(drag.edge==='start'?original.start-start:0),0,cue.duration);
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
   document.words=clone(drag.before.words);document.approved=drag.before.approved;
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
  if(!current.moved&&current.mode==='word'&&!current.toggle&&!current.touchSelect){wordSelection.clear();selectWord(wordOccurrence(current.hit.id));}
  if(!current.moved&&current.mode==='range'&&current.hit?.kind==='word')selectWord(wordOccurrence(current.hit.id),{shiftKey:true});
  if(!current.moved&&current.mode==='pan'){
   if(!current.hit&&current.x>=canvas.getBoundingClientRect().left+90&&current.y>=leadTop&&current.y<lyricBottom&&current.tool==='edit'){
    addWordsAt(current.time,current.y>=backingTop);return;
   }
   selected=current.hit?{kind:current.hit.kind,id:current.hit.id}:null;wordSelection.clear();wordAnchor=null;
   player.seek(current.time);range={start:current.time,end:current.time};rangeInputs();
  }
  if(current.moved&&current.mode==='range'&&current.y>=leadTop&&current.y<=lyricBottom){
   const inside=lyricProjection.filter(w=>w.end>range.start&&w.start<range.end&&Boolean(w.backing)===(current.y>=backingTop));wordSelection=new Set(inside.map(w=>w.source_id));
   if(inside.length){selected={kind:'word',id:inside[0].id};wordAnchor=inside[0].source_id;}
  }
  changed(current.before);inspect();draw();
  if(current.moved&&['light','light-fade'].includes(current.mode)){
   const index=current.hit.id;
   if(document.lighting.cues[index]?.fade?.curve==='waveform')void regenerateLight(index).catch(error=>toast(error.message));
  }
 };
 function endScrub(){player.scrubEnd();delete canvas.dataset.scrubbing;delete canvas.dataset.scrubRate;clock();}
 canvas.onpointercancel=()=>{endScrub();pointers.clear();pinch=null;clearSnap();if(drag){document=drag.before;viewStart=drag.viewStart;drag=null;canvas.style.cursor='';lyricProjection=words(document);rangeInputs();inspect();draw();}};
 canvas.onlostpointercapture=()=>{if(drag)canvas.onpointercancel();};
 globalThis.addEventListener('blur',()=>{if(drag||player.scrubbing())canvas.onpointercancel();});
 canvas.onkeydown=guard(async event=>{
  if(event.key==='Enter'){event.preventDefault();focusWordEditor();return;}
  if(['ArrowLeft','ArrowRight'].includes(event.key)){
   event.preventDefault();
   if(selected?.kind==='word')mutate(()=>{const source=document.words.find(w=>w.id===wordOccurrence(selected.id)?.source_id),delta=(event.key==='ArrowLeft'?-1:1)*(event.shiftKey?.25:.05);if(source?.start!=null){if(event.altKey)resizeWords(document,wordIds(),source.end-source.start+delta,data.source_duration);else nudgeWords(document,wordIds(),delta,data.source_duration);}});
   else player.seek(player.time()+(event.key==='ArrowLeft'?-1:1)*(event.shiftKey?1:.1));
  }
  if(event.key==='Home'||event.key==='End'){event.preventDefault();viewStart=event.key==='Home'?0:Math.max(0,duration(document)-viewSpan);setFollow(false,false);rangeInputs();draw();}
  if(event.key==='Delete'&&selected?.kind==='word'){event.preventDefault();q('songInspector').querySelector('[data-object=deleteWords]')?.click();}
 });
 root.addEventListener('keydown',guard(async event=>{
  if(document&&!loadingProject&&!event.defaultPrevented&&(event.ctrlKey||event.metaKey)&&!event.altKey&&!event.target.closest('input,textarea,select,[contenteditable=true]')){
   const key=event.key.toLowerCase();if(key==='z'||key==='y'){event.preventDefault();history(key==='z'&&!event.shiftKey);return;}
  }
  if(event.defaultPrevented||event.repeat||event.ctrlKey||event.metaKey||event.altKey||event.code!=='Space'||!document||loadingProject)return;
  if(event.target.closest('input,textarea,select,[contenteditable="true"]')||event.target.closest('button'))return;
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
 for(const suffix of suffixes)q('songPlay'+suffix).onclick=guard(toggle);
 q('songListen').onchange=()=>{player.setMode(q('songListen').value);clock();};
 function zoom(factor){const word=selected?.kind==='word'?wordOccurrence(selected.id):null,center=player.active()?player.time():word&&!word.outside?(word.start+word.end)/2:viewStart+viewSpan/2;viewSpan=clamp(viewSpan*factor,.25,duration(document));viewStart=clamp(center-viewSpan/2,0,duration(document)-viewSpan);rangeInputs();draw();ensureWaveDetail();}
 canvas.addEventListener('wheel',event=>{
  if(!document||!event.deltaY)return;event.preventDefault();
  const rect=canvas.getBoundingClientRect(),fraction=clamp((event.clientX-rect.left-90)/(canvas.clientWidth-100),0,1),anchor=viewStart+fraction*viewSpan;
  const unit=event.deltaMode===1?16:event.deltaMode===2?canvas.clientHeight:1;
  viewSpan=clamp(viewSpan*Math.exp(clamp(event.deltaY*unit*.002,-1,1)),.25,duration(document));
  viewStart=clamp(anchor-fraction*viewSpan,0,Math.max(0,duration(document)-viewSpan));rangeInputs();draw();cache();ensureWaveDetail();
 },{passive:false});
 q('songSetPoi').onclick=()=>mutate(()=>{document.poi=clamp(player.time(),0,Math.max(0,duration(document)-.001));});
 q('songPreviewPoi').onclick=guard(async()=>{if(document.poi==null)return;player.seek(document.poi);if(!player.active())await player.play();});
 q('songZoomIn').onclick=()=>zoom(.5);q('songZoomOut').onclick=()=>zoom(2);q('songFit').onclick=()=>{viewStart=0;viewSpan=duration(document);rangeInputs();draw();};
 q('songSplit').onclick=q('songQuickSplit').onclick=()=>mutate(()=>{const id=split(document,player.time());if(id)selected={kind:'music',id};});
 q('songCutRange').onclick=()=>mutate(()=>{
  const result=cutRange(document,range.start,range.end,Number(q('songJoinFade').value));
  selected=result.id?{kind:'music',id:result.id}:null;wordSelection.clear();wordAnchor=null;range={start:result.time,end:result.time};syncMix();player.seek(result.time);
 });
 q('songMuteVocalRange').onclick=guard(async()=>requestVocalCuts(sourceRanges(document,range.start,range.end)));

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
 function addLightCue(at,length){
  if(document.lighting.cues.length>=200)throw Error('Use up to 200 light cues');
  document.lighting.cues.push({segment_id:null,at,offset:0,duration:length,boost:1.5,label:'Light cue'});
  selected={kind:'light',id:document.lighting.cues.length-1};wordSelection.clear();wordAnchor=null;
 }
 q('songAddLight').onclick=()=>mutate(()=>{
  const total=duration(document),at=clamp(player.time(),0,Math.max(0,total-.01));
  addLightCue(at,Math.min(2,total-at));
 });
 for(const suffix of suffixes){q('songUndo'+suffix).onclick=()=>history(true);q('songRedo'+suffix).onclick=()=>history(false);}q('songSave').onclick=guard(()=>save());
 q('songLanguage').onchange=()=>mutate(()=>{document.language=q('songLanguage').value;document.approved=false;});
 q('songSensitivity').oninput=()=>{q('songSensitivityValue').value=Number(q('songSensitivity').value).toFixed(2)+'×';};
 q('songSensitivity').onchange=()=>mutate(()=>{const value=Number(q('songSensitivity').value);if(!Number.isFinite(value)||value<.25||value>3)throw Error('Use sensitivity from 0.25 to 3');document.lighting.sensitivity=value;});
 q('songUnplaced').onclick=()=>{const unplaced=document.words.filter(w=>!w.omitted&&w.start==null);if(!unplaced.length)return;const current=unplaced.findIndex(w=>w.id===wordOccurrence(selected?.id)?.source_id);selectWord(wordOccurrence('source_'+unplaced[(current+1)%unplaced.length].id));};
 q('songUncertain').onclick=()=>{const pending=uncertainWords();if(!pending.length)return;const current=pending.findIndex(w=>w.id===wordOccurrence(selected?.id)?.source_id);const target=pending[(current+1)%pending.length];wordSelection.clear();selectWord(wordOccurrence('source_'+target.id));focusWordEditor();};
 q('songApprove').onclick=guard(async()=>{if(document.words.some(w=>!w.omitted&&w.start==null))throw Error('Resolve unplaced words before approving lyrics.');mutate(()=>{document.approved=true;});await save('Lyric approval');});
 function focusWordEditor(){
  if(!document)return;
  if(selected?.kind!=='word'&&selected?.kind!=='new-words')return addWordsAtPlayhead();
  q('workbenchTab-lyrics')?.click();
  wordField()?.focus();
 }
 function addWordsAtPlayhead(){
  addWordsAt(player.time());
 }
 function addWordsAt(at,backing=false){
  if(!document)return;
  player.pause();
  const start=sourceTime(document,at);
  const section=spans(document).find(s=>s.kind==='audio'&&s.mode==='normal'&&at>=s.at&&at<s.until);
  if(start==null||!section){toast('Place the playhead in a normal music section to add lyrics.');return;}
  const next=lyricProjection.find(w=>w.start>at+.001&&Boolean(w.backing)===backing);
  selected={kind:'new-words',at,start,backing,end:Math.min(section.end,start+.5,next?start+next.start-at:Infinity),reference:document.words.find(w=>w.id===next?.source_id)};
  wordSelection.clear();wordAnchor=null;inspect();draw();focusWordEditor();
 }
 q('songAddWords').onclick=addWordsAtPlayhead;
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
 async function runAlignment(device='auto',refine=false,forStems=false){
  if(forStems)requireAudioEditSupport();
  const request=ticket;
  q('songAlignmentStatus').textContent=refine?'Saving lyrics for refinement…':'Saving lyrics for alignment…';
  if(dirty||!revision)await save(refine?'Before lyric refinement':'Before lyric alignment');
  if(request!==ticket)return;
  if(dirty||JSON.stringify(document.words)!==JSON.stringify(data.project.words))throw Error('Lyrics changed while the alignment was being queued. Save and run it again.');
  const language=document.language,words=JSON.stringify(document.words);
  const windowOptions=data.alignment_study_supported?{alignment_window_seconds:Number(q('songAlignmentWindow').value)}:{};
  const result=await api(endpoint('/jobs'),{kind:'lyric_alignment',input_artifact_id:data.source_artifact_id||null,song_project_id:revision,language,force:!forStems,device,refine,stems_only:forStems,...windowOptions});
  if(request!==ticket)return;
  requestedAlignment={id:result.id,language,words,stemsOnly:forStems};if(forStems)stemOnlyTasks.add(result.id);alignmentFailure=null;
  q('songAlignmentStatus').textContent=forStems?'Vocal separation '+result.status+' · existing lyric timings will not be replaced.':(refine?'Refinement ':'Alignment ')+result.status+' · checked timings stay fixed; other timings load unless you edit the words.';return result;
 }
 q('songAlign').onclick=guard(()=>runAlignment());
 q('songRefine').onclick=guard(()=>runAlignment('auto',true));
 q('songSyllables').onclick=guard(async()=>{
  if(!document)return;
  const before=JSON.stringify(document.words),request=ticket;
  const result=await api(endpoint('/syllables'),{words:clone(document.words)});
  if(request!==ticket||JSON.stringify(document.words)!==before)throw Error('Lyrics changed; retry splitting.');
  const count=Object.keys(result.parts).length;
  if(count)mutate(()=>{for(const word of document.words)if(!word.parts&&result.parts[word.id])word.parts=result.parts[word.id];document.approved=false;});
  toast(count+' words split · existing splits and timings kept');
 });
 const cpuButton=globalThis.document.createElement('button');cpuButton.id='songAlignCpu';cpuButton.className='secondary';
 cpuButton.textContent='Run here on CPU';cpuButton.onclick=guard(()=>runAlignment('cpu'));q('songAlign').after(cpuButton);
 function matchingStems(){
  return row?.tasks?.find(task=>task.id===document?.stem_task_id&&usableStems(task))||row?.tasks?.find(usableStems);
 }
 function usableStems(task){
  return task.kind==='lyric_alignment'&&task.status==='done'&&(!task.input_sha256||task.input_sha256===data?.source_sha256)&&(task.recipe.input_artifact_id||null)===(data?.source_artifact_id||null)&&
   ['stem_vocals','stem_accompaniment'].every(kind=>task.artifacts.some(item=>item.kind===kind&&item.available));
 }
 function applyVocalCuts(ranges,stem){
  mutate(()=>{addVocalCuts(document,ranges,stem.id);selected=null;wordSelection.clear();wordAnchor=null;syncMix();});
  q('songVocalStatus').textContent='Vocal audio muted in draft · accompaniment preserved. Save and render to publish.';
 }
 async function requestVocalCuts(ranges){
  if(!document||!ranges.length)throw Error('Select sung words or drag a range on the waveform.');
  const stem=matchingStems();if(stem){applyVocalCuts(ranges,stem);return;}
  const request=ticket,id=gid,wordsAtRequest=JSON.stringify(document.words.map(w=>[w.id,w.start,w.end,w.omitted]));
  pendingVocalCuts.set(id,{ranges:clone(ranges),source:data.source_sha256,wordsAtRequest});
  q('songVocalStatus').textContent='Separating vocals on a processing worker…';
  try{
   const queued=row?.tasks?.find(t=>t.kind==='lyric_alignment'&&['waiting','queued','running'].includes(t.status)&&!t.recipe.vocals_only&&(t.recipe.input_artifact_id||null)===(data?.source_artifact_id||null));
   const task=queued||await runAlignment('auto',false,true);
   if(request!==ticket){pendingVocalCuts.delete(id);return;}
   if(task){stemOnlyTasks.add(task.id);pendingVocalCuts.get(id).task=task.id;}
   else pendingVocalCuts.delete(id);
   toast('Vocal edit queued. The cut will be applied to your draft when both stems are ready.');
  }catch(error){pendingVocalCuts.delete(id);q('songVocalStatus').textContent='Vocal separation unavailable';throw error;}
 }
 function checkVocalSeparation(){
  const pending=pendingVocalCuts.get(gid);if(loadingProject||renderBusy||!document)return;
  if(!pending){if(matchingStems()&&!q('songVocalStatus').textContent)q('songVocalStatus').textContent='Verified vocal and accompaniment stems are ready.';return;}
  if(data.source_sha256!==pending.source||JSON.stringify(document.words.map(w=>[w.id,w.start,w.end,w.omitted]))!==pending.wordsAtRequest){
   pendingVocalCuts.delete(gid);q('songVocalStatus').textContent='Lyrics changed while waiting. Select the vocal range again to apply the cut.';return;
  }
  const stem=matchingStems();if(stem){pendingVocalCuts.delete(gid);applyVocalCuts(pending.ranges,stem);return;}
  const failed=row?.tasks?.find(t=>t.id===pending.task&&['failed','interrupted','cancelled'].includes(t.status));
  if(failed){pendingVocalCuts.delete(gid);q('songVocalStatus').textContent='Vocal separation '+failed.status+' · retry in Processing.';}
 }
 q('songSeparateVocals').onclick=guard(async()=>{if(matchingStems()){toast('Verified separated vocals are already available. Select words or a range.');return;}await runAlignment('auto',false,true);});
 function currentAlignment(){
  return row?.tasks?.find(task=>task.kind==='lyric_alignment'&&!task.recipe.stems_only&&task.input_sha256===data?.source_sha256&&
   (task.recipe.input_artifact_id||null)===(data?.source_artifact_id||null)&&task.recipe.language===document?.language&&
   (!task.recipe.lyrics_sha256||task.recipe.lyrics_sha256===data?.lyrics_sha256));
 }
 function canLoadAlignmentAutomatically(){
  // A background completion may fill estimates, never saved timing corrections.
  if(!document||renderBusy||stemOnlyTasks.has(currentAlignment()?.id))return false;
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
   const isSecondPass=Boolean(alignmentId)||document.words.some(w=>w.confirmed);
   const changes=new Set();
   if(isSecondPass)for(const [index,word] of document.words.entries()){
    if(word.confirmed||word.omitted)continue;
    const aligned=result.words[index];
    if(['start','end'].some(k=>(word[k]==null)!==(aligned[k]==null)||Math.abs((word[k]??0)-(aligned[k]??0))>=.005))changes.add(word.id);
   }
   changedAlignment=changes;
   mutate(()=>{
    document.words=document.words.map((word,index)=>{if(word.confirmed||word.omitted)return word;const aligned=result.words[index];return {...word,
     start:aligned.start,end:aligned.end,confidence:aligned.confidence,estimated:Boolean(aligned.estimated),confirmed:false,parts:word.parts||aligned.parts};});
    document.approved=false;
    if(data.alignment_study_supported)document.alignment_task_id=result.lyric_task_id;
   });
   alignmentId=result.lyric_task_id;alignmentFailure=null;
   q('songAlignmentStatus').textContent=`${result.timed_words} / ${result.words.length} words aligned · loaded into the timeline`+(isSecondPass?' · '+changes.size+' changed timings highlighted in blue':'')+(result.alignment_warnings?.length?' · '+result.alignment_warnings.join('; '):'');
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
    if(stemOnlyTasks.has(alignment.id)){q('songAlignmentStatus').textContent='Separated vocals ready · original lyric timing kept';return;}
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
 q('songExportAlignment').onclick=guard(async()=>{
  if(!document||!revision)throw Error('Save a version with its loaded alignment first.');
  const review=await api(endpoint('/alignment-review'));
  const url=URL.createObjectURL(new Blob([JSON.stringify(review,null,2)],{type:'application/json'}));
  const link=globalThis.document.createElement('a');link.href=url;link.download='gbr-alignment-'+gid.slice(0,8)+'.json';
  link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
 });

 q('songClearChecks').onclick=()=>mutate(()=>{const ids=wordIds();if(!ids.size)throw Error('Select lyric words on the timeline first.');for(const word of document.words)if(ids.has(word.id))word.confirmed=false;document.approved=false;});
 async function render(kind,{selectOnReady=false}={}){
  const request=ticket;
  const saved=dirty||!revision||pendingWordField()?await save('Before '+(kind==='mix_master'?'master':'preview')+' render'):data;
  if(request!==ticket)return;
  const start=range.end>range.start?range.start:player.time(),seconds=Math.max(1,Math.min(60,Math.ceil(range.end>range.start?range.end-range.start:30)));
  const result=await api(endpoint('/jobs'),{kind,song_project_id:saved.revision_id,input_artifact_id:saved.source_artifact_id||null,start:Math.min(start,duration(document)-.01),seconds});
  if(request!==ticket)return;
  if(selectOnReady)chooseSpeedPreview=result.id;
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
    data=value;document=clone(value.project);revision=value.revision_id;resetPlayback();syncMix();lyricProjection=words(document);viewSpan=duration(document);rangeInputs();state();inspect();
    const result=await api(endpoint('/waveform')+'?'+new URLSearchParams({artifact:id}));
    if(request!==ticket)return;
    wave=result;draw();
   }
  }
  releaseMaster=id||'';q('songMasterChoice').value=releaseMaster;await sourceChanged(releaseMaster);renders();
 }
 q('songMasterChoice').onchange=guard(()=>chooseMaster(q('songMasterChoice').value));
 function isCurrentRender(task){
  return task.recipe.song_project_id===revision&&(!document.tempo||!data?.release_tempo_version||task.recipe.tempo_render_version===data.release_tempo_version);
 }
 function releaseChecks(){
  const saved=Boolean(document&&data&&!dirty&&!pendingWordField()&&!renderBusy&&!loadingProject);
  const master=Boolean(saved&&releaseMaster&&(releaseMaster===data.reused_master_id||row?.tasks?.some(t=>t.kind==='mix_master'&&t.status==='done'&&isCurrentRender(t)&&t.artifacts.some(a=>a.id===releaseMaster&&a.available))));
  const layers=Object.keys(document?.artwork_layers||{});
  return {saved,master,approved:Boolean(document?.approved),layers:!layers.length||['background','middle','foreground'].every(role=>layers.includes(role))};
 }
 function renders(){
  if(!row||!document)return;const tasks=(row.tasks||[]).filter(isCurrentRender);
  const active=tasks.filter(t=>['queued','running'].includes(t.status)),pending=tasks.find(t=>t.id===renderPending)||active[0];
  q('songMaster').disabled=renderBusy||active.some(t=>t.kind==='mix_master');q('songPreview').disabled=renderBusy||active.some(t=>t.kind==='mix_preview');
  tempoPanel.previewButton.disabled=q('songPreview').disabled;
  const preview=tasks.find(t=>t.kind==='mix_preview'&&t.status==='done'&&t.artifacts.some(a=>a.kind==='preview_audio'&&a.available));
  if(preview&&!dirty&&(preview.id!==lastPreview||preview.id===chooseSpeedPreview)){
   lastPreview=preview.id;player.preview('/api/preparation/artifacts/'+encodeURIComponent(preview.artifacts.find(a=>a.kind==='preview_audio').id),preview.recipe.start,Math.min(preview.recipe.seconds,duration(document)-preview.recipe.start),document.tempo);q('songListen').options[1].disabled=false;
   if(preview.id===chooseSpeedPreview){chooseSpeedPreview=false;q('songListen').value='processed';player.setMode('processed');}
  }
  const masters=(row.tasks||[]).filter(t=>t.kind==='mix_master'&&t.status==='done').flatMap(t=>t.artifacts.filter(a=>a.kind==='master_candidate'&&a.available).map(a=>({id:a.id,current:isCurrentRender(t),time:t.completed_at,task:t.id})));
  if(data.reused_master_id&&!masters.some(m=>m.id===data.reused_master_id))masters.unshift({id:data.reused_master_id,current:true,time:data.versions[0]?.created_at});
  const signature=JSON.stringify([masters,releaseMaster,revision]);if(signature!==masterSignature){
   masterSignature=signature;q('songMasterChoice').replaceChildren(new Option('Choose release master…',''),...masters.map(m=>new Option((m.current?'✓ Current timeline':'Earlier render')+' · '+new Date(m.time).toLocaleTimeString(),m.id)));q('songMasterChoice').value=releaseMaster;
  }
  if(pending?.status==='failed'){chooseSpeedPreview=false;q('songRenderState').textContent=pending.error;}
  else if(active.length)q('songRenderState').textContent=active.map(t=>(t.kind==='mix_master'?'Master':'Preview')+' '+t.status).join(' · ')+'…';
  else{
   const latest=masters.find(m=>m.current),chosen=masters.find(m=>m.id===releaseMaster);
   if(latest&&!dirty&&(!releaseMaster||latest.task===renderPending)){releaseMaster=latest.id;q('songMasterChoice').value=releaseMaster;renderPending='';sourceChanged(releaseMaster).catch(error=>toast(error.message));}
   q('songRenderState').textContent=dirty?'Save and render to include these edits.':(chosen?.current||latest?.id===releaseMaster)?'Current timeline master selected for release.':latest?'Current timeline master ready. Choose it for release.':revision?'Render a master of this timeline before finishing preparation.':'';
  }
  root.dispatchEvent(new Event('gbr-release-readiness'));
 }
 q('songRestore').onclick=guard(async()=>{const request=ticket;const value=await api(endpoint('/song-project')+'?'+new URLSearchParams({revision:q('songVersions').value}));if(request!==ticket)return;mutate(()=>{document=clone(value.project);syncMix();});});
 q('songReload').onclick=guard(async()=>{
  const request=ticket,value=await api(endpoint('/song-project'));if(request!==ticket)return;resetPlayback();data=value;revision=value.revision_id;document=clone(value.project);dirty=false;undo=[];redo=[];selected=null;syncMix();lyricProjection=words(document);versions(value.versions);cache();rangeInputs();state();draw();inspect();renders();
 });
 const resize=new ResizeObserver(()=>draw());resize.observe(canvas);
 const visibility=new IntersectionObserver(([entry])=>{canvasOnscreen=entry.isIntersecting;if(canvasOnscreen)draw();});visibility.observe(canvas);
 async function loadTrackRules(request){
  if(Date.now()<nextTrackRulesRead||trackCensorSaving)return;
  nextTrackRulesRead=Date.now()+30000;
  try{
   const result=await api(endpoint('/track-censorship'));
   if(request!==ticket)return;
   trackPhrases=result.phrases;
   trackRulesStatus='ready';
  }catch(error){
   if(request!==ticket)return;
   trackRulesStatus='unavailable';
   nextTrackRulesRead=Date.now()+60000;
  }
  inspect();
  draw();
 }
 return {

  processingStatus(status){processingItems=new Map((status.items||[]).map(item=>[item.id,item]));updateAlignment();},
  artifact:()=>releaseMaster,chooseSource:chooseMaster,onSourceChange:fn=>sourceChanged=fn,canSwitch:()=>!renderBusy,
  poiSeconds(){return document?.poi==null?null:releaseTempoClock(document.tempo).output(document.poi);},
  releaseChecks,
  releaseReady(){if(!releaseChecks().saved)throw Error('Save the song timeline before finishing preparation');if(revision&&releaseMaster!==data.reused_master_id&&!row?.tasks.some(t=>t.kind==='mix_master'&&t.status==='done'&&isCurrentRender(t)&&t.artifacts.some(a=>a.id===releaseMaster&&a.available)))throw Error('Render and select a master of the latest saved song timeline before finishing');},
  time:player.time,play:player.play,pause:()=>{player.pause();audition.pause();},seek:player.seek,isPlaying:player.active,
  range:()=>{if(range.end<=range.start)throw Error('Select a range on the song timeline first');const fade=Math.min(.1,(range.end-range.start)/4);return {...range,fade_in:fade,fade_out:fade};},
  duration:()=>duration(document),source:()=>data?.source_artifact_id||null,
  mixChanged(){if(!document||restoreMix)return;const stems=getStems?.()||null;
   if(document.vocal_cuts?.length&&!stems){toast('Vocal cuts require the separated stems. Restore the cuts before disabling stems.');syncMix();return;}
   mutate(()=>{document.mix=clone(getMix());document.stem_task_id=stems;});},
  artworkChanged(){if(!document||restoreMix)return;mutate(()=>{document.artwork_id=getArtwork()||null;});},
  artworkLayerChanged(role,id){
   if(!document||!data?.artwork_layers_supported)return;
   mutate(()=>{
    if(role)document.artwork_layers={...document.artwork_layers,[role]:id};else delete document.artwork_layers;
    setArtworkLayers?.(document.artwork_layers||{},true);
   });
  },
  async update(project){
   row=project;if(!project?.ready)return;
   globalThis.document.getElementById('audio')?.pause();
   if(project.generation_id===gid&&document){
    renders();if(!frame&&!root.hidden){frame=requestAnimationFrame(tick);void loadTrackRules(ticket);}checkVocalSeparation();updateAlignment();return;
   }
   cache();
   const request=++ticket;loadingProject=true;host.inert=true;resetPlayback();gid=project.generation_id;document=null;data=null;dirty=false;wave=null;detailLoading=false;detailFailed=false;canvas.dataset.waveform='loading';selected=null;wordSelection.clear();wordAnchor=null;q('songInspector').replaceChildren();refreshWordInspector=false;undo=[];redo=[];releaseMaster='';masterSignature='';knownVersions='';renderPending='';
   alignmentLoading=false;alignmentFailure=null;requestedAlignment=null;q('songLoadAlignment').disabled=false;q('songAlignmentStatus').textContent='';q('songVocalStatus').textContent='';
   trackPhrases=[];trackRulesStatus='loading';trackCensorSaving=false;nextTrackRulesRead=0;
   recordingName.load(project.generation_id);
   q('songTitle').textContent=project.title;q('songSaveState').textContent='Loading song…';
   try{
   const value=await api(endpoint('/song-project'));if(request!==ticket)return;data=value;revision=value.revision_id;document=clone(value.project);alignmentId=document.alignment_task_id||value.lyric_task_id;changedAlignment=new Set();
   const remembered=sessionDrafts.get(gid);changedAlignment=new Set(remembered?.alignmentChanges||[]);
   let draft=remembered;
   if(!scoped&&!draft){try{draft=JSON.parse(localStorage.getItem('gbr-song-draft:'+gid)||'null');}catch{}}
   if(draft?.source_sha256===value.source_sha256){
    if(draft.dirty===true||(draft.dirty===undefined&&draft.revision_id===revision&&!equivalentDraft(draft.project,document))){document=clone(draft.project);dirty=true;revision=draft.revision_id;undo=draft.undo||[];redo=draft.redo||[];}
    if(draft.revision_id===revision){releaseMaster=draft.releaseMaster||'';if(remembered&&!dirty){undo=remembered.undo||[];redo=remembered.redo||[];}}
   }
   if(!revision&&!dirty){document.mix=clone(getMix());document.stem_task_id=getStems?.()||null;document.artwork_id=getArtwork()||null;}
   syncMix();lyricProjection=words(document);viewSpan=Math.min(remembered?.viewSpan||duration(document),duration(document));viewStart=clamp(remembered?.viewStart||0,0,Math.max(0,duration(document)-viewSpan));range=remembered?.range||{start:0,end:0};versions(value.versions);rangeInputs();state();draw();inspect();renders();
   loadingProject=false;host.inert=false;cache();
   void loadTrackRules(request);
   checkVocalSeparation();updateAlignment();
   if(!frame&&!root.hidden)frame=requestAnimationFrame(tick);
   if(!library.length){try{const result=await api('/preparation/sounds');if(request!==ticket)return;library=result.sounds;libraryList();}catch(error){if(request===ticket)q('songImportStatus').textContent=error.message;}}
   if(request!==ticket)return;
   api(endpoint('/waveform')+(value.source_artifact_id?'?'+new URLSearchParams({artifact:value.source_artifact_id}):'')).then(result=>{if(request===ticket){wave=result;canvas.dataset.waveform='ready';draw();ensureWaveDetail();}}).catch(error=>{if(request===ticket){canvas.dataset.waveform='failed';toast(error.message);}});
   }catch(error){if(request!==ticket)return;document=null;data=null;loadingProject=false;q('songSaveState').textContent=error.message;draw();throw error;}
  },
  close(){cache();++ticket;loadingProject=false;resetPlayback(true);if(frame)cancelAnimationFrame(frame);frame=null;}
 };
}
