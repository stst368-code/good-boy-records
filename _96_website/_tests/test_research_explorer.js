'use strict';
const assert=require('node:assert/strict');
require('../../_97_app/_gbr_cloud/_static/research-explorer.js');
const {canonical,group,stats}=globalThis.GBRResearchExplorer;
for(const name of ['MiniMax-Music3','minimax H3','minimax music3','MiniMax Music 3 FP16','MiniMaxAI/MiniMax-Music3'])assert.equal(canonical('model',name),'MiniMax-Music3');
assert.equal(canonical('model','ACE-Step 1.5 SFT'),'ACE-Step 1.5 SFT');
assert.equal(canonical('gpu_name','cuda:0 NVIDIA GeForce RTX4070 Ti : cudaMallocAsync'),'RTX 4070 Ti');
assert.equal(canonical('gpu_name','{"address":"secret","gpu_name":"NVIDIA A40"}'),'A40');
assert.equal(canonical('gpu_name','{"address":"secret"}'),null);
assert.equal(canonical('dit','minimax_music3_dit_fp32.safetensors'),'fp32');
assert.equal(canonical('text_encoder','prunted_int8_convrot'),'pruned_int8_convrot');
assert.equal(canonical('sampler_cfg','1.70'),1.7);
for(const v of ['Unknown','auto','not measured','',null])assert.equal(canonical('model',v),null);
for(const v of ['Unknown','unknown','unclassified','',null,undefined,'custom','llm'])assert.equal(canonical('caption_source',v),'custom');
for(const v of ['Official','minimax','sample'])assert.equal(canonical('caption_source',v),'sample');
const rows=[{model:'minimax H3',quality_score:2,duration:60,wall_seconds:30,attempts:[{status:'succeeded',pricing_complete:true,estimated_cost_usd:.1}]},{model:'MiniMax-Music3',quality_score:4,duration:120,wall_seconds:120,attempts:[{status:'succeeded',pricing_complete:true,estimated_cost_usd:.2}]},{model:'Unknown',quality_score:5}];
const groups=group(rows,r=>canonical('model',r.model));
assert.equal(groups.length,1);assert.equal(groups[0].count,2);assert.equal(groups[0].rating,3);assert.equal(groups[0].speed,45);assert.ok(Math.abs(groups[0].cost-.1)<1e-9);
assert.equal(stats(rows).count,3);assert.equal(stats(rows).rated,3);
assert.equal(stats([{quality_score:null,overall_score:5}]).rated,0);
console.log('Research aggregation checks passed');
const {date,inRange,chronological}=globalThis.GBRResearchExplorer;
const now=Date.parse('2026-12-25T12:00:00Z');
assert.equal(date({generation_datetime:'2612241200'}),now-86400000);
assert.equal(inRange(now-86400000,'1',now),true);
assert.equal(inRange(now-86400001,'1',now),false);
assert.equal(inRange(null,'',now),true);
assert.equal(inRange(null,'7',now),false);
assert.ok(chronological({generation_datetime:'2612241200'},{generation_datetime:'2612251200'},'new')>0);
assert.ok(chronological({generation_datetime:'2612241200'},{generation_datetime:'2612251200'},'old')<0);

const matched=globalThis.GBRResearchExplorer.pairedCaptionStats([
 {song_id:'a',variant_id:'1',caption_source:'official',quality_score:2},
 {song_id:'a',variant_id:'1',caption_source:'unknown',quality_score:4},
 {song_id:'b',variant_id:'1',caption_source:'official',quality_score:5},
 {song_id:'b',variant_id:'1',caption_source:'custom',quality_score:3},
 {song_id:'b',variant_id:'1',caption_source:'custom',quality_score:3},
 {song_id:'unmatched',variant_id:'1',caption_source:'custom',quality_score:5}]);
assert.deepEqual(matched,{variants:2,official:3.5,custom:3.5,officialCount:2,customCount:3,difference:0});
