export function releaseTempoClock(tempo) {
 const base=(tempo?.percent??100)/100, sections=tempo?.sections||[], spans=[];
 let start=0, master=0;
 const add=(end,rate,slope)=>{
  spans.push({start,master,rate,slope});
  master+=elapsed(end-start,rate,slope);start=end;
 };
 for(const section of sections){
  if(section.start>start)add(section.start,base,0);
  const rate=section.from/100;
  add(section.end,rate,(section.to/100-rate)/(section.end-section.start));
 }
 spans.push({start,master,rate:base,slope:0});
 return {
  output(time){
   const {start,master,rate,slope}=spans.findLast(span=>span.start<=time)||spans[0];
   return master+elapsed(time-start,rate,slope);
  },
  input(time){
   const {start,master,rate,slope}=spans.findLast(span=>span.master<=time)||spans[0];
   return start+(Math.abs(slope)<1e-12?(time-master)*rate:rate*Math.expm1((time-master)*slope)/slope);
  }
 };
}
function elapsed(length,rate,slope){
 return Math.abs(slope)<1e-12?length/rate:Math.log1p(length*slope/rate)/slope;
}


export function fitTempoSections(tempo,length){
 if(!tempo)return;
 tempo.sections=tempo.sections.flatMap(section=>{
  if(section.end<=length)return [section];
  if(length-section.start<.02)return [];
  return [{...section,end:length,to:section.from+(section.to-section.from)*(length-section.start)/(section.end-section.start)}];
 });
}

export function initReleaseTempo({mount,getRange,apply,seekRange,preview,toast}){
 const panel=document.createElement('section');
 panel.className='prep-release-tempo';
 panel.setAttribute('aria-labelledby','prepTempoHeading');
 panel.innerHTML=`
  <h3 id="prepTempoHeading">Release speed</h3>
  <div class="prep-actions">
   <label>Whole song (%) <input type="number" min="50" max="200" step="any" value="100"></label>
   <output aria-label="Rendered duration"></output>
   <button type="button" data-tempo-add>Add selected range</button>
   <button type="button" data-tempo-preview>Render speed preview</button>
  </div>
  <p class="song-hint">Speed and pitch rise and fall together in the rendered master. Set different start and end percentages for a gradual change.</p>
  <div data-tempo-sections></div>`;
 mount.before(panel);
 const base=panel.querySelector('input'),length=panel.querySelector('output'),list=panel.querySelector('[data-tempo-sections]');
 const add=panel.querySelector('[data-tempo-add]');
 const previewButton=panel.querySelector('[data-tempo-preview]');
 let tempo={percent:100,sections:[]},total=0,signature='';
 function commit(change){
  const next=structuredClone(tempo);
  try{
   change(next);
   next.sections.sort((a,b)=>a.start-b.start);
   if(!Number.isFinite(next.percent)||next.percent<50||next.percent>200)throw Error('Use a release speed from 50% to 200%.');
   if(next.sections.length>48)throw Error('Use up to 48 speed sections.');
   next.sections.forEach((section,i)=>{
    if(Object.values(section).some(v=>!Number.isFinite(v))||section.start<0||section.end>total||section.end-section.start<.02-1e-8)
     throw Error('Speed sections must fit the timeline and last at least 0.02 seconds.');
    if(section.from<50||section.from>200||section.to<50||section.to>200)throw Error('Use section speeds from 50% to 200%.');
    if(i&&next.sections[i-1].end>section.start)throw Error('Speed sections cannot overlap.');
   });
   apply(next);
  }catch(error){toast(error.message);signature='';show(tempo,total);}
 }
 base.onchange=()=>commit(next=>{next.percent=base.valueAsNumber;});
 add.onclick=()=>commit(next=>{
  const {start,end}=getRange(),speed=next.percent===120?100:120;
  next.sections.push({start,end,from:speed,to:speed});
 });
 previewButton.onclick=preview;
 function show(value,duration){
  tempo=value||{percent:100,sections:[]};total=duration;
  const key=JSON.stringify([tempo,total]);if(signature===key)return;
  signature=key;base.value=String(tempo.percent);
  const seconds=releaseTempoClock(tempo).output(total);
  length.value=`Master ${Math.floor(seconds/60)}:${(seconds%60).toFixed(2).padStart(5,'0')}`;
  list.replaceChildren(...tempo.sections.map((section,index)=>{
   const row=document.createElement('div');row.className='prep-tempo-section';
   row.innerHTML=`<label>Start (s)<input data-tempo-key="start" type="number" min="0" step="any"></label>
    <label>End (s)<input data-tempo-key="end" type="number" min="0" step="any"></label>
    <label>Start (%)<input data-tempo-key="from" type="number" min="50" max="200" step="any"></label>
    <label>End (%)<input data-tempo-key="to" type="number" min="50" max="200" step="any"></label>
    <button type="button" data-locate>Select range</button><button type="button" data-remove>Remove</button>`;
   for(const input of row.querySelectorAll('input')){
    const name=input.dataset.tempoKey;
    input.value=String(Number(section[name].toFixed(4)));
    input.onchange=()=>commit(next=>{next.sections[index][name]=input.valueAsNumber;});
   }
   row.querySelector('[data-locate]').onclick=()=>seekRange(section);
   row.querySelector('[data-remove]').onclick=()=>commit(next=>{next.sections.splice(index,1);});
   return row;
  }));
 }
 return {show,previewButton};
}
