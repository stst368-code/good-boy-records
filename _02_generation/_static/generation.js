import {catalogueTable} from '/static/catalogue-table.js';
import {expression} from './expressions.js';
import {bindTabs} from './tabs.js';
import {selectChoices} from "/static/choices.js";
import {initCaptions} from "/tools/generation/caption-table.js";
import {initJobs} from "/tools/generation/jobs.js";
import {workerLabel} from "/tools/generation/workers.js";
import {bindMultiSelect} from './selection.js';
import {initLab} from './lab.js';
export function initGeneration({api,toast,browse,configureWorkers}) {
  const root=document.getElementById('generationView');
  root.innerHTML=`
  <header class="section-heading generation-heading"><h1>Generation</h1><button id="genExperimentsTab" type="button">Experiment results</button></header>
  <div id="genWorkspaceControls" class="generation-tabs generation-workspace-tabs">
    <button id="genSetupControl" type="button">New batch</button>
    <button id="genQueueControl" type="button">Production queue</button>
    <button id="genLabControl" type="button">Quick lab</button>
  </div>
  <section id="genSetupPanel" class="generation-builder">
    <div class="gen-workerbar"><label>Run on<select id="genWorker"><option value="auto">All available workers · shared queue</option></select></label><div class="generation-inline"><button id="genWorkerSettings" type="button">Worker settings</button><button id="genRefreshWorkers" type="button">Refresh availability</button></div><p id="genConnectionStatus" class="subtle small" role="status"></p></div>
    <div class="generation-panel">
    <div class="gen-purpose"><label>Run purpose<select id="genPurpose"><option value="production">Production · send to review</option><option value="experiment">Experiment · keep out of review</option></select></label><label id="genExperimentLabelBox" hidden>Experiment name (optional)<input id="genExperimentLabel" maxlength="160" placeholder="Encoding shortlist / step sweep"></label><p id="genPurposeNote" class="subtle small"></p></div>
    <div id="genCatalogue"><h2>Tracks</h2><label>Writing catalogue<div class="generation-inline"><input id="genRoot"><button id="genBrowse" type="button">Browse</button><button id="genScan" type="button">Load</button></div></label>
    <div class="generation-inline"><label class="flex">Find a song or file<input id="genSearch" type="search"></label><label>Album<select id="genAlbum"><option value="">All albums</option></select></label></div>
    <div class="generation-inline"><button id="genSelectVisible" type="button">Select shown</button><button id="genClear" type="button">Clear</button><span id="genSelected" class="subtle small"></span></div><div id="genFiles" class="generation-files" aria-label="Writing inputs"></div>
    <p class="subtle small selection-help">Drag across rows or Shift-click to select a range.</p>
    <div class="generation-run-order"><label>Generation order<select id="genOrder"><option value="alphabetical">Song · A–Z</option><option value="newest">Song · newest first</option><option value="oldest">Song · oldest first</option><option value="caption">Caption · all songs, then next caption</option><option value="shuffle">Random shuffle · all configurations</option><option value="selection">Selection order</option><option value="album">Album track order</option><option value="filename">Filename</option></select></label><p class="subtle small">Caption order runs the songs for each chosen caption before moving on. Song age follows catalogue IDs.</p></div><details><summary>Saved-rating filter</summary><label class="generation-check"><input id="genLowRated" type="checkbox">Only tracks with low saved ratings</label><div class="generation-fields"><label>Mean rating at or below<input id="genRatingMax" type="number" min="0" max="5" step="0.1" value="3"></label><label>Review cluster<select id="genRatingCluster"><option value="">Any cluster</option></select></label><label>Review style<select id="genRatingStyle"><option value="">Any style</option></select></label></div></details></div>
    <section id="genRemix" class="generation-remix" hidden aria-label="Remix editor">
      <div class="generation-queue-heading"><h2 id="genRemixHeading">Remix</h2><button id="genRemixExit" type="button">Back to catalogue</button></div>
      <p id="genRemixNote" class="subtle small"></p>
      <label>Saved remix versions<select id="genRemixVersion"></select></label>
      <label>Track title<input id="genRemixTitle" maxlength="1000"></label>
      <div class="generation-remix-text"><label>Lyrics<textarea id="genRemixLyrics" rows="16" spellcheck="false"></textarea></label><label>Caption<textarea id="genRemixCaption" rows="16" spellcheck="false"></textarea></label></div>
      <details><summary>Song details</summary><div class="generation-fields"><label>Cluster<input id="genRemixCluster"></label><label>Style<input id="genRemixStyle"></label><label>Language<input id="genRemixLanguage"></label><label>Explicit<select id="genRemixExplicit"><option value="">Unspecified</option><option value="no">No</option><option value="yes">Yes</option></select></label></div><label>Story<textarea id="genRemixStory" rows="3"></textarea></label></details>
    </section>

      <div class="generation-modules">
    <section id="genCaptionTemplates" class="generation-module"><h2>Captions</h2><div class="generation-fields"><label>Caption source<select id="genCaptionMode"><option value="random">Random templates</option><option value="mix">Mix selected captions</option><option value="yaml">YAML caption</option><option value="catalogue">Catalogue style</option></select></label><label>Caption groups per track<input id="genCaptionGroups" type="number" min="1" max="1000" value="1"></label><label>Caption sets per group<input id="genCaptionCount" type="number" min="1" max="1000" value="1"></label></div><div id="genCaptionPool"><h3 class="caption-pool-title">Caption root groups</h3><div id="genCaptionClusters"></div></div></section>
    <section class="generation-module"><h2>Output</h2><div class="generation-fields"><label>Generations per combination<input id="genRepetitions" type="number" min="1" max="10000" value="1"></label><label>Output grouping<select id="genLayout"><option value="single">Single inbox</option><option value="track">By track</option><option value="album">By album</option></select></label></div><label id="genCloudReviewLabel" class="generation-check"><input id="genCloudReview" type="checkbox"> Host this generation in Cloud Studio</label><p id="genOutput" class="subtle small"></p><a id="genHostedQueue" target="_blank" rel="noopener" hidden>View hosted queue</a></section>
        <details class="generation-advanced">
          <summary>Advanced model and sampling settings</summary>
          <div class="generation-advanced-grid">
            <section class="generation-module"><h2>Models</h2><label>Encoder / DiT selection<select id="genModelsMode"><option value="yaml">YAML, then worker defaults / available models</option><option value="worker" selected>Worker defaults / available models</option><option value="pairs">Test listed encoder + DiT pairs</option></select></label><div id="genModelPairs" class="gen-pairs"></div><button id="genAddModelPair" type="button">+ Encoder / DiT pair</button></section>
            <section class="generation-module"><h2>Text conditioning</h2><div id="genEncodingControls" class="generation-fields"></div></section>
            <section class="generation-module"><h2>Diffusion</h2><label>Sampler / scheduler selection<select id="genSamplingMode"><option value="yaml">YAML, then worker defaults / available choices</option><option value="worker" selected>Worker defaults / available choices</option><option value="pairs">Test listed sampler + scheduler pairs</option></select></label><div id="genSamplerPairs" class="gen-pairs"></div><button id="genAddSamplerPair" type="button">+ Sampler / scheduler pair</button><div id="genDiffusionControls" class="generation-fields"></div></section>
            <section class="generation-module"><h2>Experiment settings</h2><div class="generation-fields"><label>Combinations across stages<select id="genStrategy"><option value="grid">Test every combination</option><option value="sample">Sample random combinations</option></select></label><label id="genSamplesLabel" hidden>Random combinations<input id="genSamples" type="number" min="1" max="10000" value="1"></label><label>Repeated-run seeds<select id="genSeedPolicy"><option value="preserve">Use seed controls (automatic if blank)</option><option value="shared">Same automatic seeds across batch</option><option value="randomize">Force new seeds per generation</option></select></label><label>Conditioning cache<select id="genCache"><option value="prefer">Reuse when supported</option><option value="require">Require cached encodings (native)</option><option value="disabled">Encode every time (native)</option></select></label></div></section>
          </div>
        </details>
      </div>
      <div class="generation-builder-footer">
        <p id="genEstimate" class="subtle" role="status"></p>
        <button id="genPreview" class="primary" type="button">Generate selected tracks</button>
      </div>
      <section id="genPlan" class="generation-plan" hidden aria-label="Generation submission progress"><div class="generation-inline"><h2>Submission checks</h2><button id="genOpenQueue" type="button">View queue</button></div><p id="genPlanSummary" role="status"></p><div id="genSubmissionProgress"></div><div id="genPlanRows"></div></section>
    </div>
  </section>
  <section id="genQueuePanel" hidden>
    <div id="genQueueWorkspace">
      <header class="generation-queue-heading">
        <h2 id="genQueueTitle">Production runs</h2>
        <button id="genRefreshJobs" type="button">Refresh</button>
      </header>
      <div id="genJobs"></div>
    </div>
  </section>
  <section id="genExperimentsPanel" hidden></section>
  <section id="genLabPanel" hidden></section>`;
  const $=id=>document.getElementById(id);
  let activePanel = 'setup',nextQueueStatus=null;
  const showPanel = bindTabs({
    list: $('genWorkspaceControls'), label: 'Generation workspace', initial: activePanel,
    entries: [
      {name: 'setup', button: $('genSetupControl'), panel: $('genSetupPanel')},
      {name: 'queue', button: $('genQueueControl'), panel: $('genQueuePanel')},
      {name: 'lab', button: $('genLabControl'), panel: $('genLabPanel')},
      {name: 'experiments', button: $('genExperimentsTab'), panel: $('genExperimentsPanel')},
    ],
    onSelect(name) {
      activePanel = name;
      $('genExperimentsTab').removeAttribute('aria-selected');$('genExperimentsTab').setAttribute('aria-pressed',String(name==='experiments'));$('genExperimentsTab').tabIndex=0;
      root.dataset.generationSection=name==='queue'?(dashboard.status()==='queued'?'queue':dashboard.status()):name;
      root.dispatchEvent(new CustomEvent('workspace-section-change',{bubbles:true}));
      if(name !== 'lab') lab.close();
      if (name === 'setup') return;
      if(name === 'lab') return lab.open().catch(error=>toast(error.message));
      const experiment = name === 'experiments';
      (experiment ? $('genExperimentsPanel') : $('genQueuePanel')).append($('genQueueWorkspace'));
      $('genQueueTitle').textContent = experiment ? 'Experiment runs' : 'Production runs';
      dashboard.setPurpose(experiment ? 'experiment' : 'production');
      // Set the filter before refreshing. Both paths share the same pending
      // request, avoiding a fetch of the previous tab before the requested one.
      if(!experiment&&nextQueueStatus){dashboard.showStatus(nextQueueStatus);nextQueueStatus=null;}
      return jobs().catch(error => toast(error.message));
    },
  });
  const state={paths:null,rows:[],selected:new Set(),catalogueRoot:null,scanSequence:0,workers:[],resolved:null,token:null,preview:null,loaded:false,poll:null,busy:false,revision:0,logCursors:JSON.parse(sessionStorage.getItem('gbr-generation-log-cursors')||'{}'),tasks:[]};
  const lab=initLab({root:$('genLabPanel'),api,toast,context:()=>({inputRoot:$('genRoot').value,workers:state.workers}),openExperiments:()=>showPanel('experiments')});
  $('genExperimentsTab').removeAttribute('role');$('genExperimentsTab').removeAttribute('aria-selected');$('genExperimentsTab').tabIndex=0;
  $('genExperimentsTab').addEventListener('keydown',event=>{if(['ArrowLeft','ArrowRight','Home','End'].includes(event.key))event.stopImmediatePropagation();},true);
  root.addEventListener('queue-status-change',event=>{
    if(activePanel!=='queue')return;
    root.dataset.generationSection=event.detail.status==='queued'?'queue':event.detail.status;
    root.dispatchEvent(new CustomEvent('workspace-section-change',{bubbles:true}));
  });
  const guarded=fn=>(...args)=>Promise.resolve(fn(...args)).catch(error=>toast(error.message));
  const numericFields=[['encoder_cfg','genEncoderCfg','Encoder CFG',1.5,'genEncodingControls'],['top_k','genTopK','Top-k',50,'genEncodingControls'],['duration','genDuration','Maximum seconds',360,'genEncodingControls'],['encoder_seed','genEncoderSeed','Encoder seed','auto','genEncodingControls'],['sampler_steps','genSteps','Steps',30,'genDiffusionControls'],['sampler_cfg','genCfg','Diffusion CFG',1.7,'genDiffusionControls'],['sampler_seed','genSamplerSeed','Diffusion seed','auto','genDiffusionControls']];
  for(const [key,id,label,value,container] of numericFields){
    const seed=key.endsWith('_seed'),integer=seed||['sampler_steps','top_k'].includes(key),box=document.createElement('div');box.className='gen-control';
    box.innerHTML=`<label>${label}<input id="${id}Expression" type="text" placeholder="Song / worker · e.g. ${value}" aria-label="${label} values"><output id="${id}ExpressionHint">Use saved song / worker setting</output></label><div class="gen-legacy-numeric" hidden><select id="${id}Mode"><option value="yaml">YAML</option><option value="worker">Worker</option><option value="fixed">Fixed</option><option value="list">List</option><option value="range">Range</option></select><input id="${id}" ${seed?'type="text"':'type="number" step="any"'} value="${value}"><input id="${id}List"><div id="${id}Range"><input><input><input></div></div>`;
    $(container).append(box);
    function hint(){try{const parsed=expression($(id+'Expression').value,integer,seed);$(id+'ExpressionHint').textContent=parsed.label;$(id+'Expression').removeAttribute('aria-invalid');}catch(e){$(id+'ExpressionHint').textContent=e.message;$(id+'Expression').setAttribute('aria-invalid','true');}}
    $(id+'Expression').oninput=()=>{try{const raw=$(id+'Expression').value.trim(),parsed=expression(raw,integer,seed);$(id+'Mode').value=parsed.mode;if(parsed.mode==='fixed')$(id).value=parsed.values[0];if(parsed.mode==='list')$(id+'List').value=raw;}catch{}hint();invalidate();};
    $(id+'Mode').onchange=()=>{const mode=$(id+'Mode').value;$(id+'Expression').value=mode==='yaml'?'':mode==='worker'?'worker':mode==='fixed'?$(id).value:mode==='list'?$(id+'List').value:(()=>{const v=[...$(id+'Range').querySelectorAll('input')].map(e=>e.value);return v[0]+'-'+v[1]+','+v[2]})();hint();invalidate();};
  }
  const parameterSection=document.createElement('section');parameterSection.className='generation-module generation-parameters';
  const parameterTitle=document.createElement('h2'),parameterHelp=document.createElement('p'),parameterGrid=document.createElement('div');
  parameterTitle.textContent='Generation values';parameterHelp.className='subtle small';parameterHelp.textContent='Blank keeps the song setting. Enter one value, a list (1.6,1.7), or a range (30-50,5). Generate sends valid configurations straight to the queue.';
  parameterGrid.className='generation-fields';
  for(const node of [...$('genEncodingControls').children,...$('genDiffusionControls').children])parameterGrid.append(node);
  $('genEncodingControls').closest('section').hidden=true;parameterSection.append(parameterTitle,parameterHelp,parameterGrid);
  const outputSection=$('genRepetitions').closest('section');outputSection.classList.add('generation-output');outputSection.before(parameterSection);
  const locationLabel=$('genRoot').closest('label'),locationDetails=document.createElement('details'),locationSummary=document.createElement('summary');
  locationDetails.className='catalogue-location';locationSummary.textContent='Catalogue location';locationLabel.before(locationDetails);locationDetails.append(locationSummary,locationLabel);
  const pairs=[{name:'Models',container:'genModelPairs',mode:'genModelsMode',button:'genAddModelPair',fields:[['text_encoder','Text encoder','text_encoders'],['dit','DiT','diffusion_models']]},{name:'Sampling',container:'genSamplerPairs',mode:'genSamplingMode',button:'genAddSamplerPair',fields:[['sampler','Sampler','samplers'],['scheduler','Scheduler','schedulers']]}];
  function modelChoices(key){
    const relevant=state.workers.filter(w=>w.enabled&&($('genWorker').value==='auto'||w.id===$('genWorker').value));
    const values=relevant.flatMap(w=>w.status?.models?.[key]||[]);
    return [...new Set(values)].sort();
  }
  function refreshChoices(){for(const group of pairs)for(const row of $(group.container).children)for(const [key,label,list] of group.fields){const select=row.querySelector(`[data-field="${key}"]`),old=select.value,values=modelChoices(list);select.replaceChildren(new Option('Worker default','auto'),...values.map(v=>new Option(v,v)));if(old&&old!=='auto'&&!values.includes(old))select.append(new Option('Unavailable · '+old,old));select.value=old||'auto';}}
  function addPair(group,values={}){
    const row=document.createElement('div');row.className='gen-pair-row';
    for(const [key,label,list] of group.fields){const field=document.createElement('label');field.textContent=label;const select=document.createElement('select');select.dataset.field=key;select.setAttribute('aria-label',label+' combination');select.append(new Option('Worker default','auto'),...modelChoices(list).map(v=>new Option(v,v)));if(values[key]&&values[key]!=='auto'&&![...select.options].some(o=>o.value===values[key]))select.append(new Option('Unavailable · '+values[key],values[key]));select.value=values[key]||'auto';field.append(select);row.append(field);}
    const remove=document.createElement('button');remove.type='button';remove.textContent='×';remove.setAttribute('aria-label','Remove combination');remove.onclick=()=>{row.remove();invalidate();};row.append(remove);row.onchange=()=>{$(group.mode).value='pairs';invalidate();};$(group.container).append(row);
  }
  for(const group of pairs){addPair(group);$(group.button).onclick=()=>{addPair(group);$(group.mode).value='pairs';invalidate();};$(group.mode).onchange=invalidate;}
  function connection(){return state.resolved?.connection||state.workers.find(w=>w.id===$('genWorker').value)?.connection||{backend:'automatic'};}
  function parameters(){if(root.querySelector('[id$="Expression"][aria-invalid="true"]'))throw Error('Correct the highlighted parameter expression first.');const out={};for(const [key,id] of numericFields)if($(id+'Mode').value==='fixed'){const raw=$(id).value.trim();if(raw==='')throw Error('Enter a value or choose YAML / worker.');out[key]=key.endsWith('_seed')?raw:Number(raw);}return out;}
  function sources(){const out={};for(const [key,id] of numericFields){const mode=$(id+'Mode').value;if(mode==='fixed')out[key]='control';if(mode==='worker')out[key]='worker';}for(const group of pairs)if($(group.mode).value==='worker')for(const [key] of group.fields)out[key]='worker';return out;}
  function experiments(){
    const sweeps={},groups=[];
    for(const [key,id] of numericFields){const mode=$(id+'Mode').value;if(mode==='list'){if(!$(id+'List').value.trim())throw Error('Enter the values for '+key);sweeps[key]=$(id+'List').value.trim();}if(mode==='range'){const values=[...$(id+'Range').querySelectorAll('input')].map(e=>e.value.trim());if(values.some(v=>v===''))throw Error('Complete the start, stop and step for '+key);sweeps[key]=Object.fromEntries(['start','stop','step'].map((v,i)=>[v,values[i]]));}}
    for(const group of pairs)if($(group.mode).value==='pairs'){const rows=[...$(group.container).children].map(row=>Object.fromEntries([...row.querySelectorAll('select')].map(e=>[e.dataset.field,e.value])));if(!rows.length)throw Error('Add a '+group.name.toLowerCase()+' combination.');groups.push(rows);}
    return {sweeps,groups,repetitions:Number($('genRepetitions').value),strategy:$('genStrategy').value,samples:Number($('genSamples').value),seed_policy:$('genSeedPolicy').value};
  }
  let ratingOptionsSequence=0;
  async function ratingOptions(){
    const sequence=++ratingOptionsSequence;
    const options=await api('/review/options?scope=rated',{clusters:$('genRatingCluster').value?[$('genRatingCluster').value]:[],genres:$('genRatingStyle').value?[$('genRatingStyle').value]:[]});
    if(sequence!==ratingOptionsSequence)return;
    selectChoices($('genRatingCluster'),options.clusters,{empty:'Any cluster',disabledMissing:true});
    selectChoices($('genRatingStyle'),options.genres,{empty:'Any style',disabledMissing:true});
  }
  for(const id of ['genRatingCluster','genRatingStyle'])$(id).addEventListener('change',guarded(ratingOptions));
  const captionPicker=initCaptions({root:$('genCaptionClusters'),api,onChange:()=>{
    const ids=new Set(captionPicker.ids()),sizes=new Map();for(const t of captionPicker.rows())if(ids.has(t.id))sizes.set(t.cluster,(sizes.get(t.cluster)||0)+1);
    if(sizes.size){$('genCaptionGroups').value=sizes.size;$('genCaptionCount').value=Math.max(...sizes.values());}invalidate();
  }});
  $('genCaptionMode').closest('label').hidden=true;
  const captionModes=document.createElement('div');captionModes.className='caption-source-options';captionModes.setAttribute('role','radiogroup');captionModes.setAttribute('aria-label','Caption strategy');
  for(const [value,label,help] of [['yaml','Saved in song','Keep each variant’s own caption'],['random','Selected caption sets','Generate from the checked sets below'],['mix','Mix selected sections','Combine elements from checked captions']]){
    const labelNode=document.createElement('label'),radio=document.createElement('input'),text=document.createElement('span'),small=document.createElement('small');radio.type='radio';radio.name='captionStrategy';radio.value=value;radio.onchange=()=>{$('genCaptionMode').value=value;invalidate();};text.textContent=label;small.textContent=help;labelNode.append(radio,text,small);captionModes.append(labelNode);
  }$('genCaptionTemplates').querySelector('h2').after(captionModes);
  const rememberedFields=['genRepetitions','genStrategy','genSamples','genSeedPolicy','genCache','genCaptionMode','genCaptionCount','genCaptionGroups','genOrder'];
  function controlSettings(){return {version:1,caption_pool:captionPicker.snapshot(),numeric:Object.fromEntries(numericFields.map(([key,id])=>[key,{mode:$(id+'Mode').value,value:$(id).value,list:$(id+'List').value,range:[...$(id+'Range').querySelectorAll('input')].map(e=>e.value)}])),pairs:Object.fromEntries(pairs.map(g=>[g.name,{mode:$(g.mode).value,rows:[...$(g.container).children].map(row=>Object.fromEntries([...row.querySelectorAll('select')].map(e=>[e.dataset.field,e.value])))}])),fields:Object.fromEntries(rememberedFields.map(id=>[id,$(id).value]))};}
  function restoreControls(saved){
    if(saved?.version!==1)return;
    for(const [key,id] of numericFields){const value=saved.numeric?.[key];if(!value||!['yaml','worker','fixed','list','range'].includes(value.mode))continue;$(id).value=value.value??$(id).value;$(id+'List').value=value.list||'';[...$(id+'Range').querySelectorAll('input')].forEach((e,i)=>e.value=value.range?.[i]||'');$(id+'Mode').value=value.mode;$(id+'Mode').dispatchEvent(new Event('change'));}
    for(const group of pairs){const value=saved.pairs?.[group.name];if(!value||!['yaml','worker','pairs'].includes(value.mode))continue;$(group.container).replaceChildren();for(const row of value.rows||[])addPair(group,row);$(group.mode).value=value.mode;}
    for(const id of rememberedFields)if(saved.fields?.[id]!=null)$(id).value=saved.fields[id];
    captionPicker.restore(saved.caption_pool,saved.fields||{});
    if(!saved.caption_pool&&saved.fields?.genTemplate)$('genCaptionCount').value=1;
    invalidate();
  }
  function preferences(){return {worker_id:$('genWorker').value,input_root:$('genRoot').value,parameters:parameters(),controls:controlSettings(),layout:$('genLayout').value};}
  let preferenceTimer=null;
  function invalidate(){state.revision++;state.token=null;state.preview=null;estimate();if(state.loaded&&!state.remix){clearTimeout(preferenceTimer);preferenceTimer=setTimeout(()=>save().catch(()=>{}),350);}}
  function estimate() {
    purposeNotice();
    for(const radio of root.querySelectorAll('[name=captionStrategy]'))radio.checked=radio.value===$('genCaptionMode').value;
    $('genCatalogue').hidden = Boolean(state.remix);
    $('genRemix').hidden = !state.remix;
    $('genCaptionTemplates').hidden = Boolean(state.remix);
    $('genPreview').textContent = state.remix ? 'Generate remix' : 'Generate selected tracks';
    $('genCaptionPool').hidden = !['random','mix'].includes($('genCaptionMode').value);
    $('genCaptionGroups').disabled = !['random','mix'].includes($('genCaptionMode').value);
    $('genCaptionCount').disabled = !['random','mix'].includes($('genCaptionMode').value);
    for (const group of pairs) $(group.container).hidden = $(group.mode).value !== 'pairs';
    try {
      const experiment = experiments();
      let combinations = experiment.groups.reduce((count,group)=>count*group.length,1);
      for (const [key,value] of Object.entries(experiment.sweeps)) {
        combinations *= typeof value === 'object'
          ? Math.max(0,Math.floor((Number(value.stop)-Number(value.start))/Number(value.step)+1+1e-8))
          : expression(value,['sampler_steps','top_k','encoder_seed','sampler_seed'].includes(key),key.endsWith('_seed')).values.length;
      }
      if (experiment.strategy === 'sample') combinations = experiment.samples;
      const captions = state.remix || !['random','mix'].includes($('genCaptionMode').value) ? 1 : captionPicker.count(Number($('genCaptionGroups').value),Number($('genCaptionCount').value));
      const tracks = state.remix ? 1 : state.selected.size;
      $('genEstimate').textContent = `Estimated ${tracks*captions*combinations*experiment.repetitions} generations · ${tracks} tracks × up to ${captions} captions (${Number($('genCaptionGroups').value)} groups × ${Number($('genCaptionCount').value)} sets, limited by the available pool) × ${combinations} combinations × ${experiment.repetitions} repeats.`;
    } catch {
      $('genEstimate').textContent = 'Complete the selected ranges and combinations to estimate the batch.';
    }
    $('genSamplesLabel').hidden = $('genStrategy').value !== 'sample';
  }

  const remixFields = {title:'Title',lyrics:'Lyrics',caption:'Caption',cluster:'Cluster',style:'Style',language:'Language',explicit:'Explicit',story:'Story'};
  let catalogueControls = null;
  let remixSequence = 0;
  function remixVersions(source) {
    const versions = $('genRemixVersion');
    versions.replaceChildren(new Option('Original recording',''));
    for (const version of source.versions) versions.append(new Option(
      new Date(version.created_at).toLocaleString() + ' · ' + version.generations + ' generations · ' + version.batch_id.slice(0,8),version.batch_id));
    versions.value = source.revision || '';
  }
  async function loadRemix(generationId,revision=null) {
    const sequence = ++remixSequence;
    const query = revision ? '?' + new URLSearchParams({revision}) : '';
    const source = await api('/generation/remix/' + generationId + query);
    if (sequence !== remixSequence) return;
    if (!state.remix) catalogueControls = {controls:controlSettings(),purpose:$('genPurpose').value};
    state.remix = source;
    for (const [key,name] of Object.entries(remixFields)) $('genRemix'+name).value = source.fields[key] || '';
    $('genRemixHeading').textContent = 'Remix · ' + source.fields.title;
    $('genRemixNote').textContent = 'Lyrics and captions are saved as a version with each queued remix. Use the controls below for a fixed setting, a list such as 30,35, or a range.'
      + (source.missing_parameters.length ? ' Unrecorded settings use worker defaults or automatic seeds. Missing values include ' + source.missing_parameters.join(', ') + '.' : ' The recorded generation settings and seeds are loaded.');
    remixVersions(source);
    for (const [key,id] of numericFields) {
      const value = source.parameters[key];
      $(id+'Mode').value = value == null ? 'yaml' : 'fixed';
      $(id).value = value ?? (key.endsWith('_seed') ? 'auto' : $(id).defaultValue);
      $(id+'List').value = '';
      $(id+'Mode').dispatchEvent(new Event('change'));
    }
    for (const group of pairs) {
      $(group.container).replaceChildren();
      addPair(group,source.parameters);
      $(group.mode).value = 'pairs';
    }
    $('genCaptionMode').value = 'yaml';
    $('genCaptionCount').value = $('genRepetitions').value = '1';
    $('genSeedPolicy').value = 'preserve';
    $('genStrategy').value = 'grid';
    $('genPurpose').value = 'production';
    $('genCache').value = 'prefer';
    root.querySelector('.generation-advanced').open = true;
    invalidate();
    await showPanel('setup');
    $('genRemixTitle').focus();
  }
  $('genRemixVersion').onchange = guarded(()=>loadRemix(state.remix.generation_id,$('genRemixVersion').value || null));
  $('genRemixExit').onclick = () => {
    remixSequence++;
    state.remix = null;
    if (catalogueControls) {
      restoreControls(catalogueControls.controls);
      $('genPurpose').value = catalogueControls.purpose;
      catalogueControls = null;
    }
    invalidate();
  };
  function purposeNotice(){
    const experimental=$('genPurpose').value==='experiment',cloud=!experimental&&$('genCloudReview').checked;
    $('genExperimentLabelBox').hidden=!experimental;
    $('genCloudReviewLabel').hidden=experimental;
    $('genPurposeNote').textContent=experimental?'Saved separately with timings, hardware and cache data. Listen here, then send only the results you want to review.':cloud?'Completed takes enter private Cloud Review.':'Completed songs enter the review inbox.';
    if(state.paths)$('genOutput').textContent=experimental?`Experiments: ${state.paths.experiment_root} · one folder per batch. Encoding caches stay with their worker.`:cloud?
      (state.paths.cloud_review_paired?'Studio assigns these takes to paired ComfyUI workers, which send finished audio to private R2.':'Pair this desktop with Cloud Studio to host generation.'):
      `Inbox: ${state.paths.output_root}. Each generation keeps its FLAC, completed YAML, source and report together until review.`;
  }
  $('genCloudReview').onchange=invalidate;
  $('genPurpose').onchange=()=>{if($('genPurpose').value==='experiment'&&$('genSeedPolicy').value==='preserve')$('genSeedPolicy').value='shared';invalidate();};
  async function save(){return api('/generation/preferences',preferences());}
  async function reloadWorkers(refresh=false){const current=$('genWorker').value;state.workers=(await api('/generation/workers'+(refresh?'?refresh=true':''))).workers;$('genWorker').replaceChildren(new Option('All available workers · shared queue','auto'),...state.workers.map(w=>new Option(workerLabel(w),w.id)));$('genWorker').value=state.workers.some(w=>w.id===current)?current:'auto';state.resolved=null;refreshChoices();invalidate();}
  async function chooseWorker(){state.resolved=null;invalidate();if($('genWorker').value==='auto'){$('genConnectionStatus').textContent='Enabled online workers share this queue. Each worker uses its own compatible models; busy workers join after their current job.';refreshChoices();return;}const id=$('genWorker').value,entry=await api('/generation/workers/query',{worker_id:id});if($('genWorker').value!==id)return;state.workers=state.workers.map(w=>w.id===id?entry:w);state.resolved=entry;refreshChoices();$('genConnectionStatus').textContent=entry.status?.error||workerLabel(entry);}
  function visible() {
    const search = $("genSearch").value.trim().toLowerCase(),
      album = $("genAlbum").value;
    return state.rows.filter(
      (row) =>
        (!album || row.album === album) &&
        (!search ||
          `${row.title} ${row.relative} ${row.song_id} ${row.variant_id}`
            .toLowerCase()
            .includes(search)),
    );
  }
  function paintFiles() {
    fileTable.render(visible().map(row=>({...row,id:row.relative,parent_id:row.song_id||row.title,parent_title:row.title,subtitle:'Variant '+(row.variant_id||'1'),style:row.style||row.style_primary||'',issue:row.issues?.join(', ')||''})),{reveal:Boolean($('genSearch').value.trim())});paintSelected();
  }
  function paintSelected() {
    estimate();
    $("genSelected").textContent =
      `${state.selected.size} selected · ${visible().length} shown / ${state.rows.length}`;
  }
  const fileTable=catalogueTable({root:$('genFiles'),label:'Songs and generation variants',selection:()=>state.selected,columns:[['song_id','Song ID'],['style','Style'],['issue','Status']],onChange:()=>{invalidate();paintSelected();}});
  const fileSelection=fileTable;
  function clearCatalogue() {
    state.scanSequence++;
    state.catalogueRoot = null;
    state.rows = [];
    state.selected = new Set();
    $("genAlbum").replaceChildren(new Option("All albums", ""));
    invalidate();
    paintFiles();
  }
  async function scan() {
    clearCatalogue();
    const sequence = state.scanSequence, requestedRoot = $("genRoot").value.trim();
    const result = await api(
      "/generation/catalogue?" +
        new URLSearchParams({ root: requestedRoot }),
    );
    if (sequence !== state.scanSequence || $("genRoot").value.trim() !== requestedRoot) return;
    $("genRoot").value = result.root;
    state.catalogueRoot = result.root;
    state.rows = result.inputs;
    state.selected = new Set();
    $("genAlbum").replaceChildren(new Option("All albums", ""));
    for (const album of result.albums)
      $("genAlbum").append(new Option(album, album));
    invalidate();
    paintFiles();
  }
  let submissionRefresh=null,submitting=false,currentSubmission=null,submissionSignature='',remixBatch=null,pendingSubmission=null;
  const issuePages=new Map();
  function inputIssue(issue,submission){
    const row=document.createElement('article');row.className='generation-input-error';row.dataset.submission=submission;
    const title=document.createElement('strong');title.textContent=(issue.path?.split(/[\\/]/).pop()||'Generation configuration')+(issue.template?.id?' · '+issue.template.id:'');
    const detail=document.createElement('p');detail.textContent=(issue.issues||[]).filter(i=>i.severity==='error').map(i=>i.message).join(' · ');
    const config=document.createElement('small');config.textContent=Object.entries(issue.configuration||{}).map(([k,v])=>`${k}: ${v}`).join(' · ');
    row.append(title,detail,config);return row;
  }
  async function refreshSubmissions(){
    if(submissionRefresh)return submissionRefresh;
    submissionRefresh=api('/generation/submissions').then(async({submissions})=>{
      if(submitting)return;
      if(currentSubmission&&!submissions.some(s=>s.id===currentSubmission))submissions.unshift(await api('/generation/submissions/'+currentSubmission));
      const signature=JSON.stringify(submissions);
      if(signature===submissionSignature)return;submissionSignature=signature;
      $('genPlan').hidden=!submissions.length;
      if(!submissions.length)return;
      const latest=submissions.find(s=>s.id===currentSubmission)||submissions[0];
      $('genPlan').dataset.checking=String(submissions.some(s=>['queued','checking'].includes(s.status)));
      $('genPlan').dataset.submission=latest.id;
      $('genPlan').dataset.batch=latest.batch_id||'';
      $('genPlanSummary').textContent=`${latest.queued.toLocaleString()} generations added · ${latest.checked.toLocaleString()} / ${latest.total.toLocaleString()} checked · ${(latest.invalid+Number(!!latest.error)).toLocaleString()} need attention`;
      const progress=$('genSubmissionProgress'),errors=$('genPlanRows');progress.replaceChildren();errors.replaceChildren();
      for(const item of submissions){
        if(['queued','checking'].includes(item.status)){
          const row=document.createElement('div');row.className='generation-check-progress';row.dataset.submission=item.id;
          const text=document.createElement('span');text.textContent=item.status==='queued'?'Waiting to check…':`${item.checked} / ${item.total} checked · ${item.queued} already queued`;
          const bar=document.createElement('progress');bar.max=item.total||1;if(item.total)bar.value=item.checked;bar.setAttribute('aria-label','Generation configurations checked');row.append(text,bar);progress.append(row);
        }
        if(item.error){const note=document.createElement('p');note.className='error';note.textContent=item.error+(item.queued?' Earlier valid generations remain queued.':'');errors.append(note);}
        if(['failed','interrupted'].includes(item.status)){
          const retry=document.createElement('button');retry.type='button';retry.textContent='Resume remaining checks';
          retry.onclick=guarded(async()=>{retry.disabled=true;try{await api(`/generation/submissions/${item.id}/resume`,{});submissionSignature='';await refreshSubmissions();}finally{retry.disabled=false;}});errors.append(retry);
        }
        const extra=issuePages.get(item.id)||[];
        const groups=new Map();
        for(const issue of [...item.issues,...extra]){const key=JSON.stringify(issue),group=groups.get(key);if(group)group.count++;else groups.set(key,{issue,count:1});}
        for(const {issue,count} of groups.values()){
          const row=inputIssue(issue,item.id);row.dataset.instances=String(count);
          if(count>1){const n=document.createElement('span');n.className='generation-error-count';n.textContent=` · ${count} configurations`;row.querySelector('strong').append(n);}
          errors.append(row);
        }
        if(item.invalid>item.issues.length+extra.length){
          const more=document.createElement('button');more.type='button';more.textContent=`Show more errors · ${item.invalid} total`;
          more.onclick=guarded(async()=>{
            more.disabled=true;
            try{const next=await api(`/generation/submissions/${item.id}?offset=${item.issues.length+extra.length}`);issuePages.set(item.id,[...extra,...next.issues]);submissionSignature='';await refreshSubmissions();}
            finally{more.disabled=false;}
          });errors.append(more);
        }
      }
      if(state.remix&&latest.status==='complete'&&latest.batch_id&&remixBatch!==latest.batch_id){
        remixBatch=latest.batch_id;
        api('/generation/remix/'+state.remix.generation_id).then(source=>{if(state.remix?.generation_id===source.generation_id){state.remix.versions=source.versions;remixVersions(state.remix);}}).catch(()=>{});
      }
    }).finally(()=>{submissionRefresh=null;});return submissionRefresh;
  }
  async function submitSelected() {
    if (!state.remix && (!state.catalogueRoot || $("genRoot").value.trim() !== state.catalogueRoot))
      throw new Error("Load the writing catalogue before generating.");
    if (!state.remix && !state.selected.size)
      throw new Error("Select one or more writing YAMLs first.");
    if(['random','mix'].includes($('genCaptionMode').value)&&!captionPicker.ids().length)throw new Error('Turn on at least one caption cluster.');
    const loadedRoot = state.catalogueRoot, files = state.remix ? [] : [...state.selected];
    const requestedWorker = $('genWorker').value;
    const body = {
      purpose: $('genPurpose').value,
      cloud_review: $('genPurpose').value==='production'&&$('genCloudReview').checked,
      experiment_label: $('genExperimentLabel').value.trim(),
      input_root: loadedRoot || '',
      worker_id: requestedWorker,
      files,
      order: $("genOrder").value,
      parameters: parameters(),
      parameter_priority: "yaml",
      parameter_sources:sources(),
      caption_templates: ['random','mix'].includes($('genCaptionMode').value) ? captionPicker.ids() : null,
      caption_mode: $("genCaptionMode").value,
      caption_groups: ['random','mix'].includes($('genCaptionMode').value)?Number($('genCaptionGroups').value):null,
      caption_rating: captionPicker.filters().sets,
      caption_group_rating: captionPicker.filters().groups,
      caption_count: !['random','mix'].includes($('genCaptionMode').value) ? 1 : Number($("genCaptionCount").value),
      experiments: experiments(),
      encoding_cache: $("genCache").value,
      layout: $("genLayout").value,
      remix: state.remix ? {
        generation_id:state.remix.generation_id,revision:state.remix.revision,
        fields:Object.fromEntries(Object.entries(remixFields).map(([key,name])=>[key,$('genRemix'+name).value])),
      } : null,
      model_revision:state.remix?.model_revision || null,
      rating_filter: !state.remix && $("genLowRated").checked
        ? {
            threshold: Number($("genRatingMax").value),
            cluster: $("genRatingCluster").value.trim() || null,
            style: $("genRatingStyle").value.trim() || null,
          }
        : null,
    };
    const signature=JSON.stringify(body);
    if(pendingSubmission?.signature!==signature)pendingSubmission={signature,key:Array.from(crypto.getRandomValues(new Uint8Array(16)),n=>n.toString(16).padStart(2,'0')).join('')};
    body.submission_key=pendingSubmission.key;
    if(!state.remix)await save();
    if(body.cloud_review){
      const hosted=await api('/generation/hosted-submit',body);
      pendingSubmission=null;
      const queue=$('genHostedQueue');queue.href=hosted.url;queue.hidden=false;
      $('genConnectionStatus').textContent=`${hosted.queued} takes queued in Cloud Studio${hosted.invalid?' · '+hosted.invalid+' inputs need attention':''}.`;
      toast($('genConnectionStatus').textContent);
      return hosted;
    }
    const result=await api('/generation/submit',body);
    currentSubmission=result.id;pendingSubmission=null;submitting=false;submissionSignature='';
    $('genConnectionStatus').textContent='Submitted · the first checked configurations go straight to workers while the rest are checked.';
    toast('Submitted. Valid configurations join the queue automatically.');
    await refreshSubmissions();
    return result;
  }

  const dashboard=initJobs({root:$('genJobs'),api,toast});
  async function jobs(options){return dashboard.refresh(options);}
  $('genWorker').onchange = guarded(chooseWorker);
  $('genWorkerSettings').onclick = guarded(configureWorkers);
  $('genRefreshWorkers').onclick = guarded(async () => {await reloadWorkers(true); await chooseWorker();});
  $("genBrowse").onclick = guarded(() =>
    browse((path) => {
      $("genRoot").value = path;
      invalidate();
    }),
  );
  $("genScan").onclick = guarded(scan);
  $("genSearch").oninput = paintFiles;
  $("genAlbum").onchange = paintFiles;
  $("genSelectVisible").onclick = () => {
    for (const row of visible()) state.selected.add(row.relative);
    invalidate();
    paintFiles();
  };
  $("genClear").onclick = () => {
    state.selected.clear();
    invalidate();
    paintFiles();
  };
  $("genPreview").onclick = guarded(async () => {
    if ($('genPreview').disabled) return;
    $('genPreview').disabled = true;
    submitting=true;submissionSignature='';$('genPlan').dataset.checking='true';
    $('genConnectionStatus').textContent = 'Submitting generation configuration…';
    try {await submitSelected();} catch (error) {$('genConnectionStatus').textContent = error.message; throw error;} finally {submitting=false;$('genPreview').disabled = false;}
  });
  $("genRefreshJobs").onclick = guarded(jobs);
  $('genOpenQueue').onclick=guarded(async()=>{dashboard.showQueue();await showPanel('queue');});
  $("genRoot").addEventListener("input", clearCatalogue);
  for (const element of $('genSetupPanel').querySelectorAll("input,select,textarea"))
    if (
      ![
        "genSearch",
        "genAlbum",
        "genWorker",
        "genDropErrors",
      ].includes(element.id)
    )
      element.addEventListener("input", invalidate);
  let starting=null;
  return {
    section:()=>root.dataset.generationSection||activePanel,
    async showSection(name){
      const status={queue:'queued',completed:'completed',failed:'failed',cancelled:'cancelled',attention:'attention'}[name];
      if(status){nextQueueStatus=status;await showPanel('queue');}
      else if(['setup','lab','experiments'].includes(name))await showPanel(name);
    },
    async remix(...args){if(starting)await starting;return loadRemix(...args);},
    reloadWorkers,
    close() {
      clearInterval(state.poll);
      clearTimeout(preferenceTimer);
      lab.close();
      for (const audio of root.querySelectorAll('audio')) audio.pause();
    },
    writingChanged(kind) {if(kind==='track')state.catalogueDirty=true;state.templatesDirty=true;invalidate();},
    open() {
      function failure(error){if(!root.hidden)toast(error.message);}
      void (activePanel==='setup'?ratingOptions():activePanel==='lab'?lab.open():jobs()).catch(failure);
      if(!starting&&(!state.loaded||state.catalogueDirty||state.templatesDirty)){
        $('genPreview').disabled=true;
        $('genConnectionStatus').textContent='Loading generation settings…';
        starting=(async()=>{
          if(!state.loaded){
            const [prefs,templates]=await Promise.all([api('/generation/preferences'),api('/generation/templates'),reloadWorkers()]);
            $('genRoot').value=prefs.input_root;state.paths=prefs;purposeNotice();
            restoreControls(prefs.controls);$('genLayout').value=prefs.layout;
            captionPicker.load(templates.templates);
            if(state.workers.some(w=>w.id===prefs.worker_id))$('genWorker').value=prefs.worker_id;
            const worker=state.workers.find(w=>w.id===$('genWorker').value);
            state.resolved=worker||null;refreshChoices();
            $('genConnectionStatus').textContent=worker?workerLabel(worker):'Enabled online workers share this queue.';
            await scan();state.loaded=true;state.catalogueDirty=state.templatesDirty=false;
            if(!prefs.shared_database_ready)toast('Generation needs the shared platform database. Open GBR through _97_app.');
          }else{
            if(state.catalogueDirty){await scan();state.catalogueDirty=false;}
            if(state.templatesDirty){const result=await api('/generation/templates');captionPicker.load(result.templates);state.templatesDirty=false;}
            $('genConnectionStatus').textContent='';
          }
        })().catch(error=>{$('genConnectionStatus').textContent=error.message;failure(error);})
          .finally(()=>{starting=null;$('genPreview').disabled=false;});
      }
      void refreshSubmissions().catch(failure);
      clearInterval(state.poll);
      let ticks = 0;
      let polling = false;
      state.poll = setInterval(async () => {
        ticks++;
        if (root.hidden || document.hidden || polling) return;
        if (activePanel === 'experiments' && ticks % 2) return;
        polling = true;
        try {await refreshSubmissions();if(!['setup','lab'].includes(activePanel))await jobs({background:true});} catch { /* Manual refresh reports errors. */ }
        finally {polling = false;}
      }, 2000);
    },
  };
}
