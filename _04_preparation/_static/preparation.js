import {showDownloads} from '/static/track-downloads.js';
import {initSongEditor} from './song-editor.js';
import {initMasteringStudio} from './mastering-studio.js';
import {initWorkbench} from './workbench.js';
import {initVideoStudio} from './video-studio.js';
export function initPreparation({api,toast,access=null,unified=false,preferences=null,onSwitchMode=null,onEditWriting=null}){
 const root=document.getElementById('preparationView');
 const scoped=access!==null,can=permission=>!scoped||access.includes(permission);
 root.innerHTML=`
 <header class="prep-heading prep-page-heading">
  <h1>Preparation</h1>
  <div class="prep-header-actions"><button id="prepTrackPicker" type="button" aria-controls="prepTrackSidebar" aria-expanded="true">Choose recording</button><button id="prepBackLibrary" hidden>Back to Library</button><button id="prepDownload" type="button" class="secondary">Download</button><button id="prepRefresh" class="secondary">Refresh tracks</button></div>
 </header>
 <div class="prep-project-bar" id="prepTrackSidebar"><div class="prep-picker-heading"><strong>Recordings</strong><button id="prepPickerClose" type="button" aria-label="Close recording list">Close</button></div><label class="prep-search-recording">Find recording<input id="prepProjectSearch" type="search" placeholder="Track / style / UID"></label><label>Sort<select id="prepProjectSort"><option value="az">A–Z</option><option value="za">Z–A</option><option value="new">Newest first</option><option value="old">Oldest first</option><option value="modified">Last modified</option></select></label><label id="prepAgeFilter" hidden>Date range<select id="prepProjectAge"><option value="0">All time</option><option value="1">Last 24 hours</option><option value="7">Last 7 days</option><option value="30">Last 30 days</option><option value="90">Last 90 days</option><option value="365">Last year</option></select></label><label id="prepWebsiteFilter" hidden>Catalogue<select id="prepWebsiteScope"><option value="website">On website</option><option value="studio">Studio publication records</option></select></label><label id="prepRoomFilter" hidden>Room<select id="prepRoomScope"><option value="">All rooms</option></select></label><select id="prepProject" hidden aria-label="Recording"></select><div id="prepProjectCards" class="prep-project-cards" role="group" aria-label="Recordings"></div><button id="prepProjectRefresh" type="button" hidden>Refresh recordings</button><button id="prepProjectMore" type="button" hidden>Load more recordings</button><output id="prepProjectCount" role="status" hidden></output><label id="prepFlagFilter"><input id="prepFlaggedOnly" type="checkbox" checked> Pending release only</label><label id="prepBookmarkFilter" hidden>Bookmarks<select id="prepBookmarkScope"><option value="any">All recordings</option><option value="all">All bookmarked</option><option value="mine">My bookmarks</option></select></label></div>
 <p id="prepNotice" role="status"></p>
 <section id="prepPublishedLibrary" hidden><div class="published-library-tools"><h1>Published</h1><label>Search<input id="prepPublishedSearch" type="search" placeholder="Track, genre, style or UID"></label><label>Genre<select id="prepPublishedGenre"><option value="">All genres</option></select></label><button id="prepPublishedRefresh" type="button">Refresh</button></div><p id="prepPublishedCount"></p><div id="prepPublishedGrid" class="published-grid"></div></section>
 <details id="prepQueue" class="prep-processing prep-disclosure">
  <summary>Processing queue <span id="prepQueueStatus" role="status"></span></summary>
  <button id="prepResumeQueue" class="secondary">Check / resume queue</button>
  <div id="prepQueueJobs"></div>
 </details>
 <div id="prepWorkspace" hidden>
  <div class="prep-studio">
   <section class="prep-card" aria-labelledby="prepMasteringHeading">
    <div class="prep-card-heading"><h2 id="prepMasteringHeading">Mastering</h2><button id="prepReset" class="secondary">Reset mix</button></div>
    <div class="prep-audio-pair">
     <div><span>Working audio</span><audio id="prepRaw" aria-label="Working audio" controls preload="none"></audio></div>
     <div><span>Effect preview</span><audio id="prepProcessed" aria-label="Effect preview" controls preload="metadata"></audio></div>
    </div>
    <div class="prep-audition">
     <label>Preview start <input id="prepStart" type="number" min="0" value="0" step="any" aria-label="Preview start in seconds"></label>
     <label>Length / s<input id="prepSeconds" type="number" min="1" max="60" value="30" step="1"></label>
     <button id="prepFromPlayhead" class="secondary">Use playhead</button>
     <button id="prepPreview">Render preview</button>
     <button id="prepAB" class="secondary" disabled>Compare A/B</button>
     <button id="prepClean" class="secondary" disabled>Clear preview</button>
    </div>
    <p id="prepPreviewStatus" class="prep-render-status" role="status"></p>
    <div class="prep-effect-rack">
     <h3>Add an effect</h3>
     <div id="prepEffectPresets" class="prep-presets" role="group" aria-label="Effect presets"></div>
     <p id="prepEffectsEmpty" class="prep-note">Pick a preset above to add it to the chain.</p>
     <div id="prepRackControls" class="prep-effect-buttons" hidden><span id="prepRackStatus" role="status"></span><button type="button" id="prepBypassAll" class="secondary">Bypass all</button><button type="button" id="prepEnableAll" class="secondary">Enable all</button></div>
     <ol id="prepEffectChain" aria-label="Effect chain, applied top to bottom"></ol>
    </div>
    <details id="prepMixDetails" class="prep-disclosure">
     <summary>Advanced mix</summary>
     <label class="prep-checkbox"><input id="prepUseStems" type="checkbox"> Mix separated vocals and accompaniment</label>
     <div id="prepControls" class="prep-controls"></div>
    </details>
    <div class="prep-master-actions">
     <label class="prep-checkbox"><input id="prepLimit" type="checkbox" checked> Peak limiter at −1 dBFS</label>
     <button id="prepMaster" class="primary">Render master</button>
    </div>
    <div class="prep-master-result">
     <p id="prepMasterStatus" class="prep-render-status" role="status"></p>
     <button id="prepUseMaster" class="secondary" hidden>Use this master</button>
    </div>
   </section>
   <section class="prep-card prep-artwork" aria-labelledby="prepArtworkHeading">
    <h2 id="prepArtworkHeading">Release artwork</h2>
    <div class="prep-cover-frame">
     <a id="prepCoverLink" target="_blank" rel="noopener" aria-label="Open full-size release cover" hidden><img id="prepCoverImage" alt="Selected release cover" decoding="async"></a>
     <div id="prepCoverFallback" class="prep-cover-fallback"><img src="/static/icon-512.png" alt=""><span>GBR sleeve</span></div>
    </div>
    <label>Selected cover<select id="prepReleaseArtwork"><option value="">GBR sleeve</option></select></label>
    <label>Upload a cover<input id="prepArtworkFile" type="file" accept="image/png,image/jpeg,image/webp"></label>
    <details id="prepArtworkDepth" hidden><summary>Layered artwork</summary><p class="song-hint">Upload three images with matching dimensions. Use transparency for the middle and foreground.</p><div class="prep-art-fields">
     <label>Background<input type="file" accept="image/png,image/webp" data-depth-layer="background"><output data-depth-status="background"></output></label>
     <label>Middle<input type="file" accept="image/png,image/webp" data-depth-layer="middle"><output data-depth-status="middle"></output></label>
     <label>Foreground<input type="file" accept="image/png,image/webp" data-depth-layer="foreground"><output data-depth-status="foreground"></output></label>
    </div><button type="button" id="prepClearDepth" class="secondary">Clear layers</button></details>
    <button id="prepImportArtwork" class="secondary">Attach artwork</button><button id="prepRetire" type="button" class="secondary" hidden>Retire from website</button>
    <details id="prepBriefDetails" class="prep-disclosure">
     <summary>Artwork brief</summary>
     <label>Image family<select id="prepFamily"><option value="comfyui">ComfyUI</option></select></label>
     <label>Visual direction<textarea id="prepDirection" rows="3"></textarea></label>
     <div id="prepReferences"></div>
     <button id="prepBrief">Build brief from YAML</button>
     <textarea id="prepPrompt" rows="8" readonly aria-label="Artwork prompt"></textarea>
    </details>
   </section>
  </div>
  <div class="prep-actions"><button id="prepVisuals" class="secondary">Extract visual features</button></div>
  <details id="prepHistoryHeading" class="prep-disclosure prep-history">
   <summary>Processing history</summary>
   <a href="/api/export/json?kind=processing_tasks">Export processing history</a>
   <div id="prepHistory"></div>
  </details>
  <section class="prep-complete prep-card">
   <h2>Finish preparation</h2>
   <label>Website destination<select id="prepReleaseVisibility"><option value="public">Main player</option><option value="hidden">Secret room · Cover unlock</option></select></label>
   <div class="prep-release-options">
    <label class="prep-checkbox"><input id="prepIncludeFlac" type="checkbox" checked> Include lossless FLAC when available</label>
    <label class="prep-checkbox"><input id="prepReleaseLyrics" type="checkbox" checked> Include approved lyric timings</label>
   </div>
   <ul id="prepReadiness" class="prep-readiness" aria-label="Publication readiness" hidden></ul>
   <p id="prepReleaseAudio" class="prep-note"></p>
   <section id="prepListing" class="prep-release-listing" hidden>
    <div class="prep-card-heading"><h3>Release listing</h3><button type="button" id="prepListingRefresh" class="secondary">Refresh listing</button></div>
    <form id="prepListingName" class="prep-actions" hidden>
     <label>Recording display title<input id="prepListingNameInput" type="text" maxlength="200" placeholder="Use song title"></label>
     <button type="submit" id="prepListingNameSave" class="secondary" disabled>Save title</button>
    </form><dl id="prepListingFields"></dl><div class="prep-actions"><button type="button" id="prepListingIdentity" class="secondary" hidden>Song / variant details</button><button type="button" id="prepListingCredits" class="secondary" hidden>Edit credits &amp; album in Writing</button></div><p id="prepListingStatus" class="prep-note" role="status"></p>
   </section>
   <button id="prepFlagForPublishing" class="secondary" type="button" hidden>Flag for publishing</button>
   <button id="prepPublishPoi" type="button" class="secondary" hidden>Save website POI only</button>
   <button id="prepComplete" class="primary">Finish & publish</button>
  </section>
  <details id="prepYamlDetails" class="prep-yaml">
   <summary>Preparation YAML details</summary>
   <p id="prepYamlSource" class="prep-note"></p>
   <div id="prepIdentity" class="prep-actions">
    <label>Master song<select id="prepIdentitySong"></select></label><label>Variant<select id="prepIdentityVariant"></select></label>
    <button id="prepSaveIdentity">Save song / variant IDs</button>
   </div>
   <dl id="prepYamlMetadata"></dl>
   <details><summary>Caption</summary><pre id="prepYamlCaption"></pre></details>
   <details><summary>Lyrics</summary><pre id="prepYamlLyrics"></pre></details>
   <details><summary>Current YAML</summary><pre id="prepYamlRaw"></pre><details><summary>Original imported YAML</summary><pre id="prepYamlOriginal"></pre></details></details>
  </details>
 </div>`;
 const controls=[['vocal_db','Vocals / dB',-24,12,.5,0],['accompaniment_db','Accompaniment / dB',-24,12,.5,0],['gain_db','Gain / dB',-24,12,.5,0],['bass_db','Bass / dB',-12,12,.5,0],['mid_db','Mid / dB',-12,12,.5,0],['treble_db','Treble / dB',-12,12,.5,0],['reverb','Room reverb',0,1,.05,0],['room_seconds','Room decay / sec',.1,4,.1,1.2],['fade_in','Fade in / sec',0,30,.5,0],['fade_out','Fade out / sec',0,60,.5,0]];
 const q=id=>document.getElementById(id),esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 q('prepControls').innerHTML=controls.map(([key,label,min,max,step,value])=>`<label>${label}<input type="range" data-mix="${key}" min="${min}" max="${max}" step="${step}" value="${value}"><output data-value="${key}">${value}</output></label>`).join('');
 let gallery=false,gallerySignature='';
 const modeMemory=new Map();
 let restorePickerScroll=null;
 function rememberBrowse(){
  if(!unified||!configured||root.hidden)return;
  const mode=libraryMode?'published':'drafts',prior=modeMemory.get(mode)||preferences?.read().releaseModes?.[mode]||{};
  const fields=preferences?.captureFields(browseFields,q)||Object.fromEntries(browseFields.map(id=>[id,q(id).type==='checkbox'?q(id).checked:q(id).value]));
  const saved={selected,fields,pane:root.dataset.prepPane,picker:root.dataset.trackPicker==='true',
   scroll:!q('prepTrackSidebar').hidden&&restorePickerScroll===null?q('prepProjectCards').scrollTop:prior.scroll||0};
  if(JSON.stringify(modeMemory.get(mode))===JSON.stringify(saved))return;modeMemory.set(mode,saved);
  preferences?.write({releaseModes:{...preferences.read().releaseModes,[mode]:saved}});
 }
 function restoreBrowse(mode){
  const saved=modeMemory.get(mode)||preferences?.read().releaseModes?.[mode];
  selected=typeof saved?.selected==='string'?saved.selected:'';
  if(preferences)preferences.restoreFields(browseFields,q,{fields:saved?.fields||{},dynamic:false});
  else if(saved?.fields)for(const id of browseFields){const input=q(id),value=saved.fields[id];if(input.type==='checkbox'){if(typeof value==='boolean')input.checked=value;}else if(typeof value==='string'&&(input.tagName!=='SELECT'||[...input.options].some(o=>o.value===value)))input.value=value;}
  restorePickerScroll=Math.max(0,Number(saved?.scroll)||0);
  return saved;
 }
 let browseRows=[],browseCursor=null,browseKey='',browseBusy=false,browseTicket=0,browseTimer=null,browseOnline=null;
 const browseFields=['prepProjectSearch','prepProjectSort','prepProjectAge','prepFlaggedOnly','prepBookmarkScope','prepWebsiteScope','prepRoomScope'];
 const websiteMode=()=>unified&&!scoped&&libraryMode&&q('prepWebsiteScope').value==='website';
 let websiteRows=null,websiteWarnings=[];
 if(unified){root.classList.add('unified-releases');q('prepAgeFilter').hidden=false;q('prepProjectCount').hidden=false;q('prepProjectRefresh').hidden=false;q('prepReadiness').hidden=false;const modes=document.createElement('div');modes.className='release-modes';modes.setAttribute('role','group');modes.setAttribute('aria-label','Release catalogue');
 for(const [mode,label,permission] of [['drafts','Pending release','prepare'],['published','Published','edit_published']]){const b=document.createElement('button');b.type='button';b.id=mode==='drafts'?'prepModeDrafts':'prepModePublished';b.dataset.mode=mode;b.textContent=label;b.hidden=!can(permission);b.onclick=()=>void onSwitchMode?.(mode).catch(error=>toast(error.message));modes.append(b);}
 root.querySelector('.prep-header-actions').prepend(modes);
 }
 let projects=[],selected='',timer,lastPreview=null,lastBrief=null,previewStart=0,libraryMode=false,back=null,yamlFor='',yamlSequence=0,identity=null;
 let releaseDestinationFor='',cloudProjects=false,releaseIdentity=null;
 let openSequence=0,refreshSequence=0,polling=false,configured=false,historySignature='',projectSignature='';
 const mixInputs = [...root.querySelectorAll('[data-mix]')];
 const effectPresets = new Map();
 const drafts = new Map(), coverChoices = new Map();
 let effects = [], maxEffects = 0, editing = '';
 let requestedPreview = '', requestedMaster = '';
 const submitting = new Set();
 const completing = new Set();
 const flagging = new Set();
 const artifactUrl = id => '/api/preparation/artifacts/' + encodeURIComponent(id);
 if(unified)q('prepFlaggedOnly').checked=q('prepFlaggedOnly').defaultChecked=!scoped;
 else q('prepFlaggedOnly').checked=!scoped&&localStorage.getItem('gbr-preparation-flagged')!=='false';
 const flaggedOnly=()=>!libraryMode&&q('prepFlaggedOnly').checked;
 q('prepReleaseVisibility').onchange=()=>{releaseDestinationFor=selected;paintReadiness();};
 q('prepReleaseLyrics').onchange=()=>paintReadiness();
 const handle=fn=>async()=>{try{await fn()}catch(error){toast(error.message)}};
 const getTime=()=>timeline.time(),isPlaying=()=>timeline.isPlaying(),pause=()=>timeline.pause(),play=()=>timeline.play(),seek=time=>timeline.seek(time);
 const timeline=initSongEditor({root,api,toast,scoped,getMix:()=>mix(),setMix:(settings,stem)=>loadMix(settings,Boolean(stem)),
  getStems:()=>q('prepUseStems').checked?workingStems(project())?.id:null,
  getArtwork:()=>q('prepReleaseArtwork').value,
  setArtwork:id=>{coverChoices.set(selected,id);q('prepReleaseArtwork').value=id;showCover();},
  setArtworkLayers:(layers,supported)=>{
   q('prepArtworkDepth').hidden=!supported;
   for(const output of q('prepArtworkDepth').querySelectorAll('[data-depth-status]')){
    output.textContent=layers[output.dataset.depthStatus]?'Attached':'Choose image';
   }
   q('prepClearDepth').disabled=!Object.keys(layers).length;
  }});
 const studio=initMasteringStudio({root,api,toast,getTime,seek,play,pause,isPlaying,previewStart:()=>previewStart,
  onSelection:range=>{q('prepStart').value=range.start;q('prepSeconds').value=Math.max(1,Math.min(60,Math.ceil(range.end-range.start)));editMix();q('prepPreview').click();},
  onChange:()=>editMix(),shared:timeline});
 for(const selector of ['.prep-audio-pair','.prep-audition','#prepPreviewStatus','#prepMaster','.prep-master-result','#prepVisuals'])root.querySelector(selector).hidden=true;
 root.querySelector('#prepMixDetails').append(q('prepLimit').closest('label'));
 root.querySelector('.prep-master-actions').hidden=true;
 q('prepMasteringHeading').textContent='Mastering rack';
 let mixUndo=[],mixRedo=[],lastMix='';
 function mixHistory(backwards){
  const from=backwards?mixUndo:mixRedo,to=backwards?mixRedo:mixUndo;if(!from.length)return;
  to.push(readMix());loadMix(from.pop(),q('prepUseStems').checked,Number(q('prepStart').value));lastMix=JSON.stringify(readMix());saveDraft();updateRenders(project());historyButtons();
 }
 function historyButtons(){studio.history(mixUndo.length,mixRedo.length,()=>mixHistory(true),()=>mixHistory(false));}
 function saveDraft(){
  if(editing)drafts.set(editing,{mix:readMix(),stems:q('prepUseStems').checked,start:Number(q('prepStart').value)});
  if(!scoped)try{localStorage.setItem('gbr-mix-drafts-v2',JSON.stringify([...drafts].slice(-50)));}catch{}
 }
 if(!scoped)try{for(const [id,draft] of JSON.parse(localStorage.getItem('gbr-mix-drafts-v2')||'[]'))drafts.set(id,draft);}catch{}
 historyButtons();
 q('prepHistoryHeading').before(q('prepComplete').closest('section'));
 const video=initVideoStudio({root,api,toast,getArtwork:()=>q('prepReleaseArtwork').value,getAudio:()=>timeline.artifact(),pauseSong:()=>timeline.pause()});
 const workbench=initWorkbench(root,timeline,{scoped,unified,onPaneChange:rememberBrowse});
 if(scoped){
  root.querySelector('#prepHistoryHeading a').hidden=true;
  root.querySelector('.workbench-workers').hidden=true;
  for(const selector of ['.song-library-heading','#songSoundSearch','#songImportStatus','#songSoundList'])root.querySelector(selector).hidden=true;
 }
 const project=()=>projects.find(p=>p.generation_id===selected);
 timeline.onSourceChange(async artifact => {
  setPreview(null);
  requestedPreview = '';
  q('prepRaw').src='/api/preparation/audio/'+encodeURIComponent(selected)+(artifact?'?'+new URLSearchParams({artifact}):'');
  updateRenders(project());
 });

 function readMix() {
  const values = Object.fromEntries(mixInputs.map(input => [input.dataset.mix, Number(input.value)]));
  return {...values, limiter_db: q('prepLimit').checked ? -1 : null, effects: structuredClone(effects)};
 }
 function workingStems(p) {
  return p?.tasks?.find(task => task.kind === 'lyric_alignment' && task.status === 'done' &&
   (task.recipe.input_artifact_id || '') === (timeline.source()||'') &&
   ['stem_vocals', 'stem_accompaniment'].every(kind => task.artifacts.some(item => item.kind === kind && item.available)));
 }
 function mix() {
  const values = readMix();
  if (!q('prepUseStems').checked) values.vocal_db = values.accompaniment_db = 0;
  return values;
 }
 function editMix() {
  const next=JSON.stringify(readMix());
  if(lastMix&&next!==lastMix){mixUndo.push(JSON.parse(lastMix));if(mixUndo.length>50)mixUndo.shift();mixRedo=[];}
  lastMix=next;saveDraft();historyButtons();
  timeline.mixChanged();
  updateRenders(project());
 }
 for (const input of mixInputs) {
  input.oninput = () => {
   root.querySelector(`[data-value="${input.dataset.mix}"]`).textContent = input.value;
   editMix();
  };
 }
 q('prepLimit').onchange = editMix;
 q('prepStart').oninput = editMix;
 q('prepSeconds').oninput = editMix;
 q('prepUseStems').onchange = () => {
  if (q('prepUseStems').checked && !workingStems(project())) {
   q('prepUseStems').checked = false;
   toast('Run lyric alignment for this working audio to separate stems first');
  }
  editMix();
 };

 function paintRack(focus) {
  q('prepEffectsEmpty').hidden = effects.length > 0 || !effectPresets.size;
  const active=effects.filter(effect=>!effect.bypassed).length;
  q('prepRackControls').hidden=!effects.length;
  q('prepRackStatus').textContent=active+' of '+effects.length+' active';
  q('prepBypassAll').disabled=!active;
  q('prepEnableAll').disabled=active===effects.length;
  for (const button of q('prepEffectPresets').querySelectorAll('button')) button.disabled = effects.length >= maxEffects;
  q('prepEffectChain').innerHTML = effects.map((effect, index) => {
   const {name, description} = effectPresets.get(effect.preset);
   return `<li class="prep-effect" data-index="${index}" data-bypassed="${effect.bypassed}">
    <div class="prep-effect-heading">
     <div><strong>${esc(name)}</strong><p>${esc(description)}</p></div>
     <div class="prep-effect-buttons">
      <button type="button" data-action="bypass" class="secondary" aria-pressed="${effect.bypassed}" aria-label="Bypass ${esc(name)}">Bypass</button>
      <button type="button" data-action="up" class="secondary" aria-label="Move ${esc(name)} up" title="Move up" ${index === 0 ? 'disabled' : ''}>↑</button>
      <button type="button" data-action="down" class="secondary" aria-label="Move ${esc(name)} down" title="Move down" ${index === effects.length - 1 ? 'disabled' : ''}>↓</button>
      <button type="button" data-action="remove" class="secondary" aria-label="Remove ${esc(name)}" title="Remove">×</button>
     </div>
    </div>
    <label class="prep-effect-strength">Strength <input data-strength type="range" min="0" max="100" step="1" value="${effect.strength}" aria-label="${esc(name)} strength"><output>${effect.strength}%</output></label>
   </li>`;
  }).join('');
  for(const row of q('prepEffectChain').children)studio.decorate(row,effects[Number(row.dataset.index)],effectPresets.get(effects[Number(row.dataset.index)].preset));
  if (focus != null) q('prepEffectChain').children[focus]?.querySelector('input').focus({preventScroll: true});
 }
 function bypassRack(bypassed) {
  for(const effect of effects) effect.bypassed=bypassed;
  paintRack();
  editMix();
 }
 q('prepBypassAll').onclick=()=>bypassRack(true);
 q('prepEnableAll').onclick=()=>bypassRack(false);
 q('prepEffectChain').oninput = event => {
  const input = event.target;
  if(!input.matches('[data-strength]'))return;
  const row = input.closest('[data-index]');
  effects[Number(row.dataset.index)].strength = Number(input.value);
  row.querySelector('output').textContent = input.value + '%';
  editMix();
 };
 q('prepEffectChain').onclick = event => {
  const button = event.target.closest('button[data-action]');
  if (!button) return;
  const index = Number(button.closest('[data-index]').dataset.index);
  const effect = effects[index], action = button.dataset.action;
  let focus = index;
  if (action === 'bypass') effect.bypassed = !effect.bypassed;
  else if (action === 'remove') {
   effects.splice(index, 1);
   focus = Math.min(index, effects.length - 1);
  } else {
   focus += action === 'up' ? -1 : 1;
   [effects[index], effects[focus]] = [effects[focus], effect];
  }
  paintRack(focus);
  editMix();
 };
 function showPresets(catalogue) {
  maxEffects = catalogue.max_effects;
  const picker = q('prepEffectPresets');
  for (const preset of catalogue.presets) {
   effectPresets.set(preset.id, preset);
   const button = document.createElement('button');
   button.type = 'button';
   button.title = preset.description;
   button.textContent = preset.name;
   button.dataset.preset = preset.id;
   button.onclick = () => {
    if (effects.length >= maxEffects) return;
    const effect={preset:preset.id,strength:preset.strength,bypassed:false};
    if(preset.parameters?.length)effect.parameters=Object.fromEntries(preset.parameters.map(p=>[p.id,p.default]));
    effects.push(effect);
    paintRack();
    editMix();
   };
   picker.append(button);
  }
  paintRack();
 }
 function loadMix(settings, stems = false, start = 0) {
  for (const [key,,,,,initial] of controls) {
   const input = mixInputs.find(input => input.dataset.mix === key);
   input.value = settings[key] ?? initial;
   root.querySelector(`[data-value="${key}"]`).textContent = input.value;
  }
  q('prepLimit').checked = settings.limiter_db === undefined || settings.limiter_db !== null;
  q('prepUseStems').checked = stems;
  q('prepStart').value = start;
  effects = structuredClone((settings.effects || []).filter(effect => effectPresets.has(effect.preset)));
  paintRack();
 }

 function showCover() {
  const id = q('prepReleaseArtwork').value;
  const image = q('prepCoverImage'), link = q('prepCoverLink'), fallback = q('prepCoverFallback');
  const url = id ? artifactUrl(id) : '';
  if (url === (image.getAttribute('src') || '')) return;
  link.hidden = !id;
  fallback.hidden = Boolean(id);
  fallback.querySelector('span').textContent = 'GBR sleeve';
  if (id) {
   link.href = url;
   image.src = url;
  } else {
   image.removeAttribute('src');
   link.removeAttribute('href');
  }
 }
 q('prepCoverImage').onerror = () => {
  q('prepCoverLink').hidden = true;
  q('prepCoverFallback').hidden = false;
  q('prepCoverFallback').querySelector('span').textContent = 'Cover unavailable';
 };
 q('prepReleaseArtwork').onchange = () => {
  coverChoices.set(selected, q('prepReleaseArtwork').value);
  showCover();
  timeline.artworkChanged();
 };

 function setPreview(task) {
  const id = task?.id || null;
  const player = q('prepProcessed');
  if (id === lastPreview && player.hasAttribute('src') === Boolean(id)) return;
  player.pause();
  lastPreview = id;
  previewStart = task?.recipe.start || 0;
  if (task) player.src = artifactUrl(task.artifacts.find(item => item.available && item.kind === 'preview_audio').id);
  else {
   player.removeAttribute('src');
   player.load();
  }
 }
 const active = task => ['queued', 'running'].includes(task?.status);
 const playable = task => task.status === 'done' && task.artifacts.some(item => item.available && item.kind === 'preview_audio');
 const effectValues = items => (items || []).map(effect => [effect.preset,effect.strength,Boolean(effect.bypassed),Object.entries(effect.parameters||{}).sort(),effect.range?[effect.range.start,effect.range.end,effect.range.fade_in||0,effect.range.fade_out||0]:null,(effect.automation||[]).map(p=>[p.time,p.value])]);
 function previewMatches(task) {
  const {effects: currentEffects, ...values} = mix();
  const saved = task.recipe.mix;
  const stem = q('prepUseStems').checked ? workingStems(project())?.id : undefined;
  return Object.entries(values).every(([key, value]) => value === saved[key]) &&
   JSON.stringify(effectValues(currentEffects)) === JSON.stringify(effectValues(saved.effects)) &&
   task.recipe.start === Number(q('prepStart').value) && task.recipe.seconds === Math.min(Number(q('prepSeconds').value),(project()?.duration||Infinity)-Number(q('prepStart').value)) && task.recipe.stem_task_id === stem;
 }
 const privateBookmark = p => p?.bookmarked && p.status==='not_selected';
 function paintReadiness(){
  if(!unified)return;
  const p=project(),status=timeline.releaseChecks(),checks=[
   [Boolean(p?.ready),'Original source available','Awaiting original source'],
   [['selected','published'].includes(p?.status),'Flagged for release','Flag recording for release'],
   [status.saved,'Timeline saved','Save current timeline'],
   [status.master,'Current master selected','Render and select a master of the saved timeline'],
   [libraryMode||timeline.poiSeconds()!=null,'Preview point set or retained','Set and save the Point of Interest'],
   [Boolean(q('prepReleaseVisibility').value),'Website destination selected','Choose the website destination'],
   [releaseIdentity===true,'Master song and variant IDs present',releaseIdentity===null?'Checking song and variant links':'Link master song and variant in Details'],
   [status.layers,'Artwork layers complete or unused','Attach all three artwork layers or clear them'],
  ];
  if(q('prepReleaseLyrics').checked)checks.push([status.approved,'Lyric timings approved','Approve lyric timings if available, or exclude them']);
  const targets=[null,null,['lyrics','songSave'],['effects','songMaster'],['lyrics','songSetPoi'],['publish','prepReleaseVisibility'],['details','prepIdentitySong'],['release','prepArtworkDepth'],['lyrics','songApprove']];
  const list=q('prepReadiness'),signature=JSON.stringify(checks);if(list.dataset.signature===signature)return;list.dataset.signature=signature;
  list.replaceChildren(...checks.map(([ready,yes,no],index)=>{const li=document.createElement('li');li.dataset.ready=String(ready);li.textContent=(ready?'✓ ':'○ ')+(ready?yes:no);
   if(!ready&&targets[index]&&!(index===6&&scoped)){const [pane,id]=targets[index],button=document.createElement('button');button.type='button';button.className='secondary prep-check-action';button.textContent='Open';button.setAttribute('aria-label','Open controls: '+no);button.onclick=()=>{workbench.setPane(pane);q(id)?.scrollIntoView({block:'nearest'});q(id)?.focus({preventScroll:true});};li.append(button);}
   return li;}));
 }
 root.addEventListener('gbr-release-readiness',paintReadiness);
 function updatePublishButton(p) {
  const canFlag=can('flag')&&cloudProjects&&p?.ready&&privateBookmark(p);
  q('prepPublishPoi').hidden=!libraryMode||!cloudProjects||!can('edit_published');
  q('prepComplete').disabled=Boolean(p?.do_not_release)||completing.has(selected) || privateBookmark(p) || Boolean(p?.publish_pending&&p.status!=='selected'&&p.status!=='published');
  q('prepRetire').hidden=!libraryMode||!cloudProjects||scoped;
  q('prepComplete').hidden=Boolean(canFlag)||!can(libraryMode?'edit_published':'publish');
  q('prepComplete').title=p?.do_not_release?'Do Not Release is set in Writing':p?.publish_pending&&p.status==='not_selected'?'Complete all four review ratings first':privateBookmark(p)?'Flag this recording for publishing first':'';
  q('prepFlagForPublishing').hidden=!canFlag;
  q('prepFlagForPublishing').disabled=flagging.has(selected);paintReadiness();
 }
 function updateRenders(p) {
  updatePublishButton(p);
  const tasks = p?.tasks || [], source = timeline.artifact();
  const previews = tasks.filter(task => task.kind === 'mix_preview' && (task.recipe.input_artifact_id || '') === source);
  const previewJob = previews.find(task => task.id === requestedPreview) || previews[0];
  const clip = previewJob && playable(previewJob) ? previewJob : previews.find(playable);
  q('prepPreview').disabled = submitting.has('mix_preview') || active(previewJob);
  q('prepAB').disabled = q('prepClean').disabled = !clip || submitting.has('cleanup_previews');
  q('prepPreviewStatus').textContent = active(previewJob) ? `Preview ${previewJob.status}…` : previewJob?.error ? previewJob.error :
   clip ? (previewMatches(clip) ? 'Preview ready' : 'The preview uses an earlier mix or start time.') : '';

  const masters = tasks.filter(task => task.kind === 'mix_master');
  const masterJob = masters.find(task => task.id === requestedMaster) || masters[0];
  const candidate = masterJob?.status === 'done' && masterJob.artifacts.find(item => item.available && item.kind === 'master_candidate');
  const use = q('prepUseMaster');
  use.hidden = !candidate || source === candidate.id;
  use.dataset.artifact = candidate?.id || '';
  q('prepMaster').disabled = submitting.has('mix_master') || active(masterJob);
  const measurements = masterJob?.telemetry?.measurements;
  const peakValue = measurements?.sample_peak_dbfs;
  const peak = (peakValue != null ? ` · sample peak ${peakValue.toFixed(1)} dBFS` : '')+
   (measurements?.integrated_lufs!=null?` · ${measurements.integrated_lufs.toFixed(1)} LUFS`:'')+
   (measurements?.true_peak_dbfs!=null?` · true peak ${measurements.true_peak_dbfs.toFixed(1)} dBFS`:'');
  q('prepMasterStatus').textContent = active(masterJob) ? `Master ${masterJob.status}…` : masterJob?.error ? masterJob.error :
   candidate ? (source === candidate.id ? 'Master selected for release' : 'Master ready') + peak : '';
  q('prepReleaseAudio').textContent = source ? 'Release audio · Selected master' : 'Release audio · Reviewed source';
  if (q('prepUseStems').checked && !workingStems(p)) q('prepUseStems').checked = false;
  for (const input of mixInputs.filter(input => ['vocal_db','accompaniment_db'].includes(input.dataset.mix))) {
   input.disabled = !q('prepUseStems').checked;
  }
 }
 q('prepUseMaster').onclick = handle(async () => {
  await timeline.chooseSource(q('prepUseMaster').dataset.artifact);
 });
 function history(){const p=project();if(!p)return;
  q('prepWorkspace').hidden=!p.ready;q('prepNotice').textContent=p.ready?'':`Promotion: ${p.promotion?.status||'waiting for review'}${p.promotion?.error?' · '+p.promotion.error:''}`;
  const signature=JSON.stringify([p.generation_id,p.tasks,p.artworks]);
  if(signature===historySignature)return;
  historySignature=signature;
  q('prepHistory').innerHTML=(p.tasks||[]).map(t=>`<div class="prep-task"><strong>${esc(t.kind.replaceAll('_',' '))} · ${esc(t.status)}</strong><span>${esc(t.created_at)}${t.telemetry.wall_seconds?' · '+Number(t.telemetry.wall_seconds).toFixed(2)+' sec':''}</span>${t.telemetry.measurements?.device?`<span>${esc(t.telemetry.measurements.device)}${t.telemetry.measurements.resources?.peak_observed_device_bytes!=null?' · peak device memory '+(t.telemetry.measurements.resources.peak_observed_device_bytes/1024**3).toFixed(2)+' GiB (includes other processes)':''}</span>`:''}${t.telemetry.measurements?.sample_peak_dbfs!=null?`<span>Sample peak ${Number(t.telemetry.measurements.sample_peak_dbfs).toFixed(1)} dBFS · RMS ${Number(t.telemetry.measurements.rms_dbfs).toFixed(1)} dBFS</span>`:''}${t.telemetry.cleanup?.in_use||t.telemetry.cleanup?.error?'<p>Preview cleanup pending. Stop playback, then clear previews.</p>':''}${t.error?`<p>${esc(t.error)}</p>`:''}<div>${t.artifacts.filter(a=>a.available).map(a=>`<a href="/api/preparation/artifacts/${encodeURIComponent(a.id)}" target="_blank" rel="noopener">${esc(a.kind)}</a>`).join(' ')}${['failed','interrupted','queued','running'].includes(t.status)?` <button data-retry="${esc(t.id)}" class="secondary">${t.status==='running'||t.status==='queued'?'Recover stopped task':'Retry'}</button>`:''}${t.recipe.mix?` <button data-restore="${esc(t.id)}" class="secondary">Load settings</button>`:''}</div></div>`).join('')||'<p>No processing trials yet.</p>';
  for(const button of root.querySelectorAll('[data-retry]'))button.onclick=handle(async()=>{await api('/preparation/tasks/'+encodeURIComponent(button.dataset.retry)+'/retry',{});await refresh()});
  for (const button of q('prepHistory').querySelectorAll('[data-restore]')) button.onclick = () => {
   const saved = p.tasks.find(task => task.id === button.dataset.restore).recipe;
   loadMix(saved.mix, Boolean(saved.stem_task_id && workingStems(p)), saved.start || 0);
   editMix();
  };
  const artworks = p.artworks || [];
  const preferred = coverChoices.get(p.generation_id);
  const picker = q('prepReleaseArtwork');
  picker.replaceChildren(new Option('GBR sleeve', ''), ...artworks.map((art, index) =>
   new Option(art.created_at ? 'Artwork · ' + new Date(art.created_at).toLocaleString() : 'Artwork ' + (index + 1), art.id)));
  picker.value = preferred === '' || artworks.some(item => item.id === preferred) ? preferred : artworks[0]?.id || '';
  showCover();
  const savedBrief=(p.tasks||[]).find(t=>t.kind==='artwork_brief'&&t.status==='done');
  if(savedBrief&&savedBrief.id!==lastBrief?.id){lastBrief={id:savedBrief.id,...savedBrief.recipe};q('prepPrompt').value=lastBrief.prompt;q('prepDirection').value=lastBrief.direction||'';q('prepFamily').value='comfyui';for(const input of root.querySelectorAll('[data-reference]'))input.checked=lastBrief.reference_ids.includes(input.dataset.reference);}
 }
 async function processingQueue(){
  const onlyFlagged=flaggedOnly();
  let status;try{status=await api('/preparation/processing?'+new URLSearchParams({flagged_only:String(onlyFlagged)}));}
  catch(error){if(!navigator.onLine){q('prepQueueStatus').textContent='Offline · processing status unavailable';return;}throw error;}
  if(onlyFlagged!==flaggedOnly())return;
  q('prepQueueStatus').textContent=(status.running||0)+' running · '+(status.pending||0)+' waiting'+(status.failed?' · '+status.failed+' need attention':'');
  timeline.processingStatus(status);
  q('prepWorkerStatus').textContent=status.controller_error||((status.workers||[]).length?'Connected preparation PCs':status.cloud?'No processing machine is online. Requests can wait for automatic pickup or manual start.':'No other preparation PCs connected · pair one below, or use the local processing environment.');
  q('prepWorkers').innerHTML=(status.workers||[]).map(worker=>'<div class="workbench-worker"><strong>'+esc(worker.name)+'</strong><span>'+esc(worker.device)+' · '+(worker.available?'Ready':'Busy / paused')+'</span></div>').join('');
  q('prepPairWorker').textContent=status.paired?'Replace pairing key':'Pair another PC';q('prepUnpairWorker').hidden=!status.paired;
  q('prepPairWorker').hidden=!!status.cloud;if(status.cloud){q('prepUnpairWorker').hidden=true;q('prepPairGuide').hidden=true;}
  const opened=new Set([...q('prepQueueJobs').querySelectorAll('details[open]')].map(e=>e.dataset.log));
  q('prepQueueJobs').innerHTML=status.items.map(job=>{const p=job.progress||{},elapsed=p.wall_seconds==null?'':Math.floor(p.wall_seconds/60)+'m '+Math.floor(p.wall_seconds%60)+'s',stage=p.stage_started_at?Math.max(0,Math.floor(Date.now()/1000-p.stage_started_at)):null;return `<article class="prep-task"><strong>${esc(job.title)} · ${esc(job.kind.replaceAll('_',' '))} · ${esc(job.status)}${job.position?' · queue '+job.position:''}</strong><span>${esc(job.reason||p.message||job.error||(job.status==='running'?'Running local processing':'Waiting for worker'))}${elapsed?' · '+elapsed:''}${stage!=null&&job.status==='running'?' · current stage '+stage+'s':''}</span>${p.device?`<span>${esc(p.device.toUpperCase())}${p.gpu_name?' · '+esc(p.gpu_name):''}${p.vram_bytes?' · '+(p.vram_bytes/1024**3).toFixed(1)+' GiB VRAM':''}</span>`:''}${p.measurements?.matched_words!=null?`<span>${p.measurements.matched_words} / ${p.measurements.total_words} words aligned; remaining positions are estimates.</span>`:''}${job.error&&job.status!=='waiting'?`<p>${esc(job.error)}</p>`:''}${['failed','interrupted'].includes(job.status)?`<button data-process-retry="${esc(job.id)}">Retry task</button>`:''}${p.log_tail?`<details data-log="${esc(job.id)}" ${opened.has(job.id)?'open':''}><summary>Worker log · ${esc(p.last_update||'')}</summary><pre>${esc(p.log_tail)}</pre></details>`:''}</article>`;}).join('')||'<p>No local processing jobs.</p>';
  for(const button of q('prepQueueJobs').querySelectorAll('[data-process-retry]'))button.onclick=handle(async()=>{await api(`/preparation/tasks/${button.dataset.processRetry}/retry`,{});await processingQueue();});
 }
 q('prepResumeQueue').onclick=handle(async()=>{await api('/preparation/processing/resume',{});await processingQueue();});
 q('prepPairWorker').onclick=handle(async()=>{
  const result=await api('/preparation/processing/pair',{});
  q('prepWorkerKey').value=result.token;q('prepPairGuide').hidden=false;
  q('prepWorkerServer').value=location.origin;workerCommand();await processingQueue();
 });
 function workerCommand(){
  const address=q('prepWorkerServer').value.trim();
  q('prepWorkerCommand').textContent='py -3.12 _97_app/run_gbr.py processing-worker --server '+address+' --comfy-url http://127.0.0.1:8189';
  q('prepWorkerCopyStatus').textContent=/localhost|127\.0\.0\.1/.test(address)?'Use this PC’s LAN address from the GBR startup screen.':'';
 }
 q('prepWorkerServer').oninput=workerCommand;
 q('prepCopyWorkerKey').onclick=async()=>{try{await navigator.clipboard.writeText(q('prepWorkerKey').value);q('prepWorkerCopyStatus').textContent='Pairing key copied.';}catch{const field=q('prepWorkerKey');field.type='text';field.focus();field.select();q('prepWorkerCopyStatus').textContent='Press Ctrl+C to copy the selected pairing key.';}};
 q('prepUnpairWorker').onclick=handle(async()=>{await api('/preparation/processing/unpair',{});q('prepWorkerKey').value='';q('prepPairGuide').hidden=true;await processingQueue();});
 function projectChoices(options){
  const picker=q('prepProject'),existing=new Map([...picker.options].map(option=>[option.value,option]));
  for(const [index,[id,label]] of options.entries()){
   const option=existing.get(id)||new Option(label,id);
   if(option.textContent!==label)option.textContent=label;
   if(picker.options[index]!==option)picker.insertBefore(option,picker.options[index]||null);
   existing.delete(id);
  }
  for(const option of existing.values())option.remove();
 }
 function projectCards(){
  const query=q('prepProjectSearch').value.trim().toLowerCase().replaceAll('-',' ');
  const cards=q('prepProjectCards'),scroll=cards.scrollTop,order=q('prepProjectSort').value;
  const matches=unified?browseRows:projects.filter(p=>[p.title,p.cluster,p.style,p.variant_id,p.generation_id].join(' ').toLowerCase().replaceAll('-',' ').includes(query)||String(p.generation_id).toLowerCase().includes(query));
  const stamp=p=>String(order==='modified'?p.modified_at||p.updated_at||p.created_at||'':p.generation_timestamp||p.created_at||p.updated_at||'');
  if(!unified)matches.sort((a,b)=>['new','old','modified'].includes(order)?(order!=='old'?stamp(b).localeCompare(stamp(a)):stamp(a).localeCompare(stamp(b)))||String(a.title).localeCompare(String(b.title)):String(a.title).localeCompare(String(b.title),undefined,{numeric:true})*(order==='za'?-1:1)||String(a.variant_id||'').localeCompare(String(b.variant_id||''),undefined,{numeric:true}));
  const signature=JSON.stringify([selected,configured,libraryMode,matches.map(p=>[p.generation_id,p.website_id,p.title,p.style,p.variant_id,p.variant_name,p.status,p.publish_pending,p.do_not_release,p.generation_timestamp,order,p.modified_at,p.visibility,p.bookmark_reviewers,p.ready,p.cover_asset_id,p.published_artwork_url,p.artwork_url])]);
  if(cards.dataset.signature===signature)return;cards.dataset.signature=signature;
  const formatDate=value=>{const stamp=parseRecordingDate(value);return Number.isFinite(stamp)?new Date(stamp).toLocaleString('en-GB',{dateStyle:'medium',timeStyle:'short'}):'';};
  const render=p=>{
   const button=document.createElement('button');button.type='button';button.dataset.id=p.generation_id||p.website_id;
   button.setAttribute('aria-pressed',String(!!p.generation_id&&p.generation_id===selected));button.disabled=!configured||!p.generation_id;
   const title=document.createElement('strong');title.textContent=p.title||p.website_id;
   const detail=document.createElement('small');detail.textContent=[p.variant_name||(p.variant_id?'Variant '+p.variant_id:''),p.style||p.cluster,formatDate(order==='modified'?p.modified_at:p.generation_timestamp||p.created_at)].filter(Boolean).join(' · ');
   const status=document.createElement('small');status.className='prep-recording-status';status.dataset.status=p.status;
   status.textContent=[p.website_id?'On website':p.status==='published'?'Studio: published':p.status==='selected'?'Pending release':p.publish_pending?'Flagged · awaiting ratings':'Not flagged',p.visibility||p.published_visibility,p.do_not_release?'Do Not Release':'',p.bookmark_reviewers?.length?'★ '+p.bookmark_reviewers.join(', '):'',!p.generation_id?'No linked Studio recording':!p.ready?'Source unavailable':''].filter(Boolean).join(' · ');
   const copy=document.createElement('span');copy.className='prep-picker-copy';copy.append(title,detail,status);
   if(libraryMode){const art=document.createElement('span');art.className='prep-picker-art';const url=p.artwork_url||p.published_artwork_url||(p.cover_asset_id?'/api/preparation/artifacts/'+encodeURIComponent(p.cover_asset_id):'');if(url){const img=document.createElement('img');img.alt='';img.loading='lazy';img.src=url.startsWith('showcase/')?'https://stst368-code.github.io/good-boy-records/'+url:url;art.append(img);}button.append(art);}
   button.append(copy);button.onclick=()=>{q('prepProject').value=p.generation_id;q('prepProject').dispatchEvent(new Event('change'));};return button;
  };
  cards.classList.remove('gbr-matrix');cards.replaceChildren(...matches.map(render));
  if(!matches.length){const empty=document.createElement('p');empty.className='prep-note';empty.textContent='No matching recordings.';cards.append(empty);}
  cards.scrollTop=scroll;
  if(unified&&restorePickerScroll!==null&&!q('prepTrackSidebar').hidden&&matches.length){cards.scrollTop=restorePickerScroll;if(cards.scrollTop>=restorePickerScroll||!browseCursor)restorePickerScroll=null;}
 }
 function parseRecordingDate(value){
  let stamp=String(value||'');if(/^\d{10}(\d{2})?$/.test(stamp))stamp='20'+stamp.slice(0,2)+'-'+stamp.slice(2,4)+'-'+stamp.slice(4,6)+'T'+stamp.slice(6,8)+':'+stamp.slice(8,10)+':'+(stamp.slice(10)||'00')+'Z';
  return Date.parse(stamp);
 }
 function websiteFilter(){
  const query=q('prepProjectSearch').value.trim().toLowerCase().replaceAll('-',' '),order=q('prepProjectSort').value,room=q('prepRoomScope').value,age=Number(q('prepProjectAge').value);
  const stamp=p=>parseRecordingDate(order==='modified'?p.modified_at:p.generation_timestamp);
  const name=p=>String(p.title||'').toLowerCase();
  return (websiteRows||[]).filter(p=>(!room||p.visibility===room)&&(!query||[p.title,p.style,p.cluster,p.variant_id,p.website_id,p.generation_id].join(' ').toLowerCase().replaceAll('-',' ').includes(query))&&(!age||(Number.isFinite(stamp(p))&&stamp(p)>=Date.now()-age*86400000&&stamp(p)<=Date.now())))
   .sort((a,b)=>{if(['new','old','modified'].includes(order)){const x=stamp(a),y=stamp(b);if(Number.isFinite(x)!==Number.isFinite(y))return Number.isFinite(x)?-1:1;if(Number.isFinite(x)&&x!==y)return order==='old'?x-y:y-x;}else if(name(a)!==name(b))return (name(a)<name(b)?-1:1)*(order==='za'?-1:1);return a.website_id.localeCompare(b.website_id);});
 }
 function catalogueParams(){return new URLSearchParams({published:String(libraryMode),flagged_only:String(flaggedOnly()&&q('prepBookmarkScope').value==='any'),bookmark_filter:q('prepBookmarkScope').value,paged:'true',search:q('prepProjectSearch').value,order:q('prepProjectSort').value,age:q('prepProjectAge').value});}
 function updateProjectChoices(){const merged=new Map(browseRows.filter(p=>p.generation_id).map(p=>[p.generation_id,p]));for(const p of projects)if(p.generation_id===selected)merged.set(p.generation_id,p);projectChoices([...merged.values()].map(p=>[p.generation_id,p.title+' · '+(p.style||p.cluster||'')]));q('prepProject').value=selected;projectCards();}
 async function cataloguePage(reset=false){
  const params=catalogueParams(),key=params.toString()+'|'+q('prepWebsiteScope').value+'|'+q('prepRoomScope').value;
  if(websiteMode()&&navigator.onLine){
   const token=++browseTicket;browseKey=key;browseBusy=true;q('prepProjectCount').textContent='Checking website catalogue…';
   try{
    if(!websiteRows||reset&&browseOnline!==navigator.onLine){const result=await api('/releases/website-catalogue');if(token!==browseTicket)return;websiteRows=result.tracks;websiteWarnings=result.warnings||[];}
    if(token!==browseTicket)return;browseOnline=navigator.onLine;
    const roomSelect=q('prepRoomScope'),room=roomSelect.value;roomSelect.replaceChildren(new Option('All rooms',''),...[...new Set(websiteRows.map(p=>p.visibility))].sort().map(v=>new Option(v,v)));roomSelect.value=[...roomSelect.options].some(o=>o.value===room)?room:'';
    browseRows=websiteFilter();browseCursor=null;q('prepProjectCount').textContent=browseRows.length+' website releases · '+browseRows.filter(p=>!p.generation_id).length+' not linked to Studio'+(websiteWarnings.length?' · '+websiteWarnings.join(' · '):'');updateProjectChoices();
   }catch(error){if(token===browseTicket){browseKey='';q('prepProjectCount').textContent=error.message;throw error;}}
   finally{if(token===browseTicket){browseBusy=false;q('prepProjectMore').hidden=true;}}
   return;
  }

  if(reset||key!==browseKey){browseKey=key;browseRows=[];browseCursor=null;browseBusy=false;projectCards();}
  if(browseBusy||(!reset&&browseRows.length&&!browseCursor))return;
  const token=++browseTicket,online=navigator.onLine;browseBusy=true;q('prepProjectMore').disabled=true;q('prepProjectCount').textContent='Loading recordings…';
  if(browseCursor)params.set('page_cursor',browseCursor);
  try{const result=await api('/preparation/projects?'+params);if(token!==browseTicket)return;browseOnline=online;const seen=new Map(browseRows.map(p=>[p.generation_id,p]));for(const p of result.projects)seen.set(p.generation_id,p);browseRows=[...seen.values()];browseCursor=result.next_cursor||null;q('prepProjectCount').textContent=browseRows.length+' loaded'+(browseCursor?' · more available':' matching recordings')+(websiteMode()&&!online?' · Offline Studio recordings only':'');updateProjectChoices();}
  catch(error){if(token===browseTicket){q('prepProjectCount').textContent=error.message;if(!browseRows.length)browseKey='';throw error;}}
  finally{if(token===browseTicket){browseBusy=false;q('prepProjectMore').disabled=false;q('prepProjectMore').hidden=!browseCursor;}}
 }
 q('prepProjectCards').addEventListener('scroll',()=>{if(restorePickerScroll===null)rememberBrowse();});
 async function restoreBrowseDepth(){
  const sequence=openSequence;
  for(let page=0;!q('prepTrackSidebar').hidden&&restorePickerScroll!==null&&browseCursor&&!browseBusy&&page<4;page++){
   await cataloguePage();if(sequence!==openSequence)return;
  }
  if(!q('prepTrackSidebar').hidden){restorePickerScroll=null;rememberBrowse();}
 }
 q('prepProjectMore').onclick=handle(()=>cataloguePage());
 q('prepProjectRefresh').onclick=handle(async()=>{websiteRows=null;await cataloguePage(true);await refresh();});
 function filterCatalogue(){restorePickerScroll=null;q('prepProjectCards').scrollTop=0;rememberBrowse();if(!unified){projectCards();return;}clearTimeout(browseTimer);++browseTicket;browseBusy=false;browseTimer=setTimeout(()=>cataloguePage(true).catch(e=>toast(e.message)),200);}
 function pickerOpen(open){
  if(!open)rememberBrowse();
  root.dataset.trackPicker=String(open);q('prepTrackSidebar').hidden=!open;q('prepTrackPicker').setAttribute('aria-expanded',String(open));
  if(open&&restorePickerScroll!==null&&browseRows.length){q('prepProjectCards').scrollTop=restorePickerScroll;if(q('prepProjectCards').scrollTop>=restorePickerScroll||!browseCursor)restorePickerScroll=null;}
  rememberBrowse();
 }
 q('prepTrackPicker').onclick=handle(async()=>{const open=root.dataset.trackPicker!=='true';pickerOpen(open);if(!open||!unified)return;
  if((!browseRows.length||browseOnline!==navigator.onLine)&&!browseBusy)await cataloguePage(true);
  await restoreBrowseDepth();
 });
 q('prepPickerClose').onclick=()=>pickerOpen(false);
 q('prepProjectSearch').oninput=filterCatalogue;
 q('prepProjectSort').onchange=q('prepProjectAge').onchange=q('prepRoomScope').onchange=filterCatalogue;
 q('prepWebsiteScope').onchange=handle(async()=>{q('prepRoomFilter').hidden=!websiteMode();rememberBrowse();await cataloguePage(true);});
 q('prepBookmarkScope').onchange=handle(async()=>{if(unified){rememberBrowse();await cataloguePage(true);}await refresh();});
 async function yamlDetails(p){
  const id=p.generation_id,key=id+':'+(p.yaml_sha256||'')+':'+libraryMode;
  if(yamlFor===key)return;
  const request=++yamlSequence,value=await api(`/preparation/projects/${encodeURIComponent(id)}/yaml`);
  if(request!==yamlSequence||id!==selected)return;
  q('prepYamlSource').textContent=value.cloud?'Cloud project metadata · original generation YAML retained':(value.path||'Stored generation YAML')+(value.revision_id?' · saved Preparation revision':' · original metadata')+(value.editable?'. File edits are picked up automatically.':'. Published metadata is edited through Library.');
  q('prepYamlOriginal').textContent=value.original_yaml||'';
  releaseIdentity=['song_id','variant_id'].every(key=>/^\d+$/.test(String(value.metadata[key]))&&Number(value.metadata[key])>0);paintReadiness();
  q('prepYamlMetadata').innerHTML=Object.entries(value.metadata).filter(([key])=>!['lyrics','caption'].includes(key)).map(([key,value])=>`<div><dt>${esc(key)}</dt><dd>${esc(typeof value==='object'?JSON.stringify(value):value??'—')}</dd></div>`).join('');
  q('prepYamlCaption').textContent=value.metadata.caption||'No caption stored';
  q('prepYamlLyrics').textContent=value.metadata.lyrics||'No lyrics stored';
  q('prepYamlRaw').textContent=value.yaml||'No original YAML stored';
  const canEditIdentity=!scoped&&(!libraryMode||value.cloud);
  q('prepIdentity').hidden=!canEditIdentity;
  if(canEditIdentity){
   const catalogue=await api(`/preparation/projects/${encodeURIComponent(id)}/identity`);
   if(request!==yamlSequence||id!==selected)return;
   identity=catalogue;
   q('prepIdentitySong').replaceChildren(new Option('Choose master song',''),...identity.songs.map(r=>new Option(r.title+' · '+r.id,r.id)));
   const sid=identity.song_id||identity.suggested_song_id;
   if(sid&&!identity.songs.some(r=>r.id===sid))q('prepIdentitySong').append(new Option('Unlisted song ID '+sid,sid));
   q('prepIdentitySong').value=sid||'';identityVariants();q('prepSaveIdentity').disabled=false;
  }
  yamlFor=key;if(unified)void loadListing();
 }
 let listingRequest=0,listingName=null,listingMetadata=null;
 async function loadListing(){
  if(!unified||!selected)return;
  const ticket=++listingRequest,id=selected,status=q('prepListingStatus'),fields=q('prepListingFields');
  q('prepListing').hidden=false;fields.replaceChildren();status.textContent='Loading release listing…';listingName=null;listingMetadata=null;q('prepListingIdentity').hidden=q('prepListingCredits').hidden=true;q('prepListingName').hidden=true;q('prepListingNameSave').disabled=true;
  try{
   const data=await api('/preparation/projects/'+encodeURIComponent(id)+'/release-metadata');
   if(ticket!==listingRequest||id!==selected)return;
   const values=[['Display title',data.title],['Song group',data.group_title],['Song / variant',[data.song_id,data.variant_id].filter(Boolean).join(' / ')],['Variant name',data.variant_name],['Album',data.album?.name],['Album position',data.album?.position],['Label',data.credits?.label],['Artists',Array.isArray(data.credits?.artists)?data.credits.artists.join(', '):data.credits?.artists]];
   for(const [label,value] of values){const dt=document.createElement('dt'),dd=document.createElement('dd');dt.textContent=label;dd.textContent=value??'Not set';if(value==='')dd.textContent='Not set';fields.append(dt,dd);}
   listingMetadata=data;
   q('prepListingIdentity').hidden=q('prepIdentity').hidden;
   q('prepListingCredits').hidden=!onEditWriting||!data.song_id||!data.variant_id;
   status.textContent='Credits and album are shared song / variant metadata; recording title is independent.';
   if(!scoped||can('prepare')||can('edit_published')){
    try{
     const name=await api('/releases/projects/'+encodeURIComponent(id)+'/display-name');
     if(ticket!==listingRequest||id!==selected)return;
     listingName=name;q('prepListingNameInput').value=name.display_name||'';
     q('prepListingNameInput').placeholder=data.group_title||data.title||'Use song title';
     q('prepListingName').hidden=false;
    }catch{} // An older offline download may not have recording-name metadata.
   }
  }catch(error){if(ticket===listingRequest&&id===selected)status.textContent='Listing unavailable: '+error.message;}
 }
 q('prepListingRefresh').onclick=()=>void loadListing();
 q('prepListingIdentity').onclick=()=>{workbench.setPane('details');q('prepIdentitySong').focus();};
 q('prepListingCredits').onclick=handle(async()=>{if(listingMetadata&&onEditWriting)await onEditWriting({songId:listingMetadata.song_id,variantId:listingMetadata.variant_id});});
 q('prepListingNameInput').oninput=()=>{q('prepListingNameSave').disabled=!listingName||q('prepListingNameInput').value.trim()===(listingName.display_name||'');};
 q('prepListingName').onsubmit=async event=>{
  event.preventDefault();
  if(!listingName||!selected||q('prepListingNameSave').disabled)return;
  const id=selected,ticket=listingRequest,button=q('prepListingNameSave'),value=q('prepListingNameInput').value.trim();
  button.disabled=true;
  try{
   await api('/releases/projects/'+encodeURIComponent(id)+'/display-name',{parent_id:listingName.id,display_name:value});
   if(ticket!==listingRequest||id!==selected)return;
   await loadListing();toast(libraryMode?'Title saved. Update the website release to publish the change.':'Recording title saved. Song grouping retained.');
  }catch(error){if(ticket===listingRequest&&id===selected){button.disabled=false;toast(error.message);}}
 };
 function paintGallery(){
  const genre=q('prepPublishedGenre'),previous=genre.value;
  const genres=[...new Set(projects.map(p=>p.preview_genre?.parent_genre||p.cluster).filter(Boolean))].sort();
  genre.replaceChildren(new Option('All genres',''),...genres.map(v=>new Option(v,v)));if(genres.includes(previous))genre.value=previous;
  const query=q('prepPublishedSearch').value.trim().toLowerCase(),filter=genre.value;
  const rows=projects.filter(p=>(!filter||(p.preview_genre?.parent_genre||p.cluster)===filter)&&[p.title,p.style,p.cluster,p.preview_genre?.parent_genre,p.generation_id].join(' ').toLowerCase().includes(query)).sort((a,b)=>(a.title||'').localeCompare(b.title||''));
  q('prepPublishedCount').textContent=rows.length+' published recordings';
  const signature=JSON.stringify(rows.map(p=>[p.generation_id,p.title,p.style,p.cover_asset_id,p.published_artwork_url,p.ready]));
  if(signature===gallerySignature)return;gallerySignature=signature;
  q('prepPublishedGrid').replaceChildren(...rows.map(p=>{
   const card=document.createElement('button');card.type='button';card.className='published-cover';
   const art=document.createElement('span');art.className='published-cover-art';art.textContent='GBR';
   const url=p.published_artwork_url||(p.cover_asset_id?'/api/preparation/artifacts/'+encodeURIComponent(p.cover_asset_id):'');
   if(url){const img=document.createElement('img');img.alt='';img.loading='lazy';img.src=url;img.onerror=()=>img.remove();art.append(img);}
   const copy=document.createElement('span');copy.className='published-cover-copy';const title=document.createElement('strong');title.textContent=p.title;const meta=document.createElement('small');meta.textContent=[p.preview_genre?.parent_genre||p.cluster,p.style,p.variant_id?'Variant '+p.variant_id:'',p.published_visibility,p.ready?'':'Awaiting source'].filter(Boolean).join(' · ');copy.append(title,meta);card.append(art,copy);
   card.onclick=handle(async()=>{if(!p.ready)throw Error('This recording is awaiting its source upload');gallery=false;root.dataset.publishedGallery='false';q('prepPublishedLibrary').hidden=true;selected=p.generation_id;await refresh();});return card;
  }));
 }
 function showGallery(){timeline.pause();gallery=false;root.dataset.publishedGallery='false';q('prepPublishedLibrary').hidden=true;pickerOpen(true);projectCards();}
 q('prepPublishedSearch').oninput=paintGallery;q('prepPublishedGenre').onchange=paintGallery;
 q('prepPublishedRefresh').onclick=handle(()=>refresh());
 async function refresh(){
  const sequence=++refreshSequence;
  const query=new URLSearchParams({focused:selected,published:String(libraryMode),flagged_only:String(flaggedOnly()&&q('prepBookmarkScope').value==='any'),bookmark_filter:q('prepBookmarkScope').value});
  if(unified){
   if(!browseKey||browseOnline!==navigator.onLine){await cataloguePage(true);if(sequence!==refreshSequence)return;}
   if(!selected)selected=browseRows.find(p=>p.generation_id)?.generation_id||'';
   if(selected){query.set('focused',selected);query.set('focused_only','true');}
  }
  let result=unified&&!selected?{enabled:true,cloud:true,ffmpeg:true,projects:[]}:await api('/preparation/projects?'+query);
  if(sequence!==refreshSequence)return;
  if(unified&&selected&&!result.projects.length&&browseRows.length){
   const next=browseRows.find(p=>p.generation_id&&p.generation_id!==selected);
   if(next){selected=next.generation_id;query.set('focused',selected);result=await api('/preparation/projects?'+query);}
  }
  if(sequence!==refreshSequence)return;
  projects=result.projects;
  cloudProjects=Boolean(result.cloud);q('prepBookmarkFilter').hidden=!cloudProjects||libraryMode;
  if(gallery){paintGallery();q('prepNotice').textContent='';return;}
  q('prepNotice').textContent=result.enabled?(projects.length?'':result.cloud&&!libraryMode&&flaggedOnly()?'Clear “Flagged for publish only” to see synced bookmarks.':libraryMode?'No editable release selected. Choose a linked recording from the catalogue.':'Flag a reviewed recording for distribution to begin.'):'The shared platform database is required for Preparation.';
  const options=projects.map(p=>[p.generation_id,`${p.title} · ${p.style||p.cluster||''} · ${libraryMode?'':p.audio_id.slice(0,8)}${p.ready?'':' · promoting'}${privateBookmark(p)?' · bookmarked':!libraryMode&&p.status!=='selected'?' · flag cleared':''}`]);
  const signature=JSON.stringify(options);
  if(signature!==projectSignature){if(!unified)projectChoices(options);projectSignature=signature;}
  if(unified)updateProjectChoices();
  if(!projects.some(p=>p.generation_id===selected))selected=options[0]?.[0]||'';
  q('prepProject').value=selected;
  if(unified)rememberBrowse();
  q('prepProject').disabled=!configured||!(unified?browseRows.length||projects.length:projects.length);projectCards();
  q('prepTrackPicker').textContent=project()?.title?'Recordings · '+project().title:'Choose recording';
  const changedRecording=editing!==selected;
  if(changedRecording){
   timeline.pause();editing=selected;
   const draft=drafts.get(selected);
   loadMix(draft?.mix||{},draft?.stems,draft?.start);
   mixUndo=[];mixRedo=[];lastMix=JSON.stringify(readMix());historyButtons();
   requestedPreview=requestedMaster='';lastBrief=null;
   yamlFor='';++yamlSequence;++listingRequest;q('prepListing').hidden=true;q('prepListingFields').replaceChildren();identity=null;releaseIdentity=null;q('prepSaveIdentity').disabled=true;
   q('prepYamlSource').textContent='Loading recording details…';
   q('prepYamlCaption').textContent=q('prepYamlLyrics').textContent=q('prepYamlRaw').textContent='';
   q('prepWorkspace').inert=true;
   q('prepPrompt').value=q('prepDirection').value=q('prepArtworkFile').value='';
   q('prepRaw').pause();q('prepRaw').removeAttribute('src');q('prepRaw').load();setPreview(null);
  }
  const p=project();
  if(libraryMode&&result.cloud&&p&&releaseDestinationFor!==p.generation_id){
   const destination=q('prepReleaseVisibility');
   destination.value=p.published_visibility||p.tasks.find(t=>t.kind==='release_prepare'&&t.status==='done')?.recipe.release_options?.visibility||'';
   if(destination.value)releaseDestinationFor=p.generation_id;
  }
  if(p?.ready&&!q('prepRaw').hasAttribute('src')){
   const source=changedRecording?'':timeline.artifact();
   q('prepRaw').src='/api/preparation/audio/'+encodeURIComponent(selected)+(source?'?'+new URLSearchParams({artifact:source}):'');
  }
  history();
  if(!scoped)video.update(p);
  let songError=p?.yaml_error||'';
  if(p?.ready&&!songError){
   try{
    await timeline.update(p);
    if(sequence!==refreshSequence)return;
    await studio.update(selected,timeline.artifact());
    if(sequence!==refreshSequence)return;
    q('prepWorkspace').inert=!configured;
   }catch(error){if(sequence!==refreshSequence)return;songError=error.message;}
  }
  if(sequence!==refreshSequence)return;
  updateRenders(p);
  if(p&&!p.yaml_error){
   try{await yamlDetails(p);}catch(error){if(sequence!==refreshSequence)return;q('prepYamlSource').textContent=error.message;if(!songError)q('prepNotice').textContent=error.message;}
  }
  if(sequence!==refreshSequence)return;
  q('prepWorkspace').hidden=!p?.ready||Boolean(songError);
  if(songError){q('prepNotice').textContent=songError;q('prepYamlSource').textContent=songError;}
  else if(p?.ready&&!result.ffmpeg)q('prepNotice').textContent='Install FFmpeg on the host to render previews and master candidates.';
 }
 async function references(){const result=await api('/preparation/references');q('prepReferences').innerHTML=result.references.length?'<span>Reference images</span>'+result.references.map(r=>`<label><input type="checkbox" data-reference="${esc(r.id)}"> ${esc(r.name)}</label>`).join(''):'<p class="prep-note">Add reference images under _04_preparation/_references/_artwork, then reopen this tab.</p>';for(const input of root.querySelectorAll('[data-reference]'))input.checked=!!lastBrief?.reference_ids.includes(input.dataset.reference);}
 async function start(kind) {
  const id = selected, source = timeline.artifact();
  if (!id || submitting.has(kind)) return;
  submitting.add(kind);
  updateRenders(project());
  try {
   const result = await api(`/preparation/projects/${encodeURIComponent(id)}/jobs`, {
    kind, mix: mix(), start: Number(q('prepStart').value), seconds: Number(q('prepSeconds').value), input_artifact_id: source || null,
    stem_task_id: q('prepUseStems').checked ? workingStems(project())?.id : null,
   });
   if (selected !== id) return;
   if (kind === 'mix_preview' && source === timeline.artifact()) requestedPreview = result.id;
   if (kind === 'mix_master') requestedMaster = result.id;
   await refresh();
  } finally {
   submitting.delete(kind);
   updateRenders(project());
  }
 }
 const imageContent=file=>new Promise((resolve,reject)=>{
  const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(',')[1]);
  reader.onerror=()=>reject(Error('Cannot read image'));reader.readAsDataURL(file);
 });
 for(const input of q('prepArtworkDepth').querySelectorAll('[data-depth-layer]'))input.onchange=handle(async()=>{
  const file=input.files[0];if(!file)return;
  if(file.size>10*1024**2)throw Error('Choose an image smaller than 10 MiB');
  const gid=selected,layer=input.dataset.depthLayer;
  input.value='';input.disabled=true;
  try{
   const result=await api(`/preparation/projects/${encodeURIComponent(gid)}/artwork/import`,{content:await imageContent(file),layer});
   if(gid===selected)timeline.artworkLayerChanged(layer,result.id);
  }finally{input.disabled=false;}
 });
 q('prepClearDepth').onclick=()=>timeline.artworkLayerChanged();
 q('prepImportArtwork').onclick = handle(async () => {
  const id = selected, input = q('prepArtworkFile'), file = input.files[0];
  if (!file || file.size > 10 * 1024 ** 2) throw Error('Choose an image smaller than 10 MiB');
  q('prepImportArtwork').disabled = true;
  try {
   const content=await imageContent(file);
   const result = await api(`/preparation/projects/${encodeURIComponent(id)}/artwork/import`, {content});
   coverChoices.set(id, result.id);
   if (selected === id) {
    input.value = '';
    await refresh();
    timeline.artworkChanged();
    toast('Artwork attached.');
   }
  } finally {
   q('prepImportArtwork').disabled = false;
  }
 });
 q('prepFlagForPublishing').onclick=handle(async()=>{
  const id=selected;
  if(!can('flag')||!cloudProjects||!privateBookmark(project())||flagging.has(id))return;
  flagging.add(id);updatePublishButton(project());
  try{
   if(scoped)await api('/collaboration/takes/'+encodeURIComponent(id)+'/flag',{});
   else await api('/cloud/selection/'+encodeURIComponent(id),{status:'selected',expected_status:'not_selected'});
   if(selected===id){websiteRows=null;if(unified)await cataloguePage(true);await refresh();}
   toast('Flagged for publishing.');
  }finally{flagging.delete(id);updatePublishButton(project());}
 });
 q('prepDownload').onclick=()=>showDownloads(selected);
 q('prepPublishPoi').onclick=handle(async()=>{
  const poi=timeline.poiSeconds();
  if(poi==null)throw Error('Set the Point of Interest on the timeline first.');
  await api(`/releases/library/recordings/${encodeURIComponent(selected)}/poi`,{poi,visibility:q('prepReleaseVisibility').value});
  toast('Website preview point updated.');
 });
 q('prepComplete').onclick=handle(async()=>{
  if(project()?.do_not_release)throw Error('Do Not Release is set in Writing');
  if(!timeline.canSwitch())throw Error('Wait for the current song save to finish');
  timeline.releaseReady();
  const id=selected,sequence=openSequence,published=libraryMode,onBack=back;
  if(!published&&timeline.poiSeconds()==null)throw Error('Set and save the Point of Interest before publishing.');
  if(!can(published?'edit_published':'publish')||completing.has(id)||privateBookmark(project()))return;
  const options={master_id:timeline.artifact()||null,artwork_id:q('prepReleaseArtwork').value||null,
   include_flac:q('prepIncludeFlac').checked,visibility:q('prepReleaseVisibility').value};
  if(!options.visibility)throw Error('Choose the website destination in Artwork & release.');
  const includeLyrics=q('prepReleaseLyrics').checked;
  timeline.pause();q('prepRaw').pause();q('prepRaw').removeAttribute('src');q('prepRaw').load();
  q('prepProcessed').pause();q('prepProcessed').removeAttribute('src');q('prepProcessed').load();
  completing.add(id);q('prepComplete').disabled=true;
  try{
   const editorial=await api(`/preparation/projects/${encodeURIComponent(id)}/editorial?`+new URLSearchParams(options.master_id?{artifact:options.master_id}:{}));
   if(includeLyrics&&(editorial.lyric_task_id||editorial.lyric_revision_missing)&&!editorial.approved)throw Error('Approve the saved lyric timings, or turn off their inclusion before completing');
   await api(published?`/releases/library/recordings/${encodeURIComponent(id)}/prepare`:`/releases/projects/${encodeURIComponent(id)}/finish`,
    {...options,timed_lyrics:includeLyrics&&editorial.approved});
   toast(published?'Website update queued.':'Preparation and publication queued. Follow progress in Activity.');
   if(selected===id&&sequence===openSequence){if(published)await onBack?.();else document.dispatchEvent(new CustomEvent('gbr-activity'));}
  }finally{completing.delete(id);updatePublishButton(project());}
 });
 function identityVariants(){if(!identity)return;const sid=q('prepIdentitySong').value,variants=identity.variants.filter(r=>r.song_id===sid);q('prepIdentityVariant').replaceChildren(new Option('Base variant · 1','1'),...variants.filter(r=>r.id!=='1').map(r=>new Option(r.title+' · '+r.id,r.id)));if(sid===identity.song_id&&identity.variant_id){if(![...q('prepIdentityVariant').options].some(o=>o.value===identity.variant_id))q('prepIdentityVariant').append(new Option('Existing variant · '+identity.variant_id,identity.variant_id));q('prepIdentityVariant').value=identity.variant_id;}else if(sid===(identity.song_id||identity.suggested_song_id)&&identity.suggested_variant_id)q('prepIdentityVariant').value=identity.suggested_variant_id;}
 q('prepIdentitySong').onchange=identityVariants;
 q('prepSaveIdentity').onclick=handle(async()=>{if(!identity||!q('prepIdentitySong').value)throw Error('Choose a master song');await api(`/preparation/projects/${encodeURIComponent(selected)}/identity`,{song_id:Number(q('prepIdentitySong').value),variant_id:Number(q('prepIdentityVariant').value),expected_sha256:identity.sha256});yamlFor='';if(unified)await cataloguePage(true);await refresh();toast('Preparation identity saved. Original generation metadata and reviews were retained.');});
 q('prepRefresh').onclick=handle(async()=>{websiteRows=null;if(unified)await cataloguePage(true);else await api('/preparation/sync',{});await refresh()});
 q('prepProject').onchange=handle(async()=>{if(!timeline.canSwitch()){q('prepProject').value=selected;throw Error('Wait for the current song save to finish before changing recordings');}timeline.pause();selected=q('prepProject').value;await refresh();if(project()?.ready&&!q('prepWorkspace').hidden)pickerOpen(false)});
 q('prepPreview').onclick=handle(()=>start('mix_preview'));q('prepMaster').onclick=handle(()=>start('mix_master'));q('prepVisuals').onclick=handle(()=>start('visuals'));
 q('prepClean').onclick = handle(async () => {
  submitting.add('cleanup_previews');
  setPreview(null);
  requestedPreview = '';
  updateRenders(project());
  try {
   const result = await api(`/preparation/projects/${encodeURIComponent(selected)}/cleanup-previews`, {});
   if (result.in_use) toast('Some previews are in use; stop playback and clear again.');
   await refresh();
  } finally {
   submitting.delete('cleanup_previews');
   updateRenders(project());
  }
 });
 q('prepReset').onclick = () => { loadMix({}); editMix(); };
 q('prepFromPlayhead').onclick = () => {
  const duration = project()?.duration || 0;
  q('prepStart').value = Math.max(0, Math.min(duration - .01, getTime())).toFixed(2);
  editMix();
 };
 q('prepRaw').onplay = () => q('prepProcessed').pause();
 q('prepProcessed').onplay = () => q('prepRaw').pause();
 q('prepAB').onclick = handle(async () => {
  const raw = q('prepRaw'), wet = q('prepProcessed');
  if (!wet.hasAttribute('src')) throw Error('Render a preview first');
  if (!wet.paused) {
   const time = wet.currentTime + previewStart;
   wet.pause();
   raw.currentTime = time;
   await raw.play();
  } else {
   const offset = raw.currentTime - previewStart;
   raw.pause();
   wet.currentTime = offset >= 0 && offset < (wet.duration || 30) ? offset : 0;
   await wet.play();
  }
 });
 q('prepBrief').onclick=handle(async()=>{const id=selected,result=await api(`/preparation/projects/${encodeURIComponent(id)}/artwork`,{family:q('prepFamily').value,direction:q('prepDirection').value,references:[...root.querySelectorAll('[data-reference]:checked')].map(e=>e.dataset.reference),seed:0});if(selected!==id)return;lastBrief=result;q('prepPrompt').value=lastBrief.prompt;await refresh()});
 q('prepRetire').onclick=handle(async()=>{
  const p=project();if(!p||!libraryMode||!cloudProjects||scoped)return;
  if(!confirm('Retire “'+p.title+'” from the website? The recording, media, reviews and preparation history will be kept.'))return;
  q('prepRetire').disabled=true;
  try{await api('/releases/library/recordings/'+encodeURIComponent(p.generation_id)+'/withdraw',{});toast('Recording retired. Media and history retained.');websiteRows=null;showGallery();if(unified)await cataloguePage(true);await refresh();}
  finally{q('prepRetire').disabled=false;}
 });
 q('prepBackLibrary').onclick=handle(async()=>{if(!timeline.canSwitch())throw Error('Wait for the current song save to finish before leaving');if(back)await back();else{showGallery();await refresh();}});
 q('prepFlaggedOnly').onchange=handle(async()=>{
  const input=q('prepFlaggedOnly');
  if(!timeline.canSwitch()){
   input.checked=!input.checked;
   throw Error('Wait for the current song save to finish before changing the filter');
  }
  if(!scoped&&!unified)localStorage.setItem('gbr-preparation-flagged',String(input.checked));
  if(unified){rememberBrowse();await cataloguePage(true);}
  await Promise.all([refresh(),processingQueue()]);
 });
 async function pollProcessing() {
  if(polling||!configured||root.hidden||document.hidden)return;
  polling=true;
  try{const results=await Promise.allSettled([refresh(),processingQueue()]);for(const result of results)if(result.status==='rejected'&&!root.hidden)toast(result.reason.message);}
  catch(error){if(!root.hidden)toast(error.message);}
  finally{polling=false;}
 }
 function startPolling(){clearInterval(timer);timer=setInterval(pollProcessing,matchMedia('(pointer:coarse)').matches?12000:8000);}
 return {
  canLeave:()=>timeline.canSwitch(),
  async open(options={}){
   const sequence=++openSequence;
   ++refreshSequence;++yamlSequence;yamlFor='';
   configured=false;
   q('prepWorkspace').inert=true;q('prepProject').disabled=true;
   startPolling();
   libraryMode=Boolean(options.published||options.library);
   let savedBrowse;
   if(unified){websiteRows=null;const mode=libraryMode?'published':'drafts';savedBrowse=restoreBrowse(mode);if(libraryMode)q('prepBookmarkScope').value='any';workbench.setPane(savedBrowse?.pane||'lyrics');browseRows=[];browseCursor=null;browseKey='';browseBusy=false;++browseTicket;clearTimeout(browseTimer);for(const b of root.querySelectorAll('.release-modes button'))b.setAttribute('aria-pressed',String(b.dataset.mode===mode));}
   gallery=false;root.dataset.publishedGallery=String(gallery);q('prepPublishedLibrary').hidden=!gallery;gallerySignature='';
   back=options.onBack||null;
   const recording=options.recording||options.published;
   if(recording)selected=recording;
   pickerOpen(!recording&&(savedBrowse?.picker??true));
   if(options.recording)q('prepFlaggedOnly').checked=false;
   if (options.artwork_id && !coverChoices.has(selected)) coverChoices.set(selected, options.artwork_id);
   q('prepBackLibrary').hidden=!libraryMode;
   q('prepFlagFilter').hidden=libraryMode;
   q('prepWebsiteFilter').hidden=!unified||scoped||!libraryMode; q('prepRoomFilter').hidden=!websiteMode();
   root.querySelector('h1').textContent=unified?'Releases':libraryMode?'Edit published recording':'Preparation';
   q('prepComplete').textContent=libraryMode?'Update published recording':'Finish & publish';
   const [library, catalogue] = await Promise.all([
    api('/releases/library/settings'), effectPresets.size ? null : api('/preparation/effects'),
   ]);
   if(sequence!==openSequence)return;
   if (catalogue) showPresets(catalogue);
   const config = library.settings;
   q('prepReleaseVisibility').replaceChildren(...(libraryMode?[new Option('Choose website destination…','')]:[]),...config.rooms.filter(r=>r.enabled).map(r=>new Option(r.name,r.id)));
   q('prepReleaseVisibility').value=options.room||config.default_room;
   releaseDestinationFor=options.room?options.published||'':'';
   q('prepIncludeFlac').checked=config.include_flac;
   q('prepReleaseLyrics').checked=config.timed_lyrics;
   configured=true;projectCards();
   await Promise.all([refresh(),processingQueue()]);
   if(sequence!==openSequence)return;
   // Restore previously viewed depths using bounded pages, never a full catalogue scan.
   if(unified)await restoreBrowseDepth();
   if(sequence!==openSequence)return;
   if(options.recording&&selected!==recording)throw Error('This recording is no longer in Preparation.');
   if(options.master_id)await timeline.chooseSource(options.master_id);
   if(projects.length&&!gallery)await references();
   if(sequence!==openSequence)return;
  },
  close(){
   if(unified){rememberBrowse();++browseTicket;clearTimeout(browseTimer);browseBusy=false;configured=false;}
   ++openSequence;++refreshSequence;++yamlSequence;++listingRequest;
   timeline.close();studio.close();video.close();clearInterval(timer);q('prepRaw').pause();q('prepProcessed').pause();
  },
 };
}
