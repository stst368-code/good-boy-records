/* Add approved R2 releases without rebuilding the legacy catalogue or share IDs. */
window.GBRloadReleases=async function(base,{hidden=false,room=null,requireLive=false}={}){
  const selected=room||(hidden?'hidden':'public');hidden=selected!=='public';
  const source=room?window.GBRlibrary?.catalogueUrl(selected):hidden?window.GBR_HIDDEN_CATALOGUE:window.GBR_RELEASE_CATALOGUE;
  if(!source){if(requireLive)throw Error('Live release catalogue is not configured');return base;}
  try{
    const response=await fetch(source,{cache:'no-store',signal:AbortSignal.timeout(5000)});
    if(!response.ok){if(requireLive)throw Error('Live release catalogue is unavailable');return base;}
    const data=await response.json();
    if(data.format!==(selected==='public'?'gbr-public-releases-v1':selected==='hidden'?'gbr-hidden-releases-v1':'gbr-room-releases-v1')||!Array.isArray(data.tracks))throw Error('Invalid release catalogue');
    const safeUrl=value=>{if(value==null)return true;try{const u=new URL(value);return u.protocol==='https:'&&!u.username&&!u.password;}catch{return false;}};
    const ids=new Set();
    const saved=await base;
    const original=Array.isArray(saved)?{tracks:saved}:saved||{tracks:[]};
    const validId=value=>typeof value==='string'&&/^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,199}$/.test(value);
    for(const track of data.tracks){
      if(!track||!validId(track.id)||!(track.id.startsWith('gbr-')||track.legacy_id===track.id&&/^[a-zA-Z0-9]{8}$/.test(track.shareToken||''))||ids.has(track.id)||typeof track.displayTitle!=='string'||
         !track.audio?.sources?.mp3||![track.audio.sources.mp3,track.audio.sources.flac,track.artwork_url,track.lyrics_url,track.playback_url].every(safeUrl))throw Error('Invalid public release');
      const layers=track.artwork_layers;
      if(layers&&!['background','middle','foreground'].every(role=>typeof layers[role]==='string'&&safeUrl(layers[role])))delete track.artwork_layers;
      ids.add(track.id);
    }
    if(data.withdrawn!==undefined&&(!Array.isArray(data.withdrawn)||!data.withdrawn.every(validId)))throw Error('Invalid withdrawal list');
    const withdrawn=new Set(data.withdrawn||[]);
    const hiddenIds=new Set(hidden?[]:data.tracks.filter(track=>track.visibility&&track.visibility!=='public').map(track=>track.id));
    const tracks=new Map((original.tracks||[]).filter(track=>!withdrawn.has(track.id)&&!hiddenIds.has(track.id)&&(!track.visibility||track.visibility===selected)).map(track=>[track.id,track]));
    for(const track of data.tracks)if(!withdrawn.has(track.id)&&(!track.visibility||track.visibility===selected))tracks.set(track.id,track);
    return {...original,tracks:[...tracks.values()],trackCount:tracks.size};
  }catch(error){if(requireLive)throw error;console.warn('New releases unavailable; using the saved catalogue.',error.message);return base;}
};
