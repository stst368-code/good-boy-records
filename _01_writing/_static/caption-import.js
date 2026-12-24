const node=(parent,tag,text,cls)=>{const e=document.createElement(tag);if(text!=null)e.textContent=text;if(cls)e.className=cls;parent.append(e);return e;};
const button=(parent,text,action)=>{const b=node(parent,'button',text);b.type='button';b.onclick=action;return b;};
const label=(parent,text,field)=>{const row=node(parent,'label',text);row.append(field);return row;};
const human=kind=>kind.replace('phrase.','Caption phrase: ').replaceAll('_',' ');

export function captionImporter(panel,{api,apply,roots,origin,currentRoot,toast}){
  const dialog=node(panel,'dialog',null,'cd-import-dialog');
  dialog.setAttribute('aria-label','Paste / Import Caption');
  const header=node(dialog,'header',null,'writing-heading');
  node(header,'h2','Paste / Import Caption');
  const source=document.createElement('textarea');source.rows=8;source.maxLength=200000;source.placeholder='Paste a complete caption here…';source.setAttribute('aria-label','Pasted caption');
  const sourceLabel=label(dialog,'Original caption',source);
  const controls=node(dialog,'div',null,'cd-actions');
  const rootSelect=document.createElement('select');rootSelect.setAttribute('aria-label','Import genre root');label(controls,'Genre root',rootSelect);
  const analyze=button(controls,'Parse caption',()=>parse());
  const editText=button(controls,'Edit pasted caption',()=>{reset();source.focus();});editText.hidden=true;
  const status=node(dialog,'p',null,'subtle');status.setAttribute('role','status');
  node(dialog,'p','Green: matched · Yellow: suggested · Red: caption-only. Hover or select highlighted text to review.','subtle');
  const highlighted=node(dialog,'div',null,'cd-import-highlight');highlighted.setAttribute('aria-label','Highlighted caption');
  const pop=node(dialog,'div',null,'cd-import-pop');pop.hidden=true;
  const footer=node(dialog,'div',null,'cd-actions');
  const applyButton=button(footer,'Apply',commit);applyButton.className='primary';applyButton.disabled=true;
  button(footer,'Cancel',()=>dialog.close());
  let result=null,resolutions={},ignored=new Set(),request=0,hideTimer,active=null,marks=new Map();
  function hide(){clearTimeout(hideTimer);pop.hidden=true;active=null;}
  function delayedHide(){clearTimeout(hideTimer);hideTimer=setTimeout(hide,250);}
  pop.onpointerenter=()=>clearTimeout(hideTimer);pop.onpointerleave=delayedHide;
  pop.onfocusin=()=>clearTimeout(hideTimer);
  pop.onfocusout=e=>{if(e.relatedTarget&&!pop.contains(e.relatedTarget))delayedHide();};
  dialog.addEventListener('close',()=>{request++;hide();});
  dialog.addEventListener('scroll',hide);highlighted.addEventListener('scroll',hide);
  function reset(){
    request++;result=null;resolutions={};ignored=new Set();marks.clear();applyButton.disabled=true;analyze.disabled=false;hide();
    sourceLabel.hidden=false;editText.hidden=true;analyze.hidden=false;highlighted.hidden=true;highlighted.replaceChildren();status.textContent='Parse the pasted text to review matches.';
  }
  source.oninput=reset;rootSelect.onchange=()=>{reset();if(source.value.trim())void parse();};
  async function match(){return api('/writing/caption-import',{text:source.value,root:rootSelect.value,source:origin(),resolutions});}
  async function parse(){
    const id=++request;applyButton.disabled=true;analyze.disabled=true;status.textContent='Matching against the selected catalogue…';hide();
    try{
      const data=await match();if(id!==request)return;
      result=data;if(!data.root){status.textContent=data.message;return;}
      rootSelect.value=data.root;paint(data);sourceLabel.hidden=true;editText.hidden=false;analyze.hidden=true;highlighted.hidden=false;applyButton.disabled=false;
    }catch(e){if(id===request)status.textContent=e.message;}
    finally{if(id===request)analyze.disabled=false;}
  }
  const key=span=>span.start+':'+span.end;
  function stats(){
    const review=result.spans.filter(x=>x.status!=='exact');
    status.textContent=result.spans.filter(x=>x.status==='exact').length+' exact · '+Object.keys(resolutions).length+' accepted · '+review.filter(s=>!resolutions[key(s)]&&!ignored.has(key(s))).length+' to review (kept as caption-only if left unchanged)';
  }
  function decision(span,id){
    const k=key(span),mark=marks.get(k);
    if(id){resolutions[k]=id;ignored.delete(k);}else{delete resolutions[k];ignored.add(k);}
    if(mark){mark.className='cd-match-'+(id?'exact':'unmatched');mark.title=id?'Accepted · validated when applied':'Keep original text only';}
    stats();hide();
  }
  function show(span,mark){
    clearTimeout(hideTimer);if(active===mark&&!pop.hidden)return;active=mark;pop.replaceChildren();pop.hidden=false;
    node(pop,'strong',human(span.field));
    for(const item of span.choices||[]){
      const row=node(pop,'div',null,'cd-import-choice');node(row,'span',item.label+' · '+human(item.kind));
      button(row,'Accept',()=>decision(span,item.id));
    }
    button(pop,'Keep as caption text',()=>decision(span,null));
    if(span.status==='unmatched'&&span.kinds?.length){
      const details=node(pop,'details');node(details,'summary','Add as new brick');
      const name=document.createElement('input');name.value=span.label;name.maxLength=500;label(details,'Brick name',name);
      const category=document.createElement('select');
      const preferred=span.label.split(/\s+/).length<=4?span.kinds[0]:span.kinds.find(k=>k.startsWith('phrase.'))||span.kinds[0];
      for(const kind of span.kinds)category.add(new Option(human(kind),kind));category.value=preferred;
      label(details,'Catalogue category',category);
      const add=button(details,'Confirm and add',async()=>{
        if(!name.value.trim()||!confirm('Add this reusable custom brick to '+result.root+'? It remains in the catalogue even if you cancel this import.'))return;
        add.disabled=true;const id=request;
        try{const item=await api('/writing/caption-custom-component',{root:result.root,kind:category.value,label:name.value.trim()});if(id===request)decision(span,item.id);}
        catch(e){toast(e.message);}finally{add.disabled=false;}
      });
    }
    const r=mark.getBoundingClientRect(),bounds=dialog.getBoundingClientRect();
    pop.style.left=Math.max(bounds.left+8,Math.min(r.left,bounds.right-pop.offsetWidth-8))+'px';
    pop.style.top=Math.max(bounds.top+8,Math.min(r.bottom+3,bounds.bottom-pop.offsetHeight-8))+'px';
  }
  function paint(data){
    highlighted.replaceChildren();marks.clear();
    const chars=Array.from(source.value);let pos=0;
    for(const span of data.spans){
      if(span.start<pos)continue;
      highlighted.append(document.createTextNode(chars.slice(pos,span.start).join('')));
      const mark=node(highlighted,'mark',chars.slice(span.start,span.end).join(''),'cd-match-'+span.status);marks.set(key(span),mark);
      mark.title=span.status==='exact'?'Mapped · '+human(span.kind):'Select to review match';
      if(span.status!=='exact'){
        mark.tabIndex=0;mark.setAttribute('role','button');mark.onpointerenter=()=>show(span,mark);mark.onpointerleave=delayedHide;
        mark.onfocus=()=>show(span,mark);mark.onclick=()=>show(span,mark);mark.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();show(span,mark);pop.querySelector('button')?.focus();}};
      }
      pos=span.end;
    }
    highlighted.append(document.createTextNode(chars.slice(pos).join('')));stats();
  }
  async function commit(){
    if(!result?.recipe)return;
    hide();applyButton.disabled=true;analyze.disabled=true;const id=++request;
    try{
      const final=Object.keys(resolutions).length?await match():result;if(id!==request)return;
      const unresolved=Object.entries(resolutions).filter(([k,v])=>!final.spans.some(s=>key(s)===k&&s.status==='exact'&&s.id===v));
      if(unresolved.length){for(const [k] of unresolved)delete resolutions[k];result=final;paint(final);status.textContent='Some accepted matches conflict with the caption structure. Review highlighted text or keep it as caption-only.';return;}
      if(final.recipe&&apply(final))dialog.close();
    }catch(e){if(id===request)status.textContent=e.message;}
    finally{if(id===request){applyButton.disabled=false;analyze.disabled=false;}}
  }
  return {open(text=''){
    reset();source.value=text;rootSelect.replaceChildren(new Option('Detect root from caption',''),...roots().map(r=>new Option(r,r)));
    rootSelect.value=currentRoot()||'';dialog.showModal();source.focus();if(text.trim())void parse();
  }};
}
