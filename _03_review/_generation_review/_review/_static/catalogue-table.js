import {bindMultiSelect} from '/tools/generation/selection.js';
const node=(tag,text,cls)=>{const e=document.createElement(tag);if(text!=null)e.textContent=text;if(cls)e.className=cls;return e;};
export function catalogueTable({root,label='Catalogue',selection=null,onChange=()=>{},onOpen=null,columns=[],actions=null,pageSize=30,itemLabel='Song / variant',groupNoun='songs',leafNoun='variants',children=null,hasChildren=()=>true}){
  root.classList.add('catalogue-browser');
  const scroll=node('div',null,'catalogue-scroll'),table=node('table',null,'catalogue-table'),head=node('thead'),body=node('tbody'),footer=node('div',null,'catalogue-pager');
  table.setAttribute('aria-label',label);table.append(head,body);scroll.append(table);
  const count=node('span'),previous=node('button','Previous'),next=node('button','Next'),expand=node('button','Expand page'),collapse=node('button','Collapse all');
  for(const button of [previous,next,expand,collapse])button.type='button';
  footer.append(count,expand,collapse,previous,next);root.replaceChildren(scroll,footer);
  let rows=[],page=0,sort='title',direction=1,opened=new Set(),groups=[];
  const openedLeaves=new Set(),childCache=new Map();
  async function fetchChildren(row){
    const record={rows:null,error:null};childCache.set(row.id,record);paint();
    try{record.rows=await children(row);}catch(error){record.error=error.message;}
    if(openedLeaves.has(row.id)&&childCache.get(row.id)===record)paint();
  }
  async function toggleChildren(row){
    if(openedLeaves.has(row.id)){openedLeaves.delete(row.id);paint();return;}
    openedLeaves.add(row.id);
    if(childCache.has(row.id)&&!childCache.get(row.id).error){paint();return;}
    await fetchChildren(row);
  }
  const selected=()=>selection?.()||new Set();
  const leafRows=()=>[...body.querySelectorAll('[data-selection-key]')];
  const multi=selection?bindMultiSelect({container:scroll,rows:leafRows,key:r=>r.dataset.selectionKey,
    selected:id=>selected().has(id),select:(id,on)=>on?selected().add(id):selected().delete(id),
    changed:()=>{sync();onChange();}}):null;
  function sync(){
    multi?.sync();
    for(const row of body.querySelectorAll('[data-parent]')){
      const group=groups.find(g=>g.id===row.dataset.parent),checkbox=row.querySelector('input');
      if(!checkbox||!group)continue;
      const n=group.rows.filter(r=>selected().has(r.id)).length;
      checkbox.checked=n===group.rows.length;checkbox.indeterminate=n>0&&n<group.rows.length;row.classList.toggle('is-selected',n>0);
    }
    for(const row of leafRows())row.setAttribute('aria-selected',String(selected().has(row.dataset.selectionKey)));
  }
  function paint(){
    const map=new Map();
    for(const row of rows){const id=String(row.parent_id||row.song_id||row.parent_title||row.title||row.id);
      if(!map.has(id))map.set(id,{id,title:row.parent_title||row.title||'Untitled',rows:[]});
      map.get(id).rows.push(row);
    }
    groups=[...map.values()].sort((a,b)=>sort==='updated_at'?direction*(Math.max(...a.rows.map(r=>Number(r.updated_at)||0))-Math.max(...b.rows.map(r=>Number(r.updated_at)||0))):direction*String(sort==='title'?a.title:a.rows[0]?.[sort]??'').localeCompare(String(sort==='title'?b.title:b.rows[0]?.[sort]??''),undefined,{numeric:true}));
    page=Math.min(page,Math.max(0,Math.ceil(groups.length/pageSize)-1));body.replaceChildren();head.replaceChildren();
    const headings=node('tr');headings.append(node('th',selection?'Select':''));
    for(const [key,title] of [['title',itemLabel],...columns]){
      const th=node('th'),button=node('button',title+(sort===key?(direction===1?' ↑':' ↓'):''));
      button.type='button';button.onclick=()=>{direction=sort===key?-direction:1;sort=key;paint();};th.append(button);headings.append(th);
    }if(actions)headings.append(node('th','Actions'));head.append(headings);
    const displayed=groups.slice(page*pageSize,(page+1)*pageSize);
    for(const group of displayed){
      const parent=node('tr',null,'catalogue-parent');parent.dataset.parent=group.id;
      const checkCell=node('td');
      if(selection){
        const check=node('input');check.type='checkbox';check.setAttribute('aria-label','Select all variants of '+group.title);
        check.onchange=()=>{for(const row of group.rows)check.checked?selected().add(row.id):selected().delete(row.id);sync();onChange();};checkCell.append(check);
      }
      parent.append(checkCell);
      const title=node('td'),toggle=node('button',(opened.has(group.id)?'▾ ':'▸ ')+group.title);
      toggle.type='button';toggle.setAttribute('aria-expanded',String(opened.has(group.id)));toggle.onclick=()=>{opened.has(group.id)?opened.delete(group.id):opened.add(group.id);paint();};
      title.append(toggle,node('small',group.rows.length+' '+leafNoun));parent.append(title);
      for(const [key] of columns)parent.append(node('td',key==='song_id'?group.rows[0]?.song_id||'':key==='included'&&selection?group.rows.filter(r=>selected().has(r.id)).length+' selected':''));
      if(actions)parent.append(node('td'));body.append(parent);
      if(!opened.has(group.id))continue;
      for(const row of group.rows.sort((a,b)=>sort==='updated_at'?direction*(a.updated_at-b.updated_at):String(a.variant_id||a.title).localeCompare(String(b.variant_id||b.title),undefined,{numeric:true}))){
        const tr=node('tr',null,'catalogue-leaf generation-file'+(row.className?' '+row.className:''));tr.dataset.selectionKey=row.id;
        if(row.playKey)tr.dataset.playKey=row.playKey;
        const checkCell=node('td');
        if(selection){const check=node('input');check.type='checkbox';check.setAttribute('aria-label','Select '+row.title+' · '+(row.variant_id||row.id));checkCell.append(check);}
        if(children&&hasChildren(row)){
          const toggle=node('button',openedLeaves.has(row.id)?'▾':'▸');toggle.type='button';toggle.setAttribute('aria-label','Versions of '+row.title);toggle.setAttribute('aria-expanded',String(openedLeaves.has(row.id)));toggle.onclick=()=>toggleChildren(row);checkCell.append(toggle);
        }
        tr.append(checkCell);
        const title=node('td'),name=onOpen?node('button',row.title):node('span',row.title);name.title=row.relative||row.file||row.title;
        if(row.artwork_url){const cover=node('img');cover.src=row.artwork_url;cover.loading='lazy';cover.alt='';cover.width=34;cover.height=34;cover.className='catalogue-cover';title.append(cover);}
        if(onOpen){name.type='button';name.onclick=()=>onOpen(row);}
        title.append(name,node('small',row.subtitle||('Variant '+(row.variant_id||'1'))));tr.append(title);
        for(const [key] of columns)tr.append(node('td',String(row[key]??'')));
        if(actions){const td=node('td');td.append(actions(row));tr.append(td);}body.append(tr);
        if(children&&openedLeaves.has(row.id)){
          const cached=childCache.get(row.id);
          if(!cached?.rows){const line=node('tr',null,'catalogue-child-status'),cell=node('td',cached?.error||'Loading versions…');cell.colSpan=columns.length+2+(actions?1:0);line.append(cell);body.append(line);}
          for(const child of cached?.rows||[]){
            const line=node('tr',null,'catalogue-version');line.dataset.versionOf=row.id;line.append(node('td'));
            const cell=node('td'),button=node('button',child.title);button.type='button';button.onclick=()=>onOpen?.(child);if(child.current)button.setAttribute('aria-current','true');cell.append(button,node('small',child.subtitle||''));line.append(cell);
            for(const [key] of columns)line.append(node('td',String(child[key]??'')));
            if(actions)line.append(node('td'));body.append(line);
          }
        }
      }
    }
    if(!groups.length){const tr=node('tr'),td=node('td','No matching items.');td.colSpan=columns.length+2+(actions?1:0);tr.append(td);body.append(tr);}
    count.textContent=groups.length?`${page*pageSize+1}–${Math.min((page+1)*pageSize,groups.length)} of ${groups.length} ${groupNoun} · ${rows.length} ${leafNoun}`:'0 '+groupNoun;
    previous.disabled=page===0;next.disabled=(page+1)*pageSize>=groups.length;sync();
  }
  previous.onclick=()=>{page--;paint();};next.onclick=()=>{page++;paint();};
  expand.onclick=()=>{for(const g of groups.slice(page*pageSize,(page+1)*pageSize))opened.add(g.id);paint();};
  collapse.onclick=()=>{opened.clear();paint();};
  return {render(value,{reveal=false,sort:sortBy,direction:sortDirection}={}){if(sortBy){sort=sortBy;direction=sortDirection??1;}const reload=[];if(children)for(const row of value){const before=rows.find(r=>r.id===row.id);if(before&&(before.version_key!==row.version_key||before.version_count!==row.version_count)){childCache.delete(row.id);if(openedLeaves.has(row.id))reload.push(row);}}rows=value;page=0;if(reveal)for(const r of rows)opened.add(String(r.parent_id||r.song_id||r.parent_title||r.title||r.id));paint();for(const row of reload)fetchChildren(row);},sync,
    expand(id){opened.add(String(id));paint();}};
}

// An always-open matrix. Parent headings stay visible until their own group
// scrolls out; sorting/filtering remains the responsibility of each workspace.
export function renderMatrix(root,rows,{levels=[],leaf,leafClass='',empty='No matching items.',preserveScroll=true}={}){
  const scroll=root.scrollTop,fragment=document.createDocumentFragment();
  root.classList.add('gbr-matrix');
  function branch(parent,items,depth){
    if(depth===levels.length){
      const cells=node('div',null,'matrix-cells '+leafClass);
      for(const row of items)cells.append(leaf(row));
      parent.append(cells);return;
    }
    const level=levels[depth],groups=new Map();
    for(const row of items){
      const key=String(level.key(row)??''),title=String(level.title(row)||'Unassigned');
      if(!groups.has(key))groups.set(key,{title,rows:[]});
      groups.get(key).rows.push(row);
    }
    for(const {title,rows:members} of groups.values()){
      const section=node('section',null,'matrix-group matrix-level-'+depth);
      const header=node('header',null,'matrix-heading');
      if(level.control)header.append(level.control(members,title));
      header.append(node('strong',title),node('small',String(members.length)));
      header.title=title;section.append(header);branch(section,members,depth+1);parent.append(section);
    }
  }
  if(rows.length)branch(fragment,rows,0);else fragment.append(node('p',empty,'matrix-empty'));
  root.replaceChildren(fragment);
  if(preserveScroll)root.scrollTop=scroll;
}

// Shorten only a repeated leading group name, not the saved caption identity.
export function captionTileTitle(title,group){
 const original=String(title||'').trim(),prefix=String(group||'').trim();
 if(!prefix)return original;
 const tokens=prefix.split(/[\s_-]+/).map(t=>t.replace(/[.*+?^$(){}|[\]\\]/g,'\\$&'));
 const match=original.match(new RegExp('^'+tokens.join('[\\s_-]+')+'[\\s_–—:-]+','i'));
 return match&&original.slice(match[0].length).trim()||original;
}
