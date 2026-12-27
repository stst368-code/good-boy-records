import {catalogueTable,renderMatrix,captionTileTitle} from '/static/catalogue-table.js';
import {captionImporter} from './caption-import.js';
import {componentBrowser} from './caption-components.js';
import {paintCards,insertComponent,paintCompatibility} from './caption-cards.js';

const blank=root=>({root,styles:[],moods:[],production:[],effects:[],backing:[],instruments:[],
  singers:[],arrangement:[],phrases:{},notes:{},instrumental:false});
const lf=text=>text.replace(/\r\n?/g,'\n');

// Keep direct edits on untouched lines. Ask before replacing overlapping edits.
export function mergePreview(previous,edited,next){
  if(previous===edited||edited===next)return next;
  if(previous===next)return edited;
  const before=previous.split('\n'),after=next.split('\n'),lines=edited.split('\n');
  if(before.length!==after.length)return null;
  let pos=0;
  for(let i=0;i<before.length;i++){
    if(before[i]===after[i])continue;
    const at=lines.indexOf(before[i],pos);
    if(at<0||lines.lastIndexOf(before[i])!==at)return null;
    lines[at]=after[i];pos=at+1;
  }
  return lines.join('\n');
}

export function captionDesigner(panel,{api,toast,onPublished,refreshDrafts,onAvailability,onIdentity,compareSelector,matrixBrowser=false,onLibraryChange=()=>{},onLibraryRendered=()=>{}}){
  panel.innerHTML=`
    <div class="generation-panel cd-head">
      <div class="writing-heading"><h2>Caption designer</h2>
        <div class="cd-actions"><button id="cdBrowse">Open caption</button><button id="cdIdentity" hidden>Rename / move caption</button><button id="cdImportStart">Paste / Import Caption</button><button id="captionClear">New caption</button></div></div>
      <div class="cd-grid cd-setup">
        <label>Genre root<select id="captionCluster" required><option value="">Choose a genre root…</option></select></label>
        <label>Library<select id="captionOrigin"><option value="both">Both</option><option value="official">Official</option><option value="custom">Custom</option></select></label>
        <label id="captionSubgroupField" hidden>Sub-root / group<input id="captionSubgroup" maxlength="500" list="captionSubgroups" placeholder="Use style"><datalist id="captionSubgroups"></datalist></label><label>Version name<input id="captionVersion" placeholder="Optional" maxlength="500" disabled></label>
      </div>
      <p id="cdHint" class="subtle">Choose a root to lock the genre and load its components, or open an existing caption.</p>
      <div id="cdLibrary" hidden><div class="matrix-browser-filters"><label>Find a caption or version<input id="captionLibrarySearch" type="search"></label><label class="matrix-check" id="captionDisabledFilter" hidden><input id="captionShowDisabled" type="checkbox"> Show Disabled</label><div id="captionGroupActions" hidden><button id="cdGroupMode">Group captions</button><button id="cdSyncPlayer">Sync player groupings</button><span id="cdGroupEdit" hidden><input id="cdGroupName" list="captionSubgroups" aria-label="Subgroup name" placeholder="New or existing subgroup"><button id="cdGroupApply">Move selected</button><button id="cdGroupCancel">Cancel</button></span></div></div><div id="captionLibraryTree"></div></div>
    </div>
    <nav class="cd-jump" aria-label="Caption workspace" hidden>
      <button data-jump="captionComponents">Components</button>
      <button data-jump="captionSections">Cards</button>
      <button data-jump="cdPreview">Preview &amp; save</button>
    </nav>
    <div class="cd-work" hidden>
      <details id="captionComponents" class="generation-panel" open><summary>Component library</summary></details>
      <div><p id="cdCompatibility" role="status"></p><div id="captionSections" class="cd-flow"></div></div>
      <aside id="cdPreview" class="generation-panel cd-preview">
        <div class="writing-heading"><h3>Live caption</h3><output id="cdCount"></output><output id="cdAffinity" title="Official positive vocabulary and component co-occurrence (not predicted quality)"></output><button id="cdImport">Paste / Import</button></div><div class="cd-actions"><button id="cdUndoImport" hidden>Undo import</button><button id="cdOriginalImport" hidden>View original pasted caption</button></div>
        <div id="cdRevision" hidden>
          <label>Version<select id="captionLibraryRevision"></select></label>
          <details><summary>Version note</summary><textarea aria-label="Version note" id="captionLibraryNote" rows="3" maxlength="2000"></textarea><button id="captionNoteSave">Save note</button><div id="captionDesktopNotes" hidden></div></details>
        </div>
        <p id="cdState" class="subtle" role="status"></p>
        <textarea id="captionLibraryText" aria-label="Full caption" rows="19" maxlength="200000" spellcheck="true"></textarea>
        <div id="cdConflict" hidden><p>These changes overlap your text edits. Compare the new render before saving.</p>
          <textarea readonly rows="8" aria-label="New render"></textarea>
          <button id="cdKeep">Keep my text</button>
        </div>
        <div class="cd-actions"><button id="cdRecover" hidden>Use text without cards</button><button id="cdResetText" hidden>Use rendered text</button><button id="cdCopy">Copy caption</button></div>
        <div class="cd-actions"><button class="primary" id="captionSave">Save custom caption</button>
          <button id="captionSaveRevision" hidden>Save revision</button></div>
        <section id="cdNeighbor">
          <h3>Nearest neighbor</h3>
          <p id="cdNeighborStatus" class="subtle">Choose components or tempo to find a reference.</p>
          <textarea id="cdNeighborText" aria-label="Nearest neighbor caption" readonly rows="10"></textarea>
          <p id="cdNeighborTake" class="subtle"></p>
          <audio id="cdNeighborAudio" controls preload="none" hidden></audio>
        </section>
      </aside>
    </div>
    <p role="status" id="captionStatus"></p>`;
  const $=id=>panel.querySelector('#'+id);
  const root=$('captionCluster'),origin=$('captionOrigin'),version=$('captionVersion'),work=panel.querySelector('.cd-work');
  const full=$('captionLibraryText'),status=$('captionStatus'),state=$('cdState'),history=$('captionLibraryRevision');
  const library=$('cdLibrary'),search=$('captionLibrarySearch'),note=$('captionLibraryNote'),save=$('captionSave'),revise=$('captionSaveRevision');
  const conflict=$('cdConflict'),useRender=$('cdResetText');
  for(const button of panel.querySelectorAll('button'))button.type='button';
  if(matrixBrowser){$('captionGroupActions').hidden=false;$('captionSubgroupField').hidden=false;$('captionDisabledFilter').hidden=false;$('cdBrowse').textContent='Caption library ▸';}
  let recipe=blank(''),opened=null,options,rows=null,choices=[],known={},requestId,dirty=false,busy=false;
  let previewId=0,paletteId=0,libraryId=0,timer,rendered=null,valid=false,pending=false;
  let context=null,neighborKey=null,takeSequence=0,undoImport=null,groupMode=false;const groupSelection=new Set();
  const endpoint=id=>'/writing/caption-library/'+encodeURIComponent(id);
  function readable(message){
    if(!message?.startsWith('['))return message;
    try{return JSON.parse(message).map(e=>e.loc.slice(1).join(' · ')+' — '+e.msg).join(' ');}
    catch{return message;}
  }
  function report(message){status.textContent=readable(message);toast(status.textContent);}
  function mark(){dirty=true;requestId=null;status.textContent='';}
  function permit(){
    return !busy&&(!(dirty||note.value!==(opened?.note||''))||confirm('Discard unsaved caption or note changes?'));
  }
  function update(){
    $('cdUndoImport').hidden=!undoImport;
    $('cdOriginalImport').hidden=!recipe.imported;
    const official=opened?.metadata.source==='official';
    const text=full.value;
    $('cdRecover').hidden=valid||pending||!opened||!text.trim();
    $('cdCount').textContent=(text.match(/\S+/g)||[]).length+' words';
    const manual=rendered!==null&&text!==rendered;$('cdAffinity').hidden=manual;
    useRender.hidden=!manual&&conflict.hidden;
    save.disabled=revise.disabled=busy||!valid||pending||!conflict.hidden||!text.trim();
    revise.hidden=!opened||official;
    save.textContent=opened?'Save as new custom caption':'Save custom caption';
    if(valid&&!pending)state.textContent=!conflict.hidden?'Review overlapping changes below.':
      manual?'Direct edits included.':dirty?'Unsaved changes':'Ready to edit';
  }
  function lock(value){
    busy=value;panel.inert=value;update();
  }
  function configure(data){
    options=data;
    const previous=recipe.root;
    root.replaceChildren(new Option('Choose a genre root…',''),...data.clusters.map(v=>new Option(v,v)));
    root.value=previous;root.disabled=!!previous;
  }
  function draw(){
    paintCards($('captionSections'),recipe,choices,known,options.sections,changed);
    paintCompatibility(panel,context);
  }
  function changed(repaint=true){
    mark();if(repaint)draw();preview();
  }
  const browser=componentBrowser($('captionComponents'),api,root,origin,row=>{
    known[row.id]=row;
    try{insertComponent(recipe,row);changed();status.textContent='Added '+row.label;}
    catch(e){report(e.message);}
  });
  function showContext(next){
    context=next;
    const count=next?.tag_count||0;
    $('cdCompatibility').textContent=count===0?'Select components to see observed compatibility.':
      (count>1&&!next.joint_count?'No caption contains every selected tag. ':'')+
      '🔴 Unseen · 🟡 Less frequent · 🟢 Common. Colours reflect co-occurrence with other selected tags.';
    paintCompatibility(panel,context);
    browser.compatibility(context);
    const neighbor=next?.nearest;
    $('cdNeighborText').value=neighbor?.caption||'';
    $('cdNeighborStatus').textContent=neighbor?
      neighbor.id+' · '+neighbor.source+(neighbor.selected?' · '+neighbor.matched+'/'+neighbor.selected+' tags matched':' · reference tempo'):
      'Choose components or tempo to find a reference.';
    const key=neighbor?neighbor.id+':'+neighbor.revision:null;
    if(key===neighborKey)return;
    neighborKey=key;
    const sequence=++takeSequence;
    const audio=$('cdNeighborAudio');
    audio.pause();audio.removeAttribute('src');audio.load();audio.hidden=true;
    $('cdNeighborTake').textContent=neighbor?'Looking for rated recordings…':'';
    if(!neighbor)return;
    api('/writing/caption-neighbor-take?'+new URLSearchParams({template_id:neighbor.id,revision:neighbor.revision}))
      .then(result=>{
        if(sequence!==takeSequence)return;
        const take=result.take;
        $('cdNeighborTake').textContent=take?'Highest rated available take · '+take.title+' · '+Number(take.score).toFixed(2)+'/5':'No rated recording with this exact caption available.';
        if(take){audio.src=take.playback_url;audio.hidden=false;}
      }).catch(e=>{if(sequence===takeSequence)$('cdNeighborTake').textContent='Recording lookup unavailable: '+e.message;});
  }
  async function palette(reset=false){
    const id=++paletteId;
    choices=[];
    if(reset)browser.reset();else browser.refresh();
    if(!recipe.root)return;
    draw();
    $('captionSections').inert=true;
    try{
      const data=await api('/writing/caption-palette?'+new URLSearchParams({root:recipe.root,source:origin.value}));
      if(id!==paletteId)return;
      choices=data;
      for(const item of data)known[item.id]=item;
      draw();
    }catch(e){if(id===paletteId)report(e.message);}
    finally{if(id===paletteId)$('captionSections').inert=false;}
  }
  function preview(immediate=false){
    clearTimeout(timer);
    const id=++previewId;
    pending=true;state.textContent='Rendering…';update();
    timer=setTimeout(async()=>{
      try{
        const data=await api('/writing/caption-recipes/preview'+(opened?'?exclude_caption='+encodeURIComponent(opened.id):''),structuredClone(recipe));
        if(id!==previewId)return;
        Object.assign(known,data.selected);
        if(recipe.source_text&&!('tempo' in recipe)){
          recipe=data.recipe;draw();
        }
        const next=lf(data.caption);
        const merged=rendered===null?(opened?full.value:next):mergePreview(rendered,full.value,next);
        if(merged===null||!conflict.hidden){
          conflict.hidden=false;conflict.querySelector('textarea').value=next;
        }else if(merged!==full.value)full.value=merged;
        rendered=next;valid=true;showContext(data.context);$('cdAffinity').textContent=data.sample_affinity?'Sample affinity '+data.sample_affinity.score+'/100':'';
      }catch(e){
        if(id!==previewId)return;
        valid=false;state.textContent=readable(e.message);
      }finally{if(id===previewId){pending=false;full.disabled=false;update();}}
    },immediate?0:180);
  }
  function start(name,data=null){
    undoImport=null;
    ++previewId;clearTimeout(timer);
    opened=data;dirty=false;requestId=null;rendered=null;valid=false;pending=false;
    conflict.hidden=true;status.textContent='';state.textContent='';setLibrary(false);
    showContext(null);
    known={...data?.designer?.selected};
    recipe=data?.designer?.recipe??{...blank(name),...(data?{source_text:data.caption,...data.settings}:{})};
    root.value=name;subgroupSuggestions(name);if(matrixBrowser&&name&&!rows){const id=++libraryId;api('/writing/caption-library').then(result=>{if(id===libraryId){rows=result.captions;subgroupSuggestions(root.value);}}).catch(()=>{});}root.disabled=!!name;work.hidden=!name;version.disabled=!name;$('captionSubgroup').disabled=!name||!!data;
    panel.querySelector('.cd-jump').hidden=!name;
    version.value=data?.metadata.version||'';$('captionSubgroup').value=data?.metadata.subgroup||'';
    $('cdIdentity').hidden=!data||!onIdentity;
    full.value=data?.caption||'';full.disabled=true;
    $('cdRevision').hidden=!data;
    note.value=data?.note||'';
    const desktopNotes=$('captionDesktopNotes');desktopNotes.hidden=!data?.desktop_notes?.length;
    desktopNotes.textContent=(data?.desktop_notes||[]).map(text=>'Imported desktop note: '+text).join('\n');
    if(data){
      history.replaceChildren(new Option('Current',data.current),...data.versions.map(v=>
        new Option(new Date(v.saved_at*1000).toLocaleString()+' · '+v.id.slice(0,8),v.id)));
      history.value=data.revision;
    }
    $('cdHint').textContent=!name?'Choose a root to lock the genre and load its components, or open an existing caption.':
      [data?.id,data?.metadata.source==='official'?'Official · save edits as a custom copy':data?'Custom':'New custom caption',
       data&&!data.designer?'Original wording preserved. Cards add detail to the source.':'',data&&data.current!==data.revision?'Viewing a previous version':'',
       'Genre locked'].filter(Boolean).join(' · ');
    update();palette(true);if(name)preview(true);
  }
  async function open(id,revision=''){
    if(!permit()){if(opened)history.value=opened.revision;return;}
    lock(true);
    try{
      const data=await api(endpoint(id)+(revision?'?revision='+encodeURIComponent(revision):''));
      if(!options||!options.clusters.includes(data.metadata.cluster))configure(await api('/writing/authoring'));
      start(data.metadata.cluster,data);
      panel.scrollIntoView({block:'start'});
    }catch(e){if(opened)history.value=opened.revision;report(e.message);}
    finally{lock(false);}
  }
  const tree=catalogueTable({root:$('captionLibraryTree'),label:'Caption library and versions',itemLabel:'Caption / version',
    groupNoun:'caption roots',leafNoun:'captions',columns:[['source','Source'],['history','Versions']],
    onOpen:row=>open(row.caption_id||row.id,row.revision),hasChildren:row=>row.version_count>1,
    children:async row=>{
      const data=await api(endpoint(row.id));
      return [{id:data.current,title:'Current version',current:true},...data.versions.map(v=>({id:v.id,title:new Date(v.saved_at*1000).toLocaleString()}))]
        .map(v=>({...v,caption_id:row.id,revision:v.id,subtitle:v.id.slice(0,12)}));
    }});
  function subgroupSuggestions(name){
    $('captionSubgroups').replaceChildren(...[...new Set((rows||[]).filter(r=>r.cluster===name).map(r=>r.subgroup||r.style))].sort().map(v=>new Option(v,v)));
  }
  function showRows(){
    const q=search.value.trim().toLowerCase();
    if(matrixBrowser){
      subgroupSuggestions(groupMode?rows?.find(r=>groupSelection.has(r.id))?.cluster:root.value);
      const visible=(rows||[]).filter(r=>($('captionShowDisabled').checked||r.enabled!==false&&r.enabled!==0)&&(origin.value==='both'||r.source===origin.value)&&[r.cluster,r.subgroup,r.style,r.version,r.id].join(' ').toLowerCase().includes(q)).sort((a,b)=>a.cluster.localeCompare(b.cluster)||(a.subgroup||a.style).localeCompare(b.subgroup||b.style)||String(a.version||'').localeCompare(String(b.version||''),undefined,{numeric:true}));
      $('cdGroupApply').textContent='Move selected ('+groupSelection.size+')';$('cdGroupApply').disabled=!groupSelection.size;renderMatrix($('captionLibraryTree'),visible,{levels:[{key:r=>r.cluster,title:r=>r.cluster},{key:r=>r.subgroup||r.style,title:r=>r.subgroup||r.style}],leafClass:'caption-matrix-cells',empty:rows?'No matching captions.':'Loading captions…',leaf:row=>{
        const item=document.createElement('div');item.className='caption-availability-item';item.dataset.disabled=String(row.enabled===false||row.enabled===0);
        const openButton=document.createElement('button');openButton.type='button';openButton.dataset.id=row.id;
        const title=document.createElement('strong'),meta=document.createElement('small');
        title.textContent=captionTileTitle(captionTileTitle(row.version||row.style,row.style),row.cluster);openButton.title=row.version||row.style;meta.textContent=row.source+' · '+row.version_count+' revision'+(row.version_count===1?'':'s');
        if(row.generation_count!==undefined){const score=document.createElement('small');score.className='caption-card-score';score.textContent=(row.average_score==null?'—':Number(row.average_score).toFixed(1))+'/'+row.generation_count;score.title='Average review score / generation count';openButton.append(score);}
        openButton.prepend(title,meta);openButton.setAttribute('aria-current',String(opened?.id===row.id));openButton.onclick=()=>{if(!groupMode)return open(row.id);const first=rows.find(r=>groupSelection.has(r.id));if(first&&first.cluster!==row.cluster){report('Select captions in the same root.');return;}if(groupSelection.has(row.id))groupSelection.delete(row.id);else if(groupSelection.size<200)groupSelection.add(row.id);showRows();};
        if(groupMode){openButton.setAttribute('aria-pressed',String(groupSelection.has(row.id)));openButton.classList.toggle('caption-group-selected',groupSelection.has(row.id));}
        const toggle=document.createElement('button');toggle.type='button';toggle.className='availability-switch';toggle.textContent=item.dataset.disabled==='true'?'Disabled':'Enabled';toggle.setAttribute('aria-pressed',String(item.dataset.disabled!=='true'));toggle.setAttribute('aria-label',toggle.textContent+' '+row.style+' '+row.version);
        toggle.onclick=async()=>{toggle.disabled=true;try{const result=await onAvailability(row);row.enabled=result.enabled;showRows();if(recipe.root)preview(true);}catch(e){report(e.message);}finally{toggle.disabled=false;}};
        if(compareSelector&&!groupMode)item.append(compareSelector(row));item.append(openButton);if(!groupMode)item.append(toggle);return item;
      }});onLibraryRendered();return;
    }
    if(onAvailability){
      const list=$('captionLibraryTree'),grouped=new Map();
      for(const r of (rows||[]).filter(r=>(origin.value==='both'||r.source===origin.value)&&[r.cluster,r.subgroup,r.style,r.version,r.id].join(' ').toLowerCase().includes(q))){
        if(!grouped.has(r.cluster))grouped.set(r.cluster,[]);grouped.get(r.cluster).push(r);
      }
      const fragment=document.createDocumentFragment();
      for(const [root,items] of grouped){
        const section=document.createElement('section');section.className='caption-availability-group';
        const heading=document.createElement('h3');heading.textContent=root;section.append(heading);
        const cells=document.createElement('div');cells.className='caption-availability-cells';
        for(const row of items){
          const item=document.createElement('div');item.className='caption-availability-item';item.dataset.disabled=String(row.enabled===false);
          const openButton=document.createElement('button');openButton.type='button';openButton.textContent=row.style+(row.version&&row.version!==row.style?' · '+row.version:'')+' · '+row.source;openButton.onclick=()=>open(row.id);
          const toggle=document.createElement('button');toggle.type='button';toggle.className='availability-switch';toggle.textContent=row.enabled===false?'Disabled':'Enabled';toggle.setAttribute('aria-pressed',String(row.enabled!==false));
          toggle.onclick=async()=>{toggle.disabled=true;try{const result=await onAvailability(row);row.enabled=result.enabled;showRows();if(recipe.root)preview(true);}catch(e){report(e.message);}finally{toggle.disabled=false;}};
          item.append(openButton,toggle);cells.append(item);
        }section.append(cells);fragment.append(section);
      }list.replaceChildren(fragment);return;
    }
    tree.render((rows||[]).filter(r=>(origin.value==='both'||r.source===origin.value)&&
      [r.cluster,r.subgroup,r.style,r.version,r.id].join(' ').toLowerCase().includes(q))
      .map(r=>({...r,parent_id:r.cluster,parent_title:r.cluster,title:r.style||r.id,subtitle:r.id,history:String(r.version_count)})),{reveal:!!q});
  }
  const importer=captionImporter(panel,{api,toast,roots:()=>options?.clusters||[],origin:()=>origin.value,currentRoot:()=>recipe.root,
    apply(result){
      if((recipe.root||full.value)&&!confirm('Replace the current form selections and caption with this import? You can undo the import.'))return false;
      const snapshot={recipe:structuredClone(recipe),opened,known:{...known},text:full.value,rendered,version:version.value,subgroup:$('captionSubgroup').value,note:note.value,dirty};
      const sameRoot=recipe.root===result.root, previous=sameRoot?opened:null;
      start(result.root,previous);
      undoImport=snapshot;recipe=result.recipe;known={...known,...result.selected};
      full.value=result.caption;rendered=result.caption;conflict.hidden=true;mark();draw();palette(true);preview(true);update();
      return true;
    }});
  $('cdImportStart').onclick=$('cdImport').onclick=()=>importer.open('');
  $('cdOriginalImport').onclick=()=>importer.open(recipe.imported?.original||'');
  $('cdUndoImport').onclick=()=>{
    if(!undoImport||!confirm('Restore the caption and form from before the import? Changes since importing will be discarded.'))return;
    const snapshot=undoImport;start(snapshot.recipe.root,snapshot.opened);
    recipe=snapshot.recipe;known=snapshot.known;full.value=snapshot.text;rendered=snapshot.rendered;
    version.value=snapshot.version;$('captionSubgroup').value=snapshot.subgroup||'';note.value=snapshot.note;dirty=snapshot.dirty;
    if(recipe.root){draw();palette(true);preview(true);}else full.disabled=false;
    update();
  };
  function setLibrary(visible){
    library.hidden=!visible;onLibraryChange(visible);
    if(matrixBrowser){
      panel.classList.toggle('cd-browsing',visible);$('cdBrowse').textContent=visible?'Caption library ▾':'Caption library ▸';
      $('cdBrowse').setAttribute('aria-expanded',String(visible));$('cdBrowse').setAttribute('aria-controls','cdLibrary');
    }
  }
  async function browse(visible=library.hidden){
    setLibrary(visible);if(!visible)return;
    if(matrixBrowser&&rows){showRows();return;}
    const id=++libraryId;if(!matrixBrowser)search.focus();
    if(matrixBrowser)showRows();
    try{const result=await api('/writing/caption-library');if(id===libraryId){rows=result.captions;showRows();}}
    catch(e){report(e.message);if(matrixBrowser)$('captionLibraryTree').textContent='Could not load captions. Close and reopen the library to retry.';}
  }
  $('cdBrowse').onclick=()=>browse();
  if(matrixBrowser){
    $('captionShowDisabled').onchange=showRows;
    const mode=value=>{groupMode=value;groupSelection.clear();$('cdGroupName').value='';$('cdGroupMode').hidden=value;$('cdGroupEdit').hidden=!value;showRows();};
    $('cdSyncPlayer').onclick=async()=>{const button=$('cdSyncPlayer');button.disabled=true;try{const result=await api('/writing/caption-groups/sync-player',{});report(result.published_updated+' published recordings updated. '+(result.publication_warning||''));}catch(e){report(e.message);}finally{button.disabled=false;}};
    $('cdGroupMode').onclick=()=>mode(true);$('cdGroupCancel').onclick=()=>mode(false);
    $('cdGroupApply').onclick=async()=>{if(!groupSelection.size)return;const group=$('cdGroupName').value.trim();if(!group&&!confirm('Reset selected captions to their original style group?'))return;try{const ids=[...groupSelection];const result=await api('/writing/caption-groups',{ids,subgroup:group});for(const row of rows||[])if(groupSelection.has(row.id))row.subgroup=group||row.style;if(opened&&groupSelection.has(opened.id)){$('captionSubgroup').value=group||opened.metadata.style;opened.metadata.subgroup=$('captionSubgroup').value;}mode(false);onPublished?.('template');report(ids.length+' captions moved · '+result.published_updated+' published recordings updated. '+(result.publication_warning||''));}catch(e){report(e.message);}};
  }
  search.oninput=showRows;
  history.onchange=()=>open(opened.id,history.value);
  root.onchange=()=>{if(!recipe.root&&root.value)start(root.value);};
  origin.onchange=()=>{palette(true);if(!library.hidden)showRows();};
  version.oninput=mark;$('captionSubgroup').oninput=mark;
  $('captionClear').onclick=()=>{if(permit()){start('');root.focus();}};
  full.oninput=()=>{mark();update();};
  $('cdKeep').onclick=()=>{conflict.hidden=true;mark();update();};
  useRender.onclick=()=>{
    if(rendered===null||!confirm('Replace your direct edits with the latest card render?'))return;
    full.value=rendered;conflict.hidden=true;mark();update();
  };
  for(const button of panel.querySelectorAll('[data-jump]'))button.onclick=()=>{
    const target=$(button.dataset.jump);
    if(target.tagName==='DETAILS')target.open=true;
    target.scrollIntoView({block:'start'});
  };
  $('cdRecover').onclick=()=>{
    if(!confirm('Keep the visible text and clear the unavailable cards in this draft?'))return;
    recipe={...blank(root.value),source_text:full.value};
    rendered=full.value;conflict.hidden=true;changed();
  };
  window.addEventListener('beforeunload',event=>{
    if(dirty){event.preventDefault();event.returnValue='';}
  });
  $('cdCopy').onclick=async()=>{
    try{await navigator.clipboard.writeText(full.value);toast('Caption copied.');}
    catch{full.select();report('Copy the selected caption.');}
  };
  $('cdIdentity').onclick=()=>{
    if(!opened||!permit())return;
    let dialog=panel.querySelector('#captionIdentityDialog');
    if(!dialog){dialog=document.createElement('dialog');dialog.id='captionIdentityDialog';dialog.innerHTML='<form method="dialog"><h2>Caption identity</h2><label>Style / name<input name="style" required maxlength="500"></label><label>Sub-root / group<input name="subgroup" list="captionSubgroups" maxlength="500" placeholder="Use style"></label><label>Version name<input name="version" maxlength="500"></label><label>Genre root<select name="root"></select></label><p>Updates linked recordings and queued generation labels. Original caption text and revisions stay unchanged.</p><div class="actions"><button value="cancel">Cancel</button><button value="apply" class="primary">Apply</button></div></form>';panel.append(dialog);}
    const form=dialog.querySelector('form');form.elements.style.value=opened.metadata.style;form.elements.subgroup.value=opened.metadata.subgroup||opened.metadata.style;form.elements.version.value=opened.metadata.version;
    form.elements.root.replaceChildren(...options.clusters.map(r=>new Option(r,r)));form.elements.root.value=opened.metadata.cluster;subgroupSuggestions(form.elements.root.value);form.elements.root.onchange=()=>subgroupSuggestions(form.elements.root.value);
    dialog.onclose=async()=>{if(dialog.returnValue!=='apply')return;lock(true);try{const result=await onIdentity(opened.id,Object.fromEntries(new FormData(form)));const data=await api(endpoint(opened.id));++libraryId;rows=null;start(data.metadata.cluster,data);report('Caption identity updated.'+(result.publication_warning?' '+result.publication_warning:''));}catch(e){report(e.message);}finally{lock(false);}};
    dialog.showModal();
  };
  $('captionNoteSave').onclick=async()=>{
    lock(true);
    try{
      const result=await api(endpoint(opened.id)+'/note',{revision:opened.revision,note:note.value,expected:opened.note||''});
      opened.note=note.value=result.note;report('Version note saved.');onPublished?.('template');
    }catch(e){report(e.message);}finally{lock(false);}
  };
  async function persist(revision){
    if(busy||save.disabled)return;
    if(note.value!==(opened?.note||'')){report('Save the version note first, or undo its changes.');return;}
    lock(true);
    try{
      const body={recipe};
      if(full.value!==rendered)body.edited_caption=full.value;
      let result;
      if(revision){
        result=await api('/writing/caption-recipes/'+encodeURIComponent(opened.id),{...body,expected:opened.current});
      }else{
        requestId??=crypto.randomUUID().replaceAll('-','');
        const created=await api('/writing/caption-recipes',{...body,request_id:requestId,version:version.value,subgroup:$('captionSubgroup').value,parent_caption_id:opened?.id});
        result=await api(endpoint(created.id));
      }
      ++libraryId;rows=null;start(result.metadata.cluster,result);
      report(revision?'Saved revision.':'Saved custom caption · '+result.id);
      onPublished?.('template');
      refreshDrafts?.().catch(e=>toast(e.message));
    }catch(e){report(e.message);}finally{lock(false);}
  }
  save.onclick=()=>persist(false);revise.onclick=()=>persist(true);
  return {refreshLibrary:showRows,configure,open,browse,importText:text=>importer.open(text)};
}
