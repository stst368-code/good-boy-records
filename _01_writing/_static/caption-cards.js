import {captionDocument} from './caption-text.js';

const singer=()=>({role:'lead',timbre:[],delivery:[],effects:[]});
const passage=section=>({section,instruments:[],groove:[]});
const part=(instrument,role)=>({instrument,role,techniques:[]});
const vocal=['timbre','harmony','vocal_style','vocal_fx'];
const push=(list,id)=>{if(!list.includes(id))list.push(id);};
const lanes={style:'styles',mood:'moods',effect:'effects',production:'production',backing:'backing'};

export function insertComponent(r,{id,kind,label}){
  const field=kind.split('.')[1];
  if(r.instrumental&&([...vocal,'gender','register','delivery','backing'].includes(kind)||vocal.includes(field)))
    throw Error('Turn off Instrumental to add vocal parts.');
  if(field){push(r.phrases[field]??=[],id);return;}
  if(lanes[kind]){push(r[lanes[kind]],id);return;}
  if(['register','gender','timbre','delivery'].includes(kind)){
    if(!r.singers.length)r.singers.push(singer());
    const voice=r.singers.at(-1);
    if(Array.isArray(voice[kind]))push(voice[kind],id);else voice[kind]=id;
    return;
  }
  switch(kind){
    case 'tempo':{
      const [bpm,upper]=label.split(/[–-]/).map(Number);
      r.tempo={mode:upper?'range':'fixed',bpm,upper:upper||null};break;
    }
    case 'meter':r.meter=label;break;
    case 'key':[r.key,r.scale]=label.split(' ');break;
    case 'instrument':r.instruments.push(part(id,'primary'));break;
    case 'layer':r.secondary_layer=id;break;
    case 'section':r.arrangement.push(passage(id));break;
    case 'groove':
      if(!r.arrangement.length)throw Error('Choose a section for the groove first.');
      push(r.arrangement.at(-1).groove,id);break;
    case 'technique':case 'lifecycle':{
      const p=r.instruments.at(-1);
      if(!p)throw Error('Add an instrument first.');
      if(kind==='lifecycle')p.lifecycle=id;else push(p.techniques,id);
      break;
    }
    default:throw Error('Choose a component type.');
  }
}

function node(tag,parent,cls='',text=''){
  const el=document.createElement(tag);el.className=cls;el.textContent=text;parent.append(el);return el;
}
function action(parent,text,fn,label=text){
  const el=node('button',parent,'',text);el.type='button';el.title=label;el.setAttribute('aria-label',label);el.onclick=fn;return el;
}
function field(parent,title){
  const label=node('label',parent);node('span',label,'',title);return label;
}
function select(parent,title,values,current,change,empty='Choose…'){
  const input=node('select',field(parent,title));input.setAttribute('aria-label',title);
  if(empty)input.add(new Option(empty,''));
  for(const value of values){
    const [key,label]=typeof value==='string'?[value,value]:value;
    input.add(new Option(label,key));
  }
  input.value=current??'';
  input.onchange=()=>change(input.value);
  return input;
}

export function paintCards(canvas,r,choices,known,sections,change){
  canvas.replaceChildren();
  const name=id=>known[id]?.label||'Unavailable · '+id.slice(0,6);
  const values=(kind,selected)=>choices.filter(c=>c.kind===kind).map(c=>[c.id,c.label])
    .concat(selected&&!choices.some(c=>c.id===selected)?[[selected,name(selected)]]:[]);
  function card(number,title){
    const el=node('section',canvas,'cd-card');
    const h=node('h3',el);node('small',h,'',number);node('span',h,'',title);
    return el;
  }
  function picker(parent,title,kind,add,current,empty){
    const list=values(kind,current);
    const input=select(parent,title,list,current,id=>{add(id||null);change();},list.length?empty:'No matches');
    input.dataset.componentKind=kind;
    for(const opt of input.options)if(opt.value)opt.dataset.component=opt.value;
    input.disabled=!list.length;
    return input;
  }
  function single(parent,title,kind,obj,key){
    return picker(parent,title,kind,id=>obj[key]=id,obj[key],'—');
  }
  function tokenList(parent,list){
    if(!list.length)return;
    const tokens=node('div',parent,'cd-chips');
    list.forEach((id,i)=>{
      const token=node('div',tokens,'cd-chip');
      node('span',token,'',name(id));
      if(i>0)action(token,'←',()=>{list.splice(i-1,0,...list.splice(i,1));change();},'Move '+name(id)+' earlier');
      action(token,'×',()=>{list.splice(i,1);change();},'Remove '+name(id));
    });
  }
  function multi(parent,title,kind,list){
    const container=node('div',parent,'cd-multi');
    picker(container,title,kind,id=>{if(id)push(list,id);},null,'+ Add');
    tokenList(container,list);
  }
  function line(parent,title,obj,key){
    const input=node('input',field(parent,title));input.maxLength=3000;
    input.value=obj[key]||'';input.placeholder='Optional direction';
    input.oninput=()=>{obj[key]=input.value;change(false);};
  }
  function grid(parent){return node('div',parent,'cd-grid');}
  function reorder(parent,list,type,paint,remove=()=>{}){
    let dragging=null;
    function move(from,to){
      if(from==null||to===from)return;
      list.splice(to,0,...list.splice(from,1));change();
    }
    list.forEach((item,i)=>{
      const el=node('article',parent,'cd-node'),bar=node('div',el,'cd-actions');
      const title=type+' '+(i+1);
      const handle=node('strong',bar,'', '⠿  '+title);
      handle.draggable=true;handle.title='Drag to reorder';
      handle.ondragstart=e=>{dragging=i;e.dataTransfer.setData('text/plain',title);};
      handle.ondragend=()=>{dragging=null;};
      el.ondragover=e=>{if(dragging!==null)e.preventDefault();};
      el.ondrop=e=>{e.preventDefault();move(dragging,i);};
      action(bar,'↑',()=>move(i,i-1),'Move '+title+' up').disabled=i===0;
      action(bar,'↓',()=>move(i,i+1),'Move '+title+' down').disabled=i===list.length-1;
      action(bar,'×',()=>{list.splice(i,1);remove(item);change();},'Remove '+title);
      paint(el,item);
    });
  }
  const original=r.source_text?captionDocument(r.source_text,sections).fields:{};
  function source(parent,keys){
    const text=keys.map(k=>original[k]).filter(Boolean).join('\n');
    if(!text)return;
    const details=node('details',parent,'cd-notes');
    node('summary',details,'','Original wording');
    node('p',details,'',text);
  }
  const global=card('01','Musical settings');
  source(global,['basic','emotion']);
  const tempo=node('div',global,'cd-tempo');
  const control=node('div',tempo,'cd-actions');
  const active=node('input',node('label',control,'cd-toggle'));active.type='checkbox';active.checked=!!r.tempo;
  node('span',active.parentNode,'','Set tempo');
  const range=node('input',node('label',control,'cd-toggle'));range.type='checkbox';range.checked=r.tempo?.mode==='range';
  node('span',range.parentNode,'','Range');range.id='cdRangeTempo';
  range.disabled=false;
  active.onchange=()=>{r.tempo=active.checked?{mode:'fixed',bpm:120,upper:null}:null;change();};
  range.onchange=()=>{const bpm=r.tempo?.bpm??120;r.tempo={mode:range.checked?'range':'fixed',
    bpm:Math.min(bpm,range.checked?998:999),upper:range.checked?Math.min(999,bpm+8):null};change();};
  const domain=Math.max(300,r.tempo?.upper||0,r.tempo?.bpm||0);
  tempo.dataset.tempoMax=domain;
  const tracks=node('div',tempo,'cd-tempo-tracks');
  node('div',tempo,'cd-tempo-markers');
  const inputs={};
  for(const key of r.tempo?.mode==='range'?['bpm','upper']:['bpm']){
    const title=key==='upper'?'Maximum BPM':range.checked?'Minimum BPM':'BPM';
    const row=node('div',tracks,'cd-tempo-row');
    const slider=node('input',row);slider.type='range';slider.min='1';slider.max=domain;slider.step='1';
    slider.setAttribute('aria-label',title+' slider');slider.value=r.tempo?.[key]??120;
    const input=node('input',field(row,title));input.type='number';input.min='1';input.max='999';input.step='1';
    input.value=r.tempo?.[key]??120;
    inputs[key]={slider,input};
    function set(v){
      if(!Number.isInteger(v)||v<1||v>999)return;
      const previous=r.tempo?.[key];
      if(!r.tempo){r.tempo={mode:'fixed',bpm:v,upper:null};active.checked=true;}
      if(range.checked){
        if(key==='bpm'&&v>=r.tempo.upper)v=r.tempo.upper-1;
        if(key==='upper'&&v<=r.tempo.bpm)v=r.tempo.bpm+1;
      }
      r.tempo[key]=v;input.value=v;
      if(v>Number(tempo.dataset.tempoMax)){tempo.dataset.tempoMax=v;for(const item of Object.values(inputs))item.slider.max=v;}
      slider.max=tempo.dataset.tempoMax;
      slider.value=v;if(previous!==v)change(false);
    }
    slider.oninput=()=>set(slider.valueAsNumber);
    input.oninput=()=>{const v=input.valueAsNumber;if(!range.checked||(key==='bpm'?v<r.tempo.upper:v>r.tempo.bpm))set(v);};
    input.onchange=()=>{set(input.valueAsNumber);input.value=r.tempo?.[key]??120;};
  }
  const music=grid(global);
  const keySelect=select(music,'Key',['C','C#','Db','D','D#','Eb','E','F','F#','Gb','G','G#','Ab','A','A#','Bb','B','Cb','B#','E#','Fb'],r.key,v=>{r.key=v||null;change();},'Any');
  const scaleSelect=select(music,'Scale',[...new Set(['major','minor','dorian','phrygian','lydian','mixolydian','locrian','harmonic minor','melodic minor',r.scale].filter(Boolean))],r.scale,v=>{r.scale=v||null;change();},'Any');
  const meterSelect=select(music,'Metre',[...new Set(['2/4','3/4','4/4','5/4','6/8','7/8','9/8','12/8',...choices.filter(c=>c.kind==='meter').map(c=>c.label),r.meter].filter(Boolean))],r.meter,v=>{r.meter=v||null;change();},'Any');
  for(const [input,kind,match] of [[keySelect,'key',c=>c.label.split(' ')[0]],
      [scaleSelect,'key',c=>c.label.split(' ').slice(1).join(' ')],[meterSelect,'meter',c=>c.label]]){
    for(const opt of input.options)if(opt.value){
      const ids=choices.filter(c=>c.kind===kind&&match(c)===opt.value).map(c=>c.id);
      if(ids.length)opt.dataset.components=ids.join(' ');
    }
  }
  const tone=grid(global);
  multi(tone,'Style','style',r.styles);multi(tone,'Mood progression','mood',r.moods);

  const instruments=card('02','Instruments');
  source(instruments,['primary','secondary']);
  function unlink(id){
    if(!r.instruments.some(p=>p.instrument===id))
      for(const a of r.arrangement)a.instruments=a.instruments.filter(v=>v!==id);
  }
  reorder(instruments,r.instruments,'Instrument',(el,p)=>{
    const header=grid(el);
    picker(header,'Instrument','instrument',id=>{
      if(!id)return;
      const old=p.instrument;p.instrument=id;
      if(!r.instruments.some(v=>v.instrument===old))
        for(const a of r.arrangement)a.instruments=[...new Set(a.instruments.map(v=>v===old?id:v))];
    },p.instrument,null);
    select(header,'Layer',['primary','secondary'],p.role,v=>{p.role=v;change();},null);
    const details=grid(el);
    multi(details,'Technique','technique',p.techniques);single(details,'Playing pattern','lifecycle',p,'lifecycle');
    single(details,'Enters','section',p,'enters');single(details,'Exits','section',p,'exits');
    line(el,'Playing direction',p,'direction');
  },p=>unlink(p.instrument));
  const addPart=grid(instruments);
  for(const role of ['primary','secondary'])
    picker(addPart,'Add '+role+' instrument','instrument',id=>{if(id)r.instruments.push(part(id,role));},null,'+ Choose instrument');
  single(instruments,'Secondary layer','layer',r,'secondary_layer');

  const voices=card('03','Vocals');
  source(voices,vocal);
  const toggle=node('label',voices,'cd-toggle'),box=node('input',toggle);
  box.type='checkbox';box.checked=!!r.instrumental;node('span',toggle,'','Instrumental');
  box.onchange=()=>{
    if(box.checked&&(r.source_text||r.singers.length||r.backing.length||vocal.some(k=>r.notes[k]||r.phrases[k]?.length))){
      if(!confirm('Replace the vocal section with an instrumental direction? Selected voice cards will be cleared.')){box.checked=false;return;}
      r.singers=[];r.backing=[];
      for(const k of vocal){delete r.notes[k];delete r.phrases[k];}
    }
    r.instrumental=box.checked;change();
  };
  if(!r.instrumental){
    reorder(voices,r.singers,'Voice',(el,s)=>{
      const header=grid(el);
      select(header,'Role',['lead','duet','choir','backing'],s.role,v=>{s.role=v;change();},null);
      single(header,'Gender','gender',s,'gender');single(header,'Register','register',s,'register');
      const timbre=grid(el);
      multi(timbre,'Timbre','timbre',s.timbre);multi(timbre,'Delivery','delivery',s.delivery);
      multi(timbre,'Vocal FX','effect',s.effects);line(el,'Vocal direction',s,'direction');
    });
    action(voices,'+ Add voice',()=>{r.singers.push(singer());change();});
    multi(voices,'Backing vocals','backing',r.backing);
  }

  const arrangement=card('04','Arrangement');
  source(arrangement,['groove']);
  reorder(arrangement,r.arrangement,'Passage',(el,a)=>{
    const header=grid(el);
    picker(header,'Section','section',v=>{if(v)a.section=v;},a.section,null);
    multi(header,'Groove','groove',a.groove);
    const parts=[...new Set(r.instruments.map(p=>p.instrument))];
    if(parts.length){
      const choices=node('div',el,'cd-actions');
      for(const id of parts){
        const toggle=node('label',choices,'cd-toggle'),box=node('input',toggle);
        box.type='checkbox';box.checked=a.instruments.includes(id);
        node('span',toggle,'',name(id));toggle.dataset.component=id;
        box.onchange=()=>{if(box.checked)push(a.instruments,id);else a.instruments=a.instruments.filter(v=>v!==id);change();};
      }
    }
    line(el,'Section direction',a,'direction');
  });
  picker(arrangement,'Add section','section',id=>{if(id)r.arrangement.push(passage(id));},null,'+ Choose section');
  const finish=card('05','Production & detail');
  source(finish,['sonics','textures','imagery']);
  const effects=grid(finish);
  multi(effects,'Production','production',r.production);multi(effects,'Spatial FX','effect',r.effects);
  for(const section of sections){
    const fields=section.fields.filter(f=>f.key!=='basic'&&!(r.instrumental&&vocal.includes(f.key)));
    if(!fields.length)continue;
    const extra=node('details',finish,'cd-notes');
    node('summary',extra,'',section.name+' · phrases & directions');
    extra.open=fields.some(({key})=>r.phrases[key]?.length||r.notes[key]);
    for(const {key,label} of fields){
      const input=node('input',field(extra,label));input.placeholder='Add a direction';input.maxLength=3000;input.value=r.notes[key]||'';
      input.oninput=()=>{if(input.value)r.notes[key]=input.value;else delete r.notes[key];change(false);};
      multi(extra,'Add '+label+' phrase','phrase.'+key,r.phrases[key]??=[]);
    }
  }
}

// Native selects may ignore option CSS on mobile. The symbols and tooltip
// also convey the same evidence without relying on the browser's colours.
export function paintCompatibility(container,context){
  const scores=context?.scores||{};
  for(const el of container.querySelectorAll('[data-component],[data-components]')){
    const ids=(el.dataset.components||el.dataset.component).split(' ');
    const values=ids.map(id=>scores[id]).filter(v=>v!=null);
    const score=values.length?Math.max(...values):null;
    const mark=score==null?'':score===0?'🔴 ':score<70?'🟡 ':'🟢 ';
    const color=score==null?'':`hsl(${Math.round(score*1.2)} 72% 63%)`;
    if(el.tagName==='OPTION'){
      el.dataset.label??=el.textContent;
      el.textContent=mark+el.dataset.label;el.style.color=color;el.style.backgroundColor=score==null?'':'#20242b';
    }else{
      el.style.borderLeft=score==null?'':`3px solid ${color}`;
    }
    el.title=score==null?'':score+'% of reference captions matching the other selected tags';
  }
  const tempo=container.querySelector('[data-tempo-max]');
  if(!tempo)return;
  const maximum=Number(tempo.dataset.tempoMax);
  const markers=tempo.querySelector('.cd-tempo-markers');markers.replaceChildren();
  for(const [label,bounds] of [['Root',context?.root_tempo],['Style',context?.style_tempo],['Selected tags',context?.context_tempo]]){
    if(!bounds)continue;
    const title=node('div',markers,'cd-tempo-label',label+' · '+bounds.min+'–'+bounds.max+' BPM ('+bounds.count+' captions)');
    const track=node('div',markers,'cd-reference-track');
    const band=node('div',track,'cd-reference-band');
    band.style.left=(100*(bounds.min-1)/(maximum-1))+'%';
    band.style.width=Math.max(.6,100*(bounds.max-bounds.min)/(maximum-1))+'%';
    band.title=title.textContent;
  }
}
