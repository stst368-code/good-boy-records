import {paintCompatibility} from './caption-cards.js';
export function componentBrowser(panel,api,genre,origin,add){
  const filters=document.createElement('div');
  filters.className='caption-meta';
  filters.innerHTML=`<label>Browse<select><option value="">All components</option><option value="review">Needs review</option></select></label>
    <label>Search<input type="search" placeholder="Instrument, vocal style, phrase…"></label>`;
  const kind=filters.querySelector('select'),search=filters.querySelector('input');
  const list=document.createElement('div'),status=document.createElement('span');
  status.setAttribute('role','status');
  const bar=document.createElement('div');
  bar.className='actions';
  function button(title,action){
    const el=document.createElement('button');
    el.type='button';el.textContent=title;el.onclick=action;
    return el;
  }
  const size=24;
  let offset=0,serial=0,timer,context=null;
  const prev=button('Previous',()=>{offset=Math.max(0,offset-size);load();});
  const next=button('Next',()=>{offset+=size;load();});
  bar.append(prev,status,next);
  panel.append(filters,bar,list);

  function scope(){
    return {root:genre.value,source:origin.value};
  }
  function query(params){
    return api('/writing/caption-components?'+new URLSearchParams({...scope(),...params}));
  }
  function line(parent,value,tag='p'){
    const node=document.createElement(tag);node.textContent=value;parent.append(node);return node;
  }
  const human=s=>s.replace('phrase.','Source phrase · ').replaceAll('_',' ');
  function entry(row){
    const details=document.createElement('details');
    const title=row.reason ? [row.reason,row.template,row.field] :
      [row.label,human(row.kind),row.sources.join(' + '),row.occurrences+(row.occurrences===1?' example':' examples')];
    line(details,title.filter(Boolean).join(' · '),'summary');
    if(row.reason){
      if(row.terms)line(details,row.terms.join(', '),'strong');
      line(details,row.text||'No source text available.');
    }else{
      let count=0,pending=false;
      const more=button('More examples',show);
      async function show(){
        if(pending)return;
        pending=true;more.disabled=true;
        try{
          const result=await query({component:row.id,offset:count,limit:5});
          more.remove();
          for(const ref of result.items){
            line(details,[ref.template,ref.source,human(ref.field)].join(' · '),'small');
            line(details,ref.text);
            if(ref.field!=='catalogue'){
              const listen=button('Find rated takes',async()=>{
                listen.disabled=true;
                try{
                  const data=await api('/writing/caption-auditions?'+new URLSearchParams({field:ref.field,template_id:ref.template}));
                  listen.textContent=data.recordings.length?'Rated takes':'No rated takes available';
                  for(const take of data.recordings){
                    line(details,take.title+' · '+take.score+'/5','small');
                    const audio=document.createElement('audio');audio.controls=true;audio.preload='none';
                    audio.src=take.playback_url;details.append(audio);
                  }
                }catch(e){listen.textContent=e.message;listen.disabled=false;}
              });
              details.append(listen);
            }
          }
          count+=result.items.length;
          if(count<result.total)details.append(more);
        }catch(error){line(details,error.message);}
        finally{pending=false;more.disabled=false;}
      }
      details.ontoggle=()=>{if(details.open&&!count)show();};
    }
    const rowEl=document.createElement('div');rowEl.className='cd-result';
    rowEl.append(details);
    if(row.id)rowEl.dataset.component=row.id;
    if(!row.reason){
      const insert=button('+',()=>add(row));
      insert.setAttribute('aria-label','Add '+row.label);rowEl.append(insert);
    }
    list.append(rowEl);
  }
  async function load(){
    const current=++serial;
    list.replaceChildren();prev.disabled=next.disabled=true;
    if(!panel.open||panel.hidden)return;
    status.textContent='Loading components…';
    try{
      const review=kind.value==='review';
      const result=await query({kind:review?'':kind.value,review,q:search.value,offset,limit:size});
      if(current!==serial)return;
      const selected=kind.value;
      const names=Object.keys(result.kinds).sort();
      if(selected&&!review&&!names.includes(selected))names.push(selected);
      kind.replaceChildren(new Option('All components',''),new Option('Needs review ('+result.review_count+')','review'),
        ...names.map(name=>new Option(human(name)+' ('+(result.kinds[name]||0)+')',name)));
      kind.value=selected;
      prev.disabled=!offset;next.disabled=offset+size>=result.total;
      status.textContent=result.total ? (offset+1)+'–'+(offset+result.items.length)+' of '+result.total :
        'No matches. Try Both or change your search.';
      result.items.forEach(entry);
      paintCompatibility(list,context);
    }catch(error){if(current===serial)status.textContent=error.message;}
  }
  function refresh(){
    clearTimeout(timer);offset=0;panel.hidden=!genre.value;load();
  }
  panel.ontoggle=refresh;kind.onchange=refresh;
  search.oninput=()=>{serial++;clearTimeout(timer);timer=setTimeout(refresh,200);};
  return {refresh,compatibility(value){context=value;paintCompatibility(list,context);},reset(){kind.value='';search.value='';refresh();}};
}
