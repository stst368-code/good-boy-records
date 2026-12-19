const node=(parent,tag,text,cls)=>{const el=document.createElement(tag);if(text!=null)el.textContent=text;if(cls)el.className=cls;parent.append(el);return el;};
const button=(parent,text,fn)=>{const el=node(parent,'button',text);el.type='button';el.onclick=fn;return el;};
const label=(parent,title,input)=>{const el=node(parent,'label',title);el.append(input);return el;};
const human=kind=>kind.replace('phrase.','Caption phrase: ').replaceAll('_',' ');

export function captionImporter(panel,{api,apply,roots,origin,currentRoot,toast}){
  const dialog=node(panel,'dialog',null,'cd-import-dialog');
  dialog.setAttribute('aria-label','Paste / Import Caption');
  const header=node(dialog,'header',null,'writing-heading');
  node(header,'h2','Paste / Import Caption');
  const close=button(header,'Cancel',()=>dialog.close());
  const source=document.createElement('textarea');source.rows=8;source.maxLength=200000;source.placeholder='Paste a complete caption here…';source.setAttribute('aria-label','Pasted caption');
  label(dialog,'Original caption',source);
  const controls=node(dialog,'div',null,'cd-actions');
  const rootSelect=document.createElement('select');rootSelect.setAttribute('aria-label','Import genre root');label(controls,'Genre root',rootSelect);
  const analyze=button(controls,'Parse caption',()=>parse());
  const status=node(dialog,'p',null,'subtle');status.setAttribute('role','status');
  const columns=node(dialog,'div',null,'cd-import-columns');
  const left=node(columns,'section');node(left,'h3','Matched caption');
  const legend=node(left,'p','Green: exact · Yellow: review · Red: caption-only','subtle');
  const highlighted=node(left,'pre',null,'cd-import-highlight');highlighted.setAttribute('aria-label','Highlighted caption');
  const right=node(columns,'section');node(right,'h3','Proposed form selections');
  const form=node(right,'div',null,'cd-import-fields');
  const issues=node(right,'div',null,'cd-import-issues');
  const footer=node(dialog,'div',null,'cd-actions');
  const applyButton=button(footer,'Apply',()=>{if(result?.recipe&&apply(result)){dialog.close();}});
  applyButton.className='primary';applyButton.disabled=true;
  button(footer,'Cancel',()=>dialog.close());
  let result=null,resolutions={},request=0;
  function reset(){
    request++;result=null;resolutions={};applyButton.disabled=true;analyze.disabled=false;
    highlighted.replaceChildren();form.replaceChildren();issues.replaceChildren();status.textContent='Parse the pasted text to review matches.';
  }
  source.oninput=reset;rootSelect.onchange=()=>{reset();if(source.value.trim())void parse();};
  async function parse(){
    const id=++request;applyButton.disabled=true;analyze.disabled=true;status.textContent='Matching against the selected catalogue…';
    try{
      const data=await api('/writing/caption-import',{text:source.value,root:rootSelect.value,source:origin(),resolutions});
      if(id!==request)return;
      result=data;
      if(!data.root){status.textContent=data.message;return;}
      rootSelect.value=data.root;paint(data);applyButton.disabled=false;
    }catch(e){if(id===request)status.textContent=e.message;}
    finally{if(id===request)analyze.disabled=false;}
  }
  async function resolve(span,id){
    resolutions[span.start+':'+span.end]=id;await parse();
  }
  function paint(data){
    highlighted.replaceChildren();form.replaceChildren();issues.replaceChildren();
    const chars=Array.from(source.value);let pos=0;
    for(const span of data.spans){
      if(span.start<pos)continue;
      highlighted.append(document.createTextNode(chars.slice(pos,span.start).join('')));
      const mark=node(highlighted,'mark',chars.slice(span.start,span.end).join(''),'cd-match-'+span.status);
      mark.title=span.status==='exact'?'Mapped · '+human(span.kind):span.status==='partial'?'Review required':'Kept as caption-only text';
      pos=span.end;
    }
    highlighted.append(document.createTextNode(chars.slice(pos).join('')));
    for(const [key,value] of Object.entries(data.fields))if(value){
      const row=node(form,'div');node(row,'strong',human(key));node(row,'p',value);
    }
    const exact=data.spans.filter(x=>x.status==='exact').length;
    const review=data.spans.filter(x=>x.status!=='exact');
    status.textContent=exact+' matched · '+review.length+' need review or will remain caption-only. Nothing is added automatically.';
    for(const span of review){
      const card=node(issues,'article',null,'cd-import-issue');
      node(card,'strong',chars.slice(span.start,span.end).join(''));
      node(card,'small',human(span.field)+' · '+(span.status==='partial'?'Review match':'Caption-only'));
      if(span.status==='partial'&&!span.choices?.length)node(card,'small','Edit the pasted wording or set this value on the form after Apply.');
      if(span.choices?.length){
        const select=document.createElement('select');select.setAttribute('aria-label','Resolve '+span.label);
        select.add(new Option('Keep as caption-only text',''));
        for(const item of span.choices)select.add(new Option(item.label+' · '+human(item.kind),item.id));
        label(card,'Proposed match',select);
        const accept=button(card,'Confirm match',()=>{if(select.value)void resolve(span,select.value);});
        accept.disabled=true;select.onchange=()=>accept.disabled=!select.value;
      }
      if(span.status==='unmatched'&&span.kinds?.length){
        const details=node(card,'details');node(details,'summary','Add as new brick');
        const name=document.createElement('input');name.value=span.label;name.maxLength=500;label(details,'Brick name',name);
        const category=document.createElement('select');
        const preferred=span.label.split(/\s+/).length<=4?span.kinds[0]:span.kinds.find(k=>k.startsWith('phrase.'))||span.kinds[0];
        for(const kind of span.kinds)category.add(new Option(human(kind),kind));category.value=preferred;
        label(details,'Catalogue category',category);
        const add=button(details,'Confirm and add custom brick',async()=>{
          if(!name.value.trim()||!confirm('Add this reusable custom brick to '+data.root+'? It will remain in the catalogue even if you cancel this import.'))return;
          add.disabled=true;
          try{
            const item=await api('/writing/caption-custom-component',{root:data.root,kind:category.value,label:name.value.trim()});
            await resolve(span,item.id);
          }catch(e){toast(e.message);add.disabled=false;}
        });
      }
    }
  }
  return {
    open(text=''){
      reset();source.value=text;rootSelect.replaceChildren(new Option('Detect root from caption',''),...roots().map(r=>new Option(r,r)));
      rootSelect.value=currentRoot()||'';analyze.disabled=false;dialog.showModal();source.focus();
      if(text.trim())void parse();
    }
  };
}
