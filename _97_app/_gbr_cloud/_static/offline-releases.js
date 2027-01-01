// Only explicitly downloaded recordings belong in the offline browser.
// Canonical focused snapshots are independent of search, sort and page cursors.
export function offlineReleasePath(id,published,legacy=false){
 const params=new URLSearchParams({focused:id,published:String(published),flagged_only:'false',bookmark_filter:'any'});
 if(!legacy)params.set('focused_only','true');
 return '/api/preparation/projects?'+params;
}
export async function offlineReleases(cache,ids,params,now=Date.now()){
 const published=params.get('published')==='true',focused=params.get('focused'),paged=params.get('paged')==='true';
 const only=params.get('focused_only')==='true',flagged=params.get('flagged_only')!=='false',bookmarks=params.get('bookmark_filter')||'any';
 const search=(params.get('search')||'').trim().toLowerCase().replaceAll('-',' '),age=Number(params.get('age')||0);
 const rows=[];
 for(const id of ids){
  if(only&&id!==focused)continue;
  let response;
  for(const legacy of [false,true]){
   const path=offlineReleasePath(id,published,legacy);
   response=await cache.match(path);
   if(!response&&legacy)response=await cache.match(path.replace('&bookmark_filter=any',''));
   if(response)break;
  }
  if(!response)continue;
  const snapshot=await response.json(),row=snapshot.projects?.find(p=>p.generation_id===id);
  if(!row||(row.status==='published')!==published||(!published&&flagged&&row.status!=='selected'&&!row.publish_pending))continue;
  if(bookmarks==='mine'&&!row.mine_bookmark||bookmarks==='all'&&!row.bookmarked)continue;
  if(paged){
   const title=[row.title,row.cluster,row.style,row.variant_id,id].join(' ').toLowerCase().replaceAll('-',' ');
   if(search&&!title.includes(search)&&!id.toLowerCase().includes((params.get('search')||'').trim().toLowerCase()))continue;
   const date=recordedAt(row,params.get('order')==='modified');
   if(age&&(!Number.isFinite(date)||date>now||date<now-age*86400000))continue;
   // No task, master or artwork manifests in summaries.
   rows.push({...row,tasks:[],masters:[],artworks:[]});
  }else rows.push(row);
 }
 const order=params.get('order')||'az',title=row=>String(row.title||'').toLowerCase();
 rows.sort((a,b)=>{
  if(['new','old','modified'].includes(order)){
   const x=recordedAt(a,order==='modified'),y=recordedAt(b,order==='modified');
   if(Number.isFinite(x)!==Number.isFinite(y))return Number.isFinite(x)?-1:1;
   if(Number.isFinite(x)&&x!==y)return order==='old'?x-y:y-x;
  }else if(title(a)!==title(b))return (title(a)<title(b)?-1:1)*(order==='za'?-1:1);
  return a.generation_id.localeCompare(b.generation_id);
 });
 // The downloaded set is bounded by the user's explicit choices. No network
 // cursor can be reused against this different, offline-only dataset.
 return {enabled:true,cloud:true,ffmpeg:true,projects:rows,next_cursor:null};
}
function recordedAt(row,modified=false){
 let value=String((modified&&(row.modified_at||row.updated_at))||row.generation_timestamp||row.created_at||'');
 if(/^\d{10}$/.test(value))value='20'+value.slice(0,2)+'-'+value.slice(2,4)+'-'+value.slice(4,6)+'T'+value.slice(6,8)+':'+value.slice(8,10)+':00Z';
 return Date.parse(value);
}
