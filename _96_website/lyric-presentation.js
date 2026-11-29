/* Timed display gaps share one deterministic policy across playback and seeks. */
(function(scope){
  function gapOpacity(time,end,next){
    if(time<end)return 1;
    const gap=next-end;if(!(gap>0))return 0;
    const reserve=gap<=1 ? .02 : gap>=2 ? .1 : .02+(gap-1)*.08;
    return Math.max(0,Math.min(1,1-(time-end)/(gap*(1-reserve))));
  }
  function timeline(lines){
    let depth=0;for(const line of lines)for(const word of line.words||[]){const text=String(word.text||'');if(word.backing===undefined)word.backing=depth>0||text.includes('(');depth=Math.max(0,depth+(text.match(/\(/g)||[]).length-(text.match(/\)/g)||[]).length);}
    return lines.flatMap((line,li)=>(line.words||[]).map((word,wi)=>({line:li,word:wi,start:Number(word.start),end:Number(word.end)}))).filter(w=>Number.isFinite(w.start)&&Number.isFinite(w.end)&&w.end>w.start).sort((a,b)=>a.start-b.start||a.end-b.end);
  }
  function frame(items,time,duration){
    let low=0,high=items.length;
    while(low<high){const mid=(low+high)>>>1;if(items[mid].start<=time)low=mid+1;else high=mid;}
    const previous=items[low-1],next=items[low];
    if(!previous)return {line:next?.line??-1,word:-1,opacity:0};
    if(time<previous.end)return {line:previous.line,word:previous.word,opacity:1};
    const until=next?.start??Math.min(previous.end+.35,Number(duration)>previous.end?Number(duration):previous.end+.35);
    return {line:previous.line,word:-1,opacity:gapOpacity(time,previous.end,until)};
  }
  scope.GBRLyrics={gapOpacity,timeline,frame};
})(globalThis);
