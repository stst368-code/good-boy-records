import {exportDialog} from './data-export.js';
const fields=(entries)=>entries.map(([key,label,enabled=true])=>({key,label,default:enabled}));
const lyricFields=fields([
 ['song_id','Song ID'],['title','Song title'],['variant_id','Variant ID'],['version_name','Variant title'],
 ['input_id','Writing input ID'],['revision','Revision'],['is_current','Current revision'],['enabled','Enabled'],
 ['version_note','Version notes'],['updated_at','Saved date'],['editor','Saved by',false],
 ['language','Language'],['label','Record label'],['artists','Artists'],['album_name','Album'],['album_position','Album position'],
 ['inspiration_author','Inspiration artist',false],['inspiration_track','Inspiration track',false],
 ['cluster','Legacy genre root',false],['style','Legacy style',false],['lyrics','Full lyrics',false],['caption','Legacy caption',false]
]);
const captionFields=fields([
 ['caption_id','Caption ID'],['cluster','Genre root'],['subgroup','Group'],['style','Style'],['version','Caption title'],
 ['source','Source'],['revision','Revision'],['is_current','Current revision'],['enabled','Enabled'],
 ['version_count','Revision count'],['note','Version notes'],['desktop_notes','Desktop notes',false],
 ['updated_at','Saved date'],['caption','Full caption',false]
]);
export function writingExport(kind,{send,toast}){
 const lyrics=kind==='lyrics',label=lyrics?'Song library':'Caption library',path=lyrics?'/cloud-generation/writing-export':'/writing/caption-export',options=lyrics?lyricFields:captionFields;
 async function read(history,progress,cancelled,selected){
  let offset=0;const rows=[];
  while(!cancelled()){
   const q=new URLSearchParams({offset:String(offset),history:String(history),fields:selected.join(',')});
   const page=await send(path+'?'+q);
   if(cancelled())return [];
   rows.push(...page.rows);progress(rows.length);
   if(page.next_offset==null)break;
   if(page.next_offset<=offset)throw Error('Export pagination did not advance. Retry the export.');
   offset=page.next_offset;
  }
  return rows;
 }
 return exportDialog({title:'Export '+label.toLowerCase(),toast,datasets:[
  {id:'writing-'+kind,label:'All '+label.toLowerCase()+' entries (current revisions, including disabled)',fields:options,rows:(p,c,f)=>read(false,p,c,f)},
  {id:'writing-'+kind+'-history',label:'All entries and historical revisions (including disabled)',fields:options,rows:(p,c,f)=>read(true,p,c,f)}
 ]});
}
