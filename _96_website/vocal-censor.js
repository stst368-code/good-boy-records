(function(scope){
  const terms=new Set(scope.GBRCensorWords||[]);
  const token=text=>String(text||'').normalize('NFKC').toLowerCase().replace(/[^\p{L}]/gu,'');
  const corporate=new Set((scope.GBRCensorCorporate?.words||[]).map(token));
  const phrases=(scope.GBRCensorCorporate?.phrases||[]).map(s=>s.split(/\s+/).map(token));
  const mode=value=>value===true?'profanity':['none','profanity','corporate'].includes(value)?value:'none';
  function flagged(word,setting='profanity'){
    setting=mode(setting);if(setting==='none')return false;
    if(word.censor_override==='never')return false;
    return word.censor_override==='always'||Boolean(word.censor)||terms.has(token(word.text))||setting==='corporate'&&corporate.has(token(word.text));
  }
  function flags(words,setting='profanity'){
    setting=mode(setting);const result=new Set(words.filter(w=>!w.omitted&&flagged(w,setting)));
    if(setting!=='corporate')return result;
    for(const backing of [false,true]){
      const lane=words.filter(w=>Boolean(w.backing||w.vocal_lane==='secondary')===backing)
        .map((word,index)=>({word,index})).sort((a,b)=>(Number(a.word.start)||0)-(Number(b.word.start)||0)||a.index-b.index).map(w=>w.word);
      for(let i=0;i<lane.length;i++)for(const phrase of phrases){
        const sequence=lane.slice(i,i+phrase.length);
        if(sequence.length!==phrase.length||!sequence.every((w,j)=>!w.omitted&&token(w.text)===phrase[j]&&(!j||!Number.isFinite(Number(w.start))||!Number.isFinite(Number(sequence[j-1].end))||Number(w.start)-Number(sequence[j-1].end)<=1)))continue;
        for(const word of sequence)if(word.censor_override!=='never')result.add(word);
      }
    }
    return result;
  }
  function display(word,setting,text=word.text,matched=null){
    const value=String(text||'').replace(/[()[\],.，。]/g,'');
    return mode(setting)!=='none'&&(matched?matched.has(word):flagged(word,setting))?value.replace(/\p{L}/gu,'#'):value;
  }
  function intervals(words,setting='profanity'){
    const marked=flags(words,setting);
    const ranges=words.filter(w=>marked.has(w)&&Number.isFinite(Number(w.start))&&Number(w.end)>Number(w.start))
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
    let setting='none',words=[],ranges=[],buffering=false;
    function schedule(event){
      if(event?.type==='waiting')buffering=true;
      if(['playing','seeked','pause','ended'].includes(event?.type))buffering=false;
      const now=context.currentTime,time=audio.currentTime||0,rate=Math.max(.01,audio.playbackRate||1);
      for(const param of [clean.gain,beep.gain])param.cancelScheduledValues(now);
      const active=setting!=='none'&&!buffering&&!audio.paused&&!audio.ended;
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
    const setMode=value=>{setting=mode(value);ranges=intervals(words,setting);schedule();};
    return {input:clean,setWords(value){words=value;ranges=intervals(words,setting);schedule();},setMode,setEnabled(value){setMode(Boolean(value));},
      get enabled(){return setting!=='none';},get mode(){return setting;},dispose(){for(const event of events)audio.removeEventListener(event,schedule);tone.stop();clean.disconnect();beep.disconnect();}};
  }
  scope.GBRCensor={mode,flagged,flags,display,intervals,connect};
})(globalThis);
