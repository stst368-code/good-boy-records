(() => {
  const tidy = value => String(value ?? '').normalize('NFC').trim().replace(/\s+/g, ' ');
  const titleKey = value => tidy(value).normalize('NFKC').toUpperCase().toLowerCase();
  function displayTitle(value) {
    const name = tidy(value);
    if (name !== name.toLowerCase() || name === name.toUpperCase()) return name;
    return name.replace(/(^|[^\p{L}\p{N}_'’])(\p{L})/gu, (_, prefix, letter) => prefix + letter.toUpperCase());
  }

  function groupTracks(tracks) {
    const roots = tracks.map((_, index) => index);
    function root(index) {
      while (roots[index] !== index) {
        roots[index] = roots[roots[index]];
        index = roots[index];
      }
      return index;
    }
    const aliases = new Map();
    tracks.forEach((track, index) => {
      // Older exports use a composition slug, newer releases use a song ID.
      // A case-equivalent title connects the two without changing either ID.
      const keys = [
        ['song', track.song_id?String(track.song_id):''],
        ['composition', titleKey(track.composition)],
        ['title', titleKey(track.group_title || track.displayTitle || track.title)],
      ];
      for (const [type, value] of keys) {
        if (!value) continue;
        const key = type + ':' + value;
        if (aliases.has(key)) roots[root(index)] = root(aliases.get(key));
        else aliases.set(key, index);
      }
    });
    const groups = new Map(), byIndex = [];
    tracks.forEach((track, index) => {
      const id = root(index);
      if (!groups.has(id)) {
        const title = displayTitle(track.group_title || track.displayTitle || track.title || track.composition || 'Untitled');
        groups.set(id, {key: titleKey(title) || String(index), title, allItems: []});
      }
      const group = groups.get(id);
      group.allItems.push({t: track, i: index});
      byIndex[index] = group;
    });
    return {groups: [...groups.values()], byIndex};
  }

  const COVER_WIDTH = 284;
  // Double the sleeve and its minimum centre spacing together.
  const PITCH = 464;
  const GOLDEN_ANGLE = Math.PI * (3 - Math.sqrt(5));

  function spaceCovers(nodes, anchor, exclusion) {
    const cells = new Map();
    const cell = value => Math.floor(value / PITCH);
    const key = (x, y) => x + ':' + y;
    function available(x, y) {
      if (Math.hypot(x - anchor.x, y - anchor.y) < exclusion) return false;
      const cx = cell(x), cy = cell(y);
      for (let dx = -1; dx <= 1; dx++) {
        for (let dy = -1; dy <= 1; dy++) {
          for (const node of cells.get(key(cx + dx, cy + dy)) || []) {
            if (Math.max(Math.abs(node.x - x), Math.abs(node.y - y)) < PITCH) return false;
          }
        }
      }
      return true;
    }
    for (const node of nodes) {
      const originX = node.baseX, originY = node.baseY, offset = node.seed1 * Math.PI * 2;
      let x = originX, y = originY, step = 0;
      // Look outward from the seeded location so covers remain in their genre neighbourhood.
      while (!available(x, y)) {
        step += 1;
        const radius = PITCH * .53 * Math.sqrt(step), angle = step * GOLDEN_ANGLE + offset;
        x = originX + radius * Math.cos(angle);
        y = originY + radius * Math.sin(angle);
      }
      node.x = node.baseX = x;
      node.y = node.baseY = y;
      const bucket = key(cell(x), cell(y));
      if (!cells.has(bucket)) cells.set(bucket, []);
      cells.get(bucket).push(node);
    }
  }

  function orbitCovers(genres, anchor, seed, {portrait = false} = {}) {
    const count = genres.reduce((sum, group) => sum + group.covers.length, 0);
    if (!count) return [];
    // Every cover gets arc space. Small genres keep a little breathing room
    // without taking the same sized territory as the busiest genres.
    const weights = genres.map(group => group.covers.length ? group.covers.length + 1.5 : 0);
    const total = weights.reduce((sum, weight) => sum + weight, 0);
    const extent = Math.max(1, Math.sqrt(count / 160));
    const nodes = [];
    const horizontal = portrait ? .82 : 1.17;
    const vertical = portrait ? 1.47 : .94;
    let start = -Math.PI * .58;
    genres.forEach((group, index) => {
      const width = 2 * Math.PI * weights[index] / total;
      const gap = Math.min(width * .12, .065);
      const phase = seed(group.key + '|radial');
      group.covers.forEach((node, slot) => {
        const u = (slot + .5 + (node.seed1 - .5) * .64) / group.covers.length;
        const band = (phase + slot * .61803398875 + node.seed2 * .13) % 1;
        const depth = .82 * band + .18 * seed(group.key + '|' + node.parent + '|' + node.child);
        const radius = 2450 + depth * 2800 * extent;
        const turn = start + gap + (width - 2 * gap) * u + (depth - .5) * .38;
        node.baseX = anchor.x + Math.cos(turn) * radius * horizontal;
        const dy = Math.sin(turn) * radius * vertical;
        // The portrait lyric panel sits below the cover, so leave a deeper lower arc.
        node.baseY = anchor.y + (portrait && dy > 0 ? dy * 1.38 : dy);
        nodes.push(node);
      });
      start += width;
    });
    spaceCovers(nodes, anchor, portrait ? 2020 : 2180);
    return nodes;
  }

  const coverSize = (zoom, width, height) => Math.min(COVER_WIDTH * zoom, Math.min(width, height) * .84, 720);
  const overlaps = (a, b, gap = 0) => a.x < b.x + b.width + gap && a.x + a.width + gap > b.x &&
    a.y < b.y + b.height + gap && a.y + a.height + gap > b.y;

  // Clear the featured sleeve and lyrics with a soft edge rather than blinking
  // covers in/out when their small ambient motion crosses an overlap boundary.
  function clearance(rect, reserved, buffer=24, fade=36) {
    let distance=Infinity;
    for(const box of reserved){
      const dx=Math.max(box.x-rect.x-rect.width,rect.x-box.x-box.width,0);
      const dy=Math.max(box.y-rect.y-rect.height,rect.y-box.y-box.height,0);
      distance=Math.min(distance,Math.hypot(dx,dy));
    }
    const t=Math.max(0,Math.min(1,(distance-buffer)/fade));
    return t*t*(3-2*t);
  }
  function openingIndex(tracks,previous,eligible=()=>true,random=Math.random){
    let pool=tracks.map((track,i)=>({track,i})).filter(({track})=>eligible(track));
    if(!pool.length)pool=tracks.map((track,i)=>({track,i}));
    if(pool.length>1&&pool.some(({track})=>track.id!==previous))pool=pool.filter(({track})=>track.id!==previous);
    return pool.length?pool[Math.min(pool.length-1,Math.floor(random()*pool.length))].i:0;
  }

  let previews;
  async function loadPreviews() {
    try {
      const response = await fetch('gallery-previews.json', {cache:'no-cache'});
      if (!response.ok) return false;
      const {tile, columns, images, version} = await response.json();
      if (!(tile > 0 && columns > 0 && images && /^[0-9a-f]{12}$/.test(version))) return false;
      const image = new Image();
      image.src = 'gallery-previews.webp?v=' + version;
      await image.decode();
      const rows = image.naturalHeight / tile;
      if (image.naturalWidth !== columns * tile || !Number.isInteger(rows)) return false;
      previews = {tile, columns, rows, images, image};
      return true;
    } catch {
      return false;
    }
  }

  function previewFor(src, showcaseRoot) {
    if (!previews || !showcaseRoot || !src.startsWith(showcaseRoot + '/')) return null;
    const {tile, columns, rows, images, image} = previews;
    const name = 'showcase/' + src.slice(showcaseRoot.length + 1);
    const slot = images[name];
    if (!Number.isInteger(slot) || slot < 0 || slot >= columns * rows) return null;
    return {image, tile, x:slot % columns, y:Math.floor(slot / columns), columns, rows};
  }

  function coverPlayback({sources, enabled, level}) {
    let hovered=null, pending=null, active=null;
    const voices=new Set();
    function discard(voice){
      cancelAnimationFrame(voice.frame);
      voice.audio.pause();
      voice.audio.removeAttribute('src');
      voice.audio.load();
      voices.delete(voice);
      if(active===voice)active=null;
    }
    function fade(voice,volume,ms,remove=false){
      cancelAnimationFrame(voice.frame);
      const started=performance.now(),initial=voice.audio.volume;
      function tick(now){
        const t=Math.min(1,(now-started)/ms);
        voice.audio.volume=initial+(volume-initial)*t;
        if(t<1)voice.frame=requestAnimationFrame(tick);
        else if(remove)discard(voice);
      }
      voice.frame=requestAnimationFrame(tick);
    }
    function stop(){
      clearTimeout(pending);
      pending=hovered=null;
      for(const voice of voices)discard(voice);
    }
    function hover(track){
      if(!enabled()){stop();return;}
      if(track===hovered)return;
      clearTimeout(pending);
      hovered=track;
      if(!track){for(const voice of voices)fade(voice,0,1000,true);return;}
      if(active?.track===track){fade(active,level(),150);return;}
      const crossing=voices.size>0;
      if(crossing)for(const voice of voices)fade(voice,0,150,true);
      pending=setTimeout(()=>{
        if(hovered!==track||!enabled())return;
        const urls=sources(track),audio=new Audio();
        if(!urls.length)return;
        const voice={track,audio,frame:0};
        const start=Math.max(0,Number(track.poi)||0);
        let candidate=0;
        voices.add(voice);
        audio.volume=0;
        audio.preload='auto';
        audio.onended=()=>discard(voice);
        audio.onerror=()=>{
          if(hovered===track&&enabled()&&++candidate<urls.length)audio.src=urls[candidate];
          else discard(voice);
        };
        audio.onloadedmetadata=()=>{
          if(hovered!==track||!enabled()){discard(voice);return;}
          audio.currentTime=Math.min(start,Math.max(0,audio.duration-.05));
          audio.play().then(()=>{
            if(!voices.has(voice)||hovered!==track||!enabled()){discard(voice);return;}
            active=voice;
            fade(voice,level(),crossing?150:250);
          }).catch(()=>discard(voice));
        };
        audio.src=urls[0];
      },crossing?0:150);
    }
    return {hover,stop};
  }

  window.GBRGallery = {titleKey, displayTitle, groupTracks, spaceCovers, orbitCovers, coverSize, coverWorldWidth:COVER_WIDTH, overlaps, clearance, openingIndex, loadPreviews, previewFor, coverPlayback};
})();
