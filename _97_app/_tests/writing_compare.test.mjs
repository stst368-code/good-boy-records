import test from 'node:test';
import assert from 'node:assert/strict';
import {comparisonLines,pairAlignment,alignComparison} from '../_gbr_cloud/_static/writing-compare.js';

test('blank lines, CRLF and trailing whitespace do not create false duplicates or differences',()=>{
 assert.deepEqual(comparisonLines(' [verse]  \r\n\r\nWoof\n  \n'),[' [verse]','Woof']);
 const result=alignComparison(['[intro]\nWoof\n\n[verse]\nDoja','[intro]\r\nWoof\r\n[verse]\nDoja','[intro]\nWoof\n[verse]\nDoja ']);
 assert.deepEqual(result.identical,[true,true,true]);
 assert.ok(result.rows.every(row=>!row.changed));
 assert.deepEqual(alignComparison(['a\n\nb','a\nb'],false).identical,[true,false]);
});
test('case, punctuation, structure and order distinguish real variants',()=>{
 for(const other of ['[chorus]\nWoof!','[verse]\nwoof!','[verse]\nWoof','Woof!\n[verse]']){
  const result=alignComparison(['[verse]\nWoof!',other]);
  assert.deepEqual(result.identical,[true,false]);
  assert.ok(result.rows.some(row=>row.changed));
 }
});
test('three-way comparison reconstructs each document and marks additions and deletions',()=>{
 const docs=['first\nold\nlast','first\nnew\nlast','extra\nfirst\nlast\nend'];
 const result=alignComparison(docs);
 for(let i=0;i<docs.length;i++)assert.deepEqual(result.rows.map(row=>row.cells[i].text).filter(v=>v!==null),comparisonLines(docs[i]));
 assert.ok(result.rows.some(row=>row.cells[0].state==='removed'));
 assert.ok(result.rows.some(row=>row.cells[1].state==='added'));
 assert.ok(result.rows.some(row=>row.cells[2].state==='added'));
 assert.deepEqual(result.identical,[true,false,false]);
});
test('empty and large unrelated documents remain bounded and reconstructable',()=>{
 assert.deepEqual(alignComparison([]),{rows:[],identical:[]});
 assert.deepEqual(alignComparison(['','']).identical,[true,true]);
 const base=Array.from({length:2100},(_,i)=>'a'+i),other=Array.from({length:2100},(_,i)=>'b'+i);
 const result=pairAlignment(base,other);
 assert.equal(result.cells.filter(v=>v===null).length,2100);
 assert.deepEqual(result.gaps.flat(),other);
});
