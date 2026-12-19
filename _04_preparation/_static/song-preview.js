import '/api/preparation/lyric-assets/lyric-presentation.js';
import {dictionaryEngine} from '/static/censorship-client.js';

export function createSongPreview({host,getWords,getTime,getDuration,getMetadata,getContrast=()=>1}){
 if(!document.getElementById('gbrSharedLyricStyle')){
  const style=document.createElement('link');style.id='gbrSharedLyricStyle';style.rel='stylesheet';style.href='/api/preparation/lyric-assets/lyric-view.css';document.head.append(style);
 }
 const section=document.createElement('section');section.className='song-site-preview';section.setAttribute('aria-label','Website lyric preview');
 section.innerHTML='<header><span>Website lyric preview</span><label>Text censor<select id="songPreviewCensor"><option value="none">None</option><option value="profanity">Profanity</option><option value="corporate">Corporate</option></select></label></header><div id="songLyricPreview" class="lyrics" aria-label="Live website lyrics"></div>';
 host.querySelector('.song-canvas-wrap').before(section);
 const root=section.querySelector('#songLyricPreview'),renderer=GBRLyrics.createRenderer(root);
 let previous=null,appearance='',lanes=GBRLyrics.lanes([]);const visible={primary:true,secondary:true};
 function update(){
  const projection=getWords();
  if(projection!==previous){
   previous=projection;const groups=new Map();for(const word of projection){if(!groups.has(word.line))groups.set(word.line,[]);groups.get(word.line).push(word);}
   lanes=GBRLyrics.lanes([...groups.values()].map(words=>({words})));
  }
  const meta=getMetadata()||{},genre=meta.preview_genre||meta.genre||{},color=genre.child_colour||'#c4aa82';
  const font=GBRLyrics.fontFor([genre.cluster,genre.parent_genre,genre.child_genre,meta.cluster,meta.style].filter(Boolean).join(' ')),key=[font,color,innerWidth,innerHeight,section.clientWidth,section.clientHeight].join(':');
  if(key!==appearance){
   appearance=key;root.dataset.lyricFont=font;
   if(/^#[0-9a-f]{6}$/i.test(color))root.style.setProperty('--accent-rgb',[1,3,5].map(n=>parseInt(color.slice(n,n+2),16)).join(','));
   const style=getComputedStyle(section),px=value=>parseFloat(value)||0;
   const height=section.clientHeight-px(style.paddingTop)-px(style.paddingBottom)
    -section.querySelector('header').offsetHeight-px(style.rowGap);
   const lead=Math.max(28,Math.floor(height*.63)),backing=Math.max(20,Math.floor(height-lead));
   root.style.width='100%';
   root.style.setProperty('--lead-row-height',lead+'px');
   root.style.setProperty('--backing-row-height',backing+'px');
   root.style.setProperty('--studio-lead-size',Math.min(38,Math.max(21,(lead-8)/1.2))+'px');
   root.style.setProperty('--studio-backing-size',Math.min(25,Math.max(15,(backing-7)/1.2))+'px');
  }
  if(!globalThis.GBRCensor)return;
  renderer.render(lanes,getTime(),getDuration(),{mode:section.querySelector('select').value,visible,contrast:getContrast(),censor:dictionaryEngine()||globalThis.GBRCensor});
 }
 section.querySelector('select').onchange=update;
 const wrap=host.querySelector('.song-canvas-wrap');
 for(const [lane,name,top] of [['primary','Primary',120],['secondary','Secondary',196]]){
  const label=document.createElement('label');label.className='song-lane-preview';label.style.top=(top+3)/360*100+'%';
  label.innerHTML='<input id="songPreview'+(lane==='primary'?'Lead':'Backing')+'" type="checkbox" checked aria-label="Preview '+name.toLowerCase()+' vocals"><span>'+name+'<small>Preview</small></span>';
  label.title='Show '+name.toLowerCase()+' lyrics in the website preview. Timings and audio are unchanged.';
  label.querySelector('input').onchange=event=>{visible[lane]=event.target.checked;update();};wrap.append(label);
 }
 const resize=new ResizeObserver(update);resize.observe(section);update();
 return {section,update,visible,layout({height,lead,backing}){for(const [id,top] of [['songPreviewLead',lead],['songPreviewBacking',backing]])host.querySelector('#'+id).closest('label').style.top=(top+3)/height*100+'%';}};
}
