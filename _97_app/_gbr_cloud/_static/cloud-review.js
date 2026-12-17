import {mountReviewRatings,REVIEW_SCORES as SCORES} from '/static/review-ratings.js';
import {initDefectReview} from '/static/defect-review.js';
import {initReviewPlayback,reviewTime as audioTime} from './review-playback.js';
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const takePath=(take,action)=>'/collaboration/takes/'+encodeURIComponent(take.generation_id)+'/'+action;

export function initCloudReview({send,api,openPreparation}){
 const root=document.getElementById('cloudReview');
 root.innerHTML=`<header class="cloud-review-header"><h1>Cloud Review</h1><button id="reviewReload" type="button">Refresh</button></header>
  <p id="reviewStatus" role="status"></p>
  <div class="cloud-review-layout">
   <details class="cloud-review-queue">
    <summary>Review queue <span id="reviewQueueCount"></span></summary>
    <label>Track<select id="reviewTrack"><option value="">All tracks</option></select></label>
    <label>Show<select id="reviewQueueFilter"><option value="unreviewed">Unreviewed</option><option value="all">All takes</option>
     <option value="reviewed">Reviewed</option><option value="bookmarked">Bookmarked</option><option value="skipped">Skipped</option>
     <option value="rejected">Rejected</option></select></label>
    <ul id="reviewList" aria-label="Takes"></ul>
    <button id="reviewMore" type="button" hidden>Load more</button>
   </details>
   <section id="reviewTake" hidden>
    <header class="review-header"><div class="track-heading"><div><p id="reviewDetails" class="genre"></p><h2 id="reviewTitle"></h2></div></div>
     <div class="review-navigation"><button id="reviewPrevious" type="button" class="quiet-button" disabled>Edit last review</button>
      <button id="reviewSkip" type="button" class="secondary">Skip</button></div></header>
    <section class="player" aria-label="Review waveform">
     <div class="player-top"><div class="mode-tabs" role="group" aria-label="Listening mode">
      <button type="button" data-listen-mode="fast">Fast</button><button type="button" data-listen-mode="quick">Quick</button>
      <button type="button" data-listen-mode="standard">Standard</button><button type="button" data-listen-mode="full">Full</button>
     </div><output id="reviewTime" class="subtle"></output></div>
     <div class="wave-wrap"><canvas id="reviewWaveform" tabindex="0" aria-label="Recording waveform. Tap to seek, or drag with Select range."></canvas>
      <span id="reviewWaveStatus" class="cloud-wave-status"></span><div id="defectTimeline" class="defect-timeline" hidden></div></div>
     <div class="wave-tools"><button type="button" id="reviewSelectRange" class="quiet-button" aria-pressed="false">Select range</button>
      <button type="button" id="reviewPlayRange" class="quiet-button" hidden>Play selection</button>
      <button type="button" id="reviewNextPoint" class="quiet-button" hidden>Next point</button></div>
     <audio id="reviewAudio" preload="metadata" hidden></audio>
     <div class="review-listen-controls"><button id="reviewPlay" type="button">Play review audio</button>
      <label class="autoplay-label"><input id="reviewAutoplay" type="checkbox"> Autoplay next</label></div>
    </section>
    <section class="review-tools">
     <div class="flag-buttons" role="group" aria-label="Track flags">
      <button id="reviewFlag" type="button" hidden>Flag for publish</button>
      <button id="reviewBookmark" type="button" aria-pressed="false">Bookmark</button>
      <button id="reviewReject" type="button" aria-pressed="false">Reject</button>
     </div>
     <div class="cloud-actions">
      <button id="reviewShare" type="button" hidden></button><button id="reviewFeedback" type="button" hidden>Team feedback</button>
      <button id="reviewPrep" type="button" hidden>Open in Preparation</button>
      <button id="reviewFinish" type="button" hidden>Publish rendered master</button>
     </div>
    </section>
    <form id="cloudTakeReview" hidden>
     <label class="reason-field">Reason<textarea name="note" rows="2" maxlength="5000"></textarea></label>
     <section id="cloudRatings" class="ratings" aria-label="Quality ratings"></section>
     <div class="cloud-actions"><button id="saveCloudReview" type="submit">Save review</button>
      <label class="autoplay-label"><input id="reviewAutoSave" type="checkbox"> Save after fourth rating</label>
     </div>
    </form>
    <details id="reviewDefects" class="enhanced-review" hidden><summary>Enhanced review</summary><div id="defectControls" class="actions"></div>
     <div id="defectList"></div><p id="defectStatus" role="status"></p><button type="button" id="completeDefects">Mark review complete</button></details>
    <section id="reviewFeedbackList" aria-label="Team feedback" hidden></section>
   </section>
  </div>
  <details id="reviewGeneration" class="cloud-review-generation" hidden>
   <summary>Queue generation</summary>
   <p id="reviewGenerationStatus" role="status"></p>
   <form id="reviewGenerateForm" class="desktop-controls">
    <label>Track and variant<select name="input" required></select></label>
    <label>Repetitions<input type="number" name="repetitions" min="1" max="100" value="1" required></label>
    <button type="submit">Queue to Cloud Review</button>
   </form>
   <ul id="reviewRequests" aria-label="Generation requests"></ul>
  </details>`;
 const q=id=>document.getElementById(id),track=q('reviewTrack'),audio=q('reviewAudio');
 const form=q('cloudTakeReview'),generation=q('reviewGenerateForm'),status=q('reviewStatus');
 const queue=q('reviewQueueFilter'),playback=initReviewPlayback(root,audio);
 let profile,takes=[],selected=null,next=null,sequence=0,waveRequest=0,pending=false,scores={},lastSaved=null,ratingIndex=0;
 const ratings=mountReviewRatings(q('cloudRatings'),(key,score)=>{
  if(!selected||pending||!can('review'))return;
  scores[key]=score;const missing=SCORES.findIndex(([id])=>scores[id]===undefined);
  if(missing>=0)ratingIndex=missing;
  paintScores();
  if(!selected.review&&q('reviewAutoSave').checked&&complete())void action(()=>save(true))();
 });
 const defectReview=initDefectReview({
  api:(path,value)=>send(path.replace('/tracks/','/collaboration/takes/'),value),
  reviewer:()=>profile?.username,time:()=>audio.currentTime,canMark:()=>Boolean(selected&&audio.readyState>=1),seek:playback.seek
 });
 const complete=()=>SCORES.every(([key])=>Number.isInteger(scores[key]));
 function paintScores(){
  ratings.paint(scores,pending);
  root.querySelectorAll('.rating').forEach((row,index)=>row.classList.toggle('keyboard-active',index===ratingIndex));
  q('saveCloudReview').disabled=!complete()||pending;
 }

 const staff=()=>['owner','studio'].includes(profile?.role);
 const can=permission=>Boolean(profile?.permissions.includes(permission));
 const visible=take=>take.publication_status==='published'?'Published':take.publication_status==='selected'?'Flagged for publishing':staff()?(take.shared?'Shared':'Private'):'';
 const canEdit=take=>can(take.publication_status==='published'?'edit_published':'prepare');
 function list(){
  q('reviewList').replaceChildren(...takes.map(take=>{
   const item=document.createElement('li'),button=document.createElement('button');
   button.type='button';button.className='cloud-take';button.setAttribute('aria-pressed',String(take===selected));
   button.innerHTML='<strong>'+esc(take.title)+'</strong><span>'+[take.style,audioTime(take.duration),take.generation_id.slice(0,8),take.bookmarked?'Bookmarked':'',take.rejected?'Rejected':take.skipped?'Skipped':take.review?'Reviewed':visible(take)].filter(Boolean).map(esc).join(' · ')+'</span>';
   button.onclick=()=>{if(!pending)select(take);};item.append(button);return item;
  }));
  q('reviewMore').hidden=next===null;
  q('reviewQueueCount').textContent=takes.length?String(takes.length)+(next===null?'':'+'):'';
 }
 function actions(){
  if(!selected)return;
  const take=selected;
  q('reviewDetails').textContent=[take.cluster,take.style,audioTime(take.duration),visible(take)].filter(Boolean).join(' · ');
  q('reviewShare').textContent=take.shared?'Hide from team':'Share with assigned team';
  q('reviewShare').hidden=q('reviewFeedback').hidden=!staff();
  q('reviewFlag').hidden=!can('flag')||take.publication_status!=='not_selected';
  q('reviewPrep').hidden=!canEdit(take);q('reviewPrep').textContent=take.publication_status==='published'?'Edit published release':'Open in Preparation';
  q('reviewFinish').hidden=!can('publish')||!take.master_id||canEdit(take);
  q('reviewPrevious').disabled=!lastSaved||lastSaved.generation_id===take.generation_id;
  q('reviewSkip').hidden=q('reviewBookmark').hidden=q('reviewReject').hidden=!can('review');
  q('reviewSkip').textContent=take.skipped?'Return to queue':'Skip';
  q('reviewBookmark').setAttribute('aria-pressed',String(Boolean(take.bookmarked)));
  q('reviewReject').setAttribute('aria-pressed',String(Boolean(take.rejected)));
  root.querySelector('#compositionGenre').textContent=take.cluster||take.style||'';
 }
 function select(take){
  const ticket=++waveRequest;
  selected=take;audio.pause();q('reviewFeedbackList').hidden=true;q('reviewFeedbackList').replaceChildren();
  q('reviewTake').hidden=!take;status.textContent='';form.reset();list();
  q('reviewAutoSave').checked=readPreference('review-autosave',true);
  q('reviewAutoplay').checked=readPreference('review-autoplay',false);
  scores=take?.review?{...take.review}:{};ratingIndex=0;
  if(!take){audio.removeAttribute('src');audio.load();playback.select(null);defectReview.select(null);return;}
  q('reviewTitle').textContent=take.title;audio.src='/api'+takePath(take,'audio');
  playback.select(take);
  void send(takePath(take,'waveform')).then(wave=>{if(ticket===waveRequest)playback.waveform(wave);})
    .catch(()=>{if(ticket===waveRequest)playback.waveform(null);});
  form.hidden=!can('review');
  form.elements.note.value=take.review?.note??'';
  defectReview.select(can('review')?{id:take.generation_id,duration:take.duration}:null);
  actions();paintScores();
 }
 function readPreference(key,fallback){
  try{const value=localStorage.getItem('gbr:'+key);return value===null?fallback:value==='1';}
  catch{return fallback;}
 }
 for(const [id,key] of [['reviewAutoSave','review-autosave'],['reviewAutoplay','review-autoplay']]){
  q(id).onchange=()=>{try{localStorage.setItem('gbr:'+key,q(id).checked?'1':'0');}catch{}};
 }
 async function load(before=null){
  const ticket=++sequence;
  const query=new URLSearchParams({queue:queue.value});
  if(track.value)query.set('track',track.value);
  if(before!==null)query.set('before',before);
  const data=await send('/collaboration/takes?'+query);
  if(ticket!==sequence)return;
  if(before===null){
   const filter=track.value,gid=selected?.generation_id;
   track.replaceChildren(new Option('All tracks',''),...data.tracks.map(t=>new Option(t.title,t.id)));
   track.value=data.tracks.some(t=>t.id===filter)?filter:'';
   takes=data.takes;next=data.next_before;
   const current=takes.find(t=>t.generation_id===gid);
   if(current){Object.assign(selected,current);takes[takes.indexOf(current)]=selected;actions();}
   else select(takes[0]||null);
   list();
  }else{takes.push(...data.takes);next=data.next_before;list();}
  if(!takes.length)status.textContent='No takes in this queue.';
 }
 function action(fn){
  return async event=>{
   event?.preventDefault();if(pending)return;
   pending=true;const button=event?.submitter||event?.currentTarget;
   if(button instanceof HTMLButtonElement)button.disabled=true;
   try{await fn();}catch(error){status.textContent=error.message;}
   finally{pending=false;if(button instanceof HTMLButtonElement)button.disabled=false;paintScores();}
  };
 }
 async function loadGeneration(){
  const data=await send('/collaboration/generation');
  if(root.hidden||!can('generate'))return;
  const input=generation.elements.input,chosen=input.value;
  input.replaceChildren(new Option('Choose a track and variant',''),...data.inputs.map(row=>new Option(row.title+' · '+row.version,row.id)));
  if(data.inputs.some(row=>row.id===chosen))input.value=chosen;
  generation.querySelector('button').disabled=!data.inputs.length;
  q('reviewGenerationStatus').textContent=!data.inputs.length?'No generation inputs for your assigned tracks.':data.online?'Desktop connected.':'Desktop offline. Requests wait for it to connect.';
  q('reviewRequests').innerHTML=data.requests.map(row=>'<li>'+esc('Generation · '+row.state+(row.error?' · '+row.error:''))+'</li>').join('');
 }
 q('reviewReload').onclick=action(async()=>{await load();if(can('generate')&&q('reviewGeneration').open)await loadGeneration();});
 track.onchange=queue.onchange=action(async()=>{select(null);await load();});
 q('reviewMore').onclick=action(()=>load(next));
 q('reviewPrevious').onclick=()=>{if(!pending&&lastSaved)select(lastSaved);};
 async function advance(){
  const current=selected;
  let index=takes.indexOf(current)+1;
  if(index>=takes.length&&next!==null)await load(next);
  const nextTake=takes.slice(index).find(take=>!take.review&&!take.skipped&&!take.rejected)
    ||takes.find(take=>take!==current&&!take.review&&!take.skipped&&!take.rejected);
  if(!nextTake){audio.pause();return;}
  select(nextTake);
  if(q('reviewAutoplay').checked)await playback.start();
 }
 async function save(auto){
  if(!selected||!complete())return;
  const take=selected;
  const saved=await send(takePath(take,'review'),{...Object.fromEntries(SCORES.map(([key])=>[key,scores[key]])),
   note:form.elements.note.value,revision:take.review_revision});
  take.review=saved.review;take.review_revision=saved.revision;lastSaved=take;
  list();actions();
  if(auto)await advance();
  status.textContent='Review saved.';
 }
 form.onsubmit=action(()=>save(false));
 for(const [id,field,movesQueue] of [['reviewBookmark','bookmarked',false],['reviewReject','rejected',true],['reviewSkip','skipped',true]]){
  q(id).onclick=action(async()=>{
   const take=selected;
   const changed=await send(takePath(take,'queue'),{field,enabled:!take[field]});
   Object.assign(take,changed);list();actions();
   if(movesQueue&&take[field])await advance();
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
 q('reviewShare').onclick=action(async()=>{
  const take=selected;const value=await send(takePath(take,'share'),{shared:!take.shared});
  take.shared=value.shared;list();actions();status.textContent=value.shared?'Available to the assigned team.':'Take is private.';
 });
 q('reviewFeedback').onclick=action(async()=>{
  const data=await send(takePath(selected,'feedback')),feedback=q('reviewFeedbackList');
  feedback.innerHTML=data.reviews.length?data.reviews.map(review=>`<article><strong>${esc(review.reviewer)}</strong>
   <p>${SCORES.map(([key,label])=>esc(label+' '+review[key]+'/5')).join(' · ')}</p>
   ${review.note?'<p>'+esc(review.note)+'</p>':''}</article>`).join(''):'<p>No reviews yet.</p>';
  feedback.hidden=false;
 });
 q('reviewFlag').onclick=action(async()=>{
  const take=selected;
  await send(takePath(take,'flag'),{});take.publication_status='selected';list();actions();status.textContent='Flagged for publishing.';
 });
 q('reviewPrep').onclick=action(async()=>{
  const take=selected;
  await openPreparation(take.publication_status==='published'?{published:take.generation_id,onBack:()=>q('cloudReviewTab').click()}:{recording:take.generation_id});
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
 q('reviewGeneration').ontoggle=()=>{if(q('reviewGeneration').open&&can('generate'))loadGeneration().catch(error=>{q('reviewGenerationStatus').textContent=error.message;});};
 generation.onsubmit=action(async()=>{
  const values=Object.fromEntries(new FormData(generation));
  await send('/collaboration/generation',{input:values.input,repetitions:Number(values.repetitions),id:crypto.randomUUID().replaceAll('-','')});
  await loadGeneration();status.textContent='Generation requested.';
 });
 return {
  async open(account){
   if(profile?.username!==account.username){lastSaved=null;track.value='';queue.value='unreviewed';select(null);}
   profile=account;q('reviewGeneration').hidden=staff()||!can('generate');
   await load();
   if(!q('reviewGeneration').hidden&&q('reviewGeneration').open)await loadGeneration();
  },
  close(){sequence++;select(null);},
 };
}
