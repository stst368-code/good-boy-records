const el=(tag,text,cls)=>{const n=document.createElement(tag);if(text!=null)n.textContent=text;if(cls)n.className=cls;return n;};
const button=(label,action)=>{const b=el('button',label);b.type='button';b.onclick=action;return b;};
const fields={model:'Model',dit:'DiT',text_encoder:'Text encoder',vae:'VAE',sampler:'Sampler',scheduler:'Scheduler',sampler_steps:'Steps',sampler_cfg:'Sampler CFG',encoder_cfg:'Encoder CFG',top_k:'Top K',sampler_seed:'DiT / sampler seed',encoder_seed:'Encoder seed',duration:'Requested duration',gpu:'GPU',root:'Caption root',caption:'Caption',caption_id:'Caption ID'};
const marks={audio_quality:'Audio',composition:'Composition',consistency:'Consistency',realism:'Realism'};
const metrics={integrated_lufs:'LUFS-I',true_peak_dbtp_4x:'True peak dBTP',rms_dbfs:'RMS dBFS',loudness_range_lu:'Loudness range LU',clipped_samples:'Clipped samples',stereo_correlation:'Stereo correlation',spectral_centroid_hz:'Centroid Hz',spectral_flatness:'Spectral flatness',spectral_flux:'Spectral flux',sample_peak_dbfs:'Peak dBFS',event_count:'Events'};
const value=(r,k)=>r.parameters?.[k]??r[k]??null;
const fmt=n=>typeof n==='number'&&Number.isFinite(n)?n.toLocaleString(undefined,{maximumFractionDigits:2}):'—';
const time=n=>Math.floor(n/60)+':'+(n%60).toFixed(1).padStart(4,'0');
const title=r=>[r.root,r.caption,r.generated_at&&new Date(r.generated_at).toLocaleString()].filter(Boolean).join(' · ');
const path=r=>'/collaboration/takes/'+encodeURIComponent(r.id);
const key=v=>v==null?'?':JSON.stringify(v);
function labelled(label,input){const l=el('label',null,'pg-field');l.append(el('span',label),input);return l;}
function options(select,items,placeholder){const previous=select.value;select.replaceChildren(new Option(placeholder,''),...items.map(([k,v])=>new Option(v,k)));if([...select.options].some(o=>o.value===previous))select.value=previous;}
export function initPlayground({send,toast}){
 const root=el('div',null,'research-playground'),song=el('select'),variant=el('select'),catalogueSearch=el('input'),status=el('span','','subtle'),filterGrid=el('div',null,'pg-filters'),results=el('div',null,'pg-results'),stack=el('div',null,'pg-stack'),difference=el('div',null,'pg-difference'),selectCount=el('span','','subtle');
 const play=button('▶ Play',toggle),seek=el('input'),clock=el('strong','0:00.0 / 0:00.0'),loop=el('input'),changesOnly=el('input'),lock=el('select'),volume=el('input');
 seek.type='range';seek.min='0';seek.step='.01';seek.max='0';seek.value='0';seek.setAttribute('aria-label','Shared timeline');
 volume.type='range';volume.min='0';volume.max='1';volume.step='.05';volume.value='1';loop.type=changesOnly.type='checkbox';changesOnly.checked=true;
 catalogueSearch.type='search';catalogueSearch.placeholder='Find song';
 let catalogue=[],rows=[],picks=new Map(),filterInputs={},baseline=null,active=null,position=0,running=false,raf=0,ticket=0,loaded=false,loading=false,visible=false,work=Promise.resolve(),loopStart=0,loopEnd=0;
 const start=button('Set loop start',()=>{loopStart=position;updateLoop();}),end=button('Set loop end',()=>{loopEnd=position;updateLoop();}),loopLabel=el('small','');
 const ruler=el('div',null,'pg-ruler'),ticks=el('div',null,'pg-ticks');ruler.append(el('span','Shared time'),ticks,el('span','Ratings'));
 const controls=el('div',null,'pg-transport');controls.append(clock,play,seek,labelled('Loop',loop),start,end,loopLabel,labelled('Volume',volume));
 const top=el('div',null,'pg-top');top.append(labelled('Find song',catalogueSearch),labelled('Song',song),labelled('Variant',variant),button('Refresh',()=>loadRows()),status);
 const filters=el('section',null,'research-panel');filters.append(el('h2','Comparison candidates'),filterGrid);
 const selectBar=el('div',null,'pg-selectbar');selectBar.append(labelled('Match known baseline except',lock),button('Clear filters',()=>{Object.values(filterInputs).forEach(s=>s.value='');lock.value='';paintResults();}),button('Add first 10 matches',()=>{for(const r of matching())if(picks.size<10&&!picks.has(r.id))add(r);}),button('Clear comparison',clear),selectCount);
 filters.append(selectBar,results);root.append(top,filters,ruler,stack,difference,controls);
 lock.append(new Option('No parameter lock',''),...Object.entries(fields).map(([k,v])=>new Option(v,k)));lock.onchange=paintResults;
 const total=()=>Math.max(0,...[...picks.values()].map(p=>p.duration||0));
 function updateLoop(){loopLabel.textContent=time(loopStart)+' – '+time(loopEnd||total());}
 function updateClock(){play.disabled=!picks.size||[...picks.values()].some(p=>!p.audio.getAttribute('src'));const duration=total();seek.max=duration;seek.value=Math.min(position,duration);clock.textContent=time(position)+' / '+time(duration);for(const p of picks.values())p.cursor.style.left=(duration?position/duration*100:0)+'%';updateLoop();}
 function pause(){running=false;cancelAnimationFrame(raf);for(const p of picks.values())p.audio.pause();play.textContent='▶ Play';updateClock();}
 function align(p,force=false){if(!Number.isFinite(p.audio.duration))return;const target=Math.min(position,p.audio.duration);if(force||Math.abs(p.audio.currentTime-target)>.13)p.audio.currentTime=target;}
 function seekTo(n){position=Math.max(0,Math.min(total(),n));for(const p of picks.values()){align(p,true);if(running&&position<p.duration&&p.audio.paused)void p.audio.play().catch(()=>{});}updateClock();}
 seek.oninput=()=>seekTo(Number(seek.value));volume.oninput=()=>{for(const p of picks.values())p.audio.volume=Number(volume.value);};
 function select(id){if(!picks.has(id))return;active=id;for(const [k,p] of picks){p.audio.muted=k!==id;p.row.classList.toggle('audible',k===id);p.wave.setAttribute('aria-pressed',String(k===id));}const p=picks.get(id);if(running){align(p);if(p.audio.paused&&position<p.duration)void p.audio.play().catch(()=>{});}}
 function tick(){
  if(!running)return;
  const p=picks.get(active);
  // Use actual audible media time, never advance during a buffering pause.
  if(p&&p.audio.readyState>=2&&!p.audio.paused&&!p.audio.seeking&&!p.audio.ended)position=p.audio.currentTime;
  else if(p&&position>=p.duration-.15){
   const follower=[...picks.values()].find(x=>x.duration>position&&!x.audio.paused&&!x.audio.seeking&&x.audio.readyState>=2&&!x.audio.ended);
   if(follower)position=Math.max(position,follower.audio.currentTime);
   else if(position>=total()-.15){position=total();pause();return;}
  }
  const bound=loopEnd>loopStart?loopEnd:total();
  if(loop.checked&&position>=bound-.025)seekTo(loopStart);
  if(position>=total()-.025){pause();return;}
  for(const x of picks.values())if(x!==p&&x.audio.readyState>=2&&!x.audio.seeking&&position<x.duration)align(x);
  updateClock();raf=requestAnimationFrame(tick);
 }
 function toggle(){
  if(running){pause();return;}if(!picks.size)return;
  if(position>=total()-.05)seekTo(0);if(!active)select(picks.keys().next().value);
  running=true;play.textContent='❚❚ Pause';
  for(const p of picks.values()){align(p,true);if(position<p.duration)void p.audio.play().catch(e=>{if(running&&p.id===active){p.message.textContent='Playback unavailable: '+e.message;pause();}});}
  raf=requestAnimationFrame(tick);
 }
 function renderWave(p){
  const c=p.canvas,dpr=devicePixelRatio||1,w=c.clientWidth,h=c.clientHeight;if(!w||!h)return;
  c.width=Math.round(w*dpr);c.height=Math.round(h*dpr);const ctx=c.getContext('2d');ctx.scale(dpr,dpr);ctx.fillStyle='#172730';ctx.fillRect(0,0,w,h);
  const duration=total()||1,actualWidth=w*p.duration/duration,peaks=p.peaks||[];
  ctx.strokeStyle='#334852';ctx.beginPath();ctx.moveTo(0,h/2);ctx.lineTo(w,h/2);ctx.stroke();ctx.fillStyle='#82bac5';
  for(let x=0;x<actualWidth&&peaks.length;x++){const v=peaks[Math.min(peaks.length-1,Math.floor(x/actualWidth*peaks.length))],a=Array.isArray(v)?Math.max(0,...v.flat().map(Math.abs)):Math.abs(v);if(Number.isFinite(a))ctx.fillRect(x,h/2-Math.min(1,a)*h/2,1,Math.max(1,Math.min(1,a)*h));}
  for(const event of p.events||[]){ctx.fillStyle='#f2ad5260';ctx.fillRect(w*event.start/duration,0,Math.max(2,w*(event.end-event.start)/duration),h);}
  ctx.fillStyle='#10192090';ctx.fillRect(actualWidth,0,w-actualWidth,h);
 }
 function redraw(){const duration=total();ruler.hidden=!picks.size;ticks.replaceChildren(...Array.from({length:6},(_,i)=>el('span',time(duration*i/5))));for(const p of picks.values())renderWave(p);updateClock();}
 const resize=new ResizeObserver(redraw);resize.observe(stack);
 function comparison(){
  const base=picks.get(baseline)?.record;difference.replaceChildren();if(!base||picks.size<2)return;
  const h=el('div',null,'pg-selectbar');h.append(el('h2','Parameter differences'),labelled('Differences only',changesOnly));difference.append(h);
  const table=el('table'),thead=table.createTHead().insertRow();thead.append(el('th','Parameter'));for(const p of picks.values())thead.append(el('th',p.id===baseline?'Baseline':title(p.record)));
  for(const [k,name] of Object.entries(fields)){const vals=[...picks.values()].map(p=>value(p.record,k));if(changesOnly.checked&&vals.every(v=>key(v)===key(value(base,k)))&&vals.every(v=>v!=null))continue;const tr=table.insertRow();tr.append(el('th',name));for(const v of vals){const td=el('td',v==null?'Unknown':String(v));if(key(v)!==key(value(base,k)))td.classList.add('pg-changed');tr.append(td);}}
  const wrap=el('div',null,'research-scroll');wrap.append(table);difference.append(wrap);
 }changesOnly.onchange=comparison;
 function setBaseline(id){baseline=id;for(const p of picks.values())p.base.classList.toggle('primary',p.id===id);comparison();paintResults();}
 function remove(id){const p=picks.get(id);if(!p)return;p.audio.pause();p.audio.removeAttribute('src');p.audio.load();p.row.remove();picks.delete(id);if(active===id){active=null;if(picks.size)select(picks.keys().next().value);}if(baseline===id)baseline=picks.keys().next().value||null;if(!picks.size)pause();position=Math.min(position,total());if(baseline)setBaseline(baseline);else comparison();redraw();paintResults();}
 function clear(){pause();for(const id of [...picks.keys()])remove(id);position=loopStart=loopEnd=0;active=baseline=null;updateClock();}
 function add(record){
  if(picks.size>=10||picks.has(record.id))return;if(running)pause();
  const id=record.id,row=el('article',null,'pg-track'),info=el('div',null,'pg-track-info'),head=el('div',null,'pg-wave-head'),wave=el('button',null,'pg-wave'),canvas=el('canvas'),cursor=el('div',null,'pg-cursor'),rating=el('div',null,'pg-rating'),analysis=el('div',null,'pg-analysis'),message=el('small','Loading waveform…','subtle'),audio=new Audio();
  const base=button('Baseline',()=>setBaseline(id)),removeBtn=button('Remove',()=>remove(id));info.append(el('strong',title(record)),el('small',[record.gpu||'Unknown GPU',time(record.duration||0)].join(' · ')),base,removeBtn);
  wave.type='button';wave.append(canvas,cursor);wave.setAttribute('aria-label','Listen to '+title(record)+'; click to seek');wave.onpointerenter=()=>select(id);wave.onfocus=()=>select(id);wave.onclick=e=>{select(id);if(e.detail){const rect=wave.getBoundingClientRect();seekTo((e.clientX-rect.left)/rect.width*total());}};
  rating.append(el('strong',fmt(record.rating)+' / 5'),el('small',record.review_count+' reviews'),...Object.entries(marks).map(([k,v])=>el('small',v+' '+fmt(record.ratings[k]))));
  head.append(info,wave,rating);analysis.append(message);row.append(head,analysis);stack.append(row);
  const p={id,record,row,canvas,cursor,wave,audio,duration:record.duration||0,base,message};picks.set(id,p);audio.muted=true;audio.volume=Number(volume.value);audio.preload='none';
  audio.onloadedmetadata=()=>{if(!picks.has(id))return;if(Number.isFinite(audio.duration)&&audio.duration>0)p.duration=audio.duration;align(p,true);redraw();};
  audio.onended=()=>{if(active===id&&position<p.duration)position=p.duration;};
  audio.onerror=()=>{message.textContent='Audio unavailable';if(active===id&&running)pause();};
  if(!active)select(id);if(!baseline)setBaseline(id);else comparison();redraw();paintResults();
  // Stage requests in series; no polling and no simultaneous waveform/analysis fanout.
  work=work.catch(()=>{}).then(async()=>{
   if(picks.get(id)!==p)return;
   audio.src='/api'+path(record)+'/audio';audio.preload='metadata';updateClock();
   if(running&&position<p.duration)void audio.play().catch(()=>{});
   try{const w=await send(path(record)+'/waveform');if(picks.get(id)!==p)return;p.peaks=w.peaks||[];message.textContent=p.peaks.length?'':'Waveform unavailable';
    if(p.peaks.length){const peaks=p.peaks.map(v=>Array.isArray(v)?Math.max(0,...v.flat().map(Math.abs)):Math.abs(v)).filter(Number.isFinite);
     if(peaks.length){const peak=peaks.reduce((a,b)=>Math.max(a,b),0),quiet=100*peaks.filter(v=>v<.01).length/peaks.length;
      analysis.append(el('span','Envelope peak '+fmt(peak*100)+'%','pg-metric'),el('span','Quiet envelope bins '+fmt(quiet)+'%','pg-metric'));}}
    renderWave(p);}catch(e){message.textContent='Waveform unavailable: '+e.message;}
   if(picks.get(id)!==p)return;
   try{const a=await send('/research/playground/analysis/'+encodeURIComponent(id));if(picks.get(id)!==p)return;p.events=a.events||[];for(const [k,label] of Object.entries(metrics))if(a.metrics[k]!=null)analysis.append(el('span',label+' '+fmt(a.metrics[k]),'pg-metric'));if(p.events.length){const b=el('select');b.append(new Option('Jump to analysis event ('+p.events.length+')',''),...p.events.map((v,i)=>new Option(time(v.start)+' · '+v.type,String(i))));b.onchange=()=>{if(b.value!==''){select(id);seekTo(p.events[Number(b.value)].start);}};analysis.append(b);}renderWave(p);}catch(e){analysis.append(el('small','Analysis unavailable'));}
  });
 }
 function matching(){const base=picks.get(baseline)?.record;return rows.filter(r=>Object.entries(filterInputs).every(([k,s])=>!s.value||key(value(r,k))===s.value)&&(!lock.value||!base||Object.keys(fields).every(k=>k===lock.value||(value(base,k)==null||key(value(base,k))===key(value(r,k))))));}
 function paintResults(){
  const matches=matching();selectCount.textContent=picks.size+' / 10 selected · '+matches.length+' of '+rows.length+' matching';
  results.replaceChildren(...matches.map(r=>{const b=button('',()=>picks.has(r.id)?remove(r.id):add(r));b.className='pg-candidate';b.setAttribute('aria-pressed',String(picks.has(r.id)));b.disabled=!picks.has(r.id)&&picks.size>=10;b.append(el('strong',title(r)),el('small','Steps '+(value(r,'sampler_steps')??'—')+' · '+(value(r,'sampler')??'—')+' / '+(value(r,'scheduler')??'—')+' · '+fmt(r.rating)+'/5'),el('small','DiT seed '+(value(r,'sampler_seed')??'Unknown')));return b;}));if(!matches.length)results.append(el('p',rows.length?'No matching recordings':'Choose a song and variant'));
 }
 function buildFilters(){filterGrid.replaceChildren();filterInputs={};for(const [k,name] of Object.entries(fields)){const s=el('select'),values=[...new Map(rows.map(r=>[key(value(r,k)),value(r,k)])).entries()].sort((a,b)=>String(a[1]).localeCompare(String(b[1]),undefined,{numeric:true}));options(s,values.map(([k,v])=>[k,v==null?'Unknown':String(v)]),'Any');s.onchange=paintResults;filterInputs[k]=s;filterGrid.append(labelled(name,s));}paintResults();}
 function songs(){const q=catalogueSearch.value.trim().toLowerCase(),previous=song.value;options(song,[...new Map(catalogue.filter(v=>v.title.toLowerCase().includes(q)).map(v=>[v.song_id,v.title]))],'Choose song');if(previous&&previous!==song.value)variants();}
 function variants(){options(variant,catalogue.filter(v=>v.song_id===song.value).map(v=>[v.variant_id,v.variant_name||'Variant '+v.variant_id]),'Choose variant');if(variant.options.length===2)variant.selectedIndex=1;void loadRows();}
 catalogueSearch.oninput=songs;song.onchange=variants;variant.onchange=loadRows;
 async function loadRows(){
  const req=++ticket;clear();rows=[];buildFilters();status.textContent='';if(!song.value||!variant.value)return;
  const chosenSong=song.value,chosenVariant=variant.value;let cursor='';
  try{do{const data=await send('/research/playground/recordings?'+new URLSearchParams({song:chosenSong,variant:chosenVariant,cursor}));if(req!==ticket)return;rows.push(...data.recordings);cursor=data.next_cursor;status.textContent='Loaded '+rows.length+' recordings';if(cursor)await new Promise(r=>setTimeout(r,1000));if(req!==ticket)return;}while(cursor);
   rows.sort((a,b)=>String(b.generated_at).localeCompare(String(a.generated_at)));buildFilters();
  }catch(e){if(req===ticket){status.textContent=e.message+' · Refresh to retry';buildFilters();}}
 }
 async function open(){visible=true;if(loaded||loading)return;loading=true;status.textContent='Loading song catalogue…';try{catalogue=(await send('/research/playground/catalogue')).variants;loaded=true;songs();buildFilters();status.textContent='';}catch(e){status.textContent=e.message;toast(e.message);}finally{loading=false;}}
 redraw();return {root,open,close(){visible=false;pause();},reset(){++ticket;clear();rows=[];catalogue=[];loaded=false;loading=false;song.replaceChildren();variant.replaceChildren();buildFilters();}};
}
