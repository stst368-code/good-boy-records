"""Integrate the editable process guide without routing into the legacy map."""
from pathlib import Path
import sys

STYLE = '''<style id="gbr-making-style">
#gbrMaking{position:fixed;z-index:2200;display:none;background:rgba(11,16,14,.94);border:1px solid #706047;border-radius:10px;box-shadow:0 14px 60px #0009;backdrop-filter:blur(16px);overflow:hidden}
body.gbr-making-open #gbrMaking{display:flex;flex-direction:column}
.gbr-making-bar{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:9px 14px;border-bottom:1px solid #3e4136;background:#171c16;color:#e0d3ba;font:14px system-ui}
.gbr-making-bar small{margin-left:10px;color:#a6ae9d;font-size:11px}
#gbrMakingClose{background:#282b22;color:#f0dcc0;border:1px solid #6d614b;border-radius:5px;padding:6px 10px;cursor:pointer;font:12px system-ui}
#gbrMaking iframe{display:block;flex:1;min-height:0;width:100%;height:100%;border:0;background:#0b100e}
body.gbr-making-open #playingCoverViewport{visibility:hidden!important}
#knowledgeButton{white-space:nowrap!important}
@media(max-width:600px){.gbr-making-bar{padding:7px 9px}.gbr-making-bar small{display:none}}
</style>'''
VIEW = '''<section id="gbrMaking" role="region" aria-label="How it’s made" aria-hidden="true"><header class="gbr-making-bar"><span>How it’s made<small>Explore the Studio · keep listening</small></span><button id="gbrMakingClose" type="button" aria-label="Close How it’s made">Close ×</button></header><iframe title="How it’s made" loading="lazy" data-src="how-its-made/?embedded=1"></iframe></section>
<script id="gbr-making-bridge">
(()=>{const button=document.getElementById('knowledgeButton'),view=document.getElementById('gbrMaking');if(!button||!view)return;
const frame=view.querySelector('iframe'),analytics=document.getElementById('gbrAnalyticsButton'),close=document.getElementById('gbrMakingClose');
function position(){
  if(!document.body.classList.contains('gbr-making-open'))return;
  const stage=document.getElementById('stage').getBoundingClientRect(),nav=document.getElementById('utilityNav').getBoundingClientRect(),rack=document.querySelector('.hardware').getBoundingClientRect();
  const mobile=window.GBRDisplay?.mobile,atTop=nav.top<stage.top+stage.height*.5;
  const top=atTop?Math.max(stage.top+8,nav.bottom+8):stage.top+70;
  let bottom=stage.bottom-10;
  if(mobile){if(!document.body.classList.contains('rack-collapsed'))bottom=Math.min(bottom,rack.top-8);if(!atTop)bottom=Math.min(bottom,nav.top-8);}
  Object.assign(view.style,{left:(stage.left+10)+'px',top:top+'px',width:Math.max(200,stage.width-20)+'px',height:Math.max(120,bottom-top)+'px'});
}
function hide(){document.body.classList.remove('gbr-making-open');view.setAttribute('aria-hidden','true');button.setAttribute('aria-expanded','false');button.classList.remove('active');if(frame.contentDocument)frame.contentDocument.querySelectorAll('audio,video').forEach(p=>p.pause());button.focus();}
function show(){if(document.body.classList.contains('gbr-observatory-open'))analytics?.click();if(document.body.classList.contains('panel-open'))document.getElementById('panelClose')?.click();if(!frame.hasAttribute('src'))frame.src=frame.dataset.src;document.body.classList.add('gbr-making-open');view.setAttribute('aria-hidden','false');button.setAttribute('aria-expanded','true');button.classList.add('active');position();close.focus();}
button.setAttribute('aria-controls','gbrMaking');button.setAttribute('aria-expanded','false');close.onclick=hide;
button.addEventListener('click',e=>{e.preventDefault();e.stopImmediatePropagation();document.body.classList.contains('gbr-making-open')?hide():show();},true);
window.addEventListener('resize',position);new ResizeObserver(position).observe(document.getElementById('stage'));
new MutationObserver(()=>{position();setTimeout(position,350);}).observe(document.body,{attributes:true,attributeFilter:['class']});
window.addEventListener('message',e=>{if(e.origin!==location.origin||e.source!==frame.contentWindow)return;if(e.data?.type==='gbr:close-making')hide();else if(e.data?.type==='gbr:open-analytics'){hide();analytics?.click();}});
document.addEventListener('keydown',e=>{if(e.ctrlKey||e.metaKey||e.altKey||e.target.closest('input,textarea,select,[contenteditable=true]'))return;if(e.key.toLowerCase()==='k'){e.preventDefault();e.stopImmediatePropagation();document.body.classList.contains('gbr-making-open')?hide():show();}else if(e.key==='Escape'&&document.body.classList.contains('gbr-making-open')){e.stopImmediatePropagation();hide();}},true);
})();
</script>'''

for filename in sys.argv[1:]:
    path = Path(filename)
    html = path.read_text(encoding='utf-8')
    if 'id="gbrMaking"' in html:
        continue
    if 'id="knowledgeButton"' not in html:
        raise ValueError('Player is missing How it’s made navigation')
    html = html.replace('</head>', STYLE+'\n</head>', 1).replace('</body>', VIEW+'\n</body>', 1)
    path.write_text(html, encoding='utf-8')
