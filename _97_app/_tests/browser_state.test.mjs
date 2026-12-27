import test from 'node:test';
import assert from 'node:assert/strict';
import {browserState} from '../_gbr_cloud/_static/browser-state.js';

const values=new Map();
globalThis.localStorage={getItem:k=>values.get(k)??null,setItem:(k,v)=>values.set(k,v)};
globalThis.Option=class {constructor(text,value){Object.assign(this,{text,value,defaultSelected:false});}};
const text=(value='',defaultValue='')=>({type:'search',value,defaultValue});
const check=(checked=false)=>({type:'checkbox',checked,defaultChecked:false});
const select=(value,options=['','new','old'])=>({
 tagName:'SELECT',value,options:options.map(v=>({value:v,defaultSelected:v==='new'})),
 add(o){this.options.push(o);},
 set selectedIndex(index){this.value=this.options[index]?.value||'';}
});

test('preferences are scoped to account and workspace, and do not persist anonymous state',()=>{
 values.clear();
 const a=browserState('release',{username:'Simon'});
 a.write({mode:'published'});a.write({fields:{query:'Golden'}});
 assert.deepEqual(a.read(),{mode:'published',fields:{query:'Golden'}});
 assert.deepEqual(browserState('release',{username:'Esther'}).read(),{});
 assert.deepEqual(browserState('library',{username:'Simon'}).read(),{});
 browserState('release',{}).write({mode:'drafts'});
 assert.deepEqual(browserState('release',{}).read(),{});
});
test('allowlisted fields can be restored separately for release modes; missing fields reset',()=>{
 values.clear();
 const state=browserState('release',{username:'Simon'});
 const fields={query:text('fluffies'),sort:select('old'),flagged:check(true),secret:text('do not save')};
 const ids=['query','sort','flagged'],get=k=>fields[k];
 const snapshot=state.captureFields(ids,get);
 state.write({releaseModes:{drafts:{fields:snapshot}}});
 state.restoreFields(ids,get,{fields:{},dynamic:false});
 assert.equal(fields.query.value,'');assert.equal(fields.sort.value,'new');assert.equal(fields.flagged.checked,false);
 state.restoreFields(ids,get,{fields:state.read().releaseModes.drafts.fields,dynamic:false});
 assert.deepEqual(state.captureFields(ids,get),snapshot);
 assert.equal(fields.secret.value,'do not save');assert.ok(!JSON.stringify(state.read()).includes('do not save'));
});
test('dynamic catalogue choices restore before options load; fixed choices reject obsolete values',()=>{
 values.clear();
 const state=browserState('review',{username:'Simon'}),input=select('', ['']);
 state.write({fields:{track:'song-12'}});
 state.restoreFields(['track'],()=>input);
 assert.equal(input.value,'song-12');assert.equal(input.options.length,2);
 const fixed=select('new');
 state.restoreFields(['track'],()=>fixed,{dynamic:false});
 assert.equal(fixed.value,'new');assert.equal(fixed.options.length,3);
});
test('hidden content does not overwrite saved browser scroll; corrupted preferences fail safely',()=>{
 values.clear();
 const state=browserState('library',{username:'Simon'}),node={scrollTop:330,getClientRects:()=>[{}]};
 state.saveScroll('list',node);
 state.saveScroll('list',{scrollTop:0,getClientRects:()=>[]});
 node.scrollTop=0;state.restoreScroll('list',node);assert.equal(node.scrollTop,330);
 for(const key of values.keys())values.set(key,'["invalid"]');
 assert.deepEqual(state.read(),{});state.write({active:'Review'});assert.equal(state.read().active,'Review');
});
