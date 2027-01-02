import {browserState} from './browser-state.js';
import {styleKey,priorityMatches,queryMatches,filteredQueue} from './review-filters.js';
import {renderMatrix} from '/static/catalogue-table.js';
import {showDownloads} from '/static/track-downloads.js';
import {mountReviewRatings,REVIEW_SCORES as SCORES} from '/static/review-ratings.js';
import {initDefectReview} from '/static/defect-review.js';
import {initReviewAwake,initReviewPlayback,reviewTime as audioTime} from './review-playback.js';
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const takePath=(take,action)=>'/collaboration/takes/'+encodeURIComponent(take.generation_id)+'/'+action;

export function initCloudReview({send,api}){
 const root=document.getElementById('cloudReview');
 const workspace=document.createElement('div');
 workspace.id='workspaceMain';
 workspace.append(document.getElementById('cloudReviewTemplate').content.cloneNode(true));
 root.append(workspace);
 const q=id=>document.getElementById(id);
 q('reviewDownload').onclick=()=>showDownloads(selected?.generation_id);
 const audio=document.createElement('audio');
 audio.hidden=true;audio.preload='metadata';q('reviewCard').append(audio);

 const filters=document.createElement('div');
 filters.id='cloudQueueFilters';filters.className='selection-filters';filters.hidden=false;
 filters.innerHTML=`
 <div class="review-filter-bar">
  <label class="review-query">Search<input type="search" id="reviewQuery" placeholder="Track, variant, style or UID"></label>
  <details id="reviewSongFilter" class="review-facet"><summary>Songs <span id="reviewSongSummary">All</span></summary><div class="review-facet-body"><input type="search" id="reviewSongSearch" placeholder="Find songs" aria-label="Find songs"><div class="review-facet-actions"><button type="button" data-all="song">All</button><button type="button" data-none="song">None</button></div><div id="reviewSongs" class="review-facet-options"></div></div></details>
  <details id="reviewStyleFilter" class="review-facet"><summary>Styles <span id="reviewStyleSummary">All</span></summary><div class="review-facet-body"><input type="search" id="reviewStyleSearch" placeholder="Find styles" aria-label="Find styles"><div class="review-facet-actions"><button type="button" data-all="style">All</button><button type="button" data-none="style">None</button></div><div id="reviewStyles" class="review-facet-options"></div></div></details>
  <label>Order<select id="reviewOrder"><option value="newest">Newest first</option><option value="oldest">Oldest first</option><option value="shuffle">Shuffle</option></select></label>
  <label>Diffusion priority<select id="reviewPriority"><option value="">Any priority</option><option value="2">Urgent</option><option value="1">High</option><option value="0">Normal</option><option value="-1">Low</option><option value="unknown">Unknown</option></select></label>
  <label class="review-priority-first"><input type="checkbox" id="reviewPriorityFirst"> Priority first</label>
  <button type="button" id="reviewReshuffle" hidden>Reshuffle</button><button type="button" id="reviewResetFilters">Reset</button><button type="button" id="reviewRefresh">Refresh queue</button>
 </div><p id="reviewFilterCount" class="subtle" role="status"></p>`;
 q('queueView').querySelector('.listen-queue-heading').after(filters);
 q('queueButton').onclick=()=>{filters.hidden=!filters.hidden;q('queueButton').setAttribute('aria-expanded',String(!filters.hidden));};
 q('queueButton').setAttribute('aria-controls',filters.id);
 q('queueButton').setAttribute('aria-expanded','true');
 q('queueButton').hidden=true;

 const cloudActions=document.createElement('div');cloudActions.className='actions';
 cloudActions.innerHTML=`
   <button id="reviewFinish" type="button" hidden>Publish rendered master</button>
   <button id="reviewHandle" type="button" hidden>Mark handled</button>
   <button id="reviewArchive" type="button" hidden>Archive in R2</button>`;
 const transport=document.createElement('div');transport.className='cloud-review-transport';
 q('reviewTools').append(transport,cloudActions);
 const auto=q('autoplayNext').closest('label');
 const awakeButton=document.createElement('button');awakeButton.type='button';awakeButton.id='reviewAwake';
 transport.append(auto,q('autoSubmitLabel'),q('submitReview'),q('reviewPlay'),awakeButton,q('reviewDownload'));
 const awake=initReviewAwake(audio,awakeButton);
 q('reviewPlay').classList.add('primary');q('reviewPlay').textContent='▶ Play';
 root.querySelector('.review-listen-controls').hidden=true;
 const archiveButton=q('reviewArchive');
 const captionPanel=document.createElement('section');captionPanel.id='reviewCaption';captionPanel.hidden=true;
 captionPanel.setAttribute('aria-labelledby','reviewCaptionHeading');
 captionPanel.innerHTML='<h2 id="reviewCaptionHeading">Caption</h2><div id="reviewCaptionText" aria-live="polite"></div>';
 q('reviewView').append(captionPanel);
 const feedback=document.createElement('section');feedback.id='reviewFeedbackList';
 feedback.setAttribute('aria-label','Team feedback');feedback.hidden=true;q('reviewView').append(feedback);
 q('captureButton').hidden=true;q('rescanEmpty').hidden=true;
 root.querySelector('.wave-tools').remove();
 q('waveform').setAttribute('aria-label','Recording waveform. Tap to seek.');
 q('back').textContent='Previous';q('back').className=q('skip').className;
 const uid=document.createElement('span');uid.id='reviewGenerationUid';uid.className='review-generation-uid';
 const meta=document.createElement('div');meta.className='review-title-meta';q('trackGenre').before(meta);meta.append(q('trackGenre'),uid);
 const comment=q('reason');q('reasonWrap').replaceChildren(comment);comment.placeholder='Optional Comment';comment.setAttribute('aria-label','Optional Comment');
 q('changeUser').onclick=()=>q('cloudSettings').click();
 const time=document.createElement('output');time.id='reviewTime';time.className='subtle';
 q('modeDescription').replaceWith(time);
 root.querySelector('.mode-tabs').remove();q('snippets').remove();
 const reason=q('reason'),status=q('reviewMessage');
 const playback=initReviewPlayback(root,audio);
 // Native audio can keep playing when the tab is backgrounded. Expose review
 // controls to the phone/lock screen without making a review decision.
 const media=navigator.mediaSession;
 function setMedia(take){
  if(!media)return;
  try{media.metadata=take&&typeof MediaMetadata==='function'?new MediaMetadata({title:take.title,artist:'GBR Studio · Review',album:take.style||take.cluster||''}):null;}catch{}
  for(const [action,handler] of Object.entries({
   play:take?()=>void playback.startFull():null,pause:take?()=>audio.pause():null,
   seekto:take?event=>{if(Number.isFinite(event.seekTime))playback.seek(event.seekTime);}:null,
   nexttrack:null,previoustrack:null
  }))try{media.setActionHandler(action,handler);}catch{}
  try{media.playbackState=take?(audio.paused?'paused':'playing'):'none';}catch{}
 }
 for(const event of ['play','pause','ended'])audio.addEventListener(event,()=>{if(media&&selected)try{media.playbackState=audio.paused?'paused':'playing';}catch{}});

 function expandQueue(expanded) {
  preferences?.write({expanded});
  q('listenView').classList.toggle('queue-expanded',expanded);
  q('jumpQueue').setAttribute('aria-expanded',String(expanded));
 }
 q('jumpQueue').onclick=()=>expandQueue(q('jumpQueue').getAttribute('aria-expanded')!=='true');
 let profile,preferences,restoreSelected='',takes=[],allTakes=[],songSelection=null,styleSelection=null,shuffleKeys=new Map(),selected=null,next=null,sequence=0,waveRequest=0,pending=false,scores={},lastSaved=null,ratingIndex=0;
 const ratings=mountReviewRatings(q('ratings'),(key,score)=>{
  if(!selected||pending||!can('review'))return;
  scores[key]=score;const missing=SCORES.findIndex(([id])=>scores[id]===undefined);
  if(missing>=0)ratingIndex=missing;
  paintScores();
  if(!selected.review&&q('autoSubmit').checked&&complete())void action(()=>save(true))();
 });
 q('ratingReminder')?.remove();
 const defectReview=initDefectReview({
  api:(path,value)=>send(path.replace('/tracks/','/collaboration/takes/'),value),
  reviewer:()=>profile?.username,time:()=>audio.currentTime,canMark:()=>Boolean(selected&&audio.readyState>=1),seek:playback.seek
 });
 const complete=()=>SCORES.every(([key])=>Number.isInteger(scores[key]));
 function paintScores(){
  ratings.paint(scores,pending);
  root.querySelectorAll('.rating').forEach((row,index)=>row.classList.toggle('keyboard-active',index===ratingIndex));
  q('submitReview').disabled=!complete()||pending;
  q('distributionFlag').disabled=pending||!selected;
  q('distributionFlag').title=!recommends()&&selected&&!selected.fully_rated?'Flag now; Preparation receives this recording after all four ratings are saved.':'';
 }

 const staff=()=>['owner','studio'].includes(profile?.role);
 const can=permission=>Boolean(profile?.permissions.includes(permission));
 const recommends=()=>!can('publish')&&(can('review')||can('flag'));
 const visible=take=>take.publication_status==='published'?'Published':take.publication_status==='selected'?'Flagged for publishing':take.publish_pending?'Publish flag pending ratings':'';
 const location=take=>({local:'On paired worker',cloud_copy:'In R2',archive:'Archived',offline:'Source offline'}[take.source_availability]||'');
 const canEdit=take=>can(take.publication_status==='published'?'edit_published':'prepare');
 function paintQueuePlayback(){
  for(const row of q('queueList').querySelectorAll('[data-review-id]')){
   const current=row.dataset.reviewId===selected?.generation_id,playing=current&&!audio.paused;
   const button=row.querySelector('.listen-play');
   row.toggleAttribute('data-in-review',current);
   button.dataset.playing=String(playing);
   button.setAttribute('aria-label',(playing?'Pause ':'Play ')+button.dataset.title);
  }
 }
 for(const event of ['play','pause','ended'])audio.addEventListener(event,paintQueuePlayback);
 function list(){
  renderMatrix(q('queueList'),takes,{levels:[],leafClass:'review-take-grid',leaf:take=>{
   const row=document.createElement('article');row.className='listen-row';row.dataset.reviewId=take.generation_id;
   const play=document.createElement('button');play.type='button';play.className='listen-play';
   const icon=document.createElement('span');icon.className='play-symbol';icon.setAttribute('aria-hidden','true');play.append(icon);
   play.dataset.title=take.title;
   play.onclick=()=>{
    if(pending)return;
    if(take===selected&&!audio.paused){audio.pause();return;}
    if(take!==selected)select(take);
    void playback.startFull();
   };
   const detail=document.createElement('div');
   const title=document.createElement('h3');title.className='listen-track-title';title.textContent=take.title+' · '+(take.variant_name||'Variant '+(take.variant_key||'1'))+' · '+(take.style||take.cluster||'Recording');
   const stamp=document.createElement('p');
   stamp.textContent=[take.cluster,({2:'Urgent',1:'High',0:'Normal','-1':'Low'})[take.diffusion_priority],take.do_not_release?'Do Not Release':'',take.created_at?new Date(take.created_at).toLocaleString():'',audioTime(take.duration),location(take),take.label_reviewers?.length?'For label · '+take.label_reviewers.join(', '):take.label_flagged?'Flagged for label':'',
     take.archived?'Archived in R2':'',take.bookmarked?'Bookmarked':'',take.skipped?'Skipped':take.review?'Reviewed':visible(take)].filter(Boolean).join(' · ');
   stamp.title=stamp.textContent;detail.append(title,stamp);
   row.append(play,detail);return row;
  }});
  paintQueuePlayback();
  q('moreQueue').hidden=true;
  q('queueCount').textContent=String(takes.length);
  q('reviewFilterCount').textContent=takes.length+' of '+allTakes.length+' takes · '+new Set(takes.map(t=>t.song_key)).size+' songs · '+new Set(takes.map(t=>JSON.stringify([t.song_key,t.variant_key]))).size+' variants'+(indexing?' · index updating':'');
 }
 function actions(){
  if(!selected)return;
  const take=selected;
  q('trackGenre').textContent=[take.cluster,take.style].filter(Boolean).join(' · ');
  uid.textContent=take.generation_id;uid.title='Generation UID: '+take.generation_id;
  q('viewReviews').hidden=!staff();
  archiveButton.hidden=profile?.role!=='owner'||take.publish_pending||take.shared||take.publication_status!=='not_selected'||
    take.source_availability!=='cloud'||Boolean(take.archived)||!(take.review||take.rejected)||Boolean(take.bookmarked);
  const flag=q('distributionFlag'),recommend=recommends();
  flag.hidden=recommend?['published','withdrawn'].includes(take.publication_status):
    take.publication_status!=='not_selected'||!can('flag')||!can('publish');
  flag.textContent=recommend?'Flag for label':take.do_not_release?'Flag for preparation':'Flag for publish';
  flag.setAttribute('aria-pressed',String(recommend?take.label_flagged:take.publish_pending||take.publication_status==='selected'));
  q('flagSummary').textContent=[take.do_not_release?'Do Not Release':null,staff()&&take.label_reviewers?.length?'Flagged for label by '+take.label_reviewers.join(', '):'',!recommend&&!flag.hidden&&take.publish_pending?'Flagged · awaiting all four ratings':''].filter(Boolean).join(' · ');
  q('reviewHandle').hidden=true;
  q('reviewFinish').hidden=Boolean(take.do_not_release)||!can('publish')||!take.master_id||canEdit(take);
  q('back').disabled=!lastSaved||lastSaved.generation_id===take.generation_id;
  q('skip').hidden=q('bookmarkFlag').hidden=!can('review');q('rejectFlag').hidden=true;
  q('skip').textContent=take.skipped?'Return to queue':'Skip';
  q('bookmarkFlag').setAttribute('aria-pressed',String(Boolean(take.bookmarked)));
  q('rejectFlag').setAttribute('aria-pressed',String(Boolean(take.rejected)));
  root.querySelector('#compositionGenre').textContent=take.cluster||take.style||'';
 }
 function select(take){
  const ticket=++waveRequest;
  selected=take;if(take)preferences?.write({selected:take.generation_id});audio.pause();setMedia(take);q('reviewFeedbackList').hidden=true;q('reviewFeedbackList').replaceChildren();
  captionPanel.hidden=q('reviewCard').hidden=q('trackHeading').hidden=!take;
  q('reviewCaptionText').textContent=take?'Loading caption…':'';
  q('empty').hidden=!!take;
  q('emptyText').textContent='No takes in this queue.';
  q('submitReview').hidden=q('autoSubmitLabel').hidden=!take||!can('review');
  q('skip').hidden=!take;
  q('back').disabled=!lastSaved;
  status.textContent='';reason.value='';paintQueuePlayback();
  scores=take?.review?{...take.review}:{};ratingIndex=0;
  if(!take){audio.removeAttribute('src');audio.load();playback.select(null);defectReview.select(null);return;}
  q('trackTitle').textContent=take.title;audio.src='/api'+takePath(take,'audio');
  playback.select(take);
  void send(takePath(take,'caption')).then(data=>{if(ticket===waveRequest)q('reviewCaptionText').textContent=data.caption||'Original caption not recorded.';})
    .catch(()=>{if(ticket===waveRequest)q('reviewCaptionText').textContent='Caption unavailable. Reload the recording to retry.';});
  void send(takePath(take,'waveform')).then(wave=>{if(ticket===waveRequest)playback.waveform(wave);})
    .catch(()=>{if(ticket===waveRequest)playback.waveform(null);});
  q('ratings').hidden=q('reasonWrap').hidden=!can('review');
  reason.value=take.review?.note??'';
  defectReview.select(can('review')?{id:take.generation_id,duration:take.duration}:null);
  actions();paintScores();
 }
 const browseFields=['reviewQuery','reviewOrder','reviewPriority','reviewPriorityFirst','autoSubmit','autoplayNext'];
 // A pending rating/comment is never written into preferences.
 function saveBrowse(){preferences?.saveFields(browseFields,q);preferences?.write({songSelection:songSelection===null?null:[...songSelection],styleSelection:styleSelection===null?null:[...styleSelection]});}
 for(const id of browseFields)q(id).addEventListener('change',saveBrowse);
 const shuffleKey=t=>{if(!shuffleKeys.has(t.generation_id))shuffleKeys.set(t.generation_id,Math.random());return shuffleKeys.get(t.generation_id);};
 function facet(kind){
  const song=kind==='song',selection=song?songSelection:styleSelection,key=song?t=>t.song_key:styleKey;
  // Counts reflect the other facet and priority, so combinations remain discoverable.
  const groups=new Map();
  for(const t of allTakes){
   const k=key(t),other=song?styleSelection:songSelection,otherKey=song?styleKey(t):t.song_key;
   if(!groups.has(k))groups.set(k,{key:k,title:song?t.title:styleKey(t),count:0});
   if((other===null||other.has(otherKey))&&priorityMatch(t)&&queryMatch(t))groups.get(k).count++;
  }
  const list=q(song?'reviewSongs':'reviewStyles'),query=q(song?'reviewSongSearch':'reviewStyleSearch').value.toLowerCase();
  const entries=[...groups.values()].sort((a,b)=>a.title.localeCompare(b.title));
  const picked=selection===null?entries.length:entries.filter(g=>selection.has(g.key)).length;
  q(song?'reviewSongSummary':'reviewStyleSummary').textContent=selection===null?'All':picked+' selected';
  const scroll=list.scrollTop;
  list.replaceChildren(...entries.filter(g=>g.title.toLowerCase().includes(query)).map(g=>{
   const label=document.createElement('label'),check=document.createElement('input'),text=document.createElement('span'),count=document.createElement('small');
   check.type='checkbox';check.checked=selection===null||selection.has(g.key);text.textContent=g.title||'Unassigned';count.textContent=g.count;
   check.onchange=()=>{if(pending){check.checked=!check.checked;return;}let set=selection===null?new Set(entries.map(e=>e.key)):new Set(selection);check.checked?set.add(g.key):set.delete(g.key);if(song)songSelection=set;else styleSelection=set;applyFilters();};
   label.append(check,text,count);return label;
  }));list.scrollTop=scroll;
 }
 const queryMatch=t=>queryMatches(t,q('reviewQuery').value);
 const priorityMatch=t=>priorityMatches(t,q('reviewPriority').value);
 function applyFilters({keepResolved=false,restore=''}={}){
  const gid=selected?.generation_id||restore,order=q('reviewOrder').value,first=q('reviewPriorityFirst').checked;
  takes=filteredQueue(allTakes,{songs:songSelection,styles:styleSelection,query:q('reviewQuery').value,
   priorityFilter:q('reviewPriority').value,order,priorityFirst:first,shuffleKey});
  const current=takes.find(t=>t.generation_id===gid);
  if(current&&selected){Object.assign(selected,current);takes[takes.indexOf(current)]=selected;actions();paintScores();}
  else if(current)select(current);
  else if(keepResolved&&selected===lastSaved&&!takes.length){actions();paintScores();}
  else select(takes[0]||null);
  facet('song');facet('style');q('reviewReshuffle').hidden=order!=='shuffle';saveBrowse();list();
 }
 let queueLoading=false,indexing=false;
 async function load(before=null,keepResolved=false){
  if(queueLoading)return;
  const ticket=++sequence;queueLoading=true;
  q('reviewRefresh').disabled=true;
  q('reviewFilterCount').textContent='Loading outstanding recordings…';
  try{
   const data=await send('/collaboration/review-queue');
   if(ticket!==sequence)return;
   allTakes=data.takes;indexing=Boolean(data.indexing);next=null;
   const restore=restoreSelected;restoreSelected='';applyFilters({keepResolved,restore});
   if(indexing)status.textContent='Review index is catching up. Refresh queue to check for updates.';
   else if(!takes.length)status.textContent='No takes match these filters.';
  }catch(error){
   if(ticket!==sequence)return;
   q('reviewFilterCount').textContent='Queue unavailable. Refresh queue to retry.';
   status.textContent=error.message;
  }finally{if(ticket===sequence){queueLoading=false;q('reviewRefresh').disabled=false;}}
 }
 q('reviewRefresh').onclick=()=>{if(!pending)void load();};
 function action(fn){
  return async event=>{
   event?.preventDefault();if(pending)return;
   pending=true;const button=event?.submitter||event?.currentTarget;
   if(button instanceof HTMLButtonElement)button.disabled=true;
   try{await fn();}catch(error){status.textContent=error.message;}
   finally{pending=false;if(button instanceof HTMLButtonElement)button.disabled=false;paintScores();}
  };
 }
 for(const id of ['reviewOrder','reviewPriority','reviewPriorityFirst'])q(id).onchange=()=>{if(!pending)applyFilters();};
 q('reviewQuery').oninput=()=>{if(!pending)applyFilters();};
 for(const [id,kind] of [['reviewSongSearch','song'],['reviewStyleSearch','style']])q(id).oninput=()=>facet(kind);
 for(const button of filters.querySelectorAll('[data-all],[data-none]'))button.onclick=()=>{
  if(pending)return;const kind=button.dataset.all||button.dataset.none,selection=button.dataset.all?null:new Set();
  if(kind==='song')songSelection=selection;else styleSelection=selection;applyFilters();
 };
 q('reviewReshuffle').onclick=()=>{if(pending)return;shuffleKeys.clear();applyFilters();};
 q('reviewResetFilters').onclick=()=>{if(pending)return;q('reviewQuery').value='';songSelection=styleSelection=null;q('reviewOrder').value='newest';q('reviewPriority').value='';q('reviewPriorityFirst').checked=false;q('reviewSongSearch').value=q('reviewStyleSearch').value='';applyFilters();};
 q('moreQueue').hidden=true;
 q('queueList').addEventListener('scroll',()=>{if(!root.hidden)preferences?.saveScroll('queue',q('queueList'));});
 function removeResolved(take,sameAudio=false){
  const remains=t=>t.generation_id!==take.generation_id&&!(sameAudio&&take.audio_key&&t.audio_key===take.audio_key);
  allTakes=allTakes.filter(remains);
  takes=takes.filter(remains);
  facet('song');facet('style');list();
 }
 q('back').onclick=()=>{if(!pending&&lastSaved)select(lastSaved);};
 async function advance(afterPlayback=false){
  const current=selected;
  const eligible=take=>!(current?.review&&current.audio_key&&take.audio_key===current.audio_key)&&!take.review&&!take.skipped&&!take.rejected&&(!afterPlayback||take.source_availability!=='offline');
  const index=takes.indexOf(current)+1;
  let nextTake=takes.slice(index).find(eligible);
  if(!afterPlayback)nextTake||=takes.find(take=>take!==current&&eligible(take));
  if(!nextTake){audio.pause();return;}
  select(nextTake);
  if(afterPlayback)void playback.startFull();
  else if(q('autoplayNext').checked)await playback.start();
 }
 const autoAdvance=action(()=>advance(true));
 audio.addEventListener('ended',()=>{
  if(selected&&audio.ended&&playback.playingFull&&q('autoplayNext').checked)void autoAdvance();
 });
 async function save(auto){
  if(!selected||!complete())return;
  const take=selected;
  const saved=await send(takePath(take,'review'),{...Object.fromEntries(SCORES.map(([key])=>[key,scores[key]])),
   note:reason.value,revision:take.review_revision});
  take.review=saved.review;take.review_revision=saved.revision;take.fully_rated=true;take.publication_status=saved.publication_status||take.publication_status;take.publish_pending=false;lastSaved=take;
  await advance();
  removeResolved(take,true);
  // Keep the freshly reviewed item available via Previous. Counts update locally.
  if(selected===take&&!takes.length){actions();paintScores();}
  else if(selected===take&&takes.length)select(takes[0]);
  status.textContent='Review saved.';
 }
 q('submitReview').onclick=action(()=>save(false));
 for(const [id,field,movesQueue] of [['bookmarkFlag','bookmarked',false],['skip','skipped',true]]){
  q(id).onclick=action(async()=>{
   const take=selected;
   const changed=await send(takePath(take,'queue'),{field,enabled:!take[field]});
   Object.assign(take,changed);if(field==='rejected'&&take.rejected&&can('publish'))take.publish_pending=false;list();actions();
   if(movesQueue&&take[field]){await advance();removeResolved(take);if(selected===take){select(takes[0]||null);}}else if(movesQueue){await load();}
  });
 }
 document.addEventListener('keydown',event=>{
  if(root.hidden||!selected||pending||event.repeat||event.defaultPrevented||event.ctrlKey||event.altKey||event.metaKey||
     event.target.closest('input,select,textarea,[contenteditable]')||document.querySelector('dialog[open]'))return;
  if(event.code==='Space'&&!event.target.closest('button,a,summary')){
   event.preventDefault();q('reviewPlay').click();return;
  }
  if(!can('review'))return;
  if(defectReview.key(event.key.toLowerCase())){event.preventDefault();return;}
  if(/^[0-5]$/.test(event.key)){
   event.preventDefault();
   const [key]=SCORES[ratingIndex];
   root.querySelector(`[data-dimension="${key}"] [data-score="${event.key}"]`).click();
  }else if(['ArrowUp','ArrowDown'].includes(event.key)){
   event.preventDefault();ratingIndex=(ratingIndex+SCORES.length+(event.key==='ArrowDown'?1:-1))%SCORES.length;paintScores();
  }
 });
 archiveButton.onclick=action(async()=>{
  const take=selected;
  if(!take)return;
  await send('/cloud/admin/sync-repair/'+encodeURIComponent(take.generation_id)+'/archive',{});
  take.archived=true;list();actions();status.textContent='Archived in private R2. The original recording is retained.';
 });
 q('viewReviews').onclick=action(async()=>{
  const data=await send(takePath(selected,'feedback')),feedback=q('reviewFeedbackList');
  feedback.innerHTML=data.reviews.length?data.reviews.map(review=>`<article><strong>${esc(review.reviewer)}</strong>
   <p>${SCORES.map(([key,label])=>esc(label+' '+review[key]+'/5')).join(' · ')}</p>
   ${review.note?'<p>'+esc(review.note)+'</p>':''}</article>`).join(''):'<p>No reviews yet.</p>';
  feedback.hidden=false;
 });
 q('distributionFlag').onclick=action(async()=>{
  const take=selected;
  if(recommends()){
   const changed=await send(takePath(take,'label-flag'),{enabled:!take.label_flagged});
   take.label_flagged=changed.label_flagged;
   status.textContent=take.label_flagged?'Sent to the label queue.':'Removed from the label queue.';
   list();actions();return;
  }
  const changed=await send(takePath(take,'flag'),{enabled:!take.publish_pending});Object.assign(take,changed);
  list();actions();
  status.textContent=take.publication_status==='selected'?'Flagged for publishing.':take.publish_pending?'Flagged; will enter Preparation after ratings are saved.':'Publish flag removed.';
 });
 q('reviewHandle').onclick=action(async()=>{
  await send(takePath(selected,'label-handled'),{});
  select(null);await load();
  status.textContent='Marked handled.';
 });
 q('reviewFinish').onclick=action(async()=>{
  const take=selected,gid=encodeURIComponent(take.generation_id);
  const [details,{settings}]=await Promise.all([
   api('/preparation/projects/'+gid+'/editorial?'+new URLSearchParams({artifact:take.master_id})),
   api('/releases/library/settings'),
  ]);
  if(settings.timed_lyrics&&(details.lyric_task_id||details.lyric_revision_missing)&&!details.approved)throw Error('Approve the saved lyric timings in Preparation before publishing.');
  const destination=settings.rooms.find(room=>room.id===settings.default_room&&room.enabled);
  if(!destination)throw Error('Ask the Studio owner to choose a release destination.');
  if(!confirm('Publish '+take.title+' to '+destination.name+'?'))return;
  await api('/releases/projects/'+gid+'/finish',{master_id:take.master_id,include_flac:settings.include_flac,
   timed_lyrics:settings.timed_lyrics&&details.approved,visibility:destination.id});
  status.textContent='Publication queued.';document.dispatchEvent(new CustomEvent('gbr-activity'));
 });
 return {
  async open(account){
   awake.open();
   const changed=profile?.username!==account.username;
   if(changed){lastSaved=null;preferences=null;allTakes=[];takes=[];select(null);list();q('reviewSongs').replaceChildren();q('reviewStyles').replaceChildren();}
   profile=account;preferences=browserState('review',account);
   if(changed){
    preferences.restoreFields(browseFields,q);
    const saved=preferences.read();songSelection=Array.isArray(saved.songSelection)?new Set(saved.songSelection):null;styleSelection=Array.isArray(saved.styleSelection)?new Set(saved.styleSelection):null;shuffleKeys.clear();
    // Preserve the established review defaults for new accounts.
    const fields=preferences.read().fields||{};
    if(fields.autoSubmit===undefined)q('autoSubmit').checked=true;
    if(fields.autoplayNext===undefined)q('autoplayNext').checked=false;
    expandQueue(preferences.read().expanded===true);
   }
   restoreSelected=preferences.read().selected||'';
   q('reviewerBar').hidden=false;
   q('reviewerName').textContent=account.username;
   await load();
   if(!root.hidden)preferences.restoreScroll('queue',q('queueList'));
  },
  close(){if(!root.hidden){saveBrowse();preferences?.saveScroll('queue',q('queueList'));}sequence++;queueLoading=false;q('reviewRefresh').disabled=false;awake.close();select(null);},
 };
}
