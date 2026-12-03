(function(scope){
  const mode=value=>value===true?'profanity':['none','profanity','corporate'].includes(value)?value:'none';
  function tokens(value){
    value=String(value??'').normalize('NFKC').toLowerCase().replace(/[’‘]/g,"'");
    const out=[];let word='';const chars=Array.from(value);
    for(let i=0;i<chars.length;i++){
      const c=chars[i];if(/[\p{L}\p{M}\p{N}]/u.test(c))word+=c;
      else if(c==="'"&&word&&i+1<chars.length&&/[\p{L}\p{M}\p{N}]/u.test(chars[i+1]))continue;
      else{if(word)out.push(word);word='';}
    }if(word)out.push(word);return out;
  }
  const normalise=value=>tokens(value).join(' ');
  function legacy(){return {version:3,revision:'legacy',entries:[...(scope.GBRCensorWords||[]).map(term=>({id:'legacy:'+term,term,normalised:normalise(term),enabled:true,modes:['profanity','corporate']})),...[...(scope.GBRCensorCorporate?.words||[]),...(scope.GBRCensorCorporate?.phrases||[])].map(term=>({id:'legacy:'+term,term,normalised:normalise(term),enabled:true,modes:['corporate']}))]};}
  function compile(data){
    if(!Array.isArray(data?.entries)||data.entries.length>20000)throw Error('Invalid censorship dictionary');
    const index={profanity:new Map(),corporate:new Map()},byId=new Map();
    for(const entry of data.entries){
      const ts=tokens(entry.term);if(!ts.length||ts.length>12||typeof entry.id!=='string')throw Error('Invalid dictionary entry');
      byId.set(entry.id,entry);if(!entry.enabled)continue;
      const modes=new Set(entry.modes||[]);if(modes.has('profanity'))modes.add('corporate');
      for(const setting of modes){if(!index[setting])continue;let node=index[setting];for(const t of ts){if(!node.has(t))node.set(t,new Map());node=node.get(t);}if(!node.has(''))node.set('',[]);node.get('').push(entry.id);}
    }
    function analyse(words,setting='profanity'){
      setting=mode(setting);if(setting==='none')return {matched:[],matches:[]};
      const matched=new Set(),matches=[];
      for(const backing of [false,true]){
        const stream=[];
        words.forEach((word,i)=>{
          const lane=word.vocal_override?Boolean(word.backing):['primary','secondary'].includes(word.vocal_lane)?word.vocal_lane==='secondary':Boolean(word.backing);
          if(lane!==backing)return;if(word.omitted){stream.push([null,i]);return;}
          for(const t of tokens(word.text))stream.push([t,i]);
          if(/[.!?。！？][)\]"'’”]*$/.test(word.text))stream.push([null,i]);
        });
        for(let start=0;start<stream.length;start++){
          let node=index[setting],indices=[],previous=stream[start][1];
          for(let j=start;j<Math.min(stream.length,start+12);j++){
            const [t,i]=stream[j];if(!node.has(t))break;
            const a=words[previous].end,b=words[i].start;
            if(i!==previous&&typeof a==='number'&&typeof b==='number'&&b-a>1)break;
            node=node.get(t);previous=i;if(!indices.includes(i))indices.push(i);
            if(node.has('')){
              const chosen=indices.filter(i=>words[i].censor_override!=='never');
              if(chosen.length){chosen.forEach(i=>matched.add(i));for(const id of node.get(''))matches.push({entry_id:id,indices:[...indices],masked_indices:chosen,phrase:byId.get(id).term});}
            }
          }
        }
      }
      words.forEach((word,i)=>{if(!word.omitted&&word.censor_override==='always'){matched.add(i);matches.push({entry_id:null,indices:[i],masked_indices:[i],phrase:'Track override'});}});
      return {matched:[...matched].sort((a,b)=>a-b),matches};
    }
    return {analyse,byId,data};
  }
  let engine=compile(scope.GBRCensorDictionary||legacy()),generation=0;
  function configure(data){const next=compile(data);engine=next;generation++;return data.revision;}
  const analyse=(words,setting)=>engine.analyse(words,setting);
  function flags(words,setting='profanity'){return new Set(analyse(words,setting).matched.map(i=>words[i]));}
  const flagged=(word,setting='profanity')=>flags([word],setting).has(word);
  function display(word,setting,text=word.text,matched=null){
    const value=String(text||'').replace(/[()[\],.，。]/g,'');
    return mode(setting)!=='none'&&(matched?matched.has(word):flagged(word,setting))?value.replace(/\p{L}/gu,'#'):value;
  }
  function intervals(words,setting='profanity'){
    const marked=flags(words,setting);
    const ranges=words.filter(w=>marked.has(w)&&!w.omitted&&typeof w.start==='number'&&typeof w.end==='number'&&w.end>w.start)
      .map(w=>[Math.max(0,w.start-.025),w.end+.035]).sort((a,b)=>a[0]-b[0]);
    const merged=[];for(const range of ranges){const previous=merged.at(-1);if(previous&&range[0]<=previous[1]+.01)previous[1]=Math.max(previous[1],range[1]);else merged.push(range);}return merged;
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
  scope.GBRCensor={mode,tokens,normalise,compile,configure,analyse,flagged,flags,display,intervals,connect,
    get revision(){return engine.data.revision+':'+generation;},get entries(){return engine.byId;}};
})(globalThis);
