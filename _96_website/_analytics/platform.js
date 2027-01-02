'use strict';

const REVIEW_METRICS = [
  ['average','Overall rating'], ['audio_quality','Audio quality'], ['composition','Composition'],
  ['consistency','Consistency'], ['realism','Realism'],
];
const AUDIO_METRICS = [
  ['integrated_lufs','Integrated loudness','LUFS'], ['true_peak_dbtp_4x','True peak','dBTP'],
  ['loudness_range_lu','Loudness range','LU'], ['rms_dbfs','RMS level','dBFS'],
  ['sample_peak_dbfs','Sample peak','dBFS'], ['clipped_samples','Clipped samples',''],
  ['spectral_centroid_hz','Spectral centroid','Hz'], ['stereo_correlation','Stereo correlation',''],
];
const ARCHIVE_AUDIO_METRICS = [
  ['bpm','Porto estimated tempo','BPM'], ['rms_db','Porto RMS level','dBFS'], ['peak_db','Porto peak','dBFS'],
  ['onset_density','Porto onset density','/ s'],
];
const HISTORICAL_MEASUREMENTS = [
  ['estimated_tempo','Historical estimated tempo','BPM'],
  ['spectral_bandwidth','Historical spectral bandwidth','Hz'],
  ['spectral_rolloff_85','Historical 85% spectral roll-off','Hz'],
  ['historical_onsets_per_second','Historical detected onsets','/ s'],
];
const GENRE_ALIASES = new Map([
  ['metal','Metal & Heavy Rock'], ['rap / hip hop','Hip-Hop & Rap'], ['jazz','Jazz, Swing & Big Band'],
  ['country','Country & Americana'], ['opera','Traditional Vocal & Stage'], ['soul','Soul, Blues & Gospel'],
  ['funk','Dance-Pop, Disco & Funk'], ['house','Club, EDM, House & Trance'],
  ['hardcore techno','Club, EDM, House & Trance'], ["drum 'n' bass",'Club, EDM, House & Trance'],
]);

function analyticsGenre(value) {
  const name=String(value||'').trim();
  return GENRE_ALIASES.get(name.toLowerCase())||name||'Unclassified';
}

function uniqueIndex(items, key) {
  const index=new Map();
  for(const item of items){
    const id=key(item);
    if(id)index.set(id,index.has(id)?null:item);
  }
  return index;
}

function portoIdentity(row) {
  const file=String(row.audio_file||'').normalize('NFKC').trim().toLowerCase();
  const seeds=[row.encoder_seed,row.sampler_seed];
  const valid=seeds.every(seed=>Number.isSafeInteger(seed)||typeof seed==='string'&&/^\d+$/.test(seed));
  return file&&valid?JSON.stringify([file,...seeds.map(String)]):null;
}

function mergePorto(records, archive) {
  const porto=uniqueIndex(archive,portoIdentity), studio=uniqueIndex(records,portoIdentity);
  return records.map(row=>{
    const identity=portoIdentity(row),candidate=porto.get(identity);
    const consistent=candidate&&['sampler','scheduler','sampler_steps'].every(key=>
      candidate[key]==null||row[key]==null||String(candidate[key])===String(row[key]));
    const agreement=consistent&&(!Number.isFinite(candidate.duration)||!Number.isFinite(row.duration)||Math.abs(candidate.duration-row.duration)<=0.075);
    const match=agreement&&studio.get(identity)===row?candidate:null;
    const score=match?.quality_score;
    const portoGrade=Number.isFinite(score)&&score>=0&&score<=5?score:null;
    return {...row,cluster:analyticsGenre(row.cluster),porto_matched:!!match,porto_grade:portoGrade,
      porto_catalogue_id:match?.catalogue_id,caption_source:/^(sample|official|minimax)$/i.test(String(row.caption_source??'').trim())?'sample':'custom',
      overall_score:Number.isFinite(row.quality_score)?row.quality_score:portoGrade,
      generation_day:generationDay(row),
      porto_audio_analysis:Object.fromEntries(ARCHIVE_AUDIO_METRICS.map(([key])=>[key,match?.[key]]).filter(([,value])=>Number.isFinite(value))),
    };
  });
}

async function getResearchJSON(url, timeout=8000, cache='no-cache') {
  const response=await fetch(url,{cache,credentials:'omit',signal:AbortSignal.timeout(timeout)});
  if(!response.ok)throw Error('Research request failed');
  return response.json();
}

function validPlatform(data) {
  return data?.format==='gbr-platform-analytics-v1'&&data.review_model==='four-metric-0-5'&&Array.isArray(data.generations);
}

async function researchData() {
  const [archive,saved,live,history,audioHistory]=await Promise.allSettled([
    getResearchJSON('../data/analytics/generations.json'),
    document.body.dataset.platformExport==='available'&&getResearchJSON('../data/analytics/platform.json'),
    (async()=>{
      if(!window.GBR_RELEASE_RESEARCH)return null;
      const pointer=await getResearchJSON(window.GBR_RELEASE_RESEARCH,4000,'no-store');
      if(pointer?.format!=='gbr-public-research-v1'||new URL(pointer.url).protocol!=='https:')return null;
      return getResearchJSON(pointer.url,8000,'no-store');
    })(),
    getResearchJSON('../data/analytics/compute-history.json',4000,'default'),
    getResearchJSON('../data/analytics/audio-history.json',4000,'default'),
  ]);
  // A saved export may predate a variant privacy restriction. When the live
  // ledger is configured, never fall back to an older named snapshot.
  const platform=window.GBR_RELEASE_RESEARCH?(validPlatform(live.value)?live.value:null):(validPlatform(saved.value)?saved.value:null);
  const porto=archive.value?.format==='gbr-generation-analytics-v1'&&Array.isArray(archive.value.generations)?archive.value.generations:[];
  const compute=history.value?.format==='gbr-compute-history-v1'?history.value.recordings:{};
  const historicalAudio=audioHistory.value?.format==='gbr-audio-history-v1'?audioHistory.value.recordings:{};
  return {platform,porto,compute,historicalAudio};
}

function mergeCompute(rows,history){
  return rows.map(row=>{
    const old=history?.[row.id];
    if(!old||!Number.isFinite(old.wall_seconds))return row;
    if(comfyTimed(row))return {...row,historical_cost:comfyHardware(old.gpu_name)===comfyHardware(row.gpu_name)?old.estimated_cost_usd:null};
    return {...row,...old,compute_recovered:true,historical_cost:old.estimated_cost_usd};
  });
}

async function publishedData() {
  const legacy=await getResearchJSON('../catalogue.json');
  if(!Array.isArray(legacy?.tracks))throw Error('Saved release catalogue is unavailable');
  return GBRloadReleases(legacy,{requireLive:true});
}

function publishedRecordings(catalogue, records) {
  const pcm=uniqueIndex(records,row=>/^[0-9a-f]{64}$/i.test(row.audio_hash||'')?row.audio_hash.slice(0,16).toLowerCase():null);
  const porto=uniqueIndex(records,row=>row.porto_catalogue_id);
  return catalogue.tracks.map(track=>{
    const suffix=/^gbr-.+-([0-9a-f]{16})$/i.exec(track.id)?.[1].toLowerCase();
    const recording=pcm.get(suffix)||porto.get(track.legacy_id||track.id);
    const cluster=recording?.cluster;
    const rawArt=track.artwork_url||track.artwork?.url||track.artwork?.src||(typeof track.artwork==='string'?track.artwork:null);
    let artwork=null;
    if(rawArt)try{const base=globalThis.GBR_SHOWCASE_ROOT||new URL('../showcase/',document.baseURI).href;artwork=new URL(rawArt.replace(/^showcase\//,''),base).href;}catch{}
    return {title:track.displayTitle||track.title||track.id,group:track.group_title||track.title,
      cluster:cluster&&cluster!=='Unclassified'?cluster:analyticsGenre(track.genre?.parent_genre),version:track.version||track.variant,
      recording,recording_id:recording?.id,hash:suffix,release_date:[track.release_date,globalThis.GBRReleaseDates?.[track.id],globalThis.GBRReleaseDates?.[track.legacy_id]].filter(v=>typeof v==='string'&&/^\d{4}-\d{2}-\d{2}$/.test(v)).sort()[0],artwork_url:artwork,alignment:track.alignment_analysis};
  });
}

function median(values) {
  if(!values.length)return NaN;
  const ordered=values.toSorted((a,b)=>a-b);
  const midpoint=(ordered.length-1)/2;
  return (ordered[Math.floor(midpoint)]+ordered[Math.ceil(midpoint)])/2;
}

function duration(value) {
  if(!Number.isFinite(value))return '—';
  const seconds=Math.round(value);
  return Math.floor(seconds/60)+':'+String(seconds%60).padStart(2,'0');
}

function minutesSeconds(value) {
  if(!Number.isFinite(value))return '—';
  const seconds=Math.round(value);
  return `${Math.floor(seconds/60)} min ${seconds%60} sec`;
}

function audioMeasurements(row) {
  return {...row.historical_audio,...row.porto_audio_analysis,...row.audio_analysis};
}

function audioView() {
  const definitions=[...AUDIO_METRICS,...ARCHIVE_AUDIO_METRICS,...HISTORICAL_MEASUREMENTS];
  const metrics=definitions.map(([id,label,unit])=>{
    const values=filtered.map(row=>audioMeasurements(row)[id]).filter(Number.isFinite);
    return [label,unit,values];
  }).filter(([, ,values])=>values.length);
  const durations=filtered.map(row=>row.duration).filter(value=>Number.isFinite(value)&&value>0);
  const durationPanel=durations.length ? panel('Track length',table(['Length','Takes'],[
    ...[['Under 2 minutes',0,120],['2 to under 4 minutes',120,240],['4 to under 6 minutes',240,360],['6 minutes and over',360,Infinity]].map(([label,lo,hi])=>
      [label,number(durations.filter(value=>value>=lo&&value<hi).length)]),
  ]),`Median ${duration(median(durations))} across ${number(durations.length)} takes`) : '';
  const measured=filtered.filter(row=>definitions.some(([id])=>Number.isFinite(audioMeasurements(row)[id]))).length;
  const measurementPanel=metrics.length ? panel('Audio measurements',table(['Measurement','Takes','Median','Range'],metrics.map(([label,unit,values])=>[
    [label,unit].filter(Boolean).join(' / '),number(values.length),fixed(median(values)),`${fixed(Math.min(...values))} to ${fixed(Math.max(...values))}`,
  ])),`${number(measured)} of ${number(filtered.length)} takes measured`) : '';
  return durationPanel+measurementPanel||empty('No audio measurements for this selection.');
}

function comfyGPU(row) {
  return (row.execution_mode==='comfyui'||row.compute_recovered)&&typeof row.gpu_name==='string'&&row.gpu_name.trim().length>0;
}

function comfyTimed(row) {
  return comfyGPU(row)&&Number.isFinite(row.wall_seconds)&&row.wall_seconds>0;
}

function comfyHardware(name) {
  const sampling=String(name||'').split(/\s*(?:→|->)\s*/).at(-1);
  const model=sampling.replace(/^cuda:\d+\s+/i,'').replace(/\s*:\s*cudaMalloc(?:Async)?$/i,'')
    .replace(/\s+MIG(?:\s+.*)?$/i,'').trim();
  if(/^local\s+12\s*gb\s+gpu$/i.test(model))return 'RTX4070 Ti';
  if(/^(?:NVIDIA\s+)?B300(?:\s+SXM6(?:\s+AC)?)?$/i.test(model))return 'B300';
  return globalThis.GBRGenerationLabels?.gpu(model)??model;
}

function vramRange(takes) {
  const values=takes.map(row=>row.usable_vram_bytes).filter(value=>Number.isFinite(value)&&value>0);
  if(!values.length)return '—';
  const low=fixed(Math.min(...values)/2**30,1),high=fixed(Math.max(...values)/2**30,1);
  return (low===high?low:`${low}–${high}`)+' GiB';
}

function computeView() {
  const linked=filtered.filter(comfyGPU),timed=linked.filter(comfyTimed);
  const groups=groupBy(linked,row=>comfyHardware(row.gpu_name));
  const stats=[...groups].map(([gpu,takes])=>{
    const measured=takes.filter(comfyTimed);
    const outputs=measured.filter(r=>r.duration>0);
    const realTime=outputs.map(r=>r.wall_seconds/r.duration*60);
    const prices=outputs.flatMap(row=>{
      const attempt=row.attempts?.findLast(item=>item.status==='succeeded');
      const estimated=attempt?.pricing_complete?attempt.estimated_cost_usd:row.historical_cost;
      return Number.isFinite(estimated)?[estimated/row.duration*60]:[];
    });
    const cost=median(prices);
    return {gpu,count:measured.length,total:takes.length,vram:vramRange(takes),seconds:minutesSeconds(median(realTime)),
      cost:Number.isFinite(cost)?`$${cost.toFixed(4)} · ${number(prices.length)} takes`:'—'};
  }).sort((a,b)=>b.count-a.count||b.total-a.total).map(({gpu,count,total,vram,seconds,cost})=>[
    gpu,count===total?number(count):`${number(count)} / ${number(total)}`,vram,seconds,cost,
  ]);
  const unlinked=filtered.filter(row=>!row.run_id).length;
  const recovered=timed.filter(row=>row.compute_recovered).length;
  const note=[groups.size?'Timed and priced runs include all generation stages. Split runs are grouped by the sampling GPU.':'',
    recovered?`${number(recovered)} takes matched to historical timings.`:'',
    unlinked?`${number(unlinked)} takes have no verified run link in this snapshot.`:''].filter(Boolean).join(' ');
  return panel('Generation hardware',stats.length?table(['GPU','Timed takes','VRAM available','Median time per minute of audio','Est. USD per minute of audio'],stats):empty('No hardware timings in this selection.'),
    `${number(timed.length)} timed takes across ${number(groups.size)} GPU models`,note);
}

function alignmentView() {
  const bands=[
    ['Under 3 minutes',r=>r.audio_seconds<180],
    ['3 to under 5 minutes',r=>r.audio_seconds>=180&&r.audio_seconds<300],
    ['5 minutes and over',r=>r.audio_seconds>=300],
  ];
  const data=[];
  for(const [label,includes] of bands)for(const [key,lane] of [['primary','Primary'],['secondary','Backing']]){
    const tracks=alignmentReports.filter(includes).map(report=>report.lanes[key]).filter(Boolean);
    const sum=field=>tracks.reduce((total,track)=>total+(Number(track[field])||0),0);
    const compared=sum('compared'),estimated=sum('estimated_initially');
    if(!compared&&!estimated)continue;
    data.push([label,lane,number(compared),number(sum('adjusted')),
      compared?`${Math.round(sum('start_error_ms')/compared)} ms`:'—',
      compared?`${Math.round(sum('end_error_ms')/compared)} ms`:'—',number(estimated)]);
  }
  return panel('Automatic vs approved timings',table(['Length','Vocals','Compared words','Adjusted','Mean start change','Mean end change','Initial estimates'],data),
    `${number(alignmentReports.length)} published comparisons · adjustments of at least 20 ms`);
}
