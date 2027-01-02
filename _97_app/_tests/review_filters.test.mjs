import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
const moduleSource=await readFile(new URL('../_gbr_cloud/_static/review-filters.js',import.meta.url),'utf8');
const {filteredQueue,styleKey}=await import('data:text/javascript;base64,'+Buffer.from(moduleSource).toString('base64'));
const rows=[
 {generation_id:'a',song_key:'1',title:'First Song',variant_name:'Album',cluster:'Rock',style:'Acoustic',created_at:'2026-12-30',diffusion_priority:0},
 {generation_id:'b',song_key:'2',title:'Second Song',variant_name:'Original',cluster:'Rock',style:'Electric',created_at:'2026-12-01',diffusion_priority:2},
 {generation_id:'c',song_key:'1',title:'First Song',variant_name:'Reprise',cluster:'Rock',style:'Electric',created_at:'2026-12-26',diffusion_priority:1},
 {generation_id:'d',song_key:'3',title:'Third',variant_name:'Album',cluster:'Jazz',style:'Swing',created_at:'2026-12-31',diffusion_priority:null}
];
const ids=options=>filteredQueue(rows,options).map(r=>r.generation_id);
assert.deepEqual(ids({}),['d','a','c','b']);
assert.deepEqual(ids({order:'oldest'}),['b','c','a','d']);
assert.deepEqual(ids({songs:new Set(['1','2']),styles:new Set([styleKey(rows[1])]),order:'oldest'}),['b','c']);
assert.deepEqual(ids({songs:new Set(['1']),query:'first reprise',priorityFilter:'1'}),['c']);
assert.deepEqual(ids({songs:new Set()}),[]);
assert.deepEqual(ids({priorityFilter:'unknown'}),['d']);
assert.deepEqual(ids({order:'newest',priorityFirst:true}),['b','c','a','d']);
assert.deepEqual(ids({order:'shuffle',shuffleKey:t=>({a:0.5,b:0.1,c:0.7,d:0.2})[t.generation_id]}),['b','d','a','c']);
assert.deepEqual(ids({order:'shuffle',priorityFirst:true,shuffleKey:()=>0}),['b','c','a','d']);
assert.deepEqual(rows.map(r=>r.generation_id),['a','b','c','d']);
console.log('Review queue filtering and ordering passed.');
