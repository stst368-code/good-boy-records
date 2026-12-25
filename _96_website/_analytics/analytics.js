'use strict';

const $=id=>document.getElementById(id);
const safe=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const number=value=>value.toLocaleString('en-GB');
const fixed=(value,places=2)=>Number.isFinite(value)?value.toFixed(places):'—';
const average=values=>values.length?values.reduce((sum,value)=>sum+value,0)/values.length:NaN;
const empty=message=>`<p class="notice">${safe(message)}</p>`;
const nav=[...$('nav').querySelectorAll('[data-view]')];
const filters=['search','song','cluster','captionSource','grade','age'];
const countPerPage=40;
for(const [v,l] of GBRResearchExplorer.ranges)$('age').add(new Option(l,v));
$('chronology').onchange=()=>apply();
let rows=[],filtered=[],releases=null,filteredReleases=null,page=0,view='overview',alignmentReports=[];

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
  return ['parameters','archive'].includes(view);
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
  const takesByGenre=groupBy(filtered,r=>r.cluster);
  const releasesByGenre=groupBy(filteredReleases||[],r=>r.cluster);
  const genres=[...new Set([...takesByGenre.keys(),...releasesByGenre.keys()])].sort((a,b)=>
    (takesByGenre.get(b)?.length||0)-(takesByGenre.get(a)?.length||0)||a.localeCompare(b));
  const stats=[
    ['Recorded takes',filtered.length],['Rated takes',reviewed.length],
    ['Published on player',filteredReleases?.length],['Genres',takesByGenre.size-Number(takesByGenre.has('Unclassified'))],
  ];
  const totals=`<dl class="overview-stats">${stats.map(([label,amount])=>`<div><dt>${label}</dt><dd>${amount==null?'—':number(amount)}</dd></div>`).join('')}</dl>`;
  const ratings=Array(timelineRatings.length).fill(0);
  for(const row of filtered)ratings[timelineRating(row)??6]++;
  const peak=Math.max(1,...ratings);
  const histogram=`<dl class="rating-bars">${timelineRatings.map((label,i)=>`
    <div class="rating-bar" data-rating="${i}"><dt>${label}</dt><dd><span aria-hidden="true"><mark style="width:${100*ratings[i]/peak}%"></mark></span><b>${number(ratings[i])}</b></dd></div>
  `).join('')}</dl>`;
  const archiveGrades=filtered.filter(row=>!Number.isFinite(row.quality_score)&&Number.isFinite(row.porto_grade)).length;
  const ratingPanel=panel('Overall ratings',histogram,'Rounded to the nearest whole number',
    archiveGrades?`Includes ${number(archiveGrades)} Porto single ${archiveGrades===1?'grade':'grades'} for takes without a Studio rating.`:'');
  const metrics=panel('Four review scores',table(['Score','Takes','Mean / 5'],REVIEW_METRICS.slice(1).map(([key,label])=>{
    const values=scores(filtered,key);
    return [label,number(values.length),fixed(average(values))];
  })));
  const publicationNote=filteredReleases===null?'The live player catalogue is unavailable.':
    $('captionSource').value||$('grade').value?'Review filters count releases with a linked recording.':'';
  const byGenre=panel('Takes by genre',table(['Genre','Takes','Rated','Mean / 5','Published'],genres.map(genre=>{
    const takes=takesByGenre.get(genre)||[];
    const rated=scores(takes);
    return [genre,number(takes.length),number(rated.length),fixed(average(rated)),
      filteredReleases===null?'—':number(releasesByGenre.get(genre)?.length||0)];
  })),'',publicationNote);
  return totals+`<div class="analytics-columns">${ratingPanel}${metrics}</div>`+byGenre;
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
    ${[['average','Mean rating'],['count','Take count'],['high','Rated 4 or higher'],['glitch','Audio glitches per review'],['inconsistency','Inconsistencies per review'],['invented_lyrics','Invented lyrics per review'],['breakdown','Breakdowns per review']].map(([value,label])=>`<option value="${value}" ${value===comparison.measure?'selected':''}>${label}</option>`).join('')}</select></label>
  </div>`;
  const {vertical,horizontal,measure}=comparison;
  const isDefect=['glitch','inconsistency','invented_lyrics','breakdown'].includes(measure);
  const hasSetting=value=>value!==null&&value!==undefined&&value!=='';
  const measured=filtered.filter(row=>hasSetting(row[vertical])&&hasSetting(row[horizontal])&&(!isDefect||row.defect_review?.passes));
  if(!measured.length)return panel('Settings compared',controls+empty('No takes with both settings in this selection.'));
  const valuesFor=key=>[...groupBy(measured,row=>String(row[key]))].sort((a,b)=>b[1].length-a[1].length);
  const verticals=valuesFor(vertical),horizontals=valuesFor(horizontal);
  const maxValues=16;
  const sortedKeys=values=>values.slice(0,maxValues).map(([key])=>key).sort((a,b)=>a.localeCompare(b,'en',{numeric:true}));
  const cols=sortedKeys(horizontals),lines=sortedKeys(verticals);
  const pairs=groupBy(measured,row=>JSON.stringify([String(row[vertical]),String(row[horizontal])]));
  const peak=Math.max(...[...pairs.values()].map(takes=>takes.length));
  const matrix=`<div class="plot" tabindex="0"><table class="matrix"><thead><tr><th scope="col">${safe(Object.fromEntries(EXPERIMENT_FIELDS)[vertical])}</th>${
    cols.map(col=>`<th scope="col">${safe(globalThis.GBRGenerationLabels?.field(horizontal,col)??col)}</th>`).join('')
  }</tr></thead><tbody>${lines.map(line=>`<tr><th scope="row">${safe(globalThis.GBRGenerationLabels?.field(vertical,line)??line)}</th>${cols.map(col=>{
    const takes=pairs.get(JSON.stringify([line,col]))||[];
    const rated=takes.map(reviewScore).filter(Number.isFinite);
    if(isDefect){
      const passes=takes.reduce((sum,row)=>sum+row.defect_review.passes,0);
      const events=takes.reduce((sum,row)=>sum+(row.defect_review.counts[measure]||0),0);
      return passes?`<td style="--shade:${Math.round(8+Math.min(events/passes,5)*10)}%">${fixed(events/passes)}<small>${number(passes)} completed</small></td>`:'<td>—</td>';
    }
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
    ...settings.map(([key,label])=>[label,globalThis.GBRGenerationLabels?.field(key,row[key])??row[key]]),
    ...(Number.isFinite(row.porto_grade)?[['Porto single grade',fixed(row.porto_grade)+' / 5']]:[]),
    ...(comfyGPU(row)?[['GPU',comfyHardware(row.gpu_name)],['VRAM available',vramRange([row])]]:[]),
    ...(comfyTimed(row)?[['ComfyUI time',duration(row.wall_seconds)]]:[]),
    ...[...AUDIO_METRICS,...ARCHIVE_AUDIO_METRICS,...HISTORICAL_MEASUREMENTS]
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
  if(['overview','timeline','parameters','hardware','sampler','ratings','captions','archive'].includes(view)){
    GBRResearchExplorer.render($('viewContent'),filtered,view,{openRecord:r=>detail(r.id),externalDates:true,filterKey:filters.map(id=>$(id).value).join('|'),order:$('chronology').value,releases:filteredReleases||[]});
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

function searchKey(value) {
  return String(value||'').normalize('NFKC').toLowerCase().replace(/[^\p{L}\p{N}]+/gu,' ').trim();
}

function apply() {
  const query=searchKey($('search').value);
  const song=$('song').value,genre=$('cluster').value,caption=$('captionSource').value,grade=$('grade').value;
  const songKey=searchKey(song);
  const matchesReview=row=>{
    if(!row)return !caption&&!grade;
    if(caption&&row.caption_source!==caption)return false;
    const rating=reviewScore(row);
    return !grade||(grade==='unrated'?!Number.isFinite(rating):Number.isFinite(rating)&&Math.round(rating)===Number(grade));
  };
  const matchesSong=(...titles)=>!songKey||titles.some(title=>searchKey(title)===songKey);
  const matchesQuery=(...fields)=>!query||fields.some(field=>searchKey(field).includes(query));
  filtered=rows.filter(row=>GBRResearchExplorer.inRange(GBRResearchExplorer.date(row),$('age').value)&&matchesSong(row.title)&&(!genre||row.cluster===genre)&&matchesReview(row)&&
    matchesQuery(row.title,row.version,row.audio_file,row.cluster,row.sampler,row.scheduler)).sort((a,b)=>GBRResearchExplorer.chronological(a,b,$('chronology').value));
  filteredReleases=releases?.filter(({title,group,cluster,version,recording,release_date})=>GBRResearchExplorer.inRange(Date.parse(release_date),$('age').value)&&
    matchesSong(title,group,recording?.title)&&(!genre||cluster===genre)&&matchesReview(recording)&&
    matchesQuery(title,group,cluster,version,recording?.audio_file,recording?.sampler,recording?.scheduler))??null;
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

function installFilters() {
  const songs=new Map();
  for(const title of [...rows.map(row=>row.title),...(releases||[]).map(release=>release.group||release.title)]){
    if(title&&!songs.has(searchKey(title)))songs.set(searchKey(title),title);
  }
  const genres=new Set([...rows.map(row=>row.cluster),...(releases||[]).map(release=>release.cluster)]);
  for(const [id,entries,label] of [['song',songs.values(),'All songs'],['cluster',genres,'All genres']]){
    const values=[...entries].sort((a,b)=>a.localeCompare(b));
    $(id).replaceChildren(new Option(label,''),...values.map(value=>new Option(value,value)));
  }
  $('reviewResponse').replaceChildren(...REVIEW_METRICS.map(([key,label])=>new Option(label,key)));
  $('grade').replaceChildren(new Option('All ratings',''),...timelineRatings.map((label,i)=>new Option(i<6?label+' / 5':label,i<6?String(i):'unrated')));
}

async function start() {
  const [{platform,porto,compute,historicalAudio},catalogue]=await Promise.all([researchData(),publishedData().catch(()=>null)]);
  if(!platform){
    $('dataStamp').textContent='Research snapshot unavailable';
    $('viewContent').innerHTML=empty('Refresh Analytics to try again.');
    return;
  }
  rows=mergeCompute(mergePorto(platform.generations,porto),compute).map(row=>
    ({...row,historical_audio:historicalAudio?.[row.id]?.measurements}));
  releases=catalogue?publishedRecordings(catalogue,rows):null;
  alignmentReports=(releases||[]).map(row=>row.alignment).filter(report=>report?.version===1&&report.lanes);
  nav.find(button=>button.dataset.view==='precision').hidden=!rows.some(comfyGPU);
  nav.find(button=>button.dataset.view==='alignment').hidden=!alignmentReports.length;
  installFilters();
  const date=new Date(platform.generated_at),joined=rows.filter(row=>row.porto_matched).length;
  $('dataStamp').textContent=['Research snapshot',Number.isFinite(+date)?date.toLocaleDateString('en-GB',{
    day:'numeric',month:'short',year:'numeric',timeZone:'Europe/London',
  }):'',joined?`${number(joined)} takes matched to Porto`:''].filter(Boolean).join(' · ');
  showView(location.hash.slice(1),false);
  $('reviewResponse').onchange=apply;
  filters.forEach(id=>$(id).addEventListener(id==='search'?'input':'change',apply));
  $('reset').onclick=()=>{filters.forEach(id=>{$(id).value='';});$('reviewResponse').value='average';apply();};
  nav.forEach(button=>{button.onclick=()=>showView(button.dataset.view);});
  addEventListener('hashchange',()=>showView(location.hash.slice(1),false));
  $('closeDrawer').onclick=()=>$('drawer').close();

}
start();
