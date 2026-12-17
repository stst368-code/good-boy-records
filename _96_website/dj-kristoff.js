/* Genre-matched vocal drops use the song clock and the approved lyric timings. */
(() => {
  const key = value => String(value || '').normalize('NFKC').toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ').trim();
  const length = clip => Number(clip.seconds);
  const root = record => key(record?.genre?.parent_genre);
  const style = record => key(record?.genre?.child_genre);
  const words = value => Array.isArray(value) ? value : Array.isArray(value?.words) ? value.words : [];

  function gaps(lines, duration) {
    const spans = [];
    for (const line of lines) {
      // Public lyrics can contain a whole line, independent vocal lanes, or both.
      const times = [line, ...words(line), ...words(line.secondary), ...words(line.primary)];
      const valid = times.filter(word => !word.omitted && Number.isFinite(word.start) && Number.isFinite(word.end) && word.end > word.start);
      if (valid.length) spans.push([Math.max(0, Math.min(...valid.map(word => word.start)) - .12),
                                    Math.min(duration, Math.max(...valid.map(word => word.end)) + .12)]);
    }
    if (!spans.length) return [];
    spans.sort((a, b) => a[0] - b[0]);
    const free = [];
    let cursor = 0;
    for (const [start, end] of spans) {
      if (start > cursor) free.push([cursor, start]);
      cursor = Math.max(cursor, end);
    }
    if (cursor < duration) free.push([cursor, duration]);
    return free;
  }

  function plan(track, catalogue, seconds, lines, rate = 1) {
    seconds = Number.isFinite(seconds) && seconds > 0 ? seconds : 0;
    const genre = root(track);
    if (!genre || genre === 'unclassified') return [];
    const legacyStyle = track.genre?.cluster ? style(track) : '';
    const clips = catalogue.filter(clip => (root(clip) === genre || (legacyStyle && style(clip) === legacyStyle)) &&
                                           Number.isFinite(length(clip)) && length(clip) >= .02);
    if (!clips.length) return [];
    const ranked = [...clips].sort((a, b) => Number(style(b) === style(track)) - Number(style(a) === style(track)));
    const used = new Set();
    const order = () => [...ranked.filter(clip => !used.has(clip.id)), ...ranked.filter(clip => used.has(clip.id))];
    const available = seconds && Array.isArray(lines) ? gaps(lines, seconds) : [];
    const output = [];
    const boundary = Math.min(14, seconds / 3);
    const songLength = clip => length(clip) * rate;

    function fit(role, minimum, maximum, placement) {
      for (const clip of order()) {
        const options = available.flatMap(([left, right], index) => {
          const start = Math.max(minimum, left), end = Math.min(maximum, right);
          return end - start >= songLength(clip) + .18 ? [{index, start:placement(start, end, clip), end}] : [];
        }).sort((a, b) => role === 'closer' ? b.start - a.start : role === 'opener' ? a.start - b.start : Math.abs(a.start - (minimum + maximum) / 2) - Math.abs(b.start - (minimum + maximum) / 2));
        if (!options.length) continue;
        const {index, start, end} = options[0];
        const [left, right] = available[index];
        available.splice(index, 1, [left, start - .18], [start + songLength(clip) + .18, right]);
        used.add(clip.id);
        return {role, clip, at:start, end};
      }
      return null;
    }

    function bookend(role, fallback) {
      if (fallback) return fallback;
      const clip = order()[0];
      used.add(clip.id);
      return {role, clip, at:null};
    }

    output.push(bookend('opener', fit('opener', 0, boundary, start => start)));
    output.push(bookend('closer', fit('closer', seconds - boundary, seconds, (_, end, clip) => end - songLength(clip) - .18)));
    for (let target = 60; target + boundary < seconds; target += 60) {
      const drop = fit('drop', target - 16, target + 16, (start, end, clip) => Math.max(start, Math.min(target, end - songLength(clip) - .18)));
      if (drop) output.push({...drop, slot:target});
    }
    return output;
  }

  function player({audio, context, volume, duck, permitted, catalogueUrl}) {
    let enabled = false, track, timings = null, catalogue = [], loading, current = null;
    let ready = [], consumed = new Set(), generation = 0, previous = 0, finishing = false;
    const buffers = new Map();
    const url = new URL(catalogueUrl, location.href);
    function load() {
      if (!loading) loading = fetch(url, {cache:'no-cache',signal:AbortSignal.timeout?.(3500)}).then(async response => {
        if (!response.ok) throw Error(`Soundbites unavailable (${response.status})`);
        const data = await response.json();
        if (data.format !== 'gbr-soundbites-v1' || !Array.isArray(data.clips)) throw Error('Unknown soundbite catalogue');
        catalogue = data.clips.filter(clip => {
          if (!clip?.id || !clip.url || typeof clip.text !== 'string') return false;
          try { const asset = new URL(clip.url); return asset.origin === url.origin && asset.pathname.startsWith('/gbr/v2/soundbites/audio/'); }
          catch { return false; }
        });
        rebuild();
      }).catch(() => { loading = null; });
      return loading;
    }
    function rebuild() {
      if (!enabled || !track) return;
      ready = plan(track, catalogue.filter(permitted), Number(audio.duration) || Number(track.duration), timings, audio.playbackRate);
      for (const {clip} of ready) prepare(clip);
    }
    function prepare(clip) {
      const ac = context();
      if (!ac) return Promise.resolve(null);
      if (!buffers.has(clip.id)) {
        const work = fetch(clip.url,{signal:AbortSignal.timeout?.(5000)}).then(response => {
          if (!response.ok) throw Error('Vocal clip unavailable');
          return response.arrayBuffer();
        }).then(raw => ac.decodeAudioData(raw)).catch(() => { buffers.delete(clip.id); return null; });
        buffers.set(clip.id, work);
        if (buffers.size > 48) buffers.delete(buffers.keys().next().value);
      }
      return buffers.get(clip.id);
    }
    function stop() {
      if (!current) return;
      const {source, finish} = current;
      finish();
      try { source.stop(); } catch { /* already ended */ }
    }
    async function play(item, overSong) {
      if (!enabled || current || !permitted(item.clip)) return;
      const request = generation, ac = context();
      const buffer = await prepare(item.clip);
      if (!buffer || request !== generation || !enabled || !ac || current || !permitted(item.clip)) return;
      if (overSong && (audio.paused || audio.seeking || audio.currentTime > item.at + .65 ||
                      audio.currentTime + buffer.duration * audio.playbackRate > item.end)) return;
      const source = ac.createBufferSource(), level = ac.createGain();
      source.buffer = buffer;
      level.gain.value = volume() * .78;
      source.connect(level); level.connect(ac.destination);
      if (overSong) duck(true);
      await new Promise(resolve => {
        const finish = () => {
          if (current?.source !== source) return;
          current = null;
          source.disconnect(); level.disconnect();
          if (overSong) duck(false);
          resolve();
        };
        current = {source, level, finish, end:overSong ? item.end : null, until:ac.currentTime+buffer.duration};
        source.onended = finish;
        try { source.start(); } catch { finish(); }
      });
    }
    function tick() {
      const time = audio.currentTime;
      if (!enabled || audio.paused || audio.seeking) return;
      for (const item of ready) {
        if (item.at === null || consumed.has(item.slot ?? item.role) || item.at > time || item.at < Math.min(previous, time) - .12) continue;
        consumed.add(item.slot ?? item.role);
        void play(item, true);
      }
      previous = time;
    }
    function sourceChanged(value) {
      ++generation;
      stop();
      track = value; timings = null; consumed = new Set(); ready = []; previous = 0; finishing = false;
      if (enabled) { rebuild(); void load(); }
    }
    audio.addEventListener('loadedmetadata', rebuild);
    audio.addEventListener('timeupdate', tick);
    audio.addEventListener('playing', tick);
    audio.addEventListener('pause', stop);
    audio.addEventListener('ratechange', () => {
      if (current?.end != null && audio.currentTime + (current.until - context().currentTime) * audio.playbackRate > current.end) stop();
      rebuild();
    });
    function suspend() { ++generation; finishing = false; stop(); }
    audio.addEventListener('seeking', () => { suspend(); previous = audio.currentTime; });
    audio.addEventListener('volumechange', () => { if (current) current.level.gain.value = volume() * .78; });
    return {
      sourceChanged,
      suspend,
      lyrics(forTrack, lines) { if (track === forTrack) { timings = lines; rebuild(); } },
      set(value) { enabled = !!value; if (enabled) { rebuild(); void load(); } else suspend(); },
      censorChanged() { stop(); rebuild(); },
      async start(playSong) {
        if (finishing) return;
        if (!enabled || audio.currentTime > .15 || consumed.has('opener')) return playSong();
        const request = generation;
        finishing = true;
        try {
          await Promise.race([load(), new Promise(resolve => setTimeout(resolve, 1000))]);
          if (request !== generation) return;
          rebuild();
          const item = ready.find(item => item.role === 'opener' && item.at === null);
          if (item) {
            consumed.add('opener');
            await play(item, false);
          }
        } finally {
          if (request === generation) finishing = false;
        }
        if (request === generation) return playSong();
      },
      async ended(next) {
        const request = generation;
        const item = ready.find(item => item.role === 'closer');
        if (enabled && item && !consumed.has('closer')) {
          consumed.add('closer');
          await play(item, false);
        }
        if (request === generation) next();
      },
    };
  }

  globalThis.GBRKristoff = {plan, player};
})();
