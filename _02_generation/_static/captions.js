export function initCaptions({root,onChange}){
  let templates=[],byId=new Map(),groups={},includeNew=true,legacy=null,filters={sets:'any',groups:'any'};const controls=new Map();
  const toolbar=document.createElement('div');toolbar.className='generation-inline caption-pool-toolbar';
  const status=document.createElement('span');status.className='subtle small';status.setAttribute('role','status');
  const grid=document.createElement('div');grid.className='caption-clusters';
  for(const [label,enabled]of [['All clusters',true],['Clear clusters',false]]){const b=document.createElement('button');b.type='button';b.textContent=label;b.onclick=()=>{includeNew=enabled;for(const value of Object.values(groups))value.enabled=enabled;paint();onChange();};toolbar.append(b);}
  toolbar.append(status);root.append(toolbar,grid);
  const filterBar=document.createElement('div');filterBar.className='generation-fields caption-rating-filters';
  const matches=(stats,wanted)=>wanted==='any'||(wanted==='unused'?(stats?.generations||0)===0:stats?.band===wanted);
  const eligible=t=>matches(t.stats,filters.sets)&&matches(t.group_stats,filters.groups);
  for(const [key,title] of [['groups','Root group history'],['sets','Caption set history']]){
    const label=document.createElement('label');label.textContent=title;const select=document.createElement('select');select.id=key==='groups'?'genCaptionGroupRating':'genCaptionRating';
    for(const [value,text] of [['any','All'],['unused','No recorded generations'],['low','Low · bottom 30%'],['average','Average · 30–70%'],['high','High · above 70%']])select.add(new Option(text,value));
    select.onchange=()=>{filters[key]=select.value;paint();onChange();};label.append(select);filterBar.append(label);
  }
  root.prepend(filterBar);
  const evidence=stats=>!stats||!stats.generations?'No recorded generations':`${stats.generations} generations · ${stats.reviewed} reviewed${stats.percentile==null?'':` · rank ${Math.round(stats.percentile)}%`}`;
  function ids(){return templates.flatMap(t=>{const g=groups[t.cluster];return g?.enabled&&eligible(t)&&(!g.template_id||g.template_id===t.id||g.template_id==='@saved'&&g.template_ids.includes(t.id))?[t.id]:[];}).concat(Object.values(groups).filter(g=>g.enabled&&g.template_id&&g.template_id!=='@saved'&&!templates.some(t=>t.id===g.template_id)).map(g=>g.template_id));}
  function paint(){for(const [cluster,c]of controls){const g=groups[cluster],rows=templates.filter(t=>t.cluster===cluster);c.row.hidden=!matches(rows[0]?.group_stats,filters.groups);c.button.setAttribute('aria-pressed',String(g.enabled));c.row.classList.toggle('selected',g.enabled);for(const input of c.options){input.checked=!g.template_id||g.template_id===input.value||g.template_id==='@saved'&&g.template_ids.includes(input.value);input.closest('label').hidden=!eligible(byId.get(input.value));}
      c.summary.textContent=`Caption sets (${c.options.filter(input=>input.checked&&!input.closest('label').hidden).length}/${c.options.filter(input=>!input.closest('label').hidden).length})`;}
    const included=new Set(ids());status.textContent=`${new Set(templates.filter(t=>included.has(t.id)).map(t=>t.cluster)).size} groups · ${included.size} eligible caption sets. Ratings use latest recording reviews; ties share their rank.`;
  }

  function load(rows){
    templates=rows;byId=new Map(rows.map(t=>[t.id,t]));controls.clear();grid.replaceChildren();
    const clusters=[...new Set(templates.map(t=>t.cluster))].sort();
    // Keep exactly the templates selected before the two roots were merged.
    const brass='British Brass Band',traditional='Roots, Traditional & Global';
    const previousRoot=t=>t.id.startsWith('british-brass-band-')?brass:t.cluster;
    if(groups[brass]&&clusters.includes(traditional)&&!clusters.includes(brass)){
      const rows=templates.filter(t=>t.cluster===traditional);
      const chosen=rows.filter(t=>{
        const g=groups[previousRoot(t)];
        if(!g)return includeNew;
        return g.enabled&&(!g.template_id||g.template_id===t.id||
          (g.template_id==='@saved'&&g.template_ids.includes(t.id)));
      });
      groups[traditional]={enabled:!!chosen.length,template_id:chosen.length===rows.length?'':'@saved',
        template_ids:chosen.map(t=>t.id)};
      delete groups[brass];
    }
    if(legacy){for(const cluster of clusters){const selected=templates.filter(t=>t.cluster===cluster&&(!legacy.genTemplate||t.id===legacy.genTemplate)&&(!legacy.genCaptionCluster||previousRoot(t).toLowerCase()===legacy.genCaptionCluster.toLowerCase())&&(!legacy.genCaptionStyle||t.style.toLowerCase()===legacy.genCaptionStyle.toLowerCase()));groups[cluster]={enabled:!!selected.length,template_id:selected.length===templates.filter(t=>t.cluster===cluster).length?'':'@saved',template_ids:selected.map(t=>t.id)};}includeNew=false;legacy=null;}
    for(const cluster of clusters){
      groups[cluster]||={enabled:includeNew,template_id:''};
      const row=document.createElement('div');row.className='caption-cluster';const button=document.createElement('button');button.type='button';button.className='caption-cluster-toggle';button.textContent=cluster;button.title=evidence(templates.find(t=>t.cluster===cluster)?.group_stats);button.setAttribute('aria-label','Caption cluster '+cluster);
      button.onclick=()=>{includeNew=false;groups[cluster].enabled=!groups[cluster].enabled;if(groups[cluster].enabled&&groups[cluster].template_id==='@saved'&&!groups[cluster].template_ids.length)groups[cluster].template_id='';paint();onChange();};
      const versions=document.createElement('details');versions.className='caption-versions';const summary=document.createElement('summary');summary.textContent='Versions';summary.setAttribute('aria-label','Template versions for '+cluster);
      const items=templates.filter(t=>t.cluster===cluster);
      const options=items.map(t=>{
        const label=document.createElement('label');label.className='generation-check';
        const input=document.createElement('input');input.type='checkbox';input.value=t.id;
        const name=`${t.style} · ${t.version||t.id}${t.song_id?' · song #'+t.song_id:''}`;input.setAttribute('aria-label',name);
        const description=document.createElement('span');description.className='caption-set-detail';description.append(name);
        const stats=document.createElement('small');stats.textContent=evidence(t.stats);description.append(stats);label.append(input,description);versions.append(label);

        input.onchange=()=>{
          const selected=options.filter(option=>option.checked).map(option=>option.value);
          groups[cluster]={enabled:!!selected.length,template_id:selected.length===options.length?'':'@saved',template_ids:selected};
          paint();onChange();
        };
        return input;
      });
      const all=document.createElement('button');all.type='button';all.textContent='Select all templates';
      all.onclick=()=>{groups[cluster]={enabled:true,template_id:''};paint();onChange();};
      const clear=document.createElement('button');clear.type='button';clear.textContent='Clear templates';
      clear.onclick=()=>{groups[cluster]={enabled:false,template_id:'@saved',template_ids:[]};paint();onChange();};
      const history=document.createElement('small');history.className='caption-group-history';history.textContent=evidence(items[0]?.group_stats);versions.prepend(summary,all,clear);row.append(button,history,versions);grid.append(row);
      controls.set(cluster,{row,button,options,summary});
    }
    paint();
  }
  return {load,ids,filters:()=>({...filters}),count:(groupCount,setCount)=>{const sizes=new Map(),included=new Set(ids());for(const t of templates)if(included.has(t.id))sizes.set(t.cluster,(sizes.get(t.cluster)||0)+1);return [...sizes.values()].sort((a,b)=>b-a).slice(0,groupCount).reduce((n,size)=>n+Math.min(size,setCount),0);},snapshot:()=>({include_new:includeNew,groups:structuredClone(groups),filters:{...filters}}),restore(saved,oldFields={}){if(saved){includeNew=!!saved.include_new;groups=structuredClone(saved.groups||{});for(const key of ['groups','sets']){const value=saved.filters?.[key]||'any';filters[key]=['any','unused','low','average','high'].includes(value)?value:'any';root.querySelector('#'+(key==='groups'?'genCaptionGroupRating':'genCaptionRating')).value=filters[key];}}else if(oldFields.genTemplate||oldFields.genCaptionCluster||oldFields.genCaptionStyle)legacy=oldFields;if(templates.length)load(templates);}};
}
