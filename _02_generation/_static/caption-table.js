import {catalogueTable} from '/static/catalogue-table.js';
export function initCaptions({root,onChange,api}){
  let templates=[],selected=new Set(),saved=null,initialized=false,filters={sets:'any',groups:'any'};
  const tools=document.createElement('div');tools.className='caption-table-tools';
  const search=document.createElement('input');search.type='search';search.placeholder='Find caption roots, styles or sets';search.setAttribute('aria-label','Find captions');
  const all=document.createElement('button'),clear=document.createElement('button'),status=document.createElement('output');
  all.type=clear.type='button';all.textContent='Include shown';clear.textContent='Clear selection';tools.append(search,all,clear,status);
  const filterBar=document.createElement('div');filterBar.className='caption-rating-filters';
  const history=(stats,wanted)=>wanted==='any'||(wanted==='unused'?!stats?.generations:stats?.band===wanted);
  for(const [key,label] of [['groups','Root history'],['sets','Set history']]){
    const field=document.createElement('label');field.textContent=label;const input=document.createElement('select');
    input.id=key==='groups'?'genCaptionGroupRating':'genCaptionRating';
    for(const [value,title] of [['any','All'],['unused','Unused'],['low','Low rated'],['average','Average'],['high','High rated']])input.add(new Option(title,value));
    input.onchange=()=>{filters[key]=input.value;paint();onChange();};field.append(input);filterBar.append(field);
  }
  const container=document.createElement('div'),preview=document.createElement('details'),pre=document.createElement('pre'),summary=document.createElement('summary');
  summary.textContent='Caption preview';preview.append(summary,pre);root.replaceChildren(tools,filterBar,container,preview);
  const eligible=t=>history(t.stats,filters.sets)&&history(t.group_stats,filters.groups);
  const shown=()=>templates.filter(t=>eligible(t)&&[t.cluster,t.style,t.version,t.id,t.note].join(' ').toLowerCase().includes(search.value.trim().toLowerCase()));
  const table=catalogueTable({root:container,label:'Caption roots and sets',itemLabel:'Root / caption set',groupNoun:'roots',leafNoun:'sets',selection:()=>selected,
    columns:[['style','Style'],['version','Version'],['note','Version note'],['history','Generation history']],onChange:()=>{statusText();onChange();},
    onOpen:async row=>{pre.textContent='Loading caption…';preview.open=true;pre.dataset.caption=row.id;
      try{const data=await api('/generation/templates/'+encodeURIComponent(row.id));if(pre.dataset.caption===row.id)pre.textContent=data.caption;}
      catch(error){if(pre.dataset.caption===row.id)pre.textContent=error.message;}}});
  function ids(){return templates.filter(t=>selected.has(t.id)&&eligible(t)).map(t=>t.id);}
  function statusText(){const included=new Set(ids());status.textContent=included.size+' caption sets included · '+new Set(templates.filter(t=>included.has(t.id)).map(t=>t.cluster)).size+' roots';}
  function paint(){table.render(shown().map(t=>({...t,id:t.id,parent_id:t.cluster,parent_title:t.cluster,title:t.style||t.id,subtitle:t.id,version:t.version||'',history:t.stats?.generations?`${t.stats.generations} generated · ${t.stats.reviewed||0} reviewed`:'Unused'})),{reveal:Boolean(search.value)});statusText();}
  search.oninput=paint;all.onclick=()=>{for(const t of shown())selected.add(t.id);paint();onChange();};clear.onclick=()=>{selected.clear();paint();onChange();};
  function load(rows){
    templates=rows;
    if(saved?.selected)selected=new Set(saved.selected);
    else if(saved?.groups){selected=new Set();for(const t of rows){const g=saved.groups[t.cluster];if(g?.enabled&&(!g.template_id||g.template_id===t.id||g.template_id==='@saved'&&g.template_ids?.includes(t.id)))selected.add(t.id);}}
    else if(!initialized)selected=new Set(rows.map(t=>t.id));
    initialized=true;saved=null;
    for(const key of ['groups','sets'])root.querySelector('#'+(key==='groups'?'genCaptionGroupRating':'genCaptionRating')).value=filters[key];paint();
  }
  return {load,ids,rows:()=>templates,filters:()=>({...filters}),count:(groupCount,setCount)=>{const included=new Set(ids()),sizes=new Map();for(const t of templates)if(included.has(t.id))sizes.set(t.cluster,(sizes.get(t.cluster)||0)+1);return [...sizes.values()].sort((a,b)=>b-a).slice(0,groupCount).reduce((n,size)=>n+Math.min(size,setCount),0);},
    snapshot:()=>({selected:[...selected],filters:{...filters}}),restore(value){saved=value||null;if(value?.filters)filters={...filters,...value.filters};if(templates.length)load(templates);}};
}
