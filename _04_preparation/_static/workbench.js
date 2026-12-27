const toolPanels=[
 ['sounds','Sounds'],['effects','Effects'],['lyrics','Lyrics'],['release','Artwork & release'],['video','Video'],
 ['queue','Processing'],['versions','Versions'],['details','Track details'],
];

// Keep one editor, transport and playhead. Existing tools are docked below it,
// retaining their state and handlers instead of building competing editors.
export function initWorkbench(root,timeline,{scoped=false,unified=false,onPaneChange=()=>{}}={}){
 const available=unified?toolPanels.map(([key,label])=>[key,key==='release'?'Artwork':label]).concat([['publish','Publish settings']]):toolPanels;
 const panels=scoped?available.filter(([name])=>name!=='video'):available;
 const find=selector=>root.querySelector(selector),editor=find('.song-editor');
 const dock=document.createElement('div');dock.className='workbench-dock';
 const tabs=document.createElement('div');tabs.className='workbench-tabs';tabs.role='tablist';tabs.setAttribute('aria-label','Editor tools');
 const primary=document.createElement('div');primary.className='workbench-primary';primary.setAttribute('role','group');primary.setAttribute('aria-label','Editor mode');
 const groupOf=name=>unified?(['sounds','lyrics','video'].includes(name)?'edit':name==='effects'?'master':['release','details','versions'].includes(name)?'details':'publish'):['sounds','effects','lyrics','video'].includes(name)?'timeline':'track';
 const modes=unified?[['edit','Edit'],['master','Master'],['details','Details'],['publish','Publish']]:[['timeline','Timeline tools'],['track','Track & release']];
 const defaultPane={edit:'lyrics',master:'effects',details:'details',publish:'publish',timeline:'lyrics',track:'details'};
 for(const [mode,label] of modes){
  const b=document.createElement('button');b.type='button';b.dataset.mode=mode;b.textContent=label;primary.append(b);
 }
 const navigation=document.createElement('div');navigation.className='workbench-navigation';navigation.append(primary,tabs);
 const body=document.createElement('div');body.className='workbench-body';
 const content=document.createElement('div');content.className='workbench-content';
 const inspector=find('.song-inspector');inspector.classList.add('workbench-inspector');
 body.append(inspector,content);dock.append(navigation,body);
 const footer=find('.song-render');editor.insertBefore(dock,footer);
 const panelNodes=new Map();
 const flatten=node=>{
  if(node.tagName!=='DETAILS')return node;
  const replacement=document.createElement('section');
  replacement.id=node.id;replacement.className=node.className;
  const title=document.createElement('h3');title.textContent=(node.querySelector(':scope > summary')?.firstChild?.textContent||'').replace(/[·:\s]+$/,'');replacement.append(title);
  for(const status of node.querySelectorAll(':scope > summary [id]'))replacement.append(status);
  for(const child of [...node.childNodes])if(child.nodeName!=='SUMMARY')replacement.append(child);
  node.replaceWith(replacement);return replacement;
 };
 const sources={
  sounds:find('.song-library'),effects:find('[aria-labelledby="prepMasteringHeading"]'),
  lyrics:flatten(find('.song-lyrics')),release:find('.prep-artwork'),video:find('.video-studio'),
  queue:flatten(find('#prepQueue')),versions:flatten(find('.song-versions')),
  details:flatten(find('#prepYamlDetails')),
 };
 if(scoped)sources.video.hidden=true;
 const releaseOptions=find('.prep-complete'),finish=find('#prepComplete'),flag=find('#prepFlagForPublishing');
 const releaseFields=document.createElement('div');releaseFields.className='workbench-release-options';
 releaseOptions.querySelector('h2').remove();
 for(const node of [...releaseOptions.children])if(node!==finish&&node!==flag)releaseFields.append(node);
 if(unified){sources.publish=releaseFields;releaseFields.prepend(find('#prepRetire'));}else sources.release.append(releaseFields);
 releaseOptions.remove();
 const history=flatten(find('#prepHistoryHeading'));sources.queue.append(history);
 for(const [name,label] of panels){
  const tab=document.createElement('button');tab.type='button';tab.id='workbenchTab-'+name;tab.role='tab';
  tab.textContent=label;tab.dataset.pane=name;tab.setAttribute('aria-controls','workbenchPane-'+name);
  const panel=document.createElement('section');panel.id='workbenchPane-'+name;panel.role='tabpanel';
  panel.setAttribute('aria-labelledby',tab.id);panel.append(sources[name]);
  tabs.append(tab);content.append(panel);panelNodes.set(name,panel);
 }
 find('#prepMasteringHeading').textContent='Effects on this timeline';
 const queueHeading=document.createElement('h3');queueHeading.textContent='Processing & workers';
 sources.queue.prepend(queueHeading);
 const workers=document.createElement('section');workers.className='workbench-workers';
 workers.innerHTML='<div class="workbench-worker-heading"><strong>Preparation PCs</strong><button id="prepPairWorker" type="button">Pair another PC</button><button id="prepUnpairWorker" type="button" hidden>Disconnect workers</button></div><p id="prepWorkerStatus" role="status">A paired PC can align songs while this PC generates.</p><div id="prepWorkers"></div><div id="prepPairGuide" hidden><p>On the other PC, pull main and install processing once. For the GTX 1060 use:</p><code>py -3.12 _97_app/run_gbr.py setup-processing --cuda cu126</code><label>Main GBR LAN address<input id="prepWorkerServer" placeholder="http://192.168.1.10:8765"></label><p>Then run this command on that PC. Paste the pairing key at its hidden prompt.</p><pre id="prepWorkerCommand"></pre><label>Pairing key<input id="prepWorkerKey" type="password" readonly autocomplete="off"></label><button id="prepCopyWorkerKey" type="button">Copy key</button><span id="prepWorkerCopyStatus" role="status"></span><p>Keep the worker running when that PC is available. It pauses pickup while its GPU or ComfyUI is busy. Existing workers need a replacement key if you create a new one.</p></div>';
 sources.queue.insertBefore(workers,find('#prepResumeQueue'));
 // Timeline is the primary navigation surface on desktop and mobile.
 const workspace=document.createElement('div');workspace.className='song-workspace';
 const stage=document.createElement('section');stage.className='song-timeline-stage';stage.setAttribute('aria-label','Timeline and word controls');
 editor.insertBefore(workspace,find('.song-preview-row'));
 stage.append(find('.song-preview-row'),find('.song-playback'),find('.song-timeline-tools'),find('.song-touch-tools'),find('.song-canvas-wrap'),find('#songPlayBottom').closest('.song-playback'),dock);
 workspace.append(stage);
 // Word fine-tuning and the persistent tool sections are never disclosures.
 for(const disclosure of [...editor.querySelectorAll('details')])flatten(disclosure);
 footer.querySelector('div').remove();footer.prepend(flag,finish);
 find('.song-bottom').remove();find('.prep-studio').remove();
 find('#prepVisuals').parentElement.hidden=true;
 const heading=find('.song-heading');heading.querySelector('.song-eyebrow').remove();
 heading.querySelector('h2').parentElement.classList.add('workbench-sr');
 const art=document.createElement('button');art.type='button';art.className='workbench-art';
 art.setAttribute('aria-label','Artwork and release settings');art.innerHTML='<img alt="" hidden><span>GBR</span>';
 heading.prepend(art);
 const projectBar=find('.prep-project-bar');projectBar.classList.add('workbench-recording');
 root.insertBefore(projectBar,find('#prepNotice'));
 const pageHeading=find('.prep-page-heading');pageHeading.querySelector('h1').classList.add('workbench-sr');
 heading.append(pageHeading.querySelector('.prep-header-actions'));
 root.insertBefore(heading,find('#prepNotice'));
 // The page title remains for Library mode and screen readers.
 pageHeading.classList.add('workbench-sr');
 // Alignment and utility actions remain available, but not in the timing
 // inspector. Move recording naming to Track details rather than another row.
 const lyricToolbar=sources.lyrics.querySelector('.song-lyric-toolbar');
 const toolsHeading=document.createElement('h3');toolsHeading.textContent='Lyric alignment and editing commands';
 sources.lyrics.prepend(lyricToolbar);sources.lyrics.prepend(toolsHeading);
 const approve=find('#songApprove');footer.insertBefore(approve,find('#songMaster'));
 
 sources.lyrics.insertAdjacentHTML('beforeend','<p class="song-hint">Select a lyric on the timeline to open its word editor. Drag words or their edges to adjust timing. Run alignment, refine timing or edit the selected words here.</p>');
 const form=heading.querySelector('.recording-display-form');if(form)sources.details.prepend(form);
 find('#songFit').textContent='↔';find('#songFit').setAttribute('aria-label','Fit whole song');
 find('#songLyricState').classList.add('workbench-sr');
 const gestures=document.createElement('div');gestures.className='workbench-gestures';gestures.role='group';gestures.setAttribute('aria-label','Selected music effects');
 const gestureSelect=find('#songGesture');gestureSelect.closest('label').hidden=true;
 for(const [mode,label] of [['scratch','Scratch'],['stop','Record stop'],['start','Record start'],['stutter','Stutter'],['reverse','Reverse']]){
  const button=document.createElement('button');button.type='button';button.className='secondary';
  button.textContent=label;button.setAttribute('aria-label','Apply '+label.toLowerCase()+' to selected music');
  button.onclick=()=>{gestureSelect.value=mode;gestureSelect.dispatchEvent(new Event('change',{bubbles:true}));};
  gestures.append(button);
 }
 find('.song-tools').append(gestures);
 sources.sounds.prepend(find('.song-tools'));
 const queueButton=document.createElement('button');queueButton.type='button';queueButton.className='workbench-queue';
 queueButton.textContent='Processing';queueButton.setAttribute('aria-controls','workbenchPane-queue');
 find('.song-timeline-tools').append(queueButton);queueButton.append(find('#prepQueueStatus'));
 const updateArt=()=>{
  const cover=find('#prepCoverImage'),thumb=art.querySelector('img'),url=cover.getAttribute('src');
  thumb.hidden=!url;art.querySelector('span').hidden=Boolean(url);
  if(url&&thumb.getAttribute('src')!==url)thumb.src=url;
 };
 new MutationObserver(updateArt).observe(find('#prepCoverImage'),{attributes:true,attributeFilter:['src']});updateArt();
 const lastPane=new Map();
 const setPane=(name,focus=false)=>{
  if(!panelNodes.has(name))name='lyrics';
  root.dataset.prepPane=name;const mode=groupOf(name);root.dataset.prepMode=mode;lastPane.set(mode,name);
  for(const button of primary.children)button.setAttribute('aria-pressed',String(button.dataset.mode===mode));
  for(const button of tabs.children)button.hidden=groupOf(button.dataset.pane)!==mode;
  for(const tab of tabs.children){
   const active=tab.dataset.pane===name;tab.setAttribute('aria-selected',String(active));tab.tabIndex=active?0:-1;
   panelNodes.get(tab.dataset.pane).hidden=!active;if(active&&focus)tab.focus();
  }
  if(matchMedia('(max-width:1079px)').matches){const tab=[...tabs.children].find(t=>t.dataset.pane===name);if(tab){const n=tabs.getBoundingClientRect(),b=tab.getBoundingClientRect();tabs.scrollLeft+=b.left-n.left-(tabs.clientWidth-b.width)/2;}}
  if(!unified)try{localStorage.setItem('gbr-preparation-pane',name);}catch{}
  onPaneChange(name);
  root.dispatchEvent(new CustomEvent('preppanechange',{detail:name}));
 };
 primary.onclick=event=>{const mode=event.target.closest('button')?.dataset.mode;if(mode)setPane(lastPane.get(mode)||defaultPane[mode]);};
 tabs.onclick=event=>{const tab=event.target.closest('[role=tab]');if(tab)setPane(tab.dataset.pane);};
 tabs.onkeydown=event=>{
  const group=panels.filter(([name])=>groupOf(name)===root.dataset.prepMode);const index=group.findIndex(([name])=>name===root.dataset.prepPane);
  const next={ArrowRight:(index+1)%group.length,ArrowLeft:(index+group.length-1)%group.length,Home:0,End:group.length-1}[event.key];
  if(next!=null){event.preventDefault();setPane(group[next][0],true);}
 };
 art.onclick=()=>setPane('release');queueButton.onclick=()=>setPane('queue');
 root.addEventListener('click',event=>{if(event.target.closest('[data-object="revealEffect"]'))setPane('effects');});
 let initial='lyrics';if(!unified)try{initial=localStorage.getItem('gbr-preparation-pane')||initial;}catch{}
 setPane(initial);root.classList.add('timeline-workbench');
 // Use the real remaining viewport (the local and cloud headers differ).
 const fit=()=>{
  if(root.hidden)return;
  const top=Math.max(0,Math.round(root.getBoundingClientRect().top));
  root.style.setProperty('--prep-viewport-top',top+'px');
 };
 const observer=new ResizeObserver(fit);
 for(const node of [root,document.querySelector('#workspaceHeader'),document.querySelector('.cloud-nav')].filter(Boolean))observer.observe(node);
 new MutationObserver(fit).observe(root,{attributes:true,attributeFilter:['hidden']});
 window.addEventListener('resize',fit);fit();
 // On phones the render/actions strip belongs next to the lower transport,
 // before the long editing dock, rather than below several screens of tools.
 if(unified){const narrow=matchMedia('(max-width:1079px),(max-height:649px)');const placeActions=()=>{if(narrow.matches)stage.insertBefore(footer,dock);else editor.append(footer);};narrow.addEventListener('change',placeActions);placeActions();}
 return {setPane};
}
