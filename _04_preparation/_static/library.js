import {showDownloads} from '/static/track-downloads.js';
import {initImportReview} from './library-import.js';
import {catalogueTable} from '/static/catalogue-table.js';
export function initLibrary({api,toast,onEdit,onPlay,onListChange,cloudConnected=()=>false}){
 const root=document.getElementById('libraryView'),q=id=>root.querySelector('#'+id);
 const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 root.innerHTML=`<div id="libraryManager"><p id="libraryStatus" role="status"></p>
 <nav class="library-tabs" aria-label="Library sections"><button data-library-tab="recordings" aria-pressed="true">Recordings</button><button data-library-tab="rooms">Rooms</button><button data-library-tab="history">History</button><button data-library-tab="settings">Library settings</button><button data-library-tab="import">Import old showcase</button><button id="libraryRefresh" class="quiet-button">Refresh</button></nav>
 <section data-library-panel="recordings"><div class="library-filters"><label>Room<select id="libraryRoomFilter"></select></label><label hidden>Song<select id="librarySongFilter"></select></label><label>Find songs or recordings<input id="librarySearch" type="search" placeholder="Name, song ID or style…"></label><label>Genre cluster<select id="libraryClusterFilter"></select></label><output id="libraryCount"></output></div><div id="libraryRecordings" class="listen-list"></div><section id="libraryEdit" hidden><h2 id="libraryEditHeading"></h2><div class="library-form"><label>Recording display name<input id="libraryTitle" maxlength="200"></label><label>Room<select id="libraryRoom"></select></label><label>Cluster<select id="libraryCluster"></select></label><label>Style<select id="libraryStyle"></select></label><label>Language<input id="libraryLanguage" maxlength="3"></label><label>Explicit<select id="libraryExplicit"><option value="no">No</option><option value="yes">Yes</option></select></label><label>Album<input id="libraryAlbum"></label><label>Album position<input id="libraryAlbumPosition" type="number" min="0"></label><label>Display position<input id="libraryPosition" type="number" min="0"></label><label>Artwork<select id="libraryArtwork"></select></label><label>Replace artwork<input id="libraryArtworkFile" type="file" accept="image/png,image/jpeg,image/webp"></label></div><label>Lyrics<textarea id="libraryLyrics" rows="9"></textarea></label><div class="prep-actions"><button id="librarySave">Save draft</button><button id="libraryPublish">Update website</button><label>Website POI (s) <input id="libraryPoi" type="number" min="0" step=".001"></label><button id="librarySavePoi" class="secondary" type="button">Save preview point</button><button id="libraryDownload" type="button" class="secondary">Download</button><button id="libraryTimeline">Edit timings, lights and audio</button><button id="libraryWithdraw" class="secondary">Withdraw from website</button></div><p id="libraryEditStatus" role="status"></p><div id="libraryWork"></div></section></section>
 <section data-library-panel="rooms" hidden><div class="prep-heading"><div><h2>Rooms and cover entrances</h2><p>Three clicks on each chosen playing cover open its room.</p></div><button id="libraryAddRoom">Create room</button></div><div id="libraryRooms"></div><div class="prep-actions"><button id="librarySaveRooms">Save rooms &amp; sync website</button></div></section>
 <section id="libraryHistory" data-library-panel="history" hidden></section>
 <section data-library-panel="settings" hidden><h2>Library defaults</h2><div class="library-form"><label>Overall lighting sensitivity<input id="librarySensitivity" type="range" min="0.25" max="3" step="0.05"><output id="librarySensitivityValue"></output></label><label>Display order<select id="libraryOrder"><option value="genre">Genre</option><option value="title">Title</option><option value="album">Album</option><option value="newest">Newest</option><option value="manual">Display position</option></select></label><label>Default room<select id="libraryDefaultRoom"></select></label><label><input id="libraryFlac" type="checkbox"> Include lossless FLAC when available</label><label><input id="libraryTimedLyrics" type="checkbox"> Include approved lyric timings by default</label></div><button id="librarySaveSettings">Save defaults &amp; sync website</button><div class="prep-actions"><button id="libraryResearch">Publish research snapshot</button></div></section>
 <section data-library-panel="import" hidden><h2>One-time porto showcase import</h2><p>Imports existing releases into this Library, keeps old public identities, and moves verified local files into the recording folders. MP3-only recordings remain labelled as lossy sources.</p><label>Old showcase directory<input id="libraryImportPath"></label><label class="library-check"><input id="libraryImportSync" type="checkbox" checked> Align imported releases with R2</label><button id="libraryImportStart">Import / resume showcase</button><button id="libraryImportPause" type="button" class="secondary" hidden>Pause import</button><p id="libraryImportStatus" role="status"></p><progress id="libraryImportProgress" max="1" value="0"></progress><button id="libraryImportFinish" hidden>Finish migration</button><section id="libraryImportReview" hidden></section><div id="libraryImportIssues"></div></section>
 </div><div id="libraryEditorContainer" hidden></div>`;
 let config=null,items=[],cloudItems=[],selected=null,baseline={},timer,busy=false,publishingRevision=false;
 let actionQueue=Promise.resolve(),queuedActions=0;
 const action=fn=>{queuedActions++;busy=true;actionQueue=actionQueue.then(fn).catch(error=>{q('libraryStatus').textContent=error.message;q('libraryEditStatus').textContent=error.message;}).finally(()=>{busy=--queuedActions>0;});return actionQueue;};
 const roomOptions=(value,onlyEnabled=true)=>config.settings.rooms.filter(r=>!onlyEnabled||r.enabled||r.id===value).map(r=>{const option=new Option(r.name+(r.enabled?'':' · disabled'),r.id,false,r.id===value);option.disabled=!r.enabled;return option;});
 function options(id,values,label){const previous=q(id).value;q(id).replaceChildren(new Option(label,''),...values.map(v=>new Option(v.label||v,v.value||v)));if([...q(id).options].some(o=>o.value===previous))q(id).value=previous;}
 let visible = false, historyEditor;
 let entries = [];
 const recordingTable=catalogueTable({root:q('libraryRecordings'),label:'Published songs and recordings',columns:[['style','Version / style'],['room','Room'],['duration_label','Length']],
   onOpen:row=>action(()=>detail(row.id)),actions:row=>{
     const actions=document.createElement('div');actions.className='catalogue-actions';const play=document.createElement('button'),edit=document.createElement('button');
     play.type=edit.type='button';play.className='listen-play';play.setAttribute('aria-label','Play '+row.title);play.textContent='▶';play.disabled=!row.url;
     play.onclick=()=>Promise.resolve(onPlay(entries,entries.findIndex(t=>t.id===row.id))).catch(e=>toast(e.message));
     edit.textContent='Manage';edit.onclick=()=>action(()=>detail(row.id));actions.append(play,edit);return actions;
   }});

 function list() {
  const room = q('libraryRoomFilter').value;
  const song = q('librarySongFilter').value;
  const cluster = q('libraryClusterFilter').value;
  const query = q('librarySearch').value.trim().toLowerCase();
  const filtered = items.filter(item => (!room || item.visibility === room) &&
    (!song || (item.track.group_title||item.track.displayTitle) === song) && (!cluster || item.track.genre?.parent_genre === cluster) &&
    (!query || [item.track.group_title,item.track.displayTitle,item.track.song_id,item.track.variant,item.track.genre?.parent_genre].join(' ').toLowerCase().includes(query)));
  const recordings = q('libraryRecordings');
  const rows = filtered.map(item => {
    const roomName = config.settings.rooms.find(room => room.id === item.visibility)?.name || item.visibility;
    return {
      id: item.generation_id,
      key: `library:${item.prepared_id}`,
      source: 'library',
      title: item.track.displayTitle,
      artwork_url: item.track.artwork_url||item.track.album_artwork_url||'',
      subtitle: `Library · ${roomName}`,
      duration: item.track.duration,
      url: item.playback_url,
      description: [item.track.genre?.parent_genre, item.track.variant, roomName, item.lossy_source && 'MP3 source'].filter(Boolean).join(' · '),
    };
  });
  const signature = JSON.stringify([rows,query]);
  if (recordings.dataset.signature === signature) return;
  recordings.dataset.signature = signature;
  entries = rows.filter(row => row.url);
  q('libraryCount').textContent = filtered.length + ' published recordings';
  recordingTable.render(rows.map((row,index)=>({...row,parent_id:filtered[index].track.song_id||filtered[index].track.composition||filtered[index].track.group_title||filtered[index].track.displayTitle,parent_title:filtered[index].track.group_title||filtered[index].track.displayTitle,playKey:row.key,className:'listen-row',variant_id:filtered[index].track.variant_id||filtered[index].track.variant,style:filtered[index].track.variant,room:config.settings.rooms.find(room=>room.id===filtered[index].visibility)?.name||filtered[index].visibility,duration_label:Math.floor(row.duration/60)+':'+String(Math.round(row.duration%60)).padStart(2,'0')})),{reveal:Boolean(query)});
  onListChange();
 }
 function styleOptions(value){const styles=config.genres[q('libraryCluster').value]||[];if(value&&!styles.includes(value))styles.push(value);q('libraryStyle').replaceChildren(...styles.map(v=>new Option(v,v)));if(value)q('libraryStyle').value=value;}
 async function editTimeline(item){
  q('libraryManager').hidden=true;
  q('libraryEditorContainer').hidden=false;
  await onEdit(item);
 }
 async function detail(gid){
  const remote=items.find(item=>item.generation_id===gid&&item.cloud);
  if(remote){selected=null;q('libraryEdit').hidden=true;return editTimeline({generation_id:gid,room:remote.publishedRoom});}
  selected=await api(`/releases/library/recordings/${gid}`);publishingRevision=false;const track=selected.track,draft=selected.draft.changes;q('libraryPoi').value=track.poi??'';
  baseline={title:track.displayTitle,cluster:track.genre?.parent_genre||'',style:track.genre?.child_genre||track.variant||'',language:track.language||'en',explicit:['yes',true].includes(track.explicit)?'yes':'no',lyrics:track.lyrics?.raw||'',album_name:track.album?.name||'',album_position:track.album?.position??null,display_order:track.display_order??null,...draft};
  q('libraryEdit').hidden=false;q('libraryEditHeading').textContent=track.displayTitle;
  for(const [id,key] of [['libraryTitle','title'],['libraryLanguage','language'],['libraryExplicit','explicit'],['libraryLyrics','lyrics'],['libraryAlbum','album_name'],['libraryAlbumPosition','album_position'],['libraryPosition','display_order']])q(id).value=baseline[key]??'';
  const clusters=Object.keys(config.genres);if(baseline.cluster&&!clusters.includes(baseline.cluster))clusters.push(baseline.cluster);
  q('libraryCluster').replaceChildren(...clusters.sort().map(v=>new Option(v,v)));q('libraryCluster').value=baseline.cluster;styleOptions(baseline.style);
  q('libraryRoom').replaceChildren(...roomOptions(selected.visibility));q('libraryArtwork').replaceChildren(new Option('Keep current cover',''),...selected.artworks.map(a=>new Option(a.kind+' · '+a.id.slice(0,8),a.id)));
  work(selected);q('libraryEditStatus').textContent=selected.draft.id&&!selected.draft.applied?'Saved Library draft available.':'Published version. Changes stay local until Update website.';
  q('libraryEdit').scrollIntoView({block:'start'});
 }
 function work(value){q('libraryWork').innerHTML=(value?.work||[]).slice(0,4).map(row=>{const progress=JSON.parse(row.telemetry_json);return `<div class="prep-task"><strong>${esc(row.kind.replaceAll('_',' '))} · ${esc(row.status)}</strong><span>${esc(progress.message||progress.phase||'')}</span>${row.error?`<p>${esc(row.error)}</p>`:''}${row.kind==='release_publish'&&['failed','interrupted'].includes(row.status)?`<button data-retry="${esc(JSON.parse(row.recipe_json).prepared_id)}">Retry update</button>`:''}</div>`;}).join('');for(const b of q('libraryWork').querySelectorAll('[data-retry]'))b.onclick=()=>action(async()=>{await api(`/releases/${b.dataset.retry}/publish`,{});toast('Library update retried.');});}
 function changes(){const fields={title:q('libraryTitle').value,cluster:q('libraryCluster').value,style:q('libraryStyle').value,language:q('libraryLanguage').value,explicit:q('libraryExplicit').value,lyrics:q('libraryLyrics').value,album_name:q('libraryAlbum').value,album_position:q('libraryAlbumPosition').value===''?null:Number(q('libraryAlbumPosition').value),display_order:q('libraryPosition').value===''?null:Number(q('libraryPosition').value)};return Object.fromEntries(Object.entries(fields).filter(([key,value])=>value!==baseline[key]));}
 async function save(){
  if(!selected)throw Error('Choose a recording');const patch=changes();let renamed=false;
  if(Object.hasOwn(patch,'title')){
    const current=selected.recording_name||await api(`/releases/projects/${selected.generation_id}/display-name`);
    await api(`/releases/projects/${selected.generation_id}/display-name`,{parent_id:current.id,display_name:patch.title});
    baseline.title=patch.title;delete patch.title;renamed=true;
  }
  selected=await api(`/releases/library/recordings/${selected.generation_id}`,{parent_id:selected.draft.id,changes:patch});Object.assign(baseline,patch);
  q('libraryEditHeading').textContent=baseline.title;q('libraryEditStatus').textContent=renamed?'Recording name saved. Website update is in Activity; parent song links are retained.':'Library draft saved. The live recording is unchanged.';
 }
 q('libraryCluster').onchange=()=>styleOptions();q('librarySave').onclick=()=>action(save);
 q('libraryPublish').onclick=()=>action(async()=>{await save();await api(`/releases/library/recordings/${selected.generation_id}/prepare`,{room:q('libraryRoom').value,...(q('libraryArtwork').value?{artwork_id:q('libraryArtwork').value}:{})});publishingRevision=true;q('libraryEditStatus').textContent='Release revision queued. Existing audio is reused when unchanged.';});
 q('librarySavePoi').onclick=()=>action(async()=>{
  const poi=q('libraryPoi').valueAsNumber;
  if(!Number.isFinite(poi))throw Error('Enter a preview timestamp.');
  const result=await api(`/releases/library/recordings/${selected.generation_id}/poi`,{poi});
  selected.track.poi=result.poi;
  toast('Website preview point updated.');
 });
 q('libraryDownload').onclick=()=>showDownloads(selected?.generation_id);
 q('libraryTimeline').onclick=()=>action(async()=>{await save();await editTimeline({...selected,room:q('libraryRoom').value});});
 q('libraryArtworkFile').onchange=()=>action(async()=>{if(!selected)return;const file=q('libraryArtworkFile').files[0];if(!file||file.size>10*1024**2)throw Error('Choose artwork under 10 MiB');const content=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(',')[1]);reader.onerror=reject;reader.readAsDataURL(file);});const result=await api(`/preparation/projects/${selected.generation_id}/artwork/import`,{content});q('libraryArtwork').append(new Option('New artwork',result.id,true,true));q('libraryArtworkFile').value='';});
 q('libraryWithdraw').onclick=()=>action(async()=>{if(!selected)return;await api(`/releases/${selected.prepared_id}/withdraw`,{});selected=null;q('libraryEdit').hidden=true;await refresh();});
 function rooms(){q('libraryRooms').innerHTML=config.settings.rooms.map((room,index)=>`<article class="library-room" data-room="${esc(room.id)}"><label>Name<input data-field="name" value="${esc(room.name)}"></label><label>Cover entrance<select data-field="entry_track_id"><option value="">No cover entrance</option>${config.covers.map(c=>`<option value="${esc(c.id)}">${esc(c.title)} · ${esc(c.variant)}</option>`).join('')}</select></label><label class="library-check"><input data-field="enabled" type="checkbox" ${room.enabled?'checked':''} ${room.id==='public'?'disabled':''}> Enabled</label><div><button data-up="${index}" ${index===0?'disabled':''} aria-label="Move room up">↑</button><button data-down="${index}" ${index===config.settings.rooms.length-1?'disabled':''} aria-label="Move room down">↓</button></div><small>${esc(room.id)}</small></article>`).join('');
  for(const row of q('libraryRooms').children){const room=config.settings.rooms.find(r=>r.id===row.dataset.room);row.querySelector('select').value=room.entry_track_id||'';row.querySelector('select').disabled=room.id==='public';for(const control of row.querySelectorAll('[data-field]'))control.onchange=()=>{room[control.dataset.field]=control.type==='checkbox'?control.checked:control.value||null;};}
  for(const button of q('libraryRooms').querySelectorAll('[data-up],[data-down]'))button.onclick=()=>{const index=Number(button.dataset.up??button.dataset.down),next=index+(button.dataset.up!==undefined?-1:1);[config.settings.rooms[index],config.settings.rooms[next]]=[config.settings.rooms[next],config.settings.rooms[index]];config.settings.rooms.forEach((r,i)=>r.order=i);rooms();};
 }
 q('libraryAddRoom').onclick=()=>{config.settings.rooms.push({id:'room-'+crypto.randomUUID().slice(0,8),name:'New room',entry_track_id:null,enabled:true,order:config.settings.rooms.length});rooms();};
 function settings(){q('librarySensitivity').value=config.settings.sensitivity;q('librarySensitivityValue').value=Number(config.settings.sensitivity).toFixed(2);q('libraryOrder').value=config.settings.display_order;q('libraryDefaultRoom').replaceChildren(...roomOptions(config.settings.default_room));q('libraryFlac').checked=config.settings.include_flac;q('libraryTimedLyrics').checked=config.settings.timed_lyrics;}
 q('librarySensitivity').oninput=()=>q('librarySensitivityValue').value=Number(q('librarySensitivity').value).toFixed(2);
 async function saveSettings(){Object.assign(config.settings,{sensitivity:Number(q('librarySensitivity').value),display_order:q('libraryOrder').value,default_room:q('libraryDefaultRoom').value,include_flac:q('libraryFlac').checked,timed_lyrics:q('libraryTimedLyrics').checked});config=await api('/releases/library/settings',config.settings);rooms();settings();await api('/releases/library/settings/sync',{});q('libraryStatus').textContent='Library settings and room entrances saved to the website.';}
 q('librarySaveRooms').onclick=()=>action(saveSettings);q('librarySaveSettings').onclick=()=>action(saveSettings);
 q('libraryResearch').onclick=()=>action(async()=>{await api('/releases/research',{});toast('Research snapshot published.');});
 const stories=document.createElement('button');stories.type='button';stories.textContent='Publish original Story inputs';
 q('libraryResearch').after(stories);
 stories.onclick=()=>action(async()=>{
  stories.disabled=true;
  try{const result=await api('/releases/stories/publish',{});toast(`Original inputs published for ${result.updated} recordings.`);}
  finally{stories.disabled=false;}
 });
 const importStatus=initImportReview({q,api,toast,esc,onFinished:()=>{
  const tab=root.querySelector('[data-library-tab=import]');
  if(tab.getAttribute('aria-pressed')==='true')root.querySelector('[data-library-tab=recordings]').click();
  tab.hidden=true;
 }});
 async function openHistory(){
  const {initHistoryEditor}=await import('/static/history-editor.js');
  historyEditor||=initHistoryEditor(q('libraryHistory'),api);
  if(visible&&!q('libraryHistory').hidden)await historyEditor.open();
 }
 for(const button of root.querySelectorAll('[data-library-tab]'))button.onclick=()=>{
  for(const panel of root.querySelectorAll('[data-library-panel]'))panel.hidden=panel.dataset.libraryPanel!==button.dataset.libraryTab;
  for(const b of root.querySelectorAll('[data-library-tab]'))b.setAttribute('aria-pressed',String(b===button));
  if(button.dataset.libraryTab==='history')openHistory().catch(error=>{q('libraryStatus').textContent=error.message;});
  else historyEditor?.close();
 };
 for(const id of ['libraryRoomFilter','librarySongFilter','libraryClusterFilter'])q(id).onchange=list;
 q('librarySearch').oninput=list;
 async function refresh(){
  const [local,remote]=await Promise.allSettled([
   api('/releases/library'),cloudConnected()?api('/preparation/projects?published=true'):null,
  ]);
  if(local.status==='rejected')throw local.reason;
  const byGeneration=new Map(local.value.items.map(item=>[item.generation_id,item]));
  if(remote.status==='fulfilled')cloudItems=remote.value?.projects||[];
  q('libraryStatus').textContent=remote.status==='rejected'?'Cloud Studio published recordings could not refresh. '+remote.reason.message:'';
  for(const row of cloudItems){
   if(!row.ready)continue;
   const gid=row.generation_id,previous=byGeneration.get(gid),genre=row.preview_genre;
   const publishedRoom=row.published_visibility||previous?.visibility;
   byGeneration.set(gid,{...previous,generation_id:gid,prepared_id:previous?.prepared_id||gid,cloud:true,publishedRoom,
    visibility:publishedRoom||'',playback_url:previous?.playback_url||'/api/preparation/audio/'+encodeURIComponent(gid),
    track:{...previous?.track,displayTitle:row.title,group_title:previous?.track?.group_title||row.title,
     duration:row.duration,variant:row.style||previous?.track?.variant,genre:previous?.track?.genre||{parent_genre:genre?.parent_genre||row.cluster}}});
  }
  items=[...byGeneration.values()];
  const counts=new Map();for(const item of items)counts.set(item.visibility,(counts.get(item.visibility)||0)+1);
  options('libraryRoomFilter',config.settings.rooms.filter(r=>counts.has(r.id)).map(r=>({value:r.id,label:r.name+' · '+counts.get(r.id)})),'All rooms');
  options('librarySongFilter',[...new Set(items.map(i=>i.track.group_title||i.track.displayTitle))].sort(),'All songs');
  options('libraryClusterFilter',[...new Set(items.map(i=>i.track.genre?.parent_genre).filter(Boolean))].sort(),'All clusters');
  list();importStatus(await api('/releases/library/import'));
  if(selected){const latest=await api(`/releases/library/recordings/${selected.generation_id}`);work(latest);if(publishingRevision&&latest.publication_id!==selected.publication_id&&latest.draft.applied){publishingRevision=false;selected=latest;q('libraryEditStatus').textContent='Website updated. Published recording is current.';}}
 }
 q('libraryRefresh').onclick=()=>action(refresh);
 return {
  async open() {
   visible = true;
   q('libraryManager').hidden = false;
   q('libraryEditorContainer').hidden = true;
   if (!q('libraryHistory').hidden) await openHistory();
   config = await api('/releases/library/settings');
   if (!visible) return;
   rooms();
   settings();
   if (!q('libraryImportPath').value) q('libraryImportPath').value = config.legacy_directory || '';
   await action(refresh);
   if (!visible) return;
   clearInterval(timer);
   timer = setInterval(() => {
    if (q('libraryHistory').hidden && !busy && !root.querySelector('input:focus,select:focus,textarea:focus') && !q('libraryManager').hidden) action(refresh);
   }, 4000);
  },
  close() { visible = false; historyEditor?.close(); clearInterval(timer); },
 };
}
