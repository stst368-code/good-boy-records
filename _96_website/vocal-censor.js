(function(scope){
  const terms=new Set(scope.GBRCensorWords||[]);
  const token=text=>String(text||'').normalize('NFKC').toLowerCase().replace(/[^\p{L}]/gu,'');
  function flagged(word){
    if(word.censor_override==='never')return false;
    return word.censor_override==='always'||Boolean(word.censor)||terms.has(token(word.text));
  }
  function display(word,enabled,text=word.text){
    const value=String(text||'').replace(/[()[\]]/g,'');
    return enabled&&flagged(word)?value.replace(/\p{L}/gu,'#'):value;
  }
  function intervals(words){
    const ranges=words.filter(w=>!w.omitted&&flagged(w)&&Number.isFinite(Number(w.start))&&Number(w.end)>Number(w.start))
      .map(w=>[Math.max(0,Number(w.start)-.025),Number(w.end)+.035]).sort((a,b)=>a[0]-b[0]);
    const merged=[];for(const range of ranges){
      const previous=merged.at(-1);
      if(previous&&range[0]<=previous[1]+.01)previous[1]=Math.max(previous[1],range[1]);
      else merged.push(range);
    }return merged;
  }
  function connect({audio,context,source,output}){
    const clean=context.createGain(),beep=context.createGain(),tone=context.createOscillator();
    source.connect(clean);clean.connect(output);tone.frequency.value=880;tone.type='sine';tone.connect(beep);beep.connect(output);beep.gain.value=0;tone.start();
    let enabled=false,ranges=[],buffering=false;
    function schedule(event){
      if(event?.type==='waiting')buffering=true;
      if(['playing','seeked','pause','ended'].includes(event?.type))buffering=false;
      const now=context.currentTime,time=audio.currentTime||0,rate=Math.max(.01,audio.playbackRate||1);
      for(const param of [clean.gain,beep.gain])param.cancelScheduledValues(now);
      const active=enabled&&!buffering&&!audio.paused&&!audio.ended;
      const inside=active&&ranges.some(([a,b])=>a<=time&&time<b);
      const level=audio.muted?0:.13*Math.max(0,Math.min(1,audio.volume??1));
      clean.gain.setValueAtTime(inside?0:1,now);beep.gain.setValueAtTime(inside?level:0,now);
      if(!active)return;
      for(const [start,end] of ranges){
        if(end<=time)continue;
        const a=now+Math.max(0,start-time)/rate,b=now+(end-time)/rate,fade=Math.min(.004,(b-a)/4);
        if(start>time){
          clean.gain.setValueAtTime(1,Math.max(now,a-fade));clean.gain.linearRampToValueAtTime(0,a);
          beep.gain.setValueAtTime(0,Math.max(now,a-fade));beep.gain.linearRampToValueAtTime(level,a);
        }
        clean.gain.setValueAtTime(0,Math.max(a,b-fade));clean.gain.linearRampToValueAtTime(1,b);
        beep.gain.setValueAtTime(level,Math.max(a,b-fade));beep.gain.linearRampToValueAtTime(0,b);
      }
    }
    const events=['play','playing','pause','waiting','seeking','seeked','ratechange','ended','volumechange'];
    for(const event of events)audio.addEventListener(event,schedule);
    return {input:clean,setWords(words){ranges=intervals(words);schedule();},setEnabled(value){enabled=Boolean(value);schedule();},
      get enabled(){return enabled;},dispose(){for(const event of events)audio.removeEventListener(event,schedule);tone.stop();clean.disconnect();beep.disconnect();}};
  }
  scope.GBRCensor={flagged,display,intervals,connect};
})(globalThis);
