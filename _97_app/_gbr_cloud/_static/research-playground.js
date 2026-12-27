import {renderMatrix} from '/static/catalogue-table.js';
import '/static/generation-labels.js';
const labels=globalThis.GBRGenerationLabels;
const el=(tag,text,cls)=>{const n=document.createElement(tag);if(text!=null)n.textContent=text;if(cls)n.className=cls;return n;};
const button=(label,action)=>{const b=el('button',label);b.type='button';b.onclick=action;return b;};
const fields={model:'Model',dit:'DiT',text_encoder:'Text encoder',vae:'VAE',sampler:'Sampler',scheduler:'Scheduler',sampler_steps:'Steps',sampler_cfg:'Sampler CFG',encoder_cfg:'Encoder CFG',top_k:'Top K',sampler_seed:'DiT / sampler seed',encoder_seed:'Encoder seed',duration:'Requested duration',gpu:'GPU',root:'Caption root',caption:'Caption'};
const marks={audio_quality:'Audio',composition:'Composition',consistency:'Consistency',realism:'Realism'};
const metrics={envelope_peak:'Envelope peak (%)',quiet_envelope:'Quiet envelope bins (%)',integrated_lufs:'LUFS-I',true_peak_dbtp_4x:'True peak dBTP',rms_dbfs:'RMS dBFS',loudness_range_lu:'Loudness range LU',clipped_samples:'Clipped samples',stereo_correlation:'Stereo correlation',spectral_centroid_hz:'Centroid Hz',spectral_flatness:'Spectral flatness',spectral_flux:'Spectral flux',sample_peak_dbfs:'Peak dBFS',event_count:'Events'};
const value=(r,k)=>r.parameters?.[k]??r[k]??null;
const fmt=n=>typeof n==='number'&&Number.isFinite(n)?n.toLocaleString(undefined,{maximumFractionDigits:2}):'—';
const time=n=>Number.isFinite(n)?Math.floor(n/60)+':'+(n%60).toFixed(1).padStart(4,'0'):'—';
const label=(k,v)=>v==null?'Unknown':String(labels.field(k,v));
const mediaLabel={cloud:'Cloud audio',local:'Worker audio',unavailable:'No registered audio'};
const displayDate=value=>{if(!value)return 'Unknown date';const date=new Date(value);return Number.isFinite(date.getTime())?date.toLocaleString():String(value);};
const title=r=>[r.root,r.caption,displayDate(r.generated_at)].filter(Boolean).join(' · ');
const path=r=>'/collaboration/takes/'+encodeURIComponent(r.id);
const key=v=>v==null?'?':JSON.stringify(v);
function labelled(label,input){const l=el('label',null,'pg-field');l.append(el('span',label),input);return l;}
function options(select,items,placeholder){const previous=select.value;select.replaceChildren(new Option(placeholder,''),...items.map(([k,v])=>new Option(v,k)));if([...select.options].some(o=>o.value===previous))select.value=previous;}
async function recoverWave(url,signal){
 const response=await fetch(url,{signal,headers:{'X-GBR-Request':'1'}});
 if(!response.ok)throw Error('Audio source returned '+response.status);
 const limit=128*1024*1024,length=Number(response.headers.get('Content-Length'));
 if(length>limit)throw Error('Audio exceeds browser waveform limit');
 const reader=response.body.getReader(),chunks=[];let size=0;
 try{while(true){const {done,value}=await reader.read();if(done)break;size+=value.byteLength;if(size>limit)throw Error('Audio exceeds browser waveform limit');chunks.push(value);}}
 finally{await reader.cancel().catch(()=>{});}
 const buffer=new Uint8Array(size);let offset=0;for(const chunk of chunks){buffer.set(chunk,offset);offset+=chunk.byteLength;}
 const Context=globalThis.OfflineAudioContext||globalThis.webkitOfflineAudioContext;if(!Context)throw Error('Browser audio decoding unavailable');
 const decoded=await new Context(1,1,16000).decodeAudioData(buffer.buffer);
 if(signal.aborted)throw Error('Cancelled');
 const bins=Math.min(1800,decoded.length),peaks=new Float32Array(bins);
 for(let channel=0;channel<decoded.numberOfChannels;channel++){const data=decoded.getChannelData(channel);
  for(let i=0;i<data.length;i++){const bin=Math.min(bins-1,Math.floor(i*bins/data.length));peaks[bin]=Math.max(peaks[bin],Math.abs(data[i]));}}
 return Array.from(peaks);
}
// Compare on the shared absolute-time axis, not normalised track length.
// Feature differences describe sound, never subjective quality or sample identity.
export function decodeSignature(value){
 if(value?.step!==1||value.stride!==25||typeof value.data!=='string')return null;
 try{const bytes=Uint8Array.from(atob(value.data),c=>c.charCodeAt(0));return bytes.length&&bytes.length%25===0?bytes:null;}catch{return null;}
}
function amplitude(v){return Array.isArray(v)?Math.max(0,...v.flat().map(Math.abs)):Math.abs(v);}
function envelope(p,t){
 if(!p.peaks?.length||!p.duration)return null;
 const left=Math.min(p.peaks.length-1,Math.floor(t/p.duration*p.peaks.length)),right=Math.min(p.peaks.length,Math.max(left+1,Math.ceil((t+1)/p.duration*p.peaks.length)));
 let energy=0,n=0;
 for(let i=left;i<right;i++){const a=amplitude(p.peaks[i]);if(Number.isFinite(a)){energy+=a*a;n++;}}
 return n?Math.sqrt(energy/n):null;
}
export function baselineDifferences(track,base){
 if(!base||track===base||!track.duration||!base.duration)return {method:'none',windows:[]};
 const analysed=track.signature&&base.signature,method=analysed?'signal':'envelope';
 const shared=Math.min(track.duration,base.duration),windows=[];
 for(let t=0;t<shared;t++){
  let score=null;
  if(analysed){
   const i=t*25,a=track.signature,b=base.signature;
   if(i+24<a.length&&i+24<b.length){
    const level=Math.min(1,Math.abs(a[i]-b[i])/24);
    let spectrum=0,pitch=0;
    for(let j=1;j<=12;j++)spectrum+=((a[i+j]-b[i+j])/255)**2;
    for(let j=13;j<=24;j++)pitch+=((a[i+j]-b[i+j])/255)**2;
    // Ignore spectral instability in two nearly silent windows.
    const audible=Math.max(0,Math.min(1,(Math.max(a[i],b[i])-40)/20));
    score=Math.min(1,Math.max(level,.76*audible*Math.sqrt(spectrum/2),.76*audible*Math.sqrt(pitch/2)));
   }
  }
  if(!analysed){
   const a=envelope(track,t),b=envelope(base,t);
   if(a!=null&&b!=null)score=Math.min(1,Math.abs(20*Math.log10((a+.005)/(b+.005)))/24);
  }
  if(score!=null)windows.push({start:t,end:Math.min(t+1,shared),score});
 }
 return {method:windows.length?method:'none',windows,tail:track.duration===base.duration?null:{start:shared,end:Math.max(track.duration,base.duration)}};
}
export function parameterDistance(base,candidate){
 let distance=0,known=0;
 for(const k of Object.keys(fields)){
  const a=value(base,k),b=value(candidate,k);
  if(a==null)continue;
  known++;if(b==null){distance+=1.25;continue;}if(key(a)===key(b))continue;
  if(['steps','sampler_steps','duration','sampler_cfg','encoder_cfg','top_k'].includes(k)&&Number.isFinite(Number(a))&&Number.isFinite(Number(b))){
   distance+=.5+.5*Math.min(1,Math.abs(Number(a)-Number(b))/Math.max(1,Math.abs(Number(a)),Math.abs(Number(b))));
  }else distance+=1;
 }
 return known?distance/known:Infinity;
}
export function initPlayground({send,toast}){
 const root=el('div',null,'research-playground'),song=el('select'),variant=el('select'),catalogueSearch=el('input'),status=el('span','','subtle'),filterGrid=el('div',null,'pg-filters'),results=el('div',null,'pg-results'),stack=el('div',null,'pg-stack'),difference=el('div',null,'pg-difference'),selectCount=el('span','','subtle');
 const play=button('▶ Play',toggle),seek=el('input'),clock=el('strong','0:00.0 / 0:00.0'),loop=el('input'),changesOnly=el('input'),lock=el('select'),volume=el('input');
 seek.type='range';seek.min='0';seek.step='.01';seek.max='0';seek.value='0';seek.setAttribute('aria-label','Shared timeline');
 volume.type='range';volume.min='0';volume.max='1';volume.step='.05';volume.value='1';loop.type=changesOnly.type='checkbox';changesOnly.checked=true;
 catalogueSearch.type='search';catalogueSearch.placeholder='Find song';
 let preferences=null,preferenceIdentity='',catalogue=[],rows=[],picks=new Map(),filterInputs={},baseline=null,active=null,position=0,running=false,raf=0,ticket=0,loaded=false,loading=false,opening=null,visible=false,loadedIdentity='',work=Promise.resolve(),loopStart=0,loopEnd=0;
 const waveCache=new Map(),lyricCache=new Map();
 const lyricTiming=el('section',null,'research-panel'),lyricOutput=el('div'),lyricStatus=el('p','','subtle'),lyricMode=el('select'),lyricGranularity=el('select');
 let lyricRequest=0,lyricVisible=false;
 lyricMode.append(new Option('Time from start','absolute'),new Option('Position in track (%)','relative'));
 lyricGranularity.append(new Option('Line arrivals','line'),new Option('Every word','word'));
 const loadLyricButton=button('Compare lyric timing',loadLyricTiming);
 lyricTiming.append(el('div',null,'pg-selectbar'),lyricStatus,lyricOutput);
 lyricTiming.firstChild.append(loadLyricButton,labelled('Show',lyricMode),labelled('Detail',lyricGranularity));
 lyricTiming.hidden=true;
 lyricMode.onchange=lyricGranularity.onchange=paintLyricTiming;
 async function loadLyricTiming(){
  lyricVisible=true;const run=++lyricRequest,chosen=[...picks.values()];loadLyricButton.disabled=true;
  lyricStatus.textContent='Loading available alignments…';lyricOutput.replaceChildren();
  for(const p of chosen){
   if(run!==lyricRequest)return;
   if(!lyricCache.has(p.id)){
    try{lyricCache.set(p.id,await send('/research/playground/lyrics/'+encodeURIComponent(p.id)));}
    catch(e){lyricCache.set(p.id,{words:[],status:e.message});}
   }
  }
  if(run!==lyricRequest)return;
  loadLyricButton.disabled=false;paintLyricTiming();
 }
 function paintLyricTiming(){
  if(!lyricVisible)return;
  lyricOutput.replaceChildren();
  const chosen=[...picks.values()],base=lyricCache.get(baseline);
  if(!base?.words?.length){lyricStatus.textContent='Baseline has no available lyric timing. Align it first.';return;}
  const source=base.words;
  const matches=p=>{const item=lyricCache.get(p.id);return item?.words?.length===source.length&&(!base.lyrics_sha256||!item.lyrics_sha256||base.lyrics_sha256===item.lyrics_sha256)&&source.every((w,i)=>w.id===item.words[i].id&&w.source_text===item.words[i].source_text)?item:null;};
  const byTake=chosen.map(matches),relative=lyricMode.value==='relative',field=relative?'relative':'start';
  const table=el('table'),head=table.createTHead().insertRow();head.append(el('th','Source lyric'));
  for(const p of chosen)head.append(el('th',(p.id===baseline?'Baseline · ':'')+displayDate(p.record.generated_at)));
  const groups=[];
  source.forEach((w,i)=>{const last=groups.at(-1);if(lyricGranularity.value==='line'&&last&&last.line===w.line&&last.section===w.section)last.indexes.push(i);else groups.push({line:w.line,section:w.section,indexes:[i]});});
  const format=v=>v==null?'—':relative?v.toFixed(2)+'%':time(v);
  for(const group of groups){
   const tr=table.insertRow();tr.append(el('th',group.indexes.map(i=>source[i].source_text).join(' ')));
   // Compare the same source token (line start), not an arbitrary later matched word.
   const i=group.indexes[0],reference=base.words[i]?.[field];
   for(const item of byTake){const v=item?.words[i]?.[field],cell=el('td',format(v));
    if(v!=null&&reference!=null&&Math.abs(v-reference)>.001){const delta=v-reference;cell.append(el('small',(delta>0?' +':' ')+delta.toFixed(2)+(relative?' pp':' s')));if(Math.abs(delta)>=(relative?1:.5))cell.classList.add('pg-changed');}
    tr.append(cell);}
  }
  lyricStatus.textContent='Original audio timing · estimates excluded · '+chosen.map((p,i)=>byTake[i]?((byTake[i].words.filter(w=>w.start!=null).length)+' / '+source.length+' measured'):lyricCache.get(p.id)?.status||'Not loaded').join(' · ');
  lyricOutput.append(table);
 }

 const start=button('Set loop start',()=>{loopStart=position;updateLoop();}),end=button('Set loop end',()=>{loopEnd=position;updateLoop();}),loopLabel=el('small','');
 const ruler=el('div',null,'pg-ruler'),ticks=el('div',null,'pg-ticks');ruler.append(el('span','Shared time'),ticks);
 const overlay=el('div',null,'pg-overlay-controls'),highlight=el('input'),sensitivity=el('select');
 highlight.type='checkbox';highlight.checked=true;sensitivity.append(new Option('Low','0.50'),new Option('Medium','0.28',false,true),new Option('High','0.14'));
 const legend=el('span','Amber → red: increasing difference · Hatched: different duration · Purple: analysis events','pg-overlay-legend');
 overlay.append(labelled('Highlight baseline differences',highlight),labelled('Sensitivity',sensitivity),legend);
 highlight.onchange=sensitivity.onchange=()=>redraw();
 const controls=el('div',null,'pg-transport');controls.append(clock,play,seek,labelled('Loop',loop),start,end,loopLabel,labelled('Volume',volume));
 const top=el('div',null,'pg-top');top.append(labelled('Find song',catalogueSearch),labelled('Song',song),labelled('Variant',variant),button('Refresh',async()=>{loaded=false;await open();if(song.value&&variant.value)await loadRows();}),status);
 const age=el('select'),order=el('select');for(const [v,l] of [['','All time'],['1','Last 24 hours'],['7','Last 7 days'],['30','Last 30 days'],['90','Last 90 days'],['365','Last year']])age.add(new Option(l,v));order.add(new Option('Newest','new'));order.add(new Option('Oldest','old'));age.onchange=order.onchange=()=>paintResults();
 const filters=el('section',null,'research-panel');filters.append(el('h2','Comparison candidates'),filterGrid);
 const selectBar=el('div',null,'pg-selectbar');selectBar.append(labelled('Match known baseline except',lock),button('Clear filters',()=>{Object.values(filterInputs).forEach(s=>s.value='');lock.value='';age.value='';order.value='new';paintResults();saveBrowse();}),button('Add first 10 matches',()=>{for(const r of matching())if(picks.size<10&&!picks.has(r.id))add(r);}),button('Add nearest',addNearest),button('Clear comparison',clear),selectCount);
 filters.append(selectBar,results);root.append(top,filters,overlay,ruler,stack,difference,lyricTiming,controls);
 lock.append(new Option('No parameter lock',''),...Object.entries(fields).map(([k,v])=>new Option(v,k)));lock.onchange=paintResults;
 const browseFields={catalogueSearch,age,order,lock,highlight,sensitivity,changesOnly,lyricMode,lyricGranularity};
 const saveBrowse=()=>{
  if(!preferences)return;
  preferences.saveFields(Object.keys(browseFields),key=>browseFields[key]);
  const identity=song.value+'|'+variant.value;
  preferences.write({song:song.value,variant:variant.value,
   ...(loadedIdentity===identity?{filterIdentity:identity,filterValues:preferences.captureFields(Object.keys(filterInputs),key=>filterInputs[key])}:{})});
 };
 for(const input of Object.values(browseFields)){input.addEventListener('change',saveBrowse);input.addEventListener('input',saveBrowse);}
 const total=()=>Math.max(0,...[...picks.values()].map(p=>p.duration||0));
 const playable=p=>p?.audio.getAttribute('src')&&!p.audioFailed;
 const playableEnd=()=>Math.max(0,...[...picks.values()].filter(playable).map(p=>p.duration||0));
 function updateLoop(){loopLabel.textContent=time(loopStart)+' – '+time(loopEnd||total());}
 function updateClock(){play.disabled=![...picks.values()].some(p=>p.audio.getAttribute('src')&&!p.audioFailed);const duration=total();seek.max=duration;seek.value=Math.min(position,duration);clock.textContent=time(position)+' / '+time(duration);for(const p of picks.values())p.cursor.style.left=(duration?position/duration*100:0)+'%';updateLoop();}
 function pause(){running=false;cancelAnimationFrame(raf);for(const p of picks.values())p.audio.pause();play.textContent='▶ Play';updateClock();}
 function align(p,force=false){if(!Number.isFinite(p.audio.duration))return;const target=Math.min(position,p.audio.duration);if(force||Math.abs(p.audio.currentTime-target)>.13)p.audio.currentTime=target;}
 function seekTo(n){position=Math.max(0,Math.min(total(),n));for(const p of picks.values()){align(p,true);if(running&&playable(p)&&position<p.duration&&p.audio.paused)void p.audio.play().catch(()=>{});}updateClock();}
 seek.oninput=()=>seekTo(Number(seek.value));volume.oninput=()=>{for(const p of picks.values())p.audio.volume=Number(volume.value);};
 function select(id){if(!picks.has(id)||!playable(picks.get(id)))return;active=id;for(const [k,p] of picks){p.audio.muted=k!==id;p.row.classList.toggle('audible',k===id);p.wave.setAttribute('aria-pressed',String(k===id));}const p=picks.get(id);if(running){align(p);if(p.audio.paused&&position<p.duration)void p.audio.play().catch(()=>{});}}
 function tick(){
  if(!running)return;
  const p=picks.get(active);
  // Use actual audible media time, never advance during a buffering pause.
  if(p&&p.audio.readyState>=2&&!p.audio.paused&&!p.audio.seeking&&!p.audio.ended)position=p.audio.currentTime;
  else if(p&&position>=p.duration-.15){
   const follower=[...picks.values()].find(x=>x.duration>position&&!x.audio.paused&&!x.audio.seeking&&x.audio.readyState>=2&&!x.audio.ended);
   if(follower)position=Math.max(position,follower.audio.currentTime);
   else if(position>=playableEnd()-.15){position=playableEnd();pause();return;}
  }
  const bound=loopEnd>loopStart?loopEnd:total();
  if(loop.checked&&position>=bound-.025)seekTo(loopStart);
  if(position>=playableEnd()-.025){pause();return;}
  for(const x of picks.values())if(x!==p&&x.audio.readyState>=2&&!x.audio.seeking&&position<x.duration)align(x);
  updateClock();raf=requestAnimationFrame(tick);
 }
 function toggle(){
  if(running){pause();return;}if(!picks.size)return;
  if(position>=playableEnd()-.05)seekTo(0);if(!active||!picks.get(active)?.audio.getAttribute('src')||picks.get(active)?.audioFailed)select([...picks.values()].find(p=>p.audio.getAttribute('src')&&!p.audioFailed)?.id);
  running=true;play.textContent='❚❚ Pause';
  for(const p of picks.values()){align(p,true);if(p.audio.getAttribute('src')&&!p.audioFailed&&position<p.duration)void p.audio.play().catch(e=>{if(running&&p.id===active){p.message.textContent='Playback unavailable: '+e.message;pause();}});}
  raf=requestAnimationFrame(tick);
 }
 function renderWave(p){
  const c=p.canvas,dpr=devicePixelRatio||1,w=c.clientWidth,h=c.clientHeight;if(!w||!h)return;
  c.width=Math.round(w*dpr);c.height=Math.round(h*dpr);const ctx=c.getContext('2d');ctx.scale(dpr,dpr);ctx.fillStyle='#172730';ctx.fillRect(0,0,w,h);
  const duration=total()||1,actualWidth=w*p.duration/duration,peaks=p.peaks||[];
  const baselineTrack=picks.get(baseline),diff=baselineDifferences(p,baselineTrack),threshold=Number(sensitivity.value);
  const on=highlight.checked&&p.id!==baseline;
  const visible=on?diff.windows.filter(v=>v.score>=threshold):[];
  for(const v of visible){
   const strength=Math.max(0,Math.min(1,(v.score-threshold)/(1-threshold)));
   ctx.fillStyle='rgba(255,'+Math.round(181-100*strength)+',55,'+(.18+.35*strength)+')';
   ctx.fillRect(w*v.start/duration,0,Math.max(1,w*(v.end-v.start)/duration),h);
  }
  ctx.strokeStyle='#334852';ctx.beginPath();ctx.moveTo(0,h/2);ctx.lineTo(w,h/2);ctx.stroke();
  for(let x=0;x<actualWidth&&peaks.length;x++){
   const v=peaks[Math.min(peaks.length-1,Math.floor(x/actualWidth*peaks.length))],a=amplitude(v);
   const bin=diff.windows[Math.floor(x/w*duration)];
   ctx.fillStyle=on&&bin?.score>=threshold?(bin.score>=.65?'#ff7959':'#f4c27b'):'#82bac5';
   if(Number.isFinite(a))ctx.fillRect(x,h/2-Math.min(1,a)*h/2,1,Math.max(1,Math.min(1,a)*h));
  }
  ctx.fillStyle='#10192090';ctx.fillRect(actualWidth,0,w-actualWidth,h);
  if(on&&diff.tail){const left=w*diff.tail.start/duration,right=w*diff.tail.end/duration;
   ctx.save();ctx.beginPath();ctx.rect(left,0,right-left,h);ctx.clip();ctx.fillStyle='#9e8b602b';ctx.fillRect(left,0,right-left,h);ctx.strokeStyle='#e7bb7770';ctx.lineWidth=1;
   for(let x=left-h;x<right;x+=8){ctx.beginPath();ctx.moveTo(x,h);ctx.lineTo(x+h,0);ctx.stroke();}ctx.restore();
  }
  // Event markers intentionally use a different colour and a short top strip.
  for(const event of p.events||[]){ctx.fillStyle='#b7a0ec';ctx.fillRect(w*event.start/duration,0,Math.max(2,w*(event.end-event.start)/duration),4);}
  if(p.diffLabel){
   const changed=visible.reduce((sum,v)=>sum+v.end-v.start,0),shared=Math.min(p.duration,baselineTrack?.duration||0);
   p.diffLabel.textContent=p.id===baseline?'Baseline':!on?'':diff.method==='none'?'Comparison unavailable':(diff.method==='signal'?'Signal':'Envelope only')+' · '+Math.round(changed/Math.max(shared,.001)*100)+'% of shared time highlighted';
  }
 }
 function redraw(){const duration=total();ruler.hidden=overlay.hidden=!picks.size;ticks.replaceChildren(...Array.from({length:6},(_,i)=>el('span',time(duration*i/5))));for(const p of picks.values())renderWave(p);updateClock();}
 const resize=new ResizeObserver(redraw);resize.observe(stack);
 function comparison(){
  const base=picks.get(baseline)?.record;difference.replaceChildren();lyricTiming.hidden=!base;
  if(!base){lyricOutput.replaceChildren();lyricStatus.textContent='';return;}
  if(lyricVisible)paintLyricTiming();
  const chosen=[...picks.values()],h=el('div',null,'pg-selectbar');h.append(el('h2','Comparison'),labelled('Parameter differences only',changesOnly));difference.append(h);
  const table=el('table'),thead=table.createTHead().insertRow();thead.append(el('th','Parameter / measurement'));
  for(const p of chosen){const th=el('th');const date=new Date(p.record.generated_at||NaN);th.append(el('div',Number.isFinite(+date)?date.toLocaleDateString():'Unknown date'),el('small',Number.isFinite(+date)?date.toLocaleTimeString():'—'));thead.append(th);}
  function group(name){const tr=table.insertRow(),th=el('th',name,'pg-section-heading');th.colSpan=chosen.length+1;tr.append(th);}
  function row(name,vals,formatter,colour){const tr=table.insertRow();tr.append(el('th',name));vals.forEach((v,i)=>{const td=el('td',formatter(v,i));if(colour&&v!=null){const c=colour(v,i);if(c)td.classList.add(c);}tr.append(td);});}
  row('Baseline',chosen.map(p=>p.id===baseline),v=>v?'Yes':'No',v=>v?'pg-good':null);
  for(const [k,name] of [['root','Root'],['caption','Caption']])row(name,chosen.map(p=>value(p.record,k)),v=>label(k,v),v=>key(v)!==key(value(base,k))?'pg-changed':null);
  group('Generation parameters');
  for(const [k,name] of Object.entries(fields)){
   if(k==='root'||k==='caption')continue;
   const vals=chosen.map(p=>value(p.record,k)),reference=value(base,k);
   if(changesOnly.checked&&chosen.length>1&&vals.every(v=>v!=null&&key(v)===key(reference)))continue;
   row(name,vals,v=>label(k,v),v=>key(v)!==key(reference)?'pg-changed':null);
  }
  group('Timing & output');
  row('Audio duration',chosen.map(p=>p.duration),time);
  row('Generation time',chosen.map(p=>p.record.generation_seconds),(v,i)=>v==null?'—':time(v)+' · '+chosen[i].record.timing_basis);
  row('Generation time / min audio',chosen.map(p=>Number.isFinite(p.record.generation_seconds)&&p.duration>0?p.record.generation_seconds*60/p.duration:null),time);
  group('Review ratings');
  const score=v=>Number.isFinite(v)?v>=4?'pg-good':v>=2.5?'pg-mid':'pg-bad':null;
  row('Overall / 5',chosen.map(p=>p.record.rating),fmt,score);
  for(const [k,name] of Object.entries(marks))row(name+' / 5',chosen.map(p=>p.record.ratings?.[k]),fmt,score);
  row('Reviews',chosen.map(p=>p.record.review_count),fmt);
  group('Automated audio analysis');
  row('Analysis source',chosen.map(p=>p.provenance?.codec==='flac'?'Original FLAC':Object.keys(p.measurements).some(k=>!['envelope_peak','quiet_envelope'].includes(k))?'Legacy analysis':'Not measured'),v=>v);
  for(const [k,name] of Object.entries(metrics)){
   const vals=chosen.map(p=>p.measurements?.[k]??null);
   // Only numerical quality checks with unambiguous interpretation are coloured.
   const colour=k==='clipped_samples'?v=>v>0?'pg-bad':'pg-good':k==='true_peak_dbtp_4x'?v=>v>0?'pg-bad':null:null;
   row(name,vals,fmt,colour);
  }
  const wrap=el('div',null,'research-scroll');wrap.append(table);difference.append(wrap,el('p','Ratings: green ≥ 4, amber ≥ 2.5, red below 2.5. Clipped samples and true peaks above 0 dBTP are flagged. Other measures describe sound, not quality. — = not measured.','subtle'));
 }changesOnly.onchange=comparison;
 function setBaseline(id){baseline=id;for(const p of picks.values())p.base.classList.toggle('primary',p.id===id);comparison();paintResults();redraw();}
 function remove(id){const p=picks.get(id);if(!p)return;p.abort?.abort();p.audio.pause();p.audio.removeAttribute('src');p.audio.load();p.row.remove();picks.delete(id);if(active===id){active=null;if(picks.size)select(picks.keys().next().value);}if(baseline===id)baseline=picks.keys().next().value||null;if(!picks.size)pause();position=Math.min(position,total());if(baseline)setBaseline(baseline);else comparison();redraw();paintResults();}
 function clear(){++lyricRequest;lyricVisible=false;lyricCache.clear();loadLyricButton.disabled=false;lyricOutput.replaceChildren();lyricStatus.textContent='';pause();for(const id of [...picks.keys()])remove(id);position=loopStart=loopEnd=0;active=baseline=null;updateClock();}
 function add(record){
  if(variant.value==='__unassigned__'){toast('Assign the recording to a verified song variant in Library before comparing.');return;}if(picks.size>=10||picks.has(record.id))return;if(running)pause();
  const id=record.id,row=el('article',null,'pg-track'),info=el('div',null,'pg-track-info'),head=el('div',null,'pg-wave-head'),wave=el('button',null,'pg-wave'),canvas=el('canvas'),cursor=el('div',null,'pg-cursor'),analysis=el('div',null,'pg-analysis'),message=el('small','Loading waveform…','subtle'),audio=new Audio();
  const base=button('Baseline',()=>setBaseline(id)),removeBtn=button('Remove',()=>remove(id)),diffLabel=el('small','','pg-diff-label');info.append(el('strong',title(record)),el('small',[labels.gpu(record.gpu)||'Unknown GPU',time(record.duration||0)].join(' · ')),base,removeBtn,diffLabel);
  wave.type='button';wave.append(canvas,cursor);wave.setAttribute('aria-label','Listen to '+title(record)+'; click to seek');wave.onpointerenter=()=>select(id);wave.onfocus=()=>select(id);wave.onclick=e=>{select(id);if(e.detail){const rect=wave.getBoundingClientRect();seekTo((e.clientX-rect.left)/rect.width*total());}};
  head.append(info,wave);analysis.append(message);row.append(head,analysis);stack.append(row);
  const p={id,record,row,canvas,cursor,wave,audio,duration:record.duration||0,base,message,diffLabel,measurements:{},abort:new AbortController()};picks.set(id,p);audio.muted=true;audio.volume=Number(volume.value);audio.preload='none';
  audio.onloadedmetadata=()=>{if(!picks.has(id))return;if(Number.isFinite(audio.duration)&&audio.duration>0)p.duration=audio.duration;align(p,true);redraw();comparison();};
  audio.onended=()=>{if(active===id&&position<p.duration)position=p.duration;};
  audio.onerror=()=>{p.audioFailed=true;message.textContent='Audio unavailable — check its source worker or archive';if(active===id&&running)pause();updateClock();};
  if(!baseline)setBaseline(id);else comparison();redraw();paintResults();
  // Stage requests in series; no polling and no simultaneous waveform/analysis fanout.
  work=work.catch(()=>{}).then(async()=>{
   if(picks.get(id)!==p)return;
   const audioUrl='/api'+path(record)+'/audio';
   if(record.media_state!=='unavailable'){audio.src=audioUrl;audio.preload='metadata';if(!active)select(id);updateClock();}
   else message.textContent='No registered audio · metadata comparison only';
   if(running&&audio.src&&position<p.duration)void audio.play().catch(()=>{});
   try{
    const w=await send(path(record)+'/waveform');if(picks.get(id)!==p)return;p.peaks=w.peaks||[];
   }catch(e){p.peaks=[];}
   if(picks.get(id)!==p)return;
   if(!p.peaks.length&&record.media_state!=='unavailable'){
    message.textContent='Recovering waveform from audio…';
    try{p.peaks=waveCache.get(id)||await recoverWave(audioUrl,p.abort.signal);if(picks.get(id)!==p)return;
     waveCache.set(id,p.peaks);if(waveCache.size>40)waveCache.delete(waveCache.keys().next().value);
     message.textContent='';}
    catch(e){if(picks.get(id)!==p)return;message.textContent='Waveform unavailable · '+e.message;}
   }else if(p.peaks.length)message.textContent='';
   if(p.peaks?.length){
    const peaks=p.peaks.map(v=>Array.isArray(v)?Math.max(0,...v.flat().map(Math.abs)):Math.abs(v)).filter(Number.isFinite);
    if(peaks.length){p.measurements.envelope_peak=100*peaks.reduce((a,b)=>Math.max(a,b),0);p.measurements.quiet_envelope=100*peaks.filter(v=>v<.01).length/peaks.length;}
    redraw();comparison();
   }
   if(picks.get(id)!==p)return;
   try{const a=await send('/research/playground/analysis/'+encodeURIComponent(id));if(picks.get(id)!==p)return;p.events=a.events||[];p.signature=decodeSignature(a.signature);p.provenance=a.provenance;Object.assign(p.measurements,a.metrics);
    if(p.events.length){const b=el('select');b.append(new Option('Jump to analysis event ('+p.events.length+')',''),...p.events.map((v,i)=>new Option(time(v.start)+' · '+v.type,String(i))));b.onchange=()=>{if(b.value!==''){select(id);seekTo(p.events[Number(b.value)].start);}};analysis.append(b);}redraw();comparison();
   }catch(e){analysis.append(el('small','Analysis unavailable'));}

  });
 }
 function addNearest(){
  const base=picks.get(baseline)?.record;
  if(!base){toast('Choose a baseline recording first.');return;}
  if(picks.size>=10){toast('Remove a recording before adding another.');return;}
  const candidate=matching().filter(r=>!picks.has(r.id)).sort((a,b)=>parameterDistance(base,a)-parameterDistance(base,b)||String(b.generated_at).localeCompare(String(a.generated_at))||a.id.localeCompare(b.id))[0];
  if(!candidate){toast('No further matching recordings.');return;}add(candidate);
 }
 function matching(){const base=picks.get(baseline)?.record;return rows.filter(r=>(!age.value||globalThis.GBRResearchExplorer.inRange(globalThis.GBRResearchExplorer.date({generation_datetime:r.generated_at}),age.value))&&Object.entries(filterInputs).every(([k,s])=>!s.value||key(value(r,k))===s.value)&&(!lock.value||!base||Object.keys(fields).every(k=>k===lock.value||(value(base,k)==null||key(value(base,k))===key(value(r,k)))))).sort((a,b)=>globalThis.GBRResearchExplorer.chronological({generation_datetime:a.generated_at},{generation_datetime:b.generated_at},order.value));}
 function paintResults(){
  const matches=matching();selectCount.textContent=picks.size+' / 10 selected · '+matches.length+' of '+rows.length+' matching';
  renderMatrix(results,matches,{levels:[{key:r=>r.root,title:r=>r.root||'Unknown root'},{key:r=>r.caption,title:r=>r.caption||'Unknown caption'}],leafClass:'pg-candidate-tiles',empty:rows.length?'No matching recordings':'Choose a song and variant',leaf:r=>{
   const b=button('',()=>picks.has(r.id)?remove(r.id):add(r));b.className='pg-candidate';b.setAttribute('aria-pressed',String(picks.has(r.id)));b.disabled=variant.value==='__unassigned__'||!picks.has(r.id)&&picks.size>=10;b.append(el('strong',displayDate(r.generated_at)),el('small',r.caption_variant||'Unlinked caption variant'));return b;
  }});

 }
 function buildFilters(restore=false){filterGrid.replaceChildren(labelled('Date range',age),labelled('Order',order));filterInputs={};for(const [k,name] of Object.entries(fields)){const s=el('select'),values=[...new Map(rows.map(r=>[key(value(r,k)),value(r,k)])).entries()].sort((a,b)=>String(a[1]).localeCompare(String(b[1]),undefined,{numeric:true}));options(s,values.map(([k,v])=>[k,label(k,v)]),'Any');s.onchange=()=>{paintResults();saveBrowse();};filterInputs[k]=s;filterGrid.append(labelled(name,s));}
  const saved=preferences?.read();
  if(restore&&saved?.filterIdentity===loadedIdentity)preferences.restoreFields(Object.keys(filterInputs),key=>filterInputs[key],{fields:saved.filterValues||{},dynamic:false});
  paintResults();
 }
 function songs(){const q=catalogueSearch.value.trim().toLowerCase(),previous=song.value,groups=new Map();for(const v of catalogue.filter(v=>v.title.toLowerCase().includes(q))){const row=groups.get(v.song_id)||{title:v.title,count:0};row.count+=v.recording_count||0;groups.set(v.song_id,row);}options(song,[...groups].map(([id,v])=>[id,v.title+' · '+v.count+' recordings']),'Choose song');if(previous&&previous!==song.value)variants();}
 function variants(reload=true){options(variant,catalogue.filter(v=>v.song_id===song.value).map(v=>[v.variant_id,(v.variant_name||'Variant '+v.variant_id)+' · '+(v.recording_count??0)+' recordings']),'Choose variant');if(variant.options.length===2)variant.selectedIndex=1;if(reload)void loadRows();}
 catalogueSearch.oninput=()=>{songs();saveBrowse();};song.onchange=()=>{variants();saveBrowse();};variant.onchange=()=>{void loadRows();saveBrowse();};
 async function loadRows(){
  const req=++ticket;loadedIdentity='';clear();rows=[];buildFilters();status.textContent='';if(!song.value||!variant.value)return;
  const chosenSong=song.value,chosenVariant=variant.value;let cursor='';
  try{do{const data=await send('/research/playground/recordings?'+new URLSearchParams({song:chosenSong,variant:chosenVariant,cursor}));if(req!==ticket)return;rows.push(...data.recordings);cursor=data.next_cursor;status.textContent='Loaded '+rows.length+' recordings'+(chosenVariant==='__unassigned__'?' · Variant not verified; repair assignments before comparing':'');if(cursor)await new Promise(r=>setTimeout(r,1000));if(req!==ticket)return;}while(cursor);
   rows.sort((a,b)=>String(b.generated_at).localeCompare(String(a.generated_at)));loadedIdentity=chosenSong+'|'+chosenVariant;buildFilters(true);saveBrowse();
  }catch(e){if(req===ticket){status.textContent=e.message+' · Refresh to retry';buildFilters();}}
 }
 async function open(){visible=true;if(loaded)return;if(opening)return opening;loading=true;status.textContent='Loading song catalogue…';
  opening=(async()=>{try{catalogue=(await send('/research/playground/catalogue')).variants;loaded=true;songs();
   const saved=preferences?.read()||{};
   if(!song.value&&[...song.options].some(o=>o.value===saved.song))song.value=saved.song;
   if(song.value){variants(false);if([...variant.options].some(o=>o.value===saved.variant))variant.value=saved.variant;}
   buildFilters();status.textContent='';
   if(song.value&&variant.value&&loadedIdentity!==song.value+'|'+variant.value)await loadRows();}catch(e){status.textContent=e.message;toast(e.message);}finally{loading=false;opening=null;}})();return opening;
 }
 async function openRecording(record){
  await open();
  const sid=String(record.song_key),vid=String(record.variant_key);
  if(!catalogue.some(v=>String(v.song_id)===sid&&String(v.variant_id)===vid)){toast('Recording has no verified song/variant in the Playground.');return;}
  if(loadedIdentity!==sid+'|'+vid){
   catalogueSearch.value='';songs();song.value=sid;variants(false);variant.value=vid;await loadRows();
  }
  const candidate=rows.find(r=>r.id===record.generation_id);
  if(!candidate){toast('Recording has no available audio in this variant.');return;}
  if(picks.size>=10&&!picks.has(candidate.id)){toast('Remove a recording before adding another.');return;}
  if(!picks.has(candidate.id))add(candidate);setBaseline(candidate.id);
 }
 redraw();return {root,open,openRecording,setPreferences(state,identity){
  if(preferenceIdentity===identity)return;
  preferenceIdentity=identity;preferences=state;
  preferences.restoreFields(Object.keys(browseFields),key=>browseFields[key],{dynamic:false});
  const saved=preferences.read().fields||{};
  if(saved.highlight===undefined)highlight.checked=true;
  if(saved.changesOnly===undefined)changesOnly.checked=true;
  if(saved.sensitivity===undefined)sensitivity.value='0.28';
 },exportData(){
 if(!loadedIdentity||loadedIdentity!==song.value+'|'+variant.value)throw Error('Choose a song and wait for all of its recordings to load.');
 return {candidates:matching(),selected:[...picks.values()].map(p=>({...p.record,baseline:p.id===baseline,analysis:p.measurements,analysis_provenance:p.provenance}))};
 },close(){if(visible)saveBrowse();visible=false;pause();},reset(){++ticket;clear();rows=[];catalogue=[];loadedIdentity='';loaded=false;loading=false;song.replaceChildren();variant.replaceChildren();buildFilters();}};
}
