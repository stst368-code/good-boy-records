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
  ['bpm','Estimated tempo','BPM'], ['rms_db','RMS level','dBFS'], ['peak_db','Peak','dBFS'],
  ['onset_density','Onset density','/ s'],
];

async function getResearchJSON(url, timeout=8000, cache='no-cache') {
  const response=await fetch(url,{cache,credentials:'omit',signal:AbortSignal.timeout(timeout)});
  if(!response.ok)throw Error('Research request failed');
  return response.json();
}

function validPlatform(data) {
  return data?.format==='gbr-platform-analytics-v1'&&data.review_model==='four-metric-0-5'&&Array.isArray(data.generations);
}

async function researchData() {
  const [archive,saved,live]=await Promise.allSettled([
    getResearchJSON('../data/analytics/generations.json'),
    document.body.dataset.platformExport==='available'&&getResearchJSON('../data/analytics/platform.json'),
    (async()=>{
      if(!window.GBR_RELEASE_RESEARCH)return null;
      const pointer=await getResearchJSON(window.GBR_RELEASE_RESEARCH,4000,'no-store');
      if(pointer?.format!=='gbr-public-research-v1'||new URL(pointer.url).protocol!=='https:')return null;
      return getResearchJSON(pointer.url,8000,'default');
    })(),
  ]);
  const data={};
  const platform=[saved.value,live.value].filter(validPlatform).sort((a,b)=>Date.parse(b.generated_at)-Date.parse(a.generated_at))[0];
  if(platform)data.platform=platform;
  if(archive.value?.format==='gbr-generation-analytics-v1'&&Array.isArray(archive.value.generations))data.archive=archive.value;
  return data;
}

function median(values) {
  const ordered=values.toSorted((a,b)=>a-b);
  const midpoint=(ordered.length-1)/2;
  return (ordered[Math.floor(midpoint)]+ordered[Math.ceil(midpoint)])/2;
}

function duration(value) {
  if(!Number.isFinite(value))return '—';
  const seconds=Math.round(value);
  return Math.floor(seconds/60)+':'+String(seconds%60).padStart(2,'0');
}

function audioMeasurements(row) {
  return source==='platform'?row.audio_analysis||{}:row;
}

function audioView() {
  const definitions=source==='platform'?AUDIO_METRICS:ARCHIVE_AUDIO_METRICS;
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

function comfyTimed(row) {
  return row.execution_mode==='comfyui'&&row.gpu_name&&Number.isFinite(row.wall_seconds)&&row.wall_seconds>0;
}

function comfyHardware(name) {
  return String(name).replace(/^cuda:\d+\s+/,'').replace(/\s*:\s*cudaMallocAsync$/,'').trim();
}

function computeView() {
  const timed=filtered.filter(comfyTimed);
  if(!timed.length)return empty('No ComfyUI timings for this selection.');
  const groups=groupBy(timed,row=>comfyHardware(row.gpu_name));
  const stats=[...groups].sort((a,b)=>b[1].length-a[1].length).map(([gpu,takes])=>{
    const realTime=takes.filter(r=>r.duration>0).map(r=>r.wall_seconds/r.duration*60);
    const peaks=takes.map(r=>r.peak_observed_device_bytes).filter(Number.isFinite);
    return [gpu,number(takes.length),duration(median(takes.map(r=>r.wall_seconds))),
      realTime.length?fixed(median(realTime),1):'—',
      peaks.length?`${fixed(median(peaks)/2**30,1)} GiB · ${peaks.length} measured`:'—'];
  });
  return panel('ComfyUI generation time',table(['GPU','Timed takes','Median time','Seconds per minute of audio','Median device peak'],stats),
    `${number(timed.length)} timed takes across ${number(groups.size)} GPU models`);
}

async function publicAlignment() {
  const release=await GBRloadReleases({tracks:[]});
  return release.tracks.map(track=>track.alignment_analysis).filter(report=>report?.version===1&&report.lanes);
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
