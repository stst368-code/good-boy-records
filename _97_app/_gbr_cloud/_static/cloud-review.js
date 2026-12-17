const SCORES=[['audio_quality','Audio quality'],['composition','Composition'],['consistency','Consistency'],['realism','Realism']];
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const audioTime=seconds=>Math.floor(seconds/60)+':'+String(Math.floor(seconds%60)).padStart(2,'0');
const takePath=(take,action)=>'/collaboration/takes/'+encodeURIComponent(take.generation_id)+'/'+action;

export function initCloudReview({send,api,openPreparation}){
 const root=document.getElementById('cloudReview');
 root.innerHTML=`<header class="cloud-review-header"><h1>Cloud Review</h1><button id="reviewReload" type="button">Refresh</button></header>
  <p id="reviewStatus" role="status"></p>
  <div class="cloud-review-layout">
   <section>
    <label>Track<select id="reviewTrack"><option value="">All tracks</option></select></label>
    <ul id="reviewList" aria-label="Takes"></ul>
    <button id="reviewMore" type="button" hidden>Load more</button>
   </section>
   <section id="reviewTake" hidden>
    <h2 id="reviewTitle"></h2><p id="reviewDetails"></p>
    <audio id="reviewAudio" controls preload="none" aria-label="Selected take"></audio>
    <form id="cloudTakeReview" hidden>
     <div class="team-grid">${SCORES.map(([key,label])=>`<label>${label}<select name="${key}" required><option value="">Choose</option>${[0,1,2,3,4,5].map(n=>`<option value="${n}">${n}</option>`).join('')}</select></label>`).join('')}</div>
     <label>Notes<textarea name="note" rows="3" maxlength="5000"></textarea></label>
     <button type="submit">Save review</button>
    </form>
    <div class="cloud-actions">
     <button id="reviewShare" type="button" hidden></button><button id="reviewFeedback" type="button" hidden>Team feedback</button>
     <button id="reviewFlag" type="button" hidden>Flag for publishing</button>
     <button id="reviewPrep" type="button" hidden>Open in Preparation</button>
     <button id="reviewFinish" type="button" hidden>Publish rendered master</button>
    </div>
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
 let profile,takes=[],selected=null,next=null,sequence=0,pending=false;
 const staff=()=>['owner','studio'].includes(profile?.role);
 const can=permission=>Boolean(profile?.permissions.includes(permission));
 const visible=take=>take.publication_status==='published'?'Published':take.publication_status==='selected'?'Flagged for publishing':staff()?(take.shared?'Shared':'Private'):'';
 const canEdit=take=>can(take.publication_status==='published'?'edit_published':'prepare');
 function list(){
  q('reviewList').replaceChildren(...takes.map(take=>{
   const item=document.createElement('li'),button=document.createElement('button');
   button.type='button';button.className='cloud-take';button.setAttribute('aria-pressed',String(take===selected));
   button.innerHTML='<strong>'+esc(take.title)+'</strong><span>'+[take.style,audioTime(take.duration),take.generation_id.slice(0,8),take.review?'Reviewed':visible(take)].filter(Boolean).map(esc).join(' · ')+'</span>';
   button.onclick=()=>{if(!pending)select(take);};item.append(button);return item;
  }));
  q('reviewMore').hidden=next===null;
 }
 function actions(){
  if(!selected)return;
  const take=selected;
  q('reviewDetails').textContent=[take.style,audioTime(take.duration),visible(take)].filter(Boolean).join(' · ');
  q('reviewShare').textContent=take.shared?'Hide from team':'Share with assigned team';
  q('reviewShare').hidden=q('reviewFeedback').hidden=!staff();
  q('reviewFlag').hidden=!can('flag')||take.publication_status!=='not_selected';
  q('reviewPrep').hidden=!canEdit(take);q('reviewPrep').textContent=take.publication_status==='published'?'Edit published release':'Open in Preparation';
  q('reviewFinish').hidden=!can('publish')||!take.master_id||canEdit(take);
 }
 function select(take){
  selected=take;audio.pause();q('reviewFeedbackList').hidden=true;q('reviewFeedbackList').replaceChildren();
  q('reviewTake').hidden=!take;status.textContent='';form.reset();list();
  if(!take){audio.removeAttribute('src');audio.load();return;}
  q('reviewTitle').textContent=take.title;audio.src='/api'+takePath(take,'audio');
  form.hidden=!can('review');
  for(const [key] of SCORES)form.elements[key].value=take.review?.[key]??'';
  form.elements.note.value=take.review?.note??'';
  actions();
 }
 async function load(before=null){
  const ticket=++sequence;
  const query=new URLSearchParams();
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
   if(!current&&gid)select(null);
   else if(current){Object.assign(selected,current);takes[takes.indexOf(current)]=selected;actions();}
   list();
  }else{takes.push(...data.takes);next=data.next_before;list();}
  status.textContent=takes.length?'':staff()?'Opted-in generations will appear here when their audio uploads.':'Shared takes will appear here.';
 }
 function action(fn){
  return async event=>{
   event?.preventDefault();if(pending)return;
   pending=true;const button=event?.submitter||event?.currentTarget;
   if(button instanceof HTMLButtonElement)button.disabled=true;
   try{await fn();}catch(error){status.textContent=error.message;}
   finally{pending=false;if(button instanceof HTMLButtonElement)button.disabled=false;}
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
 track.onchange=action(async()=>{select(null);await load();});
 q('reviewMore').onclick=action(()=>load(next));
 form.onsubmit=action(async()=>{
  const take=selected,values=Object.fromEntries(new FormData(form));
  const scores=Object.fromEntries(SCORES.map(([key])=>[key,Number(values[key])]));
  const saved=await send(takePath(take,'review'),{...scores,note:values.note,revision:take.review_revision});
  take.review=saved.review;take.review_revision=saved.revision;list();status.textContent='Review saved.';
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
   profile=account;q('reviewGeneration').hidden=staff()||!can('generate');
   await load();
   if(!q('reviewGeneration').hidden&&q('reviewGeneration').open)await loadGeneration();
  },
  close(){sequence++;audio.pause();},
 };
}
