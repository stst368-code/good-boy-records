/* Timed display gaps share one deterministic policy across playback and seeks. */
(function(scope){
  function gapOpacity(time,end,next){
    if(time<end)return 1;
    const gap=next-end;if(!(gap>0))return 0;
    if(gap<1)return 1;
    const reserve=gap<=1 ? .02 : gap>=2 ? .1 : .02+(gap-1)*.08;
    return Math.max(0,Math.min(1,1-(time-end)/(gap*(1-reserve))));
  }
  function timeline(lines){
    let depth=0;for(const line of lines)for(const word of line.words||[]){const text=String(word.text||'');if(word.backing===undefined)word.backing=depth>0||text.includes('(');depth=Math.max(0,depth+(text.match(/\(/g)||[]).length-(text.match(/\)/g)||[]).length);}
    return lines.flatMap((line,li)=>(line.words||[]).map((word,wi)=>({line:li,word:wi,start:Number(word.start),end:Number(word.end),displayEnd:line.display_end}))).filter(w=>Number.isFinite(w.start)&&Number.isFinite(w.end)&&w.end>w.start).sort((a,b)=>a.start-b.start||a.end-b.end);
  }
  function lanes(lines){
    const result={primary:[],secondary:[]};let depth=0;
    for(const line of lines){
      const split={primary:[],secondary:[]};
      for(const original of line.words||[]){
        const word={...original},text=String(word.text||'');
        const inferred=depth>0||/[([]/.test(text);
        depth=Math.max(0,depth+(text.match(/[([]/g)||[]).length-(text.match(/[)\]]/g)||[]).length);
        const backing=word.vocal_override?Boolean(word.backing):['primary','secondary'].includes(word.vocal_lane)?word.vocal_lane==='secondary':Boolean(word.backing||inferred||line.vocal_lane==='secondary');
        word.backing=backing;word.vocal_lane=backing?'secondary':'primary';split[word.vocal_lane].push(word);
      }
      for(const lane of ['primary','secondary']){
        let chunk=[];
        const flush=()=>{if(chunk.length)result[lane].push({...line,words:chunk,text:chunk.map(w=>w.text).join(' ')});chunk=[];};
        for(const word of split[lane]){chunk.push(word);if(/[,.!?，。！？][)\]"'’”]*$/.test(word.text))flush();}flush();
      }
    }
    const bounds=line=>{
      const timed=(line.words||[]).filter(w=>Number.isFinite(Number(w.start))&&Number(w.end)>Number(w.start));
      return {start:Math.min(...timed.map(w=>Number(w.start))),end:Math.max(...timed.map(w=>Number(w.end)))};
    };
    const lead=result.primary.map(bounds).sort((a,b)=>a.start-b.start);
    const backing=result.secondary.map(line=>({line,...bounds(line)})).sort((a,b)=>a.start-b.start);
    backing.forEach((entry,i)=>{
      const following=lead.find(line=>line.start>entry.start+.001);
      entry.line.display_end=Math.min(backing[i+1]?.start??Infinity,following?.end??entry.end+1.1);
    });
    return Object.fromEntries(Object.entries(result).map(([lane,lines])=>[lane,{lines,items:timeline(lines)}]));
  }
  function frame(items,time,duration){
    let low=0,high=items.length;
    while(low<high){const mid=(low+high)>>>1;if(items[mid].start<=time)low=mid+1;else high=mid;}
    const previous=items[low-1],next=items[low];
    if(!previous)return {line:next?.line??-1,word:-1,opacity:0};
    if(Number.isFinite(previous.displayEnd)&&time>=previous.displayEnd)return {line:previous.line,word:-1,opacity:0};
    if(time<previous.end)return {line:previous.line,word:previous.word,opacity:1};
    const until=Math.min(next?.start??previous.end+1.1,previous.displayEnd??Infinity);
    return {line:previous.line,word:-1,opacity:gapOpacity(time,previous.end,until)};
  }
  function fontFor(raw){
    raw=String(raw||'').toLowerCase();
    if(/metal|hardcore|punk|rock|grunge|industrial/.test(raw))return 'heavy';
    if(/hip.?hop|rap|trap|grime|drill|g.?funk|electro|electronic|techno|house|synth|phonk|jungle|garage/.test(raw))return 'modern';
    if(/jazz|soul|r.?b|funk|crooner|gospel|blues/.test(raw))return 'soul';
    if(/country|folk|bluegrass|americana|western|acoustic|singer.?songwriter|reggae|ska|samba|bossa|latin|mariachi|flamenco|tropical/.test(raw))return 'roots';
    if(/classical|orchestral|opera|operatic|choral|choir|showtune|musical|baroque|romantic/.test(raw))return 'classical';
    if(/pop|disco|dance|club|city.?pop|hyper.?pop/.test(raw))return 'pop';
    return 'default';
  }
  function geometry(width,height){
    const landscape=width>height&&width<=1180&&height<=600,mobile=width<=900||landscape;
    const scale=mobile?1:Math.max(1,Math.min(2.5,width/1920,height/1080));
    const lead=landscape?76:mobile?62:72*scale,backing=landscape?44:mobile?32:34*scale,gap=mobile?8:12*scale;
    const dockHeight=landscape?103:mobile?205:0;
    const cover=landscape?Math.min(276,Math.round(height*.56)):mobile?Math.max(96,Math.min(252,height-76-dockHeight-lead-backing-gap-12)):450*scale;
    const lyricWidth=landscape?Math.max(140,Math.min(700,width-cover-18-32)):mobile?Math.min(width-32,Math.max(cover,width*.9)):cover;
    return {scale,lead,backing,gap,cover,dockHeight,lyricWidth,layout:landscape?'landscape':mobile?'portrait':'desktop'};
  }
  // The player and Studio share the actual DOM renderer, not an imitation.
  function visualParts(word){
    const parts=word.parts;
    return Array.isArray(parts)&&parts.length&&parts.map(p=>p.text).join('')===word.text&&parts.every(p=>Number.isFinite(Number(p.start))&&Number.isFinite(Number(p.end))&&p.end>p.start)
      ?parts:[{text:word.text,start:0,end:1,emphasis:100}];
  }
  function partVisual(part,time,start,end,contrast=1){
    const span=end-start;
    if(!Number.isFinite(span)||span<=0)return {progress:0,brightness:1};
    const a=start+span*Number(part.start),b=start+span*Number(part.end),length=b-a;
    const clamp=x=>Math.max(0,Math.min(1,x));
    const smooth=x=>{x=clamp(x);return x*x*(3-2*x);};
    const progress=clamp((time-a)/length);
    const envelope=time<a?0:time<b?smooth((time-a)/Math.min(.08,length*.4)):1-smooth((time-b)/.16);
    const emphasis=clamp(Number(part.emphasis??100)/200)*2;
    return {progress,brightness:Math.max(0,1+(emphasis-1)*contrast*envelope)};
  }
  function createRenderer(root){
    root.classList.add('gbr-lyric-view');root.dataset.gbrLyrics='';
    let source=null,mask=null;const frames={},empty=[];
    function fit(){
      for(const row of root.querySelectorAll('.lyric-row')){
        if(row.hidden)continue;
        const cur=row.querySelector('.karaoke-current');if(!cur)continue;
        const style=getComputedStyle(row),key=[row.clientWidth,row.clientHeight,style.fontFamily,style.fontSize,style.fontWeight].join(':');
        if(cur._fit?.key!==key){
          const base=parseFloat(style.fontSize)||24,height=Math.max(1,row.clientHeight-parseFloat(style.paddingTop||0)-parseFloat(style.paddingBottom||0));
          let low=base*.72,high=base;cur.style.setProperty('--lyric-fit-font',base+'px');cur.style.transform='none';cur.style.setProperty('--lyric-shift','none');
          if(cur.scrollHeight>height+.5){
            for(let i=0;i<7;i++){const size=(low+high)/2;cur.style.setProperty('--lyric-fit-font',size+'px');if(cur.scrollHeight<=height+.5)low=size;else high=size;}
            cur.style.setProperty('--lyric-fit-font',low+'px');
          }
          const lineHeight=parseFloat(getComputedStyle(cur).lineHeight)||base*1.2;
          cur._fit={key,height,lineHeight,pageHeight:Math.max(1,Math.floor((height+.5)/lineHeight))*lineHeight,word:null};
        }
        const current=cur.querySelector('.word.current'),word=current?.dataset.word??'',f=cur._fit;
        if(!current||f.word===word)continue;f.word=word;
        const page=Math.floor((current.offsetTop+f.lineHeight*.15)/f.pageHeight),shift=Math.min(Math.max(0,cur.scrollHeight-f.height),page*f.pageHeight);
        cur.style.transform='translate3d(0,'+(-shift)+'px,0)';cur.style.setProperty('--lyric-shift',cur.style.transform);
      }
    }
    function render(data,time,duration,{mode='none',visible={},contrast=1,censor=scope.GBRCensor,force=false}={}){
      const revision=censor?.revision||censor?.data?.revision||'';
      if(source!==data||mask?.mode!==mode||mask?.revision!==revision){
        source=data;const words=Object.values(data).flatMap(lane=>lane.lines.flatMap(line=>line.words||[]));
        mask={mode,revision,flags:censor?.flags?censor.flags(words,mode):new Set((censor?.analyse(words,mode).matched||[]).map(i=>words[i]))};force=true;
      }
      if(!root.querySelector('.lyric-row')){
        root.replaceChildren();
        for(const lane of ['primary','secondary']){const row=document.createElement('div');row.className='lyric-row '+lane;row.dataset.vocalLane=lane;row.setAttribute('aria-label',lane==='primary'?'Lead vocals':'Backing vocals');root.append(row);}force=true;
      }
      for(const lane of ['primary','secondary']){
        const data=source[lane],state=frame(data.items,time,duration),row=root.querySelector('[data-vocal-lane="'+lane+'"]');
        const words=data.lines[state.line]?.words||empty,key=state.line+':'+mode;
        row.hidden=visible[lane]===false;
        if(force||frames[lane]?.key!==key||frames[lane]?.words!==words){
          const current=document.createElement('span');current.className='karaoke-current';
          words.forEach((word,i)=>{
            const span=document.createElement('span');span.className='word future';span.dataset.word=String(i);
            const parts=visualParts(word);
            if(parts===word.parts)span.dataset.parts='true';
            parts.forEach((part,j)=>{const piece=document.createElement('span');piece.className='word-part';piece.dataset.part=String(j);piece.textContent=scope.GBRCensor.display(word,mode,part.text,mask.flags);span.append(piece);});
            current.append(span);if(i<words.length-1)current.append(' ');
          });
          row.replaceChildren(current);frames[lane]={key,words};
        }
        row.style.opacity=String(data.items.length&&!row.hidden?state.opacity:0);
        row.querySelectorAll('.word').forEach((span,i)=>{
          const word=words[i];span.className='word '+(i===state.word?'current':time>=Number(word.end)?'past':'future');
          const parts=visualParts(word);
          span.querySelectorAll('.word-part').forEach(piece=>{const part=parts[Number(piece.dataset.part)],{progress,brightness}=partVisual(part,time,Number(word.start),Number(word.end),contrast);
            piece.style.setProperty('--part-progress',(100*progress)+'%');
            piece.style.setProperty('--part-brightness',brightness.toFixed(3));
            piece.style.setProperty('--part-glow',Math.max(0,(brightness-1)*5).toFixed(2)+'px');});
        });
      }
      fit();
    }
    document.fonts?.addEventListener('loadingdone',()=>{for(const cur of root.querySelectorAll('.karaoke-current'))delete cur._fit;fit();});
    return {render,fit};
  }
  scope.GBRLyrics={gapOpacity,timeline,frame,lanes,fontFor,geometry,visualParts,partVisual,createRenderer};
})(globalThis);
