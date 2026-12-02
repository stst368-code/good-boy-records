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
  scope.GBRLyrics={gapOpacity,timeline,frame,lanes};
})(globalThis);
