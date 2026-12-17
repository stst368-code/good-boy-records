const RIGHTS=[
 ['review','Review takes'],['flag','Flag for publishing'],['prepare','Edit and render drafts'],
 ['generate','Queue generations'],['publish','Publish new releases'],['edit_published','Edit published releases'],
];

export function initTeam({send,toast}){
 const dialog=document.getElementById('cloudTeamDialog');
 dialog.innerHTML=`<header><h2 id="cloudTeamTitle">Team</h2><button type="button" data-close>Close</button></header>
  <label>Account<select id="teamAccount"></select></label>
  <form id="teamForm" class="team-form">
   <div class="team-grid"><label>Username<input name="login" required minlength="2" maxlength="40" autocapitalize="none" spellcheck="false"></label>
   <label>Display name<input name="display_name" required maxlength="80"></label></div>
   <label>Access<select name="role"><option value="scoped">Assigned tracks</option><option value="studio">Full Studio</option></select></label>
   <div id="teamScope"><fieldset><legend>Permissions</legend><div class="team-permissions">${RIGHTS.map(([key,label])=>`<label class="cloud-check"><input type="checkbox" name="permission" value="${key}"> ${label}</label>`).join('')}</div></fieldset>
    <label>Assign track<select id="teamTrack"></select></label><button id="teamAddTrack" type="button">Add track</button>
    <ul id="teamTrackList" aria-label="Assigned tracks"></ul>
   </div>
   <label class="cloud-check"><input type="checkbox" name="enabled" checked> Account enabled</label>
   <div class="cloud-actions"><button type="submit" class="primary">Save account</button><button id="teamInvite" type="button" hidden>Create setup link</button></div>
   <p id="teamStatus" role="status"></p>
   <div id="teamInviteLink" hidden><label>Private setup link<input id="teamLink" type="url" readonly></label><button id="teamCopy" type="button">Copy link</button></div>
  </form>`;
 const q=id=>document.getElementById(id),form=q('teamForm'),people=q('teamAccount'),status=q('teamStatus');
 const fields=form.elements,tracks=new Set();
 let users=[],titles=new Map(),busy=false;
 const wrap=fn=>async event=>{
  event?.preventDefault();if(busy)return;busy=true;
  try{await fn();}catch(error){status.textContent=error.message;}finally{busy=false;}
 };
 function scope(){
  q('teamScope').hidden=fields.role.value!=='scoped';
  q('teamTrackList').replaceChildren(...[...tracks].map(id=>{
   const item=document.createElement('li'),remove=document.createElement('button');
   const text=titles.get(id)||'Song '+id;
   remove.type='button';remove.textContent='Remove';remove.setAttribute('aria-label','Remove '+text);
   remove.onclick=()=>{tracks.delete(id);scope();};item.append(text,remove);return item;
  }));
  q('teamTrack').replaceChildren(new Option('Choose a track',''),...[...titles].filter(([id])=>!tracks.has(id)).map(([id,title])=>new Option(title+' · '+id,id)));
 }
 function select(){
  const user=users.find(row=>row.username===people.value);
  form.reset();tracks.clear();
  fields.login.value=user?.username||'';fields.login.readOnly=Boolean(user);
  fields.display_name.value=user?.display_name||'';fields.role.value=user?.role||'scoped';
  fields.enabled.checked=user?Boolean(user.enabled):true;
  for(const input of form.querySelectorAll('[name=permission]'))input.checked=user?user.permissions.includes(input.value):input.value==='review';
  for(const id of user?.tracks||[])tracks.add(id);
  q('teamInvite').hidden=!user?.enabled;q('teamInvite').textContent=user?.has_password?'Create password reset link':'Create setup link';
  q('teamInviteLink').hidden=true;q('teamLink').value='';status.textContent='';scope();
 }
 async function load(login=people.value){
  const reply=await send('/cloud/admin/users');users=reply.users;
  titles=new Map(reply.tracks.map(({id,title})=>[id,title]));
  people.replaceChildren(new Option('New account',''),...users.map(u=>new Option(u.display_name+(u.enabled?'':' · Disabled'),u.username)));
  people.value=users.some(row=>row.username===login)?login:'';
  select();
 }
 dialog.querySelector('[data-close]').onclick=()=>dialog.close();
 dialog.addEventListener('close',()=>{q('teamInviteLink').hidden=true;q('teamLink').value='';});
 people.onchange=select;fields.role.onchange=scope;
 q('teamAddTrack').onclick=()=>{if(q('teamTrack').value){tracks.add(q('teamTrack').value);scope();}};
 form.onsubmit=wrap(async()=>{
  const user=users.find(row=>row.username===people.value);
  const reply=await send('/cloud/admin/users',{username:fields.login.value,display_name:fields.display_name.value,role:fields.role.value,
    enabled:fields.enabled.checked,revision:user?.revision??null,tracks:[...tracks],
    permissions:[...form.querySelectorAll('[name=permission]:checked')].map(input=>input.value)});
  await load(reply.login);status.textContent='Account saved.';
 });
 q('teamInvite').onclick=wrap(async()=>{
  const {login,code}=await send('/cloud/admin/users/'+encodeURIComponent(people.value)+'/invite',{});
  const url=new URL(location.pathname,location.origin);url.hash=new URLSearchParams({setup:login,code}).toString();
  q('teamLink').value=url.href;q('teamInviteLink').hidden=false;status.textContent='This one-time link expires in 24 hours.';
 });
 q('teamCopy').onclick=async()=>{
  const field=q('teamLink');
  try{await navigator.clipboard.writeText(field.value);toast('Setup link copied.');}catch{field.focus();field.select();}
 };
 return {async open(){dialog.showModal();try{await load();}catch(error){status.textContent=error.message;}}};
}
