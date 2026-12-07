const node = (tag, text) => {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  return element;
};
const active = task => ['waiting', 'queued', 'running'].includes(task?.status);
const recordPath = id => `/capture/recordings/${encodeURIComponent(id)}`;

export function initCapture({api, current, pauseMain, audioUrl}) {
  const get = id => document.getElementById(`capture${id}`);
  const dialog = get('Dialog'), recordings = get('Recordings'), details = get('Details');
  const clips = get('Clips'), player = get('Audio'), message = get('Message');
  let rows = [], selected = null, timer, revision = 0, busy = false;

  function clearPlayer() {
    player.pause();
    player.removeAttribute('src');
    player.load();
    player.hidden = true;
  }

  function action(work) {
    return async event => {
      event?.preventDefault();
      if (busy) return;
      busy = true;
      dialog.setAttribute('aria-busy', 'true');
      message.textContent = '';
      try { await work(event); }
      catch (error) { message.textContent = error.message; }
      finally { busy = false; dialog.removeAttribute('aria-busy'); }
    };
  }

  function button(label, work) {
    const control = node('button', label);
    control.type = 'button';
    control.className = 'quiet-button';
    control.onclick = action(work);
    return control;
  }

  function clipCard(row, gid, total) {
    const card = node('article');
    card.className = 'capture-clip';
    const title = node('strong', row.text);
    const state = node('small', [row.section, `${row.matched_words}/${row.word_count} words matched`, row.state].filter(Boolean).join(' · '));
    const controls = node('div'); controls.className = 'capture-actions';
    const locked = ['uploaded', 'uploading'].includes(row.state);
    const number = (label, value) => {
      const field = node('label', label), input = node('input');
      Object.assign(input, {type:'number', min:'0', max:String(total), step:'any', required:true, value:String(value), disabled:locked});
      field.append(input); controls.append(field);
      return input;
    };
    const start = number('Start (s)', row.start), end = number('End (s)', row.end);
    const path = `${recordPath(gid)}/clips/${encodeURIComponent(row.id)}`;
    const trim = () => {
      if (!start.checkValidity() || !end.checkValidity() || end.valueAsNumber - start.valueAsNumber < .02) {
        throw Error('Choose a valid start and end at least 20 milliseconds apart.');
      }
      return {start:start.valueAsNumber, end:end.valueAsNumber};
    };
    controls.append(button('Audition', async () => {
      const query = new URLSearchParams(trim());
      pauseMain();
      player.src = audioUrl ? await audioUrl(gid, row.id, trim()) : `/api${path}/audio?${query}`;
      player.hidden = false;
      try { await player.play(); }
      catch (error) { if (error.name !== 'AbortError') throw Error('The vocal preview could not play. Check that the desktop still has the recording.'); }
    }));
    if (!locked) {
      const save = next => async () => {
        const saved = await api(path, {...trim(), version:row.version, state:next});
        if (selected?.generation_id !== gid) return;
        selected.clips = selected.clips.map(value => value.id === row.id ? saved : value);
        card.replaceWith(clipCard(saved, gid, total));
        paintDetails();
      };
      controls.append(button('Save trim', save(row.state)), button('Approve', save('approved')), button('Reject', save('rejected')));
    }
    card.append(title, state, controls);
    return card;
  }

  function paintDetails() {
    details.replaceChildren();
    if (!selected) return;
    const {task, genre, generation_id:gid} = selected;
    const description = [genre.parent_genre, genre.child_genre, task?.error || task?.message || task?.status].filter(Boolean).join(' · ');
    details.append(node('p', description));
    if (!active(task) && task?.status !== 'done') {
      details.append(button(task ? 'Retry vocal separation' : 'Separate vocals', async () => {
        await api(`${recordPath(gid)}/process`, {cpu:get('Cpu').checked});
        await refresh(gid);
      }));
    }
    if (task?.status === 'done' && !selected.clips.length) details.append(node('p', 'No lyric lines had usable timing anchors.'));
    const pending = selected.clips.filter(clip => ['approved', 'uploading'].includes(clip.state));
    if (pending.length) details.append(button(`Upload ${pending.length} approved to DJ Kristoff`, async () => {
      message.textContent = 'Uploading approved vocal clips…';
      try { await api(`${recordPath(gid)}/upload`, {}); }
      finally { await select(gid); }
      message.textContent = 'Approved clips are available to DJ Kristoff.';
    }));
  }

  async function select(gid) {
    const request = ++revision;
    const row = gid ? await api(recordPath(gid)) : null;
    if (request !== revision || !dialog.open) return;
    if (selected?.generation_id !== gid) clearPlayer();
    selected = row;
    paintDetails();
    clips.replaceChildren(...(row?.clips || []).map(clip => clipCard(clip, gid, row.duration)));
  }

  async function refresh(gid = recordings.value) {
    rows = await api('/capture/recordings');
    if (!dialog.open) return;
    const desired = rows.some(row => row.generation_id === gid) ? gid : rows[0]?.generation_id;
    recordings.replaceChildren(...rows.map(row => new Option(
      `${row.original_filename || row.title}${row.task ? ` · ${row.task.status}` : ''}`, row.generation_id)));
    recordings.value = desired || '';
    recordings.disabled = !rows.length;
    get('Queue').disabled = !rows.some(row => !row.task || ['failed','interrupted'].includes(row.task.status));
    const latest = rows.find(row => row.generation_id === desired);
    if (desired !== selected?.generation_id || active(selected?.task) || latest?.task?.status !== selected?.task?.status) await select(desired);
  }

  get('Button').onclick = action(async () => {
    get('Flag').disabled = !current();
    dialog.showModal();
    await refresh();
    clearInterval(timer);
    timer = setInterval(() => {
      if (!busy && dialog.open && rows.some(row => active(row.task))) refresh().catch(error => { message.textContent = error.message; });
    }, 2000);
  });
  dialog.addEventListener('close', () => { clearInterval(timer); ++revision; selected = null; clearPlayer(); });
  recordings.onchange = action(() => select(recordings.value));
  get('Import').onsubmit = action(async event => {
    const result = await api('/capture/bookmarks', {title:new FormData(event.target).get('title')});
    await refresh();
    message.textContent = result.added ? `Flagged ${result.added} bookmarked take${result.added === 1 ? '' : 's'}.` : 'No new bookmarked takes for this song.';
  });
  get('Flag').onclick = action(async () => {
    const gid = current();
    if (gid) { await api(recordPath(gid), {}); await refresh(gid); }
  });
  get('Queue').onclick = action(async () => {
    const pending = rows.filter(row => !row.task || ['failed','interrupted'].includes(row.task.status));
    let queued = 0;
    const errors = [];
    for (const row of pending) {
      try { await api(`${recordPath(row.generation_id)}/process`, {cpu:get('Cpu').checked}); queued++; }
      catch (error) { errors.push(error.message); }
    }
    await refresh();
    message.textContent = `Queued ${queued} of ${pending.length} takes.${errors.length ? ' ' + errors[0] : ''}`;
  });
}
