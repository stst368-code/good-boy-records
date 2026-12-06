import {captionGroups,captionOpacity,cycleLength,clipTime,expandedPlacements,overlaps,uid} from './video-model.js';
import {uploadCloudFile} from '/static/cloud-controls.js';

const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const clone=value=>structuredClone(value),clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
const stamp=s=>`${Math.floor(s/60)}:${(s%60).toFixed(2).padStart(5,'0')}`;
const artifact=id=>'/api/preparation/artifacts/'+encodeURIComponent(id);

export function initVideoStudio({root,api,toast,getArtwork,getAudio,pauseSong}){
 const sheet=document.createElement('link');sheet.rel='stylesheet';sheet.href=new URL('./video-studio.css',import.meta.url).href;document.head.append(sheet);
 const host=document.createElement('section');host.className='video-studio';host.setAttribute('aria-label','Album artwork video studio');
 host.innerHTML=`
 <header class="video-heading"><div><h2>Video</h2><p>Animate small areas. Keep the whole sleeve.</p></div><div class="video-actions"><span id="videoSaveState" role="status"></span><button id="videoUndo" class="secondary" aria-label="Undo video edit">↶</button><button id="videoRedo" class="secondary" aria-label="Redo video edit">↷</button><button id="videoReload" class="secondary">Reload saved</button><button id="videoSave">Save video project</button></div></header>
 <p id="videoGate" role="status"></p>
 <div id="videoWorkspace" hidden>
  <div class="video-toolbar"><button id="videoDraw" class="secondary" aria-pressed="true">Draw crop zones</button><button id="videoComposite" class="secondary" aria-pressed="false">Composition preview</button><label>ComfyUI worker<select id="videoWorker" aria-label="Video ComfyUI worker"></select></label><button id="videoGenerateAll">Generate pending zones</button><button id="videoResume" class="secondary">Reconnect queue</button></div>
  <div class="video-layout">
   <aside class="video-zones"><h3>Crop zones <span id="videoZoneCount"></span></h3><p class="prep-note">Draw roughly 350 × 350 px, or click for a square. Zones cannot overlap.</p><div id="videoZoneList"></div></aside>
   <div class="video-stage-column">
    <div class="video-stage"><canvas id="videoCropCanvas" width="1254" height="1254" tabindex="0" role="application" aria-label="Artwork crop zones. Draw a rectangle; select and drag zones, or resize their lower right corner. Arrow keys nudge a selected zone."></canvas><canvas id="videoCanvas" width="1920" height="1080" hidden tabindex="0" aria-label="1080p video composition preview. Click to position lyric captions."></canvas></div>
    <p id="videoHint" class="prep-note">Crop coordinates are saved in original artwork pixels.</p>
    <div class="video-transport"><button id="videoPlay" aria-label="Play video composition">▶ Play</button><output id="videoClock">0:00</output><input id="videoSeek" type="range" min="0" max="1" step=".01" value="0" aria-label="Video playhead"><label>Speed<select id="videoSpeed"><option value=".25">0.25×</option><option value=".5">0.5×</option><option value="1" selected>1×</option></select></label><label class="prep-checkbox"><input id="videoLoopSelection" type="checkbox"> Loop selected placement</label></div>
    <div class="video-timeline-tools"><strong>Song timeline</strong><span>Double-click a lane to add a clip. Drag to move; Shift-drag duplicates.</span><label>Zoom<input id="videoZoom" type="range" min="1" max="20" step=".25" value="1"></label></div>
    <canvas id="videoTimeline" height="180" tabindex="0" role="application" aria-label="Video timeline. Drag placements to move them. Double-click a zone lane to add a clip at that time. Delete removes the selected placement."></canvas>
    <input id="videoPan" type="range" min="0" max="0" step=".01" value="0" aria-label="Video timeline view start">
    <div class="video-actions"><button id="videoAdd" class="secondary">Add selected clip at playhead</button><button id="videoRepeatSong" class="secondary">Repeat across song</button><button id="videoDeletePlacement" class="secondary">Delete placement</button></div>
    <div id="videoPlacementFields" class="video-fields" hidden><label>Start / s<input id="videoAt" type="number" min="0" step=".01"></label><label>Repeats<input id="videoRepeats" type="number" min="1" max="1000" step="1"></label><label>Gap / s<input id="videoGap" type="number" min="0" step=".01"></label></div>
   </div>
   <aside class="video-inspector"><h3 id="videoZoneHeading">Select a crop zone</h3><div id="videoZoneFields" hidden>
    <label>Name<input id="videoZoneName" maxlength="100"></label>
    <div class="video-fields">${['x','y','w','h'].map(k=>`<label>${{x:'X',y:'Y',w:'Width',h:'Height'}[k]} / px<input data-zone="${k}" id="videoZone-${k}" type="number" min="${['w','h'].includes(k)?32:0}" step="1"></label>`).join('')}</div>
    <label>Positive prompt<textarea id="videoPrompt" rows="5" maxlength="10000" placeholder="Describe only the movement inside this crop…"></textarea></label>
    <div class="video-fields"><label>Generate / s<input id="videoSeconds" type="number" min="5" max="20" step=".25" value="5"></label><label>Seed<input id="videoSeed" type="number" min="0" max="9007199254740991" step="1"></label></div>
    <p id="videoReviewState" role="status"></p>
    <div class="video-actions"><button id="videoGenerate">Generate clip</button><label class="video-file-button">Import existing clip<input id="videoImport" type="file" accept="video/webm,video/mp4,.webm,.mp4,.mkv"></label><button id="videoDeleteZone" class="secondary">Delete zone</button></div>
    <video id="videoReviewPlayer" controls preload="metadata" hidden></video>
    <div class="video-actions" id="videoReviewActions" hidden><button id="videoApprove">Approve</button><button id="videoReject" class="secondary">Reject → review prompt</button></div>
    <details id="videoEditTools" open><summary>Trim, loop & freeze</summary><p class="prep-note">Trim out unwanted motion. For a seamless return, set a midpoint and play forward then backward.</p>
     <div class="video-fields"><label>Trim start / s<input data-edit="trim_start" type="number" min="0" step=".01"></label><label>Trim end / midpoint<input data-edit="trim_end" type="number" min=".05" step=".01" placeholder="End of clip"></label></div>
     <div class="video-actions"><button id="videoTrimStart" class="secondary">Start at clip playhead</button><button id="videoTrimEnd" class="secondary">End / midpoint here</button></div>
     <label>Loop<select data-edit="loop"><option value="pingpong">Forward → reverse → start</option><option value="forward">Forward repeat</option></select></label>
     <div class="video-fields"><label>Freeze start / s<input data-edit="freeze_start" type="number" min="0" max="30" step=".1"></label><label>Freeze end / s<input data-edit="freeze_end" type="number" min="0" max="30" step=".1"></label></div>
     <label class="prep-checkbox"><input data-edit="hold" type="checkbox"> Hold first / last frame between placements</label>
     <p id="videoCycleLength" class="prep-note"></p>
    </details>
    <details open><summary>Remove edge artifacts & blend</summary><p class="prep-note">Inset pixels from the original crop. The remaining image keeps its exact position.</p>
     <div class="video-fields">${['left','right','top','bottom'].map(k=>`<label>${k} / px<input data-edit="${k}" type="number" min="0" step="1"></label>`).join('')}</div>
     <div class="video-fields"><label>Feather / px<input data-edit="feather" type="number" min="0" max="80" step="1"></label><label>Opacity<input data-edit="opacity" type="number" min="0" max="1" step=".05"></label><label>Blend in/out / s<input data-edit="fade" type="number" min="0" max="3" step=".05"></label></div>
    </details>
    <details><summary>Colour & styling</summary><div class="video-fields"><label>Brightness<input data-edit="brightness" type="number" min="-.5" max=".5" step=".05"></label><label>Contrast<input data-edit="contrast" type="number" min=".25" max="3" step=".05"></label><label>Saturation<input data-edit="saturation" type="number" min="0" max="3" step=".05"></label></div><div class="video-actions"><button data-video-look="neutral" class="secondary">Neutral</button><button data-video-look="mono" class="secondary">Monochrome</button><button data-video-look="vivid" class="secondary">Vivid</button><button data-video-look="muted" class="secondary">Muted</button></div></details>
   </div></aside>
  </div>
  <details class="video-captions" open><summary>Lyric captions</summary><div class="video-caption-settings">
   <label class="prep-checkbox"><input data-caption="enabled" type="checkbox" checked> Burn lyrics into video</label>
   <label>Font<select data-caption="font" id="videoFont"></select></label><label>Size / px<input data-caption="size" type="number" min="12" max="160" step="1"></label>
   <label>Text<input data-caption="color" type="color"></label><label>Highlight<input data-caption="highlight" type="color"></label><label>Outline<input data-caption="outline" type="color"></label>
   <label>Words per phrase<input data-caption="words" type="number" min="1" max="16" step="1"></label><label>Highlight<select data-caption="mode"><option value="word">Current word / word part</option><option value="sweep">Progressive fill</option></select></label>
   <label>X / %<input data-caption="x" type="number" min="0" max="100" step=".1"></label><label>Y / %<input data-caption="y" type="number" min="0" max="100" step=".1"></label><label class="prep-checkbox"><input data-caption="background" type="checkbox"> Caption background</label>
  </div><p class="prep-note">Click the composition preview to position captions. Saved word-part timings are used for emphasis.</p></details>
  <footer class="video-export"><div class="video-actions"><button id="videoRender">Render 1080p MP4</button><button id="videoRenderPreview" class="secondary">Render 10s from playhead</button><button id="videoExportClip" class="secondary">Export edited clip · WebM</button><label>Frame rate<select id="videoFps"><option>24</option><option>25</option><option>30</option><option>60</option></select></label><a id="videoManifest">Download project / crop map</a></div><p class="prep-note">Approve or delete every crop zone to unlock exports. Finished files stay with the recording.</p><div id="videoDownloads" class="video-actions"></div></footer>
  <section class="video-jobs"><h3>Video queue & renders</h3><div id="videoJobs"></div><video id="videoRenderedPlayer" controls preload="none" hidden></video></section>
 </div>`;
 root.querySelector('#prepWorkspace').append(host);
 const q=id=>host.querySelector('#'+id),crop=q('videoCropCanvas'),canvas=q('videoCanvas'),timeline=q('videoTimeline');
 let gid='',data=null,doc=null,selected='',placement='',dirty=false,drawing=true,composition=false,loadedKey='',request=0,busy=false,undo=[],redo=[],frame=0,poll=0,drag=null,previewRect=null,viewStart=0,viewSpan=1,groups=[];
 const audio=new Audio();audio.preload='metadata';const image=new Image(),videos=new Map(),patches=new Map();
 const current=()=>doc?.zones.find(z=>z.id===selected),chosen=()=>doc?.timeline.find(p=>p.id===placement);
 const endpoint=suffix=>`/preparation/projects/${encodeURIComponent(gid)}/video${suffix||''}`;
 const active=()=>!root.hidden&&root.dataset.prepPane==='video';
 const time=()=>Number.isFinite(audio.currentTime)?audio.currentTime:0;
 const media=z=>data?.jobs.find(j=>j.id===z?.clip_task_id&&j.status==='done')?.artifacts.find(a=>a.kind==='video_clip');
 const duration=z=>Number(videos.get(z?.id)?.duration)||Number(data?.jobs.find(j=>j.id===z?.clip_task_id)?.telemetry?.video_duration)||z?.seconds||5;
 const clipDurations=()=>Object.fromEntries((doc?.zones||[]).map(z=>[z.id,duration(z)]));
 function report(error){toast(error.message||String(error));}
 const guard=fn=>async()=>{if(busy)return;busy=true;buttons();try{await fn();}catch(error){report(error);}finally{busy=false;buttons();}};
 function cache(){if(!gid||!doc)return;try{localStorage.setItem('gbr-video-draft:'+gid,JSON.stringify({revision_id:data?.revision_id,project:doc,dirty}));}catch{}}
 function state(){q('videoSaveState').textContent=dirty?'Unsaved video edits':data?.revision_id?'Video project saved':'Choose crop zones';q('videoUndo').disabled=!undo.length;q('videoRedo').disabled=!redo.length;buttons();}
 function buttons(){
  const eligible=Boolean(data?.eligible),all=eligible&&doc?.zones.every(z=>z.review==='approved'&&media(z));
  for(const id of ['videoSave','videoGenerateAll','videoGenerate','videoImport','videoApprove','videoReject'])q(id).disabled=busy||!eligible;
  for(const id of ['videoRender','videoRenderPreview','videoExportClip'])q(id).disabled=busy||!all||!data?.options.ffmpeg||id==='videoExportClip'&&!current();
  q('videoGenerateAll').disabled||=!doc?.zones.some(z=>z.review==='pending')||!q('videoWorker').value;
  q('videoGenerate').disabled||=!current()||!q('videoWorker').value;
  q('videoAdd').disabled=q('videoRepeatSong').disabled=!current()||current().review!=='approved'||!media(current());
  q('videoSave').disabled||=!doc;
 }
 function mutate(fn,redraw=true){
  if(!doc)return;const before=clone(doc);fn();
  if(JSON.stringify(before)===JSON.stringify(doc))return;
  undo.push(before);if(undo.length>80)undo.shift();redo=[];dirty=true;groups=captionGroups(data.context?.words||[],doc.captions.words);cache();state();
  if(redraw)paint();
 }
 function history(back){const from=back?undo:redo,to=back?redo:undo;if(!from.length)return;to.push(clone(doc));doc=from.pop();dirty=true;cache();paint();state();}
 q('videoUndo').onclick=()=>history(true);q('videoRedo').onclick=()=>history(false);
 function stop(){audio.pause();q('videoPlay').textContent='▶ Play';cancelAnimationFrame(frame);frame=0;}
 function cleanupVideos(){for(const video of videos.values()){video.pause();video.removeAttribute('src');video.load();}videos.clear();patches.clear();}
 function accept(value,restore=false){
  data=value;doc=clone(value.project);dirty=false;
  if(restore){try{const draft=JSON.parse(localStorage.getItem('gbr-video-draft:'+gid)||'null');if(draft?.dirty&&draft.revision_id===value.revision_id){doc=draft.project;dirty=true;}}catch{}}
  if(!doc.zones.some(z=>z.id===selected))selected=doc.zones[0]?.id||'';
  if(!doc.timeline.some(p=>p.id===placement))placement='';
  q('videoGate').textContent=value.reason|| (value.stale?'Audio, lyrics or artwork changed. Save this project to use the current recording.':!value.options.workers.length?'Add or enable a desktop ComfyUI worker in Settings to generate clips. Existing clips can still be imported.':!value.options.ffmpeg?'Install FFmpeg and FFprobe on this PC to render or import video.':'');
  q('videoWorkspace').hidden=!value.eligible;
  q('videoGate').classList.toggle('video-error',!value.eligible||value.stale);
  const oldWorker=q('videoWorker').value;q('videoWorker').replaceChildren(...(value.options.workers.length?value.options.workers.map(w=>new Option(w.name,w.id)):[new Option('Configure in Settings','')]));
  if(value.options.workers.some(w=>w.id===oldWorker))q('videoWorker').value=oldWorker;
  q('videoFont').replaceChildren(...value.options.fonts.map(f=>new Option(f,f)));
  if(value.context){
   crop.width=value.context.artwork_width;crop.height=value.context.artwork_height;
   const url=artifact(value.context.artwork_id);if(image.getAttribute('src')!==url)image.src=url;
   const source='/api/preparation/audio/'+encodeURIComponent(gid)+(value.context.input_artifact_id?'?'+new URLSearchParams({artifact:value.context.input_artifact_id}):'');
   if(audio.getAttribute('src')!==source){stop();audio.src=source;}
   q('videoSeek').max=value.context.duration;viewSpan=value.context.duration/Number(q('videoZoom').value);
  }
  q('videoManifest').href='/api'+endpoint('/manifest');q('videoManifest').hidden=!value.revision_id;
  groups=captionGroups(value.context?.words||[],doc.captions.words);syncVideos();paint();state();cache();
 }
 async function load(force=false){
  if(!gid)return;const ticket=++request,id=gid;
  const params=new URLSearchParams({artifact:getAudio()||'',artwork:getArtwork()||''});
  const value=await api(endpoint()+'?'+params);
  if(ticket!==request||id!==gid)return;
  if(!force&&dirty&&doc){const draft=doc,parent=data?.revision_id;accept({...value,project:draft,revision_id:parent});dirty=true;cache();state();return;}
  accept(value,!force);
 }
 async function save(){
  if(!data?.eligible)throw Error(data?.reason||'Complete the song, lyric alignment and artwork first');
  const ticket=request,id=gid;
  const value=await api(endpoint(),{parent_revision_id:data.revision_id,input_artifact_id:data.context.input_artifact_id||null,artwork_id:data.context.artwork_id,project:doc});
  if(ticket!==request||id!==gid)return;accept(value);
 }
 q('videoSave').onclick=guard(save);q('videoReload').onclick=guard(()=>load(true));
 image.onload=()=>{drawCrop();drawComposition();};
 function syncVideos(){
  const alive=new Set();
  for(const z of doc.zones){const item=media(z);if(!item)continue;alive.add(z.id);let video=videos.get(z.id);
   if(video?.dataset.artifact===item.id)continue;
   if(video){video.pause();video.removeAttribute('src');video.load();}
   video=document.createElement('video');video.muted=true;video.preload='metadata';video.playsInline=true;video.dataset.artifact=item.id;video.src=artifact(item.id);
   video.onloadedmetadata=()=>{if(selected===z.id)inspect();drawComposition();drawTimeline();};video.onseeked=drawComposition;videos.set(z.id,video);
  }
  for(const [id,v] of videos)if(!alive.has(id)){v.removeAttribute('src');v.load();videos.delete(id);}
 }
 function paint(){
  q('videoZoneCount').textContent=String(doc.zones.length);
  q('videoZoneList').innerHTML=doc.zones.map((z,i)=>{const job=data.jobs.find(j=>j.id===z.clip_task_id);return `<button class="video-zone ${z.id===selected?'selected':''}" data-select-zone="${esc(z.id)}"><strong>${i+1}. ${esc(z.name)}</strong><span>${z.w} × ${z.h} · ${esc(job&&job.status!=='done'?job.status:z.review)}</span></button>`;}).join('')||'<p class="prep-note">Select areas in the artwork to begin.</p>';
  inspect();captionFields();paintJobs();drawCrop();drawComposition();drawTimeline();buttons();
 }
 function inspect(){
  const z=current(),p=chosen();q('videoZoneFields').hidden=!z;q('videoPlacementFields').hidden=!p;
  q('videoZoneHeading').textContent=z?z.name:'Select a crop zone';
  if(p)for(const [id,key] of [['videoAt','at'],['videoRepeats','repeats'],['videoGap','gap']])q(id).value=p[key];
  if(!z){q('videoReviewPlayer').pause();return;}
  q('videoZoneName').value=z.name;q('videoPrompt').value=z.prompt;q('videoSeconds').value=z.seconds;q('videoSeed').value=z.seed;
  for(const input of host.querySelectorAll('[data-zone]'))input.value=z[input.dataset.zone];
  for(const input of host.querySelectorAll('[data-edit]')){const value=z.edit[input.dataset.edit];if(input.type==='checkbox')input.checked=value;else input.value=value??'';}
  const job=data.jobs.find(j=>j.id===z.clip_task_id),item=media(z),player=q('videoReviewPlayer');
  player.hidden=!item;q('videoReviewActions').hidden=!item;
  if(item&&player.dataset.artifact!==item.id){player.src=artifact(item.id);player.dataset.artifact=item.id;}
  if(!item){player.pause();player.removeAttribute('src');delete player.dataset.artifact;}
  q('videoReviewState').textContent=job&&job.status!=='done'?`${job.status}: ${job.error||job.telemetry.phase||'Queued'}`:z.review==='rejected'?'Rejected. Review the prompt, then queue a new attempt.':item?z.review==='approved'?'Approved':'Ready for review':'Prompt needed before generation';
  q('videoGenerate').textContent=z.review==='rejected'?'Queue reviewed prompt':item?'Regenerate clip':'Generate clip';
  q('videoCycleLength').textContent=item?`Edited cycle: ${cycleLength(z,duration(z)).toFixed(2)}s. Crop: ${z.w-z.edit.left-z.edit.right} × ${z.h-z.edit.top-z.edit.bottom}px.`:'';
 }
 function captionFields(){for(const input of host.querySelectorAll('[data-caption]')){const value=doc.captions[input.dataset.caption];if(input.type==='checkbox')input.checked=value;else input.value=value;}q('videoFps').value=doc.fps;}
 function selectZone(id){selected=id;placement='';paint();}
 q('videoZoneList').onclick=event=>{const button=event.target.closest('[data-select-zone]');if(button)selectZone(button.dataset.selectZone);};
 function setView(comp){composition=comp;crop.hidden=comp;canvas.hidden=!comp;q('videoDraw').setAttribute('aria-pressed',String(!comp));q('videoComposite').setAttribute('aria-pressed',String(comp));q('videoHint').textContent=comp?'Click to position captions. Preview includes trims, reverse loops, edge cropping and frozen gaps.':'Draw a new area. Select a zone to drag it; use the lower right corner to resize. Zones cannot overlap.';drawComposition();drawCrop();}
 q('videoDraw').onclick=()=>{drawing=true;setView(false);};q('videoComposite').onclick=()=>{drawing=false;setView(true);};
 function cropPoint(event){const r=crop.getBoundingClientRect();return {x:Math.round(clamp((event.clientX-r.left)/r.width*crop.width,0,crop.width)),y:Math.round(clamp((event.clientY-r.top)/r.height*crop.height,0,crop.height))};}
 function validZone(z){return z.w>=32&&z.h>=32&&z.x>=0&&z.y>=0&&z.x+z.w<=crop.width&&z.y+z.h<=crop.height&&!doc.zones.some(other=>other.id!==z.id&&overlaps(other,z));}
 function drawCrop(){
  if(!doc||!image.complete||!image.naturalWidth)return;const ctx=crop.getContext('2d');ctx.clearRect(0,0,crop.width,crop.height);ctx.drawImage(image,0,0,crop.width,crop.height);
  const scale=crop.width/Math.max(1,crop.clientWidth),line=2*scale;
  for(const [index,z] of doc.zones.entries()){
   ctx.fillStyle=z.id===selected?'#edbe7030':'#00000018';ctx.fillRect(z.x,z.y,z.w,z.h);ctx.strokeStyle=z.id===selected?'#eebf70':z.review==='approved'?'#80c19b':'#eee6d5';ctx.lineWidth=line;ctx.strokeRect(z.x,z.y,z.w,z.h);
   ctx.font=`bold ${13*scale}px sans-serif`;ctx.fillStyle='#151515d9';ctx.fillRect(z.x,z.y,Math.min(z.w,180*scale),22*scale);ctx.fillStyle='#fff';ctx.fillText(`${index+1} · ${z.w}×${z.h}`,z.x+5*scale,z.y+16*scale);
   if(z.id===selected){ctx.fillStyle='#eebf70';ctx.fillRect(z.x+z.w-10*scale,z.y+z.h-10*scale,10*scale,10*scale);}
  }
  if(previewRect){ctx.strokeStyle=validZone(previewRect)?'#eebf70':'#fa6d6d';ctx.lineWidth=line;ctx.setLineDash([6*scale]);ctx.strokeRect(previewRect.x,previewRect.y,previewRect.w,previewRect.h);ctx.setLineDash([]);}
 }
 crop.onpointerdown=event=>{
  if(!doc||event.button!==0)return;crop.focus();const point=cropPoint(event),z=[...doc.zones].reverse().find(z=>point.x>=z.x&&point.x<=z.x+z.w&&point.y>=z.y&&point.y<=z.y+z.h);
  if(z){selected=z.id;drawing=false;const handle=16*crop.width/Math.max(1,crop.clientWidth);drag={kind:point.x>z.x+z.w-handle&&point.y>z.y+z.h-handle?'resize':'move',point,original:clone(z)};paint();}
  else{drawing=true;drag={kind:'new',point};previewRect={id:uid(),x:point.x,y:point.y,w:0,h:0};}
  crop.setPointerCapture(event.pointerId);
 };
 crop.onpointermove=event=>{
  if(!drag)return;const p=cropPoint(event),dx=p.x-drag.point.x,dy=p.y-drag.point.y;
  if(drag.kind==='new')previewRect={...previewRect,x:Math.min(p.x,drag.point.x),y:Math.min(p.y,drag.point.y),w:Math.abs(dx),h:Math.abs(dy)};
  else{const z=drag.original;previewRect={...z,...(drag.kind==='move'?{x:clamp(z.x+dx,0,crop.width-z.w),y:clamp(z.y+dy,0,crop.height-z.h)}:{w:clamp(z.w+dx,32,crop.width-z.x),h:clamp(z.h+dy,32,crop.height-z.y)})};}
  drawCrop();
 };
 function finishCrop(){
  if(!drag)return;const gesture=drag;drag=null;let rect=previewRect;
  if(gesture.kind==='new'&&(!rect||rect.w<8&&rect.h<8))rect={id:uid(),x:Math.min(gesture.point.x,crop.width-350),y:Math.min(gesture.point.y,crop.height-350),w:Math.min(350,crop.width),h:Math.min(350,crop.height)};
  previewRect=null;
  if(!rect){drawCrop();return;}
  if(!validZone(rect)){toast('Keep zones at least 32px, inside the artwork, without overlapping.');drawCrop();return;}
  if(gesture.kind==='new')mutate(()=>{selected=rect.id;doc.zones.push({...rect,name:'Zone '+(doc.zones.length+1),prompt:'',seconds:5,seed:Math.floor(Math.random()*2**48),review:'pending',clip_task_id:null,edit:{trim_start:0,trim_end:null,loop:'pingpong',freeze_start:0,freeze_end:0,hold:true,left:0,right:0,top:0,bottom:0,feather:6,opacity:1,brightness:0,contrast:1,saturation:1,fade:.15}});});
  else mutate(()=>Object.assign(current(),{x:rect.x,y:rect.y,w:rect.w,h:rect.h}));
 }
 crop.onpointerup=finishCrop;crop.onpointercancel=()=>{drag=null;previewRect=null;drawCrop();};
 crop.onkeydown=event=>{const z=current();if(!z)return;const delta={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]}[event.key];if(delta){event.preventDefault();const n=event.shiftKey?10:1,changed={...z,x:z.x+delta[0]*n,y:z.y+delta[1]*n};if(validZone(changed))mutate(()=>Object.assign(z,changed));}};
 q('videoZoneName').onchange=()=>mutate(()=>current().name=q('videoZoneName').value);
 q('videoPrompt').oninput=()=>mutate(()=>current().prompt=q('videoPrompt').value,false);
 for(const [id,key] of [['videoSeconds','seconds'],['videoSeed','seed']])q(id).onchange=()=>mutate(()=>current()[key]=Number(q(id).value));
 for(const input of host.querySelectorAll('[data-zone]'))input.onchange=()=>{const z=current(),changed={...z,[input.dataset.zone]:Number(input.value)};if(validZone(changed))mutate(()=>Object.assign(z,changed));else{toast('Crop zones cannot overlap or extend outside the artwork.');inspect();}};
 for(const input of host.querySelectorAll('[data-edit]'))input.onchange=()=>mutate(()=>current().edit[input.dataset.edit]=input.type==='checkbox'?input.checked:input.tagName==='SELECT'?input.value:input.value===''&&input.dataset.edit==='trim_end'?null:Number(input.value));
 q('videoTrimStart').onclick=()=>mutate(()=>current().edit.trim_start=Number(q('videoReviewPlayer').currentTime.toFixed(2)));
 q('videoTrimEnd').onclick=()=>mutate(()=>current().edit.trim_end=Number(q('videoReviewPlayer').currentTime.toFixed(2)));
 for(const button of host.querySelectorAll('[data-video-look]'))button.onclick=()=>mutate(()=>Object.assign(current().edit,({neutral:{brightness:0,contrast:1,saturation:1},mono:{brightness:0,contrast:1.1,saturation:0},vivid:{brightness:0,contrast:1.15,saturation:1.3},muted:{brightness:0,contrast:.95,saturation:.6}})[button.dataset.videoLook]));
 for(const input of host.querySelectorAll('[data-caption]'))input.onchange=()=>mutate(()=>{doc.captions[input.dataset.caption]=input.type==='checkbox'?input.checked:['number','range'].includes(input.type)?Number(input.value):input.value;});
 canvas.onclick=event=>{const r=canvas.getBoundingClientRect();mutate(()=>{doc.captions.x=Number(clamp((event.clientX-r.left)/r.width*100,0,100).toFixed(1));doc.captions.y=Number(clamp((event.clientY-r.top)/r.height*100,0,100).toFixed(1));});};
 q('videoFps').onchange=()=>mutate(()=>doc.fps=Number(q('videoFps').value));
 q('videoDeleteZone').onclick=guard(async()=>{const z=current(),id=gid,ticket=request;if(!z)return;const job=data.jobs.find(j=>j.id===z.clip_task_id);if(job&&['queued','running'].includes(job.status))await api(endpoint('/tasks/'+job.id+'/cancel'),{});if(id!==gid||ticket!==request)return;mutate(()=>{doc.zones=doc.zones.filter(x=>x.id!==z.id);doc.timeline=doc.timeline.filter(p=>p.zone_id!==z.id);selected=doc.zones[0]?.id||'';});});
 async function generate(ids){const id=gid,ticket=request,worker=q('videoWorker').value;await save();if(id!==gid||ticket!==request)return;const value=await api(endpoint('/generate'),{zone_ids:ids,worker_id:worker,prompt_reviewed:true});if(id===gid&&ticket===request)accept(value);}
 q('videoGenerate').onclick=guard(()=>generate([selected]));q('videoGenerateAll').onclick=guard(async()=>{const id=gid,ticket=request;await save();if(id!==gid||ticket!==request)return;await generate(doc.zones.filter(z=>z.review==='pending'&&!data.jobs.some(j=>j.id===z.clip_task_id&&['queued','running'].includes(j.status))).map(z=>z.id));});
 q('videoResume').onclick=guard(async()=>{await api(endpoint('/resume'),{});await load();});
 async function review(approved){const ticket=request,id=gid,zone=selected;await save();if(id!==gid||ticket!==request)return;const value=await api(endpoint('/zones/'+encodeURIComponent(zone)+'/review'),{approved});if(id===gid&&ticket===request)accept(value);}
 q('videoApprove').onclick=guard(()=>review(true));q('videoReject').onclick=guard(()=>review(false));
 q('videoImport').onchange=guard(async()=>{const file=q('videoImport').files[0],id=gid,ticket=request,zone=selected;if(!file)return;if(file.size>128*1024**2)throw Error('Import a video up to 128 MiB');await save();if(id!==gid||ticket!==request)return;let value;if(data.options.cloud){const uploaded=await uploadCloudFile(file);value=await api(endpoint('/zones/'+encodeURIComponent(zone)+'/import'),{sha256:uploaded.sha256});}else{const response=await fetch('/api'+endpoint('/zones/'+encodeURIComponent(zone)+'/import'),{method:'POST',headers:{'X-GBR-Request':'1','Content-Type':'application/octet-stream'},body:file});value=await response.json();if(!response.ok)throw Error(value.detail||'Could not import video');}if(id===gid&&ticket===request){q('videoImport').value='';accept(value);}});
 function add(at,repeat=false){const z=current();if(!z||z.review!=='approved')throw Error('Approve this clip before adding it to the timeline');const n=cycleLength(z,duration(z));mutate(()=>{placement=uid();if(repeat)doc.timeline=doc.timeline.filter(p=>p.zone_id!==z.id);doc.timeline.push({id:placement,zone_id:z.id,at:repeat?0:at,repeats:repeat?Math.ceil(data.context.duration/n):1,gap:0});});setView(true);}
 q('videoAdd').onclick=()=>{try{add(time());}catch(e){report(e);}};q('videoRepeatSong').onclick=()=>{try{add(0,true);}catch(e){report(e);}};
 q('videoDeletePlacement').onclick=()=>mutate(()=>{doc.timeline=doc.timeline.filter(p=>p.id!==placement);placement='';});
 for(const [id,key] of [['videoAt','at'],['videoRepeats','repeats'],['videoGap','gap']])q(id).onchange=()=>mutate(()=>{if(chosen())chosen()[key]=Number(q(id).value);});
 function timelineSize(){const ratio=devicePixelRatio||1,w=Math.max(300,timeline.clientWidth),h=34+Math.max(1,doc?.zones.length||0)*38;if(timeline.width!==Math.round(w*ratio)||timeline.height!==Math.round(h*ratio)){timeline.width=Math.round(w*ratio);timeline.height=Math.round(h*ratio);timeline.style.height=h+'px';}return {w,h,ratio};}
 function drawTimeline(){
  if(!doc||!data?.context||!active())return;const {w,h,ratio}=timelineSize(),ctx=timeline.getContext('2d'),label=100;ctx.setTransform(ratio,0,0,ratio,0,0);ctx.fillStyle='#15191e';ctx.fillRect(0,0,w,h);
  const x=t=>label+(t-viewStart)/viewSpan*(w-label),step=Math.max(1,Math.ceil(viewSpan/8));ctx.font='11px sans-serif';
  for(let t=Math.ceil(viewStart/step)*step;t<viewStart+viewSpan;t+=step){ctx.strokeStyle='#343942';ctx.beginPath();ctx.moveTo(x(t),0);ctx.lineTo(x(t),h);ctx.stroke();ctx.fillStyle='#aaa';ctx.fillText(stamp(t),x(t)+4,14);}
  doc.zones.forEach((z,i)=>{const y=29+i*38;ctx.fillStyle='#20252c';ctx.fillRect(0,y,100,36);ctx.fillStyle='#e8dfce';ctx.fillText(z.name.slice(0,14),6,y+22);});
  for(const p of doc.timeline){const index=doc.zones.findIndex(z=>z.id===p.zone_id),z=doc.zones[index];if(!z)continue;const seconds=cycleLength(z,duration(z)),total=p.repeats*seconds+(p.repeats-1)*p.gap,left=Math.max(100,x(p.at)),right=Math.min(w,x(p.at+total));if(right<=left)continue;const y=32+index*38;ctx.fillStyle=p.id===placement?'#b47d3b':'#426d68';ctx.fillRect(left,y,right-left,29);ctx.strokeStyle='#eebf70';if(p.id===placement)ctx.strokeRect(left,y,right-left,29);ctx.fillStyle='#fff';ctx.fillText(`${p.repeats}× ${seconds.toFixed(1)}s`,left+5,y+19);}
  const px=x(time());if(px>=100&&px<=w){ctx.strokeStyle='#f2cb83';ctx.beginPath();ctx.moveTo(px,0);ctx.lineTo(px,h);ctx.stroke();}
 }
 function timelinePoint(event){const r=timeline.getBoundingClientRect();return {at:clamp(viewStart+(event.clientX-r.left-100)/Math.max(1,r.width-100)*viewSpan,0,data.context.duration),lane:Math.floor((event.clientY-r.top-29)/38),y:event.clientY-r.top};}
 timeline.onpointerdown=event=>{if(!doc||!data.context)return;timeline.focus();const p=timelinePoint(event);if(p.y<29){audio.currentTime=p.at;drawComposition();drawTimeline();return;}const z=doc.zones[p.lane];if(!z)return;selected=z.id;const hit=[...doc.timeline].reverse().find(v=>v.zone_id===z.id&&p.at>=v.at&&p.at<=v.at+v.repeats*cycleLength(z,duration(z))+(v.repeats-1)*v.gap);placement=hit?.id||'';if(hit){drag={kind:'placement',id:hit.id,at:p.at,original:clone(hit),duplicate:event.shiftKey,before:clone(doc)};timeline.setPointerCapture(event.pointerId);}inspect();drawTimeline();};
 timeline.onpointermove=event=>{if(drag?.kind!=='placement')return;const point=timelinePoint(event),item=chosen();if(item){item.at=Number(clamp(drag.original.at+point.at-drag.at,0,data.context.duration).toFixed(2));drawTimeline();}};
 timeline.onpointerup=()=>{if(drag?.kind!=='placement')return;const gesture=drag;drag=null;const moved=chosen()?.at;if(moved===gesture.original.at)return;doc=gesture.before;mutate(()=>{if(gesture.duplicate){const p={...gesture.original,id:uid(),at:moved};doc.timeline.push(p);placement=p.id;}else doc.timeline.find(p=>p.id===gesture.id).at=moved;});};
 timeline.onpointercancel=()=>{if(drag?.kind==='placement')doc=drag.before;drag=null;drawTimeline();};
 timeline.ondblclick=event=>{const p=timelinePoint(event),z=doc.zones[p.lane];if(z){selected=z.id;try{add(p.at);}catch(e){report(e);}}};
 timeline.onkeydown=event=>{if(['Delete','Backspace'].includes(event.key)){event.preventDefault();q('videoDeletePlacement').click();}};
 function zoom(){viewSpan=(data?.context?.duration||1)/Number(q('videoZoom').value);q('videoPan').max=Math.max(0,(data?.context?.duration||1)-viewSpan);viewStart=Math.min(viewStart,Number(q('videoPan').max));q('videoPan').value=viewStart;drawTimeline();}
 q('videoZoom').oninput=zoom;q('videoPan').oninput=()=>{viewStart=Number(q('videoPan').value);drawTimeline();};
 function seek(){audio.currentTime=Number(q('videoSeek').value);q('videoClock').textContent=`${stamp(time())} / ${stamp(data?.context?.duration||0)}`;drawComposition();drawTimeline();}q('videoSeek').oninput=seek;
 q('videoSpeed').onchange=()=>{audio.playbackRate=Number(q('videoSpeed').value);};
 q('videoPlay').onclick=async()=>{if(audio.paused){pauseSong();setView(true);try{await audio.play();q('videoPlay').textContent='❚❚ Pause';tick();}catch(e){report(e);}}else stop();};audio.onended=stop;
 document.addEventListener('visibilitychange',()=>{if(!document.hidden&&active()&&!audio.paused)tick();});
 let lastVideoFrame=0,stageOnscreen=true,timelineOnscreen=true;
 const visibility=new IntersectionObserver(entries=>{for(const e of entries){if(e.target===canvas)stageOnscreen=e.isIntersecting;else timelineOnscreen=e.isIntersecting;}if(stageOnscreen)drawComposition();if(timelineOnscreen)drawTimeline();});visibility.observe(canvas);visibility.observe(timeline);
 function tick(now=performance.now()){cancelAnimationFrame(frame);frame=0;if(!active()||document.hidden){frame=0;return;}if(matchMedia('(max-width:1079px)').matches&&now-lastVideoFrame<33){if(!audio.paused)frame=requestAnimationFrame(tick);return;}lastVideoFrame=now;if(q('videoLoopSelection').checked&&chosen()){const p=chosen(),z=doc.zones.find(z=>z.id===p.zone_id),length=p.repeats*cycleLength(z,duration(z))+(p.repeats-1)*p.gap;if(time()>p.at+length||time()<p.at)audio.currentTime=p.at;}q('videoSeek').value=time();q('videoClock').textContent=`${stamp(time())} / ${stamp(data?.context?.duration||0)}`;if(stageOnscreen)drawComposition();if(timelineOnscreen)drawTimeline();if(!audio.paused)frame=requestAnimationFrame(tick);}
 function drawComposition(){
  if(!doc||!image.complete||!image.naturalWidth||!active())return;const ctx=canvas.getContext('2d');ctx.fillStyle='#000';ctx.fillRect(0,0,1920,1080);const scale=Math.min(1920/image.naturalWidth,1080/image.naturalHeight),ox=(1920-image.naturalWidth*scale)/2,oy=(1080-image.naturalHeight*scale)/2;ctx.drawImage(image,ox,oy,image.naturalWidth*scale,image.naturalHeight*scale);
  const t=time(),all=expandedPlacements(doc,clipDurations(),data?.context?.duration||1);
  for(const z of doc.zones){const video=videos.get(z.id);if(!video||video.readyState<2)continue;const schedule=all.filter(p=>p.zone_id===z.id);if(!schedule.length)continue;const slot=schedule.find(p=>t>=p.at&&t<p.end),e=z.edit;
   if(!slot&&!e.hold)continue;let local=0;
   if(slot)local=clipTime(z,duration(z),t-slot.at);else if(schedule.some(p=>p.end<=t))local=e.loop==='pingpong'?e.trim_start:(e.trim_end??duration(z))-1/16;else local=e.trim_start;
   local=clamp(local,0,Math.max(0,duration(z)-.001));if(!video.seeking&&Math.abs(video.currentTime-local)>.025)video.currentTime=local;
   const w=z.w-e.left-e.right,h=z.h-e.top-e.bottom,x=ox+(z.x+e.left)*scale,y=oy+(z.y+e.top)*scale,sw=w*scale,sh=h*scale;
   if(w<=0||h<=0)continue;ctx.save();ctx.globalAlpha=e.opacity*(slot&&!e.hold&&e.fade?clamp(Math.min((t-slot.at)/e.fade,(slot.end-t)/e.fade),0,1):1);ctx.filter=`brightness(${1+e.brightness}) contrast(${e.contrast}) saturate(${e.saturation})`;
   // Feather in an isolated small canvas so neighbouring artwork stays intact.
   let patch=patches.get(z.id);if(!patch){patch=document.createElement('canvas');patches.set(z.id,patch);}if(patch.width!==Math.round(sw)||patch.height!==Math.round(sh)){patch.width=Math.round(sw);patch.height=Math.round(sh);}const pc=patch.getContext('2d');pc.clearRect(0,0,patch.width,patch.height);pc.drawImage(video,e.left/z.w*video.videoWidth,e.top/z.h*video.videoHeight,w/z.w*video.videoWidth,h/z.h*video.videoHeight,0,0,patch.width,patch.height);
   if(e.feather){const f=Math.min(e.feather*scale,sw/2,sh/2);pc.globalCompositeOperation='destination-in';for(const vertical of [false,true]){const gradient=pc.createLinearGradient(0,0,vertical?0:sw,vertical?sh:0);gradient.addColorStop(0,'transparent');gradient.addColorStop(f/(vertical?sh:sw),'#fff');gradient.addColorStop(1-f/(vertical?sh:sw),'#fff');gradient.addColorStop(1,'transparent');pc.fillStyle=gradient;pc.fillRect(0,0,sw,sh);}pc.globalCompositeOperation='source-over';}
   ctx.drawImage(patch,x,y,sw,sh);ctx.restore();
  }
  drawCaptions(ctx,t);
 }
 function drawCaptions(ctx,t){
  const s=doc.captions;if(!s.enabled)return;const group=groups.find((g,i)=>t>=g[0].start&&t<(groups[i+1]?.[0].start??g.at(-1).end+.35));if(!group)return;
  ctx.save();ctx.globalAlpha=captionOpacity(data.context.words,t);ctx.font=`bold ${s.size}px "${s.font}"`;ctx.textBaseline='middle';const space=ctx.measureText(' ').width,parts=[];
  for(const [wi,w] of group.entries()){for(const [pi,p] of (w.parts||[{text:w.text,start:0,end:1}]).entries())parts.push({text:p.text,start:w.start+(w.end-w.start)*p.start,end:w.start+(w.end-w.start)*p.end,space:wi>0&&pi===0,backing:!!w.backing});}
  const lines=[[]];let width=0;for(const p of parts){ctx.font=`${p.backing?'italic ':''}bold ${s.size}px "${s.font}"`;p.width=ctx.measureText(p.text).width;const needed=p.width+(p.space?space:0);if(width+needed>1720&&lines.at(-1).length){lines.push([]);width=0;p.space=false;}lines.at(-1).push(p);width+=needed;}
  for(const [li,line] of lines.entries()){const total=line.reduce((n,p)=>n+p.width+(p.space?space:0),0);let x=s.x*19.2-total/2;const y=s.y*10.8+(li-(lines.length-1)/2)*s.size*1.18;
   if(s.background){ctx.fillStyle='#171615cc';ctx.fillRect(x-14,y-s.size*.7,total+28,s.size*1.4);}
   for(const p of line){ctx.font=`${p.backing?'italic ':''}bold ${s.size}px "${s.font}"`;if(p.space)x+=space;ctx.lineWidth=4;ctx.strokeStyle=s.outline;ctx.strokeText(p.text,x,y);ctx.fillStyle=s.color;ctx.fillText(p.text,x,y);
    const amount=s.mode==='word'?(t>=p.start&&t<p.end?1:0):clamp((t-p.start)/Math.max(.001,p.end-p.start),0,1);
    if(amount){ctx.save();ctx.beginPath();ctx.rect(x,y-s.size,p.width*amount,s.size*2);ctx.clip();ctx.fillStyle=s.highlight;ctx.fillText(p.text,x,y);ctx.restore();}x+=p.width;
   }
  }ctx.restore();
 }
 function paintJobs(){
  if(!data||!doc)return;const all=doc.zones.every(z=>z.review==='approved'&&media(z));
  q('videoDownloads').innerHTML=all?doc.zones.map(z=>`<a href="/api${endpoint('/download/'+media(z).id)}" download="${esc(z.name)}.webm">${esc(z.name)} · original WebM</a>`).join(''):'';
  q('videoJobs').innerHTML=data.jobs.slice(0,40).map(j=>`<div class="video-job"><strong>${esc(j.kind.replace('video_',''))}${j.zone_id?' · '+esc(doc.zones.find(z=>z.id===j.zone_id)?.name||'Deleted zone'):''}</strong><span>${esc(j.status)}${j.telemetry.phase?' · '+esc(j.telemetry.phase):''}</span>${typeof j.telemetry.progress==='number'?`<progress max="1" value="${j.telemetry.progress}"></progress>`:''}${j.error?`<p class="video-error">${esc(j.error)}</p>`:''}<small>${esc(j.started_at||j.created_at)}${j.completed_at?' → '+esc(j.completed_at):''}</small><div class="video-actions">${['queued','running','interrupted'].includes(j.status)?`<button class="secondary" data-cancel-video="${j.id}">Cancel</button>`:''}${j.status==='done'&&j.kind!=='video_clip'?j.artifacts.map(a=>`<button class="secondary" data-watch-video="${a.id}">Preview</button>${all?`<a href="/api${endpoint('/download/'+a.id)}">Download ${j.kind==='video_export'?'WebM':'MP4'}</a>`:''}`).join(''):''}</div></div>`).join('')||'<p class="prep-note">No video jobs yet.</p>';
 }
 q('videoJobs').onclick=async event=>{try{const cancel=event.target.closest('[data-cancel-video]'),watch=event.target.closest('[data-watch-video]');if(cancel){await api(endpoint('/tasks/'+cancel.dataset.cancelVideo+'/cancel'),{});await load();}if(watch){const player=q('videoRenderedPlayer');player.src=artifact(watch.dataset.watchVideo);player.hidden=false;}}catch(e){report(e);}};
 async function render(preview=false,zone=false){const id=gid,ticket=request,zoneId=selected;await save();if(id!==gid||ticket!==request)return;await api(endpoint('/render'),{preview,start:time(),seconds:10,zone_id:zone?zoneId:null});if(id===gid&&ticket===request)await load();}
 q('videoRender').onclick=guard(()=>render());q('videoRenderPreview').onclick=guard(()=>render(true));q('videoExportClip').onclick=guard(()=>render(false,true));
 async function refreshVisible(){if(document.hidden||!active()||busy||!gid)return;const id=gid,ticket=request;try{if(!data){await load();return;}const status=await api(endpoint('/status'));if(id!==gid||ticket!==request)return;data.jobs=status.jobs;syncVideos();paintJobs();inspectStatus();buttons();}catch(error){q('videoSaveState').textContent=error.message;}}
 function inspectStatus(){const z=current(),job=data?.jobs.find(j=>j.id===z?.clip_task_id);if(!z)return;if(job&&job.status!=='done')q('videoReviewState').textContent=`${job.status}: ${job.error||job.telemetry.phase||'Queued'}`;else if(media(z)&&q('videoReviewPlayer').dataset.artifact!==media(z).id)inspect();}
 root.addEventListener('preppanechange',event=>{if(event.detail==='video'){pauseSong();load().catch(report);startPolling();}else stop();});
 function startPolling(){if(!poll)poll=setInterval(refreshVisible,4000);}
 const resize=new ResizeObserver(()=>{drawTimeline();drawCrop();});resize.observe(host);
 return {
  element:host,
  update(project){const id=project?.generation_id||'',key=id+'|'+(getAudio()||'')+'|'+(getArtwork()||'');if(gid!==id){cache();stop();cleanupVideos();gid=id;data=doc=null;undo=[];redo=[];selected=placement='';dirty=false;++request;q('videoWorkspace').hidden=true;}
   if(key!==loadedKey){loadedKey=key;if(active()&&gid)load().catch(report);}if(active())startPolling();},
  close(){cache();stop();++request;clearInterval(poll);poll=0;q('videoReviewPlayer').pause();q('videoRenderedPlayer').pause();},
 };
}
