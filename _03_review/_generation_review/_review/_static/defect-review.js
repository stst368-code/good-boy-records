const categories={
  w:{id:'glitch',label:'Audio glitch',colour:'#ff9e79'},
  a:{id:'inconsistency',label:'Inconsistency',colour:'#f0cc68'},
  s:{id:'invented_lyrics',label:'Invented lyrics',colour:'#a6d2ff'},
  d:{id:'breakdown',label:'Musical breakdown',colour:'#e2adfa'},
};
const choices=Object.values(categories);

export function initDefectReview({api,reviewer,time,canMark,seek}){
  const get=id=>document.getElementById(id);
  const details=get('reviewDefects'), controls=get('defectControls'), list=get('defectList'),
    timeline=get('defectTimeline'), status=get('defectStatus'), complete=get('completeDefects');
  let current,track;
  const sessions=new Map();
  const button=(name,action)=>{
    const element=document.createElement('button');element.type='button';element.textContent=name;
    element.onclick=action;return element;
  };

  function save(done){
    const session=current;
    if(!session?.loaded)return;
    session.completed=done;
    const markers=structuredClone(session.markers);
    status.textContent='Saving…';
    session.pending=session.pending.catch(()=>{}).then(async()=>{
      if(reviewer()!==session.reviewer)throw Error('Return to the original reviewer to save these markers.');
      const result=await api('/tracks/'+session.gid+'/defects',{revision:session.revision,completed:done,markers});
      session.revision=result.revision;session.error='';
    }).catch(error=>{session.error=error.message;}).finally(()=>{
      if(current===session){status.textContent=session.error||description(session);reload.hidden=!session.error;}
    });
  }

  function description(session){
    if(session.completed)return session.markers.length?'Complete · '+session.markers.length+' markers':'Complete · No defects';
    return session.markers.length?'Draft · '+session.markers.length+' markers':'Awaiting a completed review';
  }

  function paint(){
    list.replaceChildren();timeline.replaceChildren();
    timeline.hidden=!details.open||!current?.loaded;
    complete.disabled=!current?.loaded;
    for(const item of controls.children)item.disabled=!current?.loaded;
    if(!current?.loaded)return;
    complete.textContent=current.completed?'Review complete':'Mark review complete';
    status.textContent=current.error||description(current);
    for(const marker of [...current.markers].sort((a,b)=>a.seconds-b.seconds)){
      const category=choices.find(value=>value.id===marker.category);
      const title=category.label+' at '+marker.seconds.toFixed(2)+' seconds';
      const pin=button('',()=>seek(marker.seconds));pin.title=title;pin.setAttribute('aria-label',title);
      pin.style.setProperty('--marker-colour',category.colour);
      pin.style.left=Math.max(0,Math.min(100,100*marker.seconds/track.duration))+'%';timeline.append(pin);
      const row=document.createElement('div');row.className='defect-row';
      row.style.setProperty('--marker-colour',category.colour);
      const seconds=document.createElement('input');seconds.type='number';seconds.step='.01';seconds.min='0';
      seconds.max=track.duration;seconds.value=marker.seconds.toFixed(2);seconds.setAttribute('aria-label','Marker time in seconds');
      seconds.onchange=()=>{
        if(!Number.isFinite(seconds.valueAsNumber)||!seconds.validity.valid){seconds.value=marker.seconds.toFixed(2);return;}
        marker.seconds=seconds.valueAsNumber;save(false);paint();
      };
      const select=document.createElement('select');select.setAttribute('aria-label','Defect category');
      select.replaceChildren(...choices.map(choice=>new Option(choice.label,choice.id,false,choice.id===marker.category)));
      select.onchange=()=>{marker.category=select.value;save(false);paint();};
      const remove=button('Delete',()=>{current.markers=current.markers.filter(item=>item!==marker);save(false);paint();});
      const jump=button('Seek',()=>seek(marker.seconds));
      jump.setAttribute('aria-label','Seek to '+title);remove.setAttribute('aria-label','Delete '+title);
      row.append(jump,seconds,select,remove);list.append(row);
    }
  }

  function mark(category){
    if(!current?.loaded)return;
    if(!canMark()){status.textContent='Play or seek this take to place a marker.';return;}
    if(current.markers.length>=500){status.textContent='This pass has 500 markers.';return;}
    const position=Math.min(track.duration,Math.max(0,time()));
    const id=Array.from(crypto.getRandomValues(new Uint8Array(16)),byte=>byte.toString(16).padStart(2,'0')).join('');
    current.markers.push({id,category:category.id,seconds:Math.round(position*1000)/1000});
    save(false);paint();
  }

  for(const [key,category] of Object.entries(categories)){
    const element=button(`${key.toUpperCase()} · ${category.label}`,()=>mark(category));
    element.style.setProperty('--marker-colour',category.colour);controls.append(element);
  }
  complete.onclick=()=>{save(true);paint();};
  const reload=button('Reload markers',()=>{sessions.delete(current.key);void load();});
  reload.hidden=true;status.after(reload);
  async function load(){
    reload.hidden=true;
    if(!details.open||!track){paint();return;}
    const person=reviewer(),key=person+':'+track.id;
    if(sessions.has(key)){current=sessions.get(key);paint();return;}
    const session={key,gid:track.id,reviewer:person,pending:Promise.resolve()};
    current=session;sessions.set(key,session);paint();status.textContent='Loading markers…';
    try{Object.assign(session,await api('/tracks/'+session.gid+'/defects'),{loaded:true});if(current===session)paint();}
    catch(error){sessions.delete(key);if(current===session){status.textContent=error.message;reload.hidden=false;}}
  }
  details.ontoggle=()=>{void load();};

  return {
    select(value){current=null;track=value;details.hidden=!track;void load();},
    key(key){if(!details.open||!current?.loaded||!categories[key])return false;mark(categories[key]);return true;},
  };
}
