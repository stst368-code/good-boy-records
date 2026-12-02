export function lyricEditor(input,{language=null}={}){
  input.spellcheck=true;input.classList.add('writing-document');input.wrap='soft';
  const wrapper=document.createElement('section');wrapper.className='writing-document-editor';const field=input.closest('label');(field||input).before(wrapper);
  const toolbar=document.createElement('div');toolbar.className='writing-document-toolbar';toolbar.setAttribute('role','toolbar');toolbar.setAttribute('aria-label','Lyric editing tools');
  const status=document.createElement('output');status.className='writing-document-status';
  const find=document.createElement('div');find.className='writing-find';find.hidden=true;
  find.innerHTML='<label>Find<input type="search" data-find></label><label>Replace with<input data-replace></label><label class="writing-inline-check"><input type="checkbox" data-match-case>Match case</label><button type="button" data-next>Next</button><button type="button" data-replace-one>Replace</button><button type="button" data-replace-all>Replace all</button><button type="button" data-close-find aria-label="Close find and replace">×</button><output data-find-count></output>';
  wrapper.append(toolbar,find,field||input,status);
  const update=()=>{status.textContent=`${input.value.trim().split(/\s+/).filter(Boolean).length} words · ${input.value.split('\n').length} lines${input.selectionEnd>input.selectionStart?' · '+(input.selectionEnd-input.selectionStart)+' selected':''}`;input.lang=(language?.value||'en').split(/[, ]/)[0];};
  function replace(value,start=input.selectionStart,end=input.selectionEnd){input.focus();input.setRangeText(value,start,end,'select');input.dispatchEvent(new Event('input',{bubbles:true}));update();}
  function button(label,action){const b=document.createElement('button');b.type='button';b.textContent=label;b.onpointerdown=e=>e.preventDefault();b.onclick=action;toolbar.append(b);return b;}
  button('Find & replace',()=>{find.hidden=!find.hidden;if(!find.hidden)find.querySelector('[data-find]').focus();});
  for(const [title,convert] of [['UPPER',s=>s.toLocaleUpperCase()],['lower',s=>s.toLocaleLowerCase()],['Title case',s=>s.toLocaleLowerCase().replace(/(^|[^\p{L}])(\p{L})/gu,(_,a,b)=>a+b.toLocaleUpperCase())]]){
    const b=button(title,()=>{if(input.selectionStart===input.selectionEnd){status.textContent='Select the text to change first.';return;}replace(convert(input.value.slice(input.selectionStart,input.selectionEnd)));});b.title='Change selected text only';
  }
  button('Repeat selection',()=>{const text=input.value.slice(input.selectionStart,input.selectionEnd);if(text)replace(text+'\n'+text);});
  button('(Backing vocals)',()=>replace('('+input.value.slice(input.selectionStart,input.selectionEnd)+')'));
  button('Tidy spaces',()=>replace(input.value.replace(/[ \t]+$/gm,'').replace(/[ \t]{2,}/g,' '),0,input.value.length));
  const spell=button('Spelling ✓',()=>{input.spellcheck=!input.spellcheck;spell.textContent='Spelling'+(input.spellcheck?' ✓':'');input.focus();});spell.title='Use the browser spelling checker; right-click underlined words';
  for(const tag of ['verse','chorus','bridge','intro','outro'])button('['+tag+']',()=>replace((input.selectionStart&&!input.value.slice(0,input.selectionStart).endsWith('\n')?'\n':'')+'['+tag+']\n'));
  const f=find.querySelector('[data-find]'),r=find.querySelector('[data-replace]'),caseBox=find.querySelector('[data-match-case]'),count=find.querySelector('[data-find-count]');
  function matches(){
    const query=f.value;if(!query)return [];
    const needle=query.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
    const result=[...input.value.matchAll(new RegExp(needle,caseBox.checked?'gu':'giu'))].map(match=>match.index);
    count.textContent=result.length+' matches';return result;
  }
  function next(){const found=matches();if(!found.length)return;const at=found.find(n=>n>=input.selectionEnd)??found[0];input.focus();input.setSelectionRange(at,at+f.value.length);update();}
  find.querySelector('[data-next]').onclick=next;f.oninput=matches;caseBox.onchange=matches;
  find.querySelector('[data-replace-one]').onclick=()=>{const selected=input.value.slice(input.selectionStart,input.selectionEnd);if((caseBox.checked?selected:selected.toLowerCase())===(caseBox.checked?f.value:f.value.toLowerCase()))replace(r.value);next();};
  find.querySelector('[data-replace-all]').onclick=()=>{const found=matches();let value=input.value;for(const at of found.reverse())value=value.slice(0,at)+r.value+value.slice(at+f.value.length);if(found.length)replace(value,0,input.value.length);count.textContent=found.length+' replacements';};
  find.querySelector('[data-close-find]').onclick=()=>{find.hidden=true;input.focus();};
  f.onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();next();}};
  input.addEventListener('keydown',e=>{if((e.ctrlKey||e.metaKey)&&['f','h'].includes(e.key.toLowerCase())){e.preventDefault();find.hidden=false;f.focus();}});
  for(const event of ['input','select','keyup','click'])input.addEventListener(event,update);language?.addEventListener('input',update);update();
}
