import {componentBrowser} from './caption-components.js';
import {catalogueTable} from '/static/catalogue-table.js';
import {lyricEditor} from './lyric-editor.js';
import {selectChoices} from '/static/choices.js';
import {captionDocument,replaceCaptionField} from './caption-text.js';

export function initAuthoring({root,api,toast,onPublished,openRoster,refreshDrafts}) {
  const assistant=root.querySelector('.writing-grid');
  assistant.id='writingAssistant';assistant.hidden=true;
  const nav=document.createElement('div');nav.className='writing-tabs';nav.setAttribute('role','tablist');nav.setAttribute('aria-label','Writing tools');
  const base=document.createElement('section');base.id='writingBase';base.className='generation-panel writing-base';
  base.innerHTML=`<div class="writing-heading"><h2>Lyrics</h2><span class="subtle small">Write, revise and save song variants</span></div>
    <label>Start from<select id="baseSource"><option value="">New song</option></select></label>
    <div class="writing-base-grid"><label>Song name<input id="baseTitle" maxlength="500" autocomplete="off"></label><label class="base-lyrics">Lyrics<textarea id="baseLyrics" rows="18" spellcheck="false"></textarea></label>
    <div class="base-metadata"><label>Version name <input id="baseVersionName" maxlength="120"></label><label>Version note <textarea id="baseVersionNote" rows="3" maxlength="2000"></textarea></label><button id="baseSaveVersion" type="button" hidden>Save version details</button><label>Languages<input id="baseLanguage" value="en" placeholder="en, ro, de" maxlength="500"></label><p class="subtle small">Separate codes with commas. In the lyrics, {en} or {ro} changes the language for following words. These markers stay out of music generation.</p><label>Label<select id="baseLabel" required><option value="">Choose a label</option></select></label><label>Artist<select id="baseArtists" multiple size="3"></select></label><div class="actions"><button id="baseRoster" type="button">Labels &amp; artists</button><button id="baseSaveCredits" type="button" hidden>Save credits</button></div><label>Inspiration artist<input id="baseInspirationAuthor"></label><label>Song inspiration<input id="baseInspirationTrack"></label><label>Album<input id="baseAlbum" list="writingAlbums" autocomplete="off"><datalist id="writingAlbums"></datalist></label><label>Album position<input id="basePosition" type="number" min="1" step="1"></label></div></div>
    <div class="writing-heading"><span class="subtle small">Keeps lyric capitalisation, normalises section tags and saves a new variant without replacing its source.</span><button id="baseSave" class="primary" type="button">Save new song</button></div><p id="baseStatus" role="status" class="small"></p>`;
  const caption=document.createElement('section');caption.id='writingCaptions';caption.hidden=true;
  caption.innerHTML=`<div class="generation-panel"><div class="writing-heading"><h2>Caption builder</h2><button id="captionClear" type="button">Clear caption</button></div>
    <div class="caption-meta"><label>Genre root<select id="captionCluster" required></select></label><label>References<select id="captionOrigin"><option value="both">Both</option><option value="official">Official</option><option value="custom">Custom</option></select></label><label>Version (optional)<input id="captionVersion"></label><label>Song link<select id="captionSong"><option value="">Unlinked · available for any song</option></select></label></div>
    <p class="subtle small">Choose a root to start. Clear caption to start again with a different root.</p></div>
    <details class="generation-panel" id="captionComponents" hidden><summary>Component library</summary></details>
    <div id="captionSections" class="caption-sections"></div><div class="generation-panel writing-heading"><span id="captionStatus" role="status" class="small"></span><button id="captionSaveRevision" type="button" class="primary" hidden>Save caption revision</button><button id="captionSave" type="button" class="primary">Save custom caption</button></div>`;
  const library=document.createElement('details');
  library.className='generation-panel';
  library.innerHTML=`<summary>Caption library and versions</summary>
    <label>Search captions<input id="captionLibrarySearch" type="search"></label>
    <div id="captionLibraryTree"></div>
    <label hidden>Caption<select id="captionLibraryPick"></select></label>
    <label hidden>Revision<select id="captionLibraryRevision"></select></label>
    <label>Caption text<textarea id="captionLibraryText" rows="16" spellcheck="false"></textarea></label>
<label>Version note <textarea id="captionLibraryNote" rows="2" maxlength="2000" disabled></textarea></label>
<button id="captionNoteSave" type="button" disabled>Save note</button>
    <button id="captionLibrarySave" type="button" class="primary" disabled>Save as current revision</button>
    <p id="captionLibraryStatus" role="status"></p>`;
  caption.prepend(library);
  root.insertBefore(nav,assistant);root.insertBefore(base,assistant);root.insertBefore(caption,assistant);
  const panels=[base,caption,assistant],buttons=[];nav.id='writingControls';nav.hidden=true;
  function showSection(name){
    const index={lyrics:0,captions:1,assistant:2}[name]??0;
    panels.forEach((panel,i)=>{panel.hidden=i!==index;buttons[i].setAttribute(i===2?'aria-pressed':'aria-selected',String(i===index));});
    root.dataset.writingSection=['lyrics','captions','assistant'][index];
    root.dispatchEvent(new CustomEvent('workspace-section-change',{bubbles:true}));
  }
  panels.forEach((panel,index)=>{
    const button=document.createElement('button');button.type='button';button.textContent=['Lyrics','Captions','Model assistant'][index];
    button.id=index===2?'writingMode2':'writingControl'+index;button.onclick=()=>showSection(['lyrics','captions','assistant'][index]);buttons.push(button);
    panel.setAttribute('role',index===2?'region':'tabpanel');panel.setAttribute('aria-labelledby',index===2?button.id:'writingMode'+index);
    if(index===2){button.className='quiet-button';root.querySelector('.section-heading').append(button);}else nav.append(button);
  });
  const $=id=>document.getElementById(id);
  for(const [id,languageId] of [['baseLyrics','baseLanguage'],['writeLyrics','writeDraftLanguage']]){
    const input=$(id),field=input.closest('label'),wrapper=document.createElement('div');wrapper.className='writing-lyric-editor';
    field.before(wrapper);const rail=document.createElement('details');rail.className='writing-shortcuts';rail.open=false;
    const summary=document.createElement('summary');summary.textContent='More section and language tags';rail.append(summary);
    const insert=(tag,section=false,language=null)=>{
      const start=input.selectionStart,end=input.selectionEnd,before=input.value.slice(0,start),after=input.value.slice(end);
      const value=section?`${before&&!before.endsWith('\n')?'\n':''}${tag}\n`:tag;
      input.setRangeText(value,start,end,'end');input.focus();input.dispatchEvent(new Event('input',{bubbles:true}));
      if(language&&$(languageId)){
        const codes=$(languageId).value.split(/[,\s]+/).filter(Boolean);if(!codes.includes(language))codes.push(language);$(languageId).value=codes.join(', ');$(languageId).dispatchEvent(new Event('input',{bubbles:true}));
      }
    };
    const addGroup=(title,rows,section=false)=>{
      const heading=document.createElement('strong');heading.textContent=title;rail.append(heading);const group=document.createElement('div');group.className='writing-tag-buttons';
      for(const [label,tag,language] of rows){const button=document.createElement('button');button.type='button';button.textContent=label;button.title='Insert '+tag;button.onpointerdown=event=>event.preventDefault();button.onclick=()=>insert(tag,section,language);group.append(button);}rail.append(group);
    };
    addGroup('Structure',['intro','verse','pre-chorus','chorus','bridge','instrumental','outro'].map(tag=>[tag,'['+tag+']']),true);
    addGroup('Language',[['English','en'],['Spanish','es'],['French','fr'],['German','de'],['Italian','it'],['Portuguese','pt'],['Russian','ru'],['Romanian','ro'],['Japanese','ja'],['Chinese','zh']].map(([label,code])=>[label,'{'+code+'}',code]));
    const backing=document.createElement('button');backing.type='button';backing.textContent='(backing vocals)';backing.onpointerdown=event=>event.preventDefault();backing.onclick=()=>{const start=input.selectionStart,end=input.selectionEnd;input.setRangeText('('+input.value.slice(start,end)+')',start,end,'select');input.focus();input.setSelectionRange(start+1,end+1);input.dispatchEvent(new Event('input',{bubbles:true}));};rail.append(backing);
    wrapper.append(field,rail);lyricEditor(input,{language:$(languageId)});
  }
  let options=null,source=null,baseRequest=null,captionRequest=null;
  const sourceLabel=$('baseSource').closest('label');sourceLabel.hidden=true;
  const sourceBar=document.createElement('div');sourceBar.className='writing-source-bar';
  const chooseSource=document.createElement('button'),newSong=document.createElement('button'),sourceHint=document.createElement('small');
  chooseSource.type=newSong.type='button';chooseSource.textContent='Browse songs & variants';newSong.textContent='New song';sourceHint.textContent='Choose a parent song, expand its variants, or start a new lyric.';
  sourceBar.append(newSong,chooseSource,sourceHint);sourceLabel.before(sourceBar);
  const dialog=document.createElement('dialog');dialog.className='writing-source-dialog';dialog.setAttribute('aria-label','Choose a source song or variant');
  const heading=document.createElement('h2'),search=document.createElement('input'),close=document.createElement('button'),catalogue=document.createElement('div');
  heading.textContent='Songs & variants';search.type='search';search.placeholder='Find a song, variant, style or ID';search.setAttribute('aria-label','Find source songs');close.type='button';close.textContent='Close';close.onclick=()=>dialog.close();dialog.append(heading,search,close,catalogue);document.body.append(dialog);
  const sourceTable=catalogueTable({root:catalogue,label:'Writing songs and variants',columns:[['song_id','Song ID'],['style','Style']],
    onOpen:row=>{$('baseSource').value=row.id;$('baseSource').dispatchEvent(new Event('change'));dialog.close();chooseSource.textContent=row.title+' · variant '+(row.variant_id||'1');}});
  function paintSources(){const query=search.value.trim().toLowerCase();sourceTable.render(tracks().filter(t=>[t.title,t.song_id,t.variant_id,t.file,t.style].join(' ').toLowerCase().includes(query)).map(t=>({...t,id:t.file,parent_id:t.song_id,parent_title:t.title,subtitle:'Variant '+t.variant_id+' · '+t.file})),{reveal:Boolean(query)});}
  chooseSource.onclick=()=>{paintSources();dialog.showModal();search.focus();};search.oninput=paintSources;
  newSong.onclick=()=>{$('baseSource').value='';$('baseSource').dispatchEvent(new Event('change'));chooseSource.textContent='Browse songs & variants';};

  const changed=()=>{baseRequest=null;};
  const selectedArtists=()=>[...$('baseArtists').selectedOptions].map(option=>option.value);
  function paintArtists(values=[]){
    const label=options?.labels.find(row=>row.id===$('baseLabel').value);
    const choices=(label?.artists||[]).map(artist=>new Option(artist.name,artist.id,false,values.includes(artist.id)));
    const old=source?.credits;
    if(old?.label===$('baseLabel').value){
      old.artists.forEach((artist,index)=>{
        if(values.includes(artist)&&!choices.some(choice=>choice.value===artist))
          choices.push(new Option((old.artist_names[index]||artist)+' · archived',artist,false,true));
      });
    }
    $('baseArtists').replaceChildren(...choices);
    $('baseArtists').disabled=!choices.length;
  }
  function paintLabels(value=$('baseLabel').value,artists=selectedArtists()){
    const choices=(options?.labels||[]).map(row=>new Option(row.name,row.id));
    const old=source?.credits;
    if(old?.label===value&&!choices.some(choice=>choice.value===value))
      choices.push(new Option(old.label_name+' · archived',value));
    $('baseLabel').replaceChildren(new Option('Choose a label',''),...choices);
    $('baseLabel').value=value;paintArtists(artists);
  }
  $('baseRoster').onclick=()=>openRoster?.();
  $('baseLabel').onchange=()=>{paintArtists();changed();};
  $('baseArtists').onchange=changed;
  const captionChanged=()=>{captionRequest=null;};
  const genre=$('captionCluster'),origin=$('captionOrigin'),resetReferences=[];
  const browser=componentBrowser($('captionComponents'),api,genre,origin);
  function updateRoot(){
    genre.disabled=Boolean(genre.value);
    origin.disabled=!genre.value;
    $('captionSections').hidden=!genre.value;
    $('captionSections').inert=!genre.value;
    $('captionSections').style.display=genre.value?'':'none';
    $('captionLibraryText').disabled=!genre.value;
    $('captionSave').disabled=!genre.value;
    $('captionVersion').disabled=!genre.value;
    $('captionSong').disabled=!genre.value;
    for(const reset of resetReferences)reset();
    browser.refresh();
  }
  genre.onchange=updateRoot;
  origin.onchange=()=>{for(const reset of resetReferences)reset();browser.refresh();};
  for(const node of base.querySelectorAll('input,textarea'))node.addEventListener('input',changed);
  for(const node of caption.querySelectorAll('input,select'))node.addEventListener('input',captionChanged);
  function guard(button,status,fn){return async()=>{button.disabled=true;status.textContent='Saving…';try{await fn();}catch(error){status.textContent=error.message;toast(error.message);}finally{button.disabled=false;}};}
  let libraryRows=null,loadedCaption=null,revisionSequence=0,revisionSaving=false;
  const captionTree=catalogueTable({root:$('captionLibraryTree'),label:'Caption library and versions',itemLabel:'Caption / version',groupNoun:'caption roots',leafNoun:'captions',columns:[['history','Versions']],
    onOpen:row=>{$('captionLibraryPick').value=row.caption_id||row.id;loadRevision(row.revision||'');},hasChildren:row=>row.version_count>1,
    children:async row=>{
      const data=await api('/writing/caption-library/'+encodeURIComponent(row.id));
      return [{id:data.current,title:'Current version',current:true},...data.versions.map(version=>({id:version.id,title:'Saved '+new Date(version.saved_at*1000).toLocaleString()}))].map(version=>({...version,caption_id:row.id,revision:version.id,subtitle:version.id.slice(0,12)}));
    }});
  function fillCaptionFields(){
    const parsed=captionDocument($('captionLibraryText').value,options.sections);
    for(const node of caption.querySelectorAll('[data-caption-field]')){node.value=parsed.fields[node.dataset.captionField]||'';node.dispatchEvent(new Event('input',{bubbles:true}));}
  }
  let fillingCaption=false;
  function loadCaptionText(){fillingCaption=true;try{fillCaptionFields();}finally{fillingCaption=false;}captionChanged();}
  $('captionLibraryText').oninput=()=>{loadCaptionText();$('captionLibraryStatus').textContent=loadedCaption?'Unsaved caption changes.':'';};
  function paintLibrary(){
    const pick=$('captionLibraryPick'),current=pick.value;
    const query=$('captionLibrarySearch').value.trim().toLowerCase();
    const choices=(libraryRows||[]).filter(row=>[row.cluster,row.style,row.id,row.version].join(' ').toLowerCase().includes(query));
    pick.replaceChildren(new Option('Choose a caption',''),...choices.map(row=>
      new Option([...new Set([row.cluster,row.style,row.version].filter(Boolean))].join(' · ')+' — '+row.id,row.id)));
    if(choices.some(row=>row.id===current))pick.value=current;
    captionTree.render(choices.map(row=>({...row,parent_id:row.cluster,parent_title:row.cluster,title:row.style||row.id,subtitle:row.id,history:(row.version_count||1)+' '+(row.version_count>1?'versions':'version')})),{reveal:Boolean(query)});
  }
  async function loadLibrary(){
    const data=await api('/writing/caption-library');
    libraryRows=data.captions;paintLibrary();
  }
  library.ontoggle=async()=>{
    if(!library.open||libraryRows)return;
    try{await loadLibrary();}catch(error){$('captionLibraryStatus').textContent=error.message;}
  };
  $('captionLibrarySearch').oninput=paintLibrary;
  function paintRevision(data,preserveDraft=false){
    loadedCaption=data;
    sections();
    $('captionLibraryNote').value=data.note||'';
    $('captionLibraryNote').disabled=false;$('captionNoteSave').disabled=false;
    if(!preserveDraft){
      $('captionLibraryText').value=data.caption;loadCaptionText();
      const metadata=data.metadata||libraryRows?.find(row=>row.id===data.id)||{};
      genre.value=metadata.cluster||'';updateRoot();$('captionVersion').value=metadata.version||'';$('captionSong').value=metadata.song_id||'';
    }
    $('captionLibraryRevision').replaceChildren(new Option('Current',data.current),
      ...data.versions.map(version=>new Option(new Date(version.saved_at*1000).toLocaleString()+' · '+version.id.slice(0,8),version.id)));
    $('captionLibraryRevision').value=data.revision;
    $('captionLibrarySave').disabled=false;
    $('captionSaveRevision').hidden=false;$('captionSave').textContent='Save as new custom caption';
    $('captionLibraryStatus').textContent=data.current===data.revision?'':'Viewing an older revision. Save to make this text current.';
    $('captionStatus').textContent='Editing '+data.id+(data.current===data.revision?' · current version':' · saved version');
  }
  function captionLoading(value){$('captionSections').inert=value||!genre.value;caption.querySelector('.caption-meta').inert=value;$('captionLibraryText').disabled=value||!genre.value;$('captionSave').disabled=value||!genre.value;}
  async function loadRevision(revision=''){
    const sequence=++revisionSequence,id=$('captionLibraryPick').value;
    loadedCaption=null;$('captionLibrarySave').disabled=true;
    $('captionLibraryNote').value='';$('captionLibraryNote').disabled=true;$('captionNoteSave').disabled=true;
    $('captionSaveRevision').hidden=true;$('captionSave').textContent='Save custom caption';
    if(!id){captionLoading(false);$('captionLibraryText').value='';loadCaptionText();$('captionLibraryRevision').replaceChildren();return;}
    captionLoading(true);
    try{
      const data=await api('/writing/caption-library/'+encodeURIComponent(id)+(revision?'?revision='+encodeURIComponent(revision):''));
      if(sequence===revisionSequence)paintRevision(data);
    }catch(error){if(sequence===revisionSequence)$('captionLibraryStatus').textContent=error.message;}
    finally{if(sequence===revisionSequence)captionLoading(false);}
  }
  $('captionLibraryPick').onchange=()=>loadRevision();
  $('captionLibraryRevision').onchange=()=>loadRevision($('captionLibraryRevision').value);
  $('captionNoteSave').onclick=async()=>{
    if(!loadedCaption)return;
    const {id,revision,note}=loadedCaption, sequence=revisionSequence;
    const field=$('captionLibraryNote'), button=$('captionNoteSave'), submitted=field.value;
    button.disabled=true;
    try{
      const saved=await api('/writing/caption-library/'+encodeURIComponent(id)+'/note',{revision,note:submitted,expected:note||''});
      if(sequence===revisionSequence){loadedCaption.note=saved.note;if(field.value===submitted)field.value=saved.note;$('captionLibraryStatus').textContent='Version note saved.';}
      onPublished?.('template');
    }catch(error){if(sequence===revisionSequence)$('captionLibraryStatus').textContent=error.message;}
    finally{if(sequence===revisionSequence)button.disabled=false;}
  };
  $('captionLibrarySave').onclick=async()=>{
    if(!loadedCaption||revisionSaving)return;
    const {id,current}=loadedCaption,sequence=revisionSequence,save=$('captionLibrarySave');
    const previousNote=loadedCaption.note||'';
    const text=$('captionLibraryText').value;revisionSaving=true;save.disabled=$('captionSaveRevision').disabled=true;
    $('captionStatus').textContent='Saving caption revision…';
    try{
      const data=await api('/writing/caption-library/'+encodeURIComponent(id),{expected:current,caption:text});
      if(sequence===revisionSequence){const changed=$('captionLibraryText').value!==text,noteDraft=$('captionLibraryNote').value;paintRevision(data,changed);if(noteDraft!==previousNote)$('captionLibraryNote').value=noteDraft;$('captionStatus').textContent=$('captionLibraryStatus').textContent=changed?'Revision saved. Newer edits are still unsaved.':'Saved revision.';await loadLibrary();}
      onPublished?.('template');
    }catch(error){if(sequence===revisionSequence)$('captionStatus').textContent=$('captionLibraryStatus').textContent=error.message;}
    finally{revisionSaving=false;if(sequence===revisionSequence)save.disabled=$('captionSaveRevision').disabled=false;}
  };
  $('captionSaveRevision').onclick=()=>$('captionLibrarySave').click();
  function key(){return crypto.randomUUID().replaceAll('-','');}
  function tracks(){return (options?.tracks||[]).filter(r=>r.song_id);}
  function buildOptions(){
    const selected=$('baseSource').value;
    $('baseSource').replaceChildren(new Option('New song',''),...tracks().map(t=>new Option(`${t.title} · #${t.song_id} / ${t.variant_id}`,t.file)));$('baseSource').value=selected;
    $('writingAlbums').replaceChildren(...options.albums.map(value=>new Option(value,value)));
    const activeRoot=genre.value;
    genre.replaceChildren(new Option('Choose a genre root…',''),...options.clusters.map(value=>new Option(value,value)));
    genre.value=activeRoot;
    updateRoot();
    selectChoices($('captionSong'),tracks().filter(t=>t.variant_id==='1').map(t=>({value:t.song_id,label:t.title+' · #'+t.song_id})),{empty:'Unlinked · available for any song'});
    paintLabels();
  }
  $('baseSource').onchange=async()=>{
    const file=$('baseSource').value;source=null;baseRequest=null;$('baseSave').disabled=true;
    try{
      if(file){const loaded=await api('/writing/base?file='+encodeURIComponent(file));if($('baseSource').value!==file)return;source=loaded;}
      const metadata=source?.metadata||{},values=source?.values||{};
      $('baseTitle').value=values.title||metadata.song_name||'';$('baseLyrics').value=values.lyrics||'';
      $('baseVersionName').value=source?.version?.version_name||'';
      $('baseVersionNote').value=source?.version?.version_note||'';
      $('baseSaveVersion').hidden=!file;
      $('baseLanguage').value=Array.isArray(values.language)?values.language.join(', '):values.language||'en';
      $('baseLyrics').dispatchEvent(new Event('input',{bubbles:true}));
      for(const [id,name] of [['baseInspirationAuthor','inspiration_author'],['baseInspirationTrack','inspiration_track'],['baseAlbum','album_name'],['basePosition','album_position']])$(id).value=metadata[name]||'';
      paintLabels(source?.credits?.label||metadata.label||(file?'gbr':''),source?.credits?.artists||[]);
      $('baseSaveCredits').hidden=!file;
      $('baseSave').textContent=file?'Save as new variant':'Save new song';$('baseStatus').textContent=file?'The selected source is preserved. Saving creates the next variant.':'';
    }catch(error){$('baseStatus').textContent=error.message;toast(error.message);}finally{$('baseSave').disabled=!!file&&!source;}
  };
  function versionDetails(){return {version_name:$('baseVersionName').value,version_note:$('baseVersionNote').value};}
  $('baseSaveVersion').onclick=guard($('baseSaveVersion'),$('baseStatus'),async()=>{
    const file=$('baseSource').value;
    if(!source||source.file!==file)throw Error('Reload the selected track before saving');
    await api('/writing/base/version',{file,...versionDetails()});
    $('baseStatus').textContent='Version details saved.';
  });
  $('baseSave').onclick=guard($('baseSave'),$('baseStatus'),async()=>{
    if($('baseSource').value&&!source)throw new Error('Reload the selected track before saving');
    if(!$('baseLabel').value)throw new Error('Choose a label before saving');
    const request=baseRequest||{request_id:key(),file:$('baseSource').value,source_sha256:source?.sha256||'',title:$('baseTitle').value,lyrics:$('baseLyrics').value,preserve_case:true,language:$('baseLanguage').value,
      ...versionDetails(),label:$('baseLabel').value,artists:selectedArtists(),inspiration_author:$('baseInspirationAuthor').value,inspiration_track:$('baseInspirationTrack').value,album_name:$('baseAlbum').value,album_position:$('basePosition').value?Number($('basePosition').value):null};
    baseRequest=request;const result=await api('/writing/base',request);
    $('baseTitle').value=result.values.title;$('baseLyrics').value=result.values.lyrics;
    // Keep the request and saved result together; editing creates a new request.
    options=await api('/writing/authoring');buildOptions();await refreshDrafts();onPublished?.('track');
    $('baseStatus').textContent=`Saved #${result.publication.song_id} · variant ${result.publication.variant_id} · ${result.publication.target}`;toast('Song saved to Built and the catalogue.');
  });
  $('baseSaveCredits').onclick=guard($('baseSaveCredits'),$('baseStatus'),async()=>{
    if(!source||!$('baseLabel').value)throw Error('Choose a label for the selected song');
    source=await api('/writing/base/credits',{file:source.file,label:$('baseLabel').value,artists:selectedArtists()});
    onPublished?.('track');$('baseStatus').textContent='Credits saved.';toast('Credits saved.');
  });
  function fields(){return Object.fromEntries([...caption.querySelectorAll('[data-caption-field]')].map(node=>[node.dataset.captionField,node.value]));}
  function sections(){
    if($('captionSections').children.length)return;
    for(const section of options.sections){
      const panel=document.createElement('section');panel.className='generation-panel';const heading=document.createElement('h3');heading.textContent=section.name;panel.append(heading);
      for(const field of section.fields){
        if(field.key==='primary'){const title=document.createElement('h4');title.textContent='Instrument Lifecycle Description (Primary/Secondary Layering)';panel.append(title);}
        const group=document.createElement('div');group.className='caption-field';const label=document.createElement('label');label.textContent=field.label;
        const text=document.createElement('textarea');text.id='caption-'+field.key;text.rows=4;text.dataset.captionField=field.key;label.htmlFor=text.id;label.append(text);text.oninput=()=>{
          captionChanged();if(fillingCaption)return;
          $('captionLibraryText').value=replaceCaptionField($('captionLibraryText').value,field.key,text.value,options.sections,fields());
          if(loadedCaption)$('captionLibraryStatus').textContent='Unsaved caption changes.';
        };
        const references=document.createElement('div');references.className='caption-reference';
        const search=document.createElement('input');search.type='search';search.placeholder='Search reference examples';search.setAttribute('aria-label','Search '+field.label+' examples');
        const pick=document.createElement('select');pick.setAttribute('aria-label',field.label+' reference');pick.append(new Option('Load a reference…',''));
        let choices=[],serial=0,timer;
        resetReferences.push(()=>{serial++;clearTimeout(timer);choices=[];pick.replaceChildren(new Option('Load a reference…',''));});
        async function query(){if(!genre.value)return;const id=++serial;try{const result=await api('/writing/caption-examples?'+new URLSearchParams({field:field.key,cluster:genre.value,source:origin.value,q:search.value}));if(id!==serial)return;choices=result.examples;pick.replaceChildren(new Option(result.total?`Choose example (${result.total}${result.total>100?' · first 100':''})`:'No matching labelled examples',''),...choices.map((r,i)=>new Option(r.cluster+' / '+r.version+' · '+r.text.slice(0,90),String(i))));}catch(error){if(id===serial)pick.replaceChildren(new Option(error.message,''));}}
        search.oninput=()=>{clearTimeout(timer);timer=setTimeout(query,300);};pick.onfocus=()=>{if(!choices.length)query();};
        const auditions=document.createElement('div');auditions.className='caption-auditions';auditions.setAttribute('role','group');auditions.setAttribute('aria-label',field.label+' listening examples');let auditionRequest=0;
        text.addEventListener('input',()=>{auditionRequest++;for(const audio of auditions.querySelectorAll('audio'))audio.pause();auditions.replaceChildren();});
        pick.onchange=async()=>{if(pick.value==='')return;const chosen=choices[Number(pick.value)];text.value=chosen.text;text.dispatchEvent(new Event('input',{bubbles:true}));pick.value='';text.focus();const id=++auditionRequest;auditions.textContent='Finding recordings rated 4–5…';
          try{const result=await api('/writing/caption-auditions?field='+field.key+'&template_id='+encodeURIComponent(chosen.id));if(id!==auditionRequest)return;auditions.replaceChildren();const note=document.createElement('span');note.className='subtle small';note.textContent=result.recordings.length?'Recordings using this element · latest overall rating 4–5':'No available recordings rated 4–5 using this element.';auditions.append(note);
            for(const recording of result.recordings){const row=document.createElement('div');row.className='caption-audition-row';const title=document.createElement('span');title.textContent=recording.title+' · '+recording.score.toFixed(1)+'/5';const audio=document.createElement('audio');audio.controls=true;audio.preload='none';audio.src=recording.playback_url;audio.setAttribute('aria-label','Play '+recording.title);audio.onplay=()=>{for(const other of root.querySelectorAll('audio'))if(other!==audio)other.pause();};audio.onerror=()=>{title.textContent=recording.title+' · playback unavailable';};row.append(title,audio);auditions.append(row);}
          }catch(error){if(id===auditionRequest)auditions.textContent=error.message;}
        };
        references.append(search,pick);group.append(label,references,auditions);panel.append(group);
      }
      $('captionSections').append(panel);
    }
  }
  $('captionClear').onclick=()=>{++revisionSequence;captionLoading(false);loadedCaption=null;$('captionLibraryPick').value='';$('captionLibraryRevision').replaceChildren();$('captionLibrarySave').disabled=true;$('captionSaveRevision').hidden=true;$('captionSave').textContent='Save custom caption';for(const audio of caption.querySelectorAll('audio'))audio.pause();for(const node of caption.querySelectorAll('[data-caption-field],input')){node.value='';node.dispatchEvent(new Event('input'));}$('captionLibraryText').value='';$('captionLibraryStatus').textContent='';$('captionSong').value='';genre.value='';updateRoot();captionChanged();$('captionStatus').textContent='';paintLibrary();};
  $('captionSave').onclick=guard($('captionSave'),$('captionStatus'),async()=>{
    const request=captionRequest||{request_id:key(),cluster:$('captionCluster').value,version:$('captionVersion').value,song_id:$('captionSong').value,fields:fields()};captionRequest=request;
    const result=await api('/writing/captions',request);if(library.open)await loadLibrary();else libraryRows=null;options=await api('/writing/authoring');buildOptions();await refreshDrafts();onPublished?.('template');
    $('captionStatus').textContent='Saved custom caption: '+result.id+(request.song_id?' · linked to song #'+request.song_id:' · unlinked pool');toast('Custom caption saved.');
  });
  return {showSection,section:()=>root.dataset.writingSection||'lyrics',async open(){options=await api('/writing/authoring');buildOptions();sections();}};
}
