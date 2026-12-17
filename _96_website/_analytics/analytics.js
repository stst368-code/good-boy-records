'use strict';

const $=id=>document.getElementById(id);
const safe=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const number=value=>value.toLocaleString('en-GB');
const fixed=(value,places=2)=>Number.isFinite(value)?value.toFixed(places):'—';
const average=values=>values.length?values.reduce((sum,value)=>sum+value,0)/values.length:NaN;
const empty=message=>`<p class="notice">${safe(message)}</p>`;
const nav=[...$('nav').querySelectorAll('[data-view]')];
const filters=['search','song','cluster','captionSource','grade'];
const countPerPage=40;
let exports={},source,rows=[],filtered=[],page=0,view='overview',alignmentReports=[];

document.body.classList.toggle('embedded',parent!==window);
document.querySelector('.home-link').onclick=event=>{
  if(parent===window)return;
  event.preventDefault();
  parent.postMessage({type:'gbr:close-observatory'},location.origin);
};

function groupBy(items,key) {
  const groups=new Map();
  for(const row of items){
    const name=key(row);
    if(!groups.has(name))groups.set(name,[]);
    groups.get(name).push(row);
  }
  return groups;
}

function scores(takes,metric='average') {
  return takes.map(row=>metric==='average'?row.overall_score:row.review_metrics?.[metric]).filter(Number.isFinite);
}

function reviewScore(row) {
  const metric=$('reviewResponse').value;
  return usesReviewResponse()&&metric!=='average'?row.review_metrics?.[metric]:row.overall_score;
}

function usesReviewResponse() {
  return source==='platform'&&['parameters','archive'].includes(view);
}

function panel(title,body,tag='',note='') {
  return `<article class="instrument"><div class="cap"><h2>${safe(title)}</h2>${tag?`<small>${safe(tag)}</small>`:''}</div>${body}${note?`<p class="subtext">${safe(note)}</p>`:''}</article>`;
}

function table(headers,entries) {
  return `<div class="plot" tabindex="0"><table><thead><tr>${headers.map(header=>`<th scope="col">${safe(header)}</th>`).join('')}</tr></thead><tbody>${
    entries.map(([head,...cells])=>`<tr><th scope="row">${safe(head)}</th>${cells.map(value=>`<td>${safe(value)}</td>`).join('')}</tr>`).join('')
  }</tbody></table></div>`;
}

function overviewView() {
  const reviewed=scores(filtered);
  const genres=[...groupBy(filtered,r=>r.cluster||'Unclassified')].sort((a,b)=>b[1].length-a[1].length);
  const stats=[
    ['Recorded takes',filtered.length],['Rated takes',reviewed.length],
    ['Published in snapshot',filtered.filter(r=>r.published).length],['Genres',genres.filter(([name])=>name!=='Unclassified').length],
  ];
  const totals=`<dl class="overview-stats">${stats.map(([label,amount])=>`<div><dt>${label}</dt><dd>${number(amount)}</dd></div>`).join('')}</dl>`;
  const ratings=Array(timelineRatings.length).fill(0);
  for(const row of filtered)ratings[timelineRating(row)??6]++;
  const peak=Math.max(1,...ratings);
  const histogram=`<dl class="rating-bars">${timelineRatings.map((label,i)=>`
    <div class="rating-bar" data-rating="${i}"><dt>${label}</dt><dd><span aria-hidden="true"><mark style="width:${100*ratings[i]/peak}%"></mark></span><b>${number(ratings[i])}</b></dd></div>
  `).join('')}</dl>`;
  const ratingPanel=panel('Overall ratings',histogram,'Rounded to the nearest whole number');
  const metrics=source==='platform' ? panel('Four review scores',table(['Score','Takes','Mean / 5'],REVIEW_METRICS.slice(1).map(([key,label])=>{
    const values=scores(filtered,key);
    return [label,number(values.length),fixed(average(values))];
  }))) : '';
  const byGenre=panel('Takes by genre',table(['Genre','Takes','Rated','Mean / 5','Published'],genres.map(([genre,takes])=>{
    const rated=scores(takes);
    return [genre,number(takes.length),number(rated.length),fixed(average(rated)),number(takes.filter(r=>r.published).length)];
  })));
  return totals+`<div class="analytics-columns">${ratingPanel}${metrics||byGenre}</div>`+(metrics?byGenre:'');
}

const EXPERIMENT_FIELDS=[
  ['sampler','Sampler'],['scheduler','Scheduler'],['sampler_steps','Steps'],['encoder_cfg','Encoder CFG'],
  ['sampler_cfg','Sampler CFG'],['top_k','Top K'],['text_encoder','Text encoder'],['dit','DiT precision'],
];
const comparison={vertical:'sampler',horizontal:'scheduler',measure:'average'};

function experimentsView() {
  const settings=(id,selected)=>`<select id="${id}">${EXPERIMENT_FIELDS.map(([key,label])=>
    `<option value="${key}" ${selected===key?'selected':''}>${label}</option>`).join('')}</select>`;
  const controls=`<div class="experiment-controls">
    <label class="field">Rows${settings('compareRows',comparison.vertical)}</label>
    <label class="field">Columns${settings('compareColumns',comparison.horizontal)}</label>
    <label class="field">Show<select id="compareMeasure">
    ${[['average','Mean rating'],['count','Take count'],['high','Rated 4 or higher']].map(([value,label])=>`<option value="${value}" ${value===comparison.measure?'selected':''}>${label}</option>`).join('')}</select></label>
  </div>`;
  const {vertical,horizontal,measure}=comparison;
  const hasSetting=value=>value!==null&&value!==undefined&&value!=='';
  const measured=filtered.filter(row=>hasSetting(row[vertical])&&hasSetting(row[horizontal]));
  if(!measured.length)return panel('Settings compared',controls+empty('No takes with both settings in this selection.'));
  const valuesFor=key=>[...groupBy(measured,row=>String(row[key]))].sort((a,b)=>b[1].length-a[1].length);
  const verticals=valuesFor(vertical),horizontals=valuesFor(horizontal);
  const maxValues=16;
  const sortedKeys=values=>values.slice(0,maxValues).map(([key])=>key).sort((a,b)=>a.localeCompare(b,'en',{numeric:true}));
  const cols=sortedKeys(horizontals),lines=sortedKeys(verticals);
  const pairs=groupBy(measured,row=>JSON.stringify([String(row[vertical]),String(row[horizontal])]));
  const peak=Math.max(...[...pairs.values()].map(takes=>takes.length));
  const matrix=`<div class="plot" tabindex="0"><table class="matrix"><thead><tr><th scope="col">${safe(Object.fromEntries(EXPERIMENT_FIELDS)[vertical])}</th>${
    cols.map(col=>`<th scope="col">${safe(col)}</th>`).join('')
  }</tr></thead><tbody>${lines.map(line=>`<tr><th scope="row">${safe(line)}</th>${cols.map(col=>{
    const takes=pairs.get(JSON.stringify([line,col]))||[];
    const rated=takes.map(reviewScore).filter(Number.isFinite);
    const mean=average(rated),high=rated.length?rated.filter(value=>value>=4).length/rated.length:NaN;
    const value=measure==='count'?number(takes.length):measure==='high'?(Number.isFinite(high)?fixed(high*100,0)+'%':'—'):fixed(mean);
    const shade=measure==='count'?takes.length/peak:measure==='high'?high:mean/5;
    return takes.length?`<td style="--shade:${Number.isFinite(shade)?Math.round(8+shade*52):0}%">${value}<small>${number(rated.length)} / ${number(takes.length)} rated</small></td>`:'<td>—</td>';
  }).join('')}</tr>`).join('')}</tbody></table></div>`;
  const note=verticals.length>maxValues||horizontals.length>maxValues?'The 16 most used values per setting are shown. Use the filters to narrow the comparison.':'';
  return panel('Settings compared',controls+matrix,`${number(measured.length)} takes with both settings`,note);
}

function archiveView() {
  if(!filtered.length)return empty('No recordings match these filters.');
  const start=page*countPerPage,end=Math.min(start+countPerPage,filtered.length);
  const items=filtered.slice(start,end);
  return panel('Recordings',`<div class="archive-controls">
    <span>${number(start+1)}–${number(end)} of ${number(filtered.length)}</span>
    <div><button id="prev" type="button" ${page===0?'disabled':''}>Previous</button> <button id="next" type="button" ${end>=filtered.length?'disabled':''}>Next</button></div>
    </div><div class="plot" tabindex="0"><table><thead><tr><th>Recording</th><th>Style</th><th>Genre</th><th>Rating / 5</th><th>Length</th></tr></thead><tbody>
    ${items.map(row=>`<tr><th scope="row"><button type="button" class="table-button" data-record="${safe(row.id)}">${safe(row.title||row.audio_file||'Recording')}</button></th><td>${safe(row.version||'—')}</td><td>${safe(row.cluster||'—')}</td><td>${fixed(reviewScore(row))}</td><td>${duration(row.duration)}</td></tr>`).join('')}
    </tbody></table></div>`);
}

function detail(id) {
  const row=rows.find(record=>record.id===id);
  if(!row)return;
  $('recordTitle').textContent=row.title||row.audio_file||'Recording';
  const settings=[...EXPERIMENT_FIELDS,['encoder_seed','Encoder seed'],['sampler_seed','Sampler seed'],['model','Model']];
  const fields=[
    ...(Number.isFinite(row.overall_score)?[['Overall rating',fixed(row.overall_score)+' / 5']]:[]),
    ...REVIEW_METRICS.slice(1).map(([key,label])=>[label,row.review_metrics?.[key]]),
    ['Genre',row.cluster],['Style',row.version],['Length',duration(row.duration)],
    ...settings.map(([key,label])=>[label,row[key]]),
    ...(comfyTimed(row)?[['GPU',comfyHardware(row.gpu_name)],['ComfyUI time',duration(row.wall_seconds)]]:[]),
    ...(source==='platform'?AUDIO_METRICS:ARCHIVE_AUDIO_METRICS)
      .filter(([key])=>Number.isFinite(audioMeasurements(row)[key]))
      .map(([key,label,unit])=>[label,[fixed(audioMeasurements(row)[key]),unit].filter(Boolean).join(' ')]),
  ];
  $('drawerBody').innerHTML=`<p>${safe(row.audio_file)}</p><dl class="record-fields">${fields.filter(([,value])=>value!=null&&value!=='').map(([label,value])=>
    `<div><dt>${safe(label)}</dt><dd>${safe(value)}</dd></div>`).join('')}</dl>`;
  $('drawer').showModal();
}

const views={overview:overviewView,parameters:experimentsView,audio:audioView,precision:computeView,archive:archiveView,alignment:alignmentView};
function render() {
  nav.forEach(button=>button.setAttribute('aria-current',button.dataset.view===view?'page':'false'));
  $('responseLabel').hidden=!usesReviewResponse();
  $('filters').hidden=view==='alignment';
  if(view==='timeline'){
    renderTimeline($('viewContent'),rows,filtered);
    return;
  }
  $('viewContent').innerHTML=views[view]();
  for(const [id,key] of [['compareRows','vertical'],['compareColumns','horizontal'],['compareMeasure','measure']]){
    const input=$(id);
    if(input)input.onchange=()=>{
      const other=key==='vertical'?'horizontal':'vertical';
      if(key!=='measure'&&comparison[other]===input.value)comparison[other]=comparison[key];
      comparison[key]=input.value;
      render();
      $(id)?.focus();
    };
  }
  $('viewContent').querySelectorAll('[data-record]').forEach(button=>{button.onclick=()=>detail(button.dataset.record);});
  if($('prev'))$('prev').onclick=()=>{page--;render();};
  if($('next'))$('next').onclick=()=>{page++;render();};
}

function apply() {
  const query=$('search').value.trim().toLowerCase();
  const song=$('song').value,genre=$('cluster').value,caption=$('captionSource').value,grade=$('grade').value;
  filtered=rows.filter(row=>{
    if(song&&row.title!==song||genre&&row.cluster!==genre)return false;
    if(caption&&(caption==='missing'?row.caption_source:row.caption_source!==caption))return false;
    const rating=reviewScore(row);
    if(grade&&(grade==='unrated'?Number.isFinite(rating):!Number.isFinite(rating)||Math.round(rating)!==Number(grade)))return false;
    return !query||[row.title,row.version,row.audio_file,row.cluster,row.sampler,row.scheduler].some(value=>String(value||'').toLowerCase().includes(query));
  });
  const active=filters.filter(id=>$(id).value).length;
  $('filterCount').textContent=active?`${active} active`:'';
  page=0;
  render();
}

function showView(requested,updateAddress=true) {
  const button=nav.find(button=>button.dataset.view===requested&&!button.hidden);
  view=button?requested:'overview';
  if(updateAddress)history.replaceState(null,'',location.pathname+location.search+(view==='overview'?'':'#'+view));
  apply();
}

function chooseSource(name,requested=view) {
  source=name;
  const data=exports[source];
  rows=data.generations.map(row=>({...row,overall_score:row.quality_score,generation_day:generationDay(row)}));
  for(const [id,key,label] of [['song','title','All songs'],['cluster','cluster','All genres']]){
    const values=[...new Set(rows.map(row=>row[key]).filter(Boolean))].sort((a,b)=>a.localeCompare(b));
    $(id).replaceChildren(new Option(label,''),...values.map(value=>new Option(value,value)));
  }
  filters.forEach(id=>{$(id).value='';});
  $('reviewResponse').value='average';
  $('grade').replaceChildren(new Option('All ratings',''),...timelineRatings.map((label,i)=>new Option(i<6?label+' / 5':label,i<6?String(i):'unrated')));
  const date=new Date(data.generated_at);
  $('dataStamp').textContent=(Number.isFinite(+date)?date.toLocaleDateString('en-GB',{day:'numeric',month:'short',year:'numeric',timeZone:'Europe/London'})+' · ':'')+
    (source==='platform'?'Four-score reviews':'Historical single grades');
  nav.find(button=>button.dataset.view==='precision').hidden=!rows.some(comfyTimed);
  showView(requested,false);
}

async function start() {
  exports=await researchData();
  const sources=Object.keys(exports);
  if(!sources.length){
    $('dataStamp').textContent='Research snapshot unavailable';
    $('viewContent').innerHTML=empty('Refresh Analytics to try again.');
    return;
  }
  $('researchSource').replaceChildren(...sources.map(key=>new Option(key==='platform'?'Research snapshot':'Porto archive',key)));
  $('researchSource').disabled=false;
  $('reviewResponse').replaceChildren(...REVIEW_METRICS.map(([key,label])=>new Option(label,key)));
  const requested=location.hash.slice(1);
  chooseSource(sources[0],requested);
  $('researchSource').onchange=event=>chooseSource(event.target.value);
  $('reviewResponse').onchange=apply;
  filters.forEach(id=>$(id).addEventListener(id==='search'?'input':'change',apply));
  $('reset').onclick=()=>{filters.forEach(id=>{$(id).value='';});$('reviewResponse').value='average';apply();};
  nav.forEach(button=>{button.onclick=()=>showView(button.dataset.view);});
  addEventListener('hashchange',()=>showView(location.hash.slice(1),false));
  $('closeDrawer').onclick=()=>$('drawer').close();

  publicAlignment().then(reports=>{
    alignmentReports=reports;
    const button=nav.find(button=>button.dataset.view==='alignment');
    button.hidden=!reports.length;
    if(reports.length&&location.hash==='#alignment')showView('alignment',false);
  }).catch(()=>{});
}
start();
