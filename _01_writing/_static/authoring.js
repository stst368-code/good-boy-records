import {captionDesigner} from './caption-designer.js';
import {catalogueTable} from '/static/catalogue-table.js';
import {lyricEditor} from './lyric-editor.js';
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
  let options=null,source=null,baseRequest=null;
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
  const designer=captionDesigner(caption,{api,toast,onPublished,refreshDrafts});
  for(const node of base.querySelectorAll('input,textarea'))node.addEventListener('input',changed);
  function guard(button,status,fn){return async()=>{button.disabled=true;status.textContent='Saving…';try{await fn();}catch(error){status.textContent=error.message;toast(error.message);}finally{button.disabled=false;}};}
  function key(){return crypto.randomUUID().replaceAll('-','');}
  function tracks(){return (options?.tracks||[]).filter(r=>r.song_id);}
  function buildOptions(){
    const selected=$('baseSource').value;
    $('baseSource').replaceChildren(new Option('New song',''),...tracks().map(t=>new Option(`${t.title} · #${t.song_id} / ${t.variant_id}`,t.file)));$('baseSource').value=selected;
    $('writingAlbums').replaceChildren(...options.albums.map(value=>new Option(value,value)));
    designer.configure(options);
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
  return {showSection,openCaption:designer.open,section:()=>root.dataset.writingSection||'lyrics',
    async open(){options=await api('/writing/authoring');buildOptions();}};
}
