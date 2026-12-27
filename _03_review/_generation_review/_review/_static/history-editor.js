import {action, mountHistory, node, pauseHistory} from '/shared/history/history-board.js';

const ENDPOINT = '/releases/history';
const LIMIT = 16 * 1024 ** 2;
const KINDS = {note: 'Note', image: 'Image or graph', audio: 'Audio clip', comparison: 'Audio comparison', link: 'Link'};
const MEDIA = {note: 0, image: 1, audio: 1, comparison: 2, link: 1};
const id = () => 'h-' + crypto.randomUUID();

function source(item, index) {
  while (item.media.length <= index) item.media.push({label: '', url: ''});
  return item.media[index];
}

function select(choices, value) {
  const input = node('select');
  input.append(...choices.map(([key, label]) => new Option(label, key)));
  input.value = value;
  return input;
}

function input(type, value, options = {}) {
  const control = node(type === 'textarea' ? 'textarea' : 'input');
  if (type !== 'textarea') control.type = type;
  Object.assign(control, {value, ...options});
  return control;
}

function field(name, control, change) {
  const label = node('label');
  label.append(node('span', name), control);
  if (change) control.onchange = () => change(control.value);
  return label;
}

function loadStyle() {
  if (document.getElementById('historyStyles')) return;
  const stylesheet = node('link');
  Object.assign(stylesheet, {id: 'historyStyles', rel: 'stylesheet', href: '/shared/history/history.css'});
  document.head.append(stylesheet);
}

export function initHistoryEditor(root, api, preferences=null) {
  loadStyle();
  root.classList.add('history-editor');
  const status = node('p', undefined, 'history-editor-status');
  status.setAttribute('role', 'status');
  const toolbar = node('div', undefined, 'history-editor-toolbar');
  const controls = node('div', undefined, 'history-editor-controls');
  const workspace = node('div', undefined, 'history-editor-workspace');
  const tabletop = node('div', undefined, 'history-board');
  const inspector = node('section', undefined, 'history-inspector');
  inspector.setAttribute('aria-label', 'History editing controls');
  const publicLink = node('a', 'Open live history');
  publicLink.target = '_blank';
  publicLink.rel = 'noreferrer';
  let current, selected = preferences?.read().selected||'', group = preferences?.read().group||'', dirty = false, preview = false, busy = false, restore = false;

  function mark(message = 'Unsaved changes') {
    dirty = true;
    status.textContent = message;
    buttons();
  }

  async function run(work) {
    if (busy) return;
    busy = true;
    buttons();
    try {
      await work();
    } catch (error) {
      status.textContent = error.message;
    } finally {
      busy = false;
      buttons();
    }
  }

  async function load(published = false) {
    if (dirty && !window.confirm('Replace the unsaved changes in this editor?')) return;
    status.textContent = 'Opening history…';
    const result = await api(ENDPOINT + (published ? '?published=true' : ''));
    current = result;
    if(!current.board.items.some(item=>item.id===selected))selected='';
    if(!current.board.groups.some(item=>item.id===group))group='';
    dirty = restore = published;
    preview = false;
    status.textContent = published ? 'Public board loaded into the editor. Save it to replace the draft.' :
      current.revision ? 'Draft loaded' : 'Make changes and save a draft';
    render();
  }

  const save = action('Save draft', () => run(async () => {
    const {revision, base_revision, board} = current;
    current = await api(ENDPOINT, {revision, base_revision, board, restore_published: restore});
    dirty = restore = false;
    status.textContent = 'Draft saved';
    render();
  }));
  const publish = action('Publish history', () => run(async () => {
    current = await api(ENDPOINT + '/publish', {revision: current.revision});
    status.textContent = 'History published';
    render();
  }));
  const previewButton = action('Preview', () => {
    preview = !preview;
    delete tabletop.dataset.layout;
    render();
  });
  const addGroup = action('Add milestone', () => {
    const milestone = {id: id(), title: 'New milestone', date: ''};
    current.board.groups.push(milestone);
    group = milestone.id;
    selected = '';
    mark();
    render();
    inspector.querySelector('[data-milestone-title]')?.focus();
  });
  const addCard = action('Add card', () => {
    const last = current.board.items.find(item => item.id === selected) || current.board.items.find(item => item.group === group);
    const x = last ? Math.min(10000, last.x + last.width + 20) : 35;
    const y = last?.y || 36;
    const item = {id: id(), group, kind: 'note', title: 'New card', text: '', x, y, width: 345, height: 230, layer: 0, media: []};
    current.board.items.push(item);
    selected = item.id;
    mark();
    render();
    const card = tabletop.querySelector('.history-card-selected');
    const clip = tabletop.querySelector('.history-viewport');
    if (card && clip) {
      const target = card.getBoundingClientRect(), frame = clip.getBoundingClientRect();
      if (target.right > frame.right || target.left < frame.left || target.bottom > frame.bottom || target.top < frame.top) {
        clip.scrollBy({left: target.left - frame.left - 20, top: target.top - frame.top - 20});
      }
    }
    inspector.querySelector('[data-card-title]')?.focus({preventScroll: true});
  });
  const reload = action('Reload draft', () => run(() => load()));
  const latest = action('Load public board', () => run(() => load(true)));

  function buttons() {
    addGroup.disabled = busy || !current || preview || current.board.groups.length >= 32;
    addCard.disabled = busy || !current || preview || current.board.items.length >= 120;
    save.disabled = busy || !current || !dirty && Boolean(current.revision);
    publish.disabled = busy || !current?.revision || dirty;
    reload.disabled = latest.disabled = busy;
    previewButton.disabled = busy || !current;
    previewButton.textContent = preview ? 'Back to editor' : 'Preview';
    previewButton.setAttribute('aria-pressed', String(preview));
  }

  function finishChange(message) {
    mark(message);
    renderTabletop();
  }

  async function upload(file, item, index) {
    if (!file) return;
    if (file.size > LIMIT) throw Error('Choose a history attachment up to 16 MiB');
    status.textContent = 'Uploading attachment…';
    const response = await fetch('/api' + ENDPOINT + '/assets', {method: 'POST',
      headers: {'Content-Type': 'application/octet-stream', 'X-GBR-Request': '1'}, body: file});
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw Error(result.detail || 'The attachment could not be uploaded');
    const media = source(item, index);
    media.url = result.url;
    if (!media.label) media.label = file.name.replace(/\.[^.]+$/, '').slice(0, 120);
    mark('Attachment uploaded to the draft. Save to keep it on this card.');
    render();
  }

  function selectCard(cardId) {
    selected = cardId;
    group = current.board.items.find(item => item.id === selected)?.group || '';
    if(!dirty)preferences?.write({selected,group});
    renderInspector();
  }

  function renderTabletop() {
    const sources = {site: current.site, showcase: current.showcase, assets: location.origin + '/api' + ENDPOINT + '/assets/'};
    mountHistory(tabletop, current.board, {sources, edit: !preview, selected, onSelect: selectCard,
      onGeometry: item => {
        selected = item.id;
        mark();
        renderInspector();
      }
    });
  }

  function appendMedia(item, form) {
    for (let index = 0; index < MEDIA[item.kind]; index++) {
      const get = () => source(item, index);
      const media = node('fieldset');
      media.append(node('legend', item.kind === 'comparison' ? 'Clip ' + (index + 1) : KINDS[item.kind]));
      const label = item.kind === 'image' ? 'Image description' : 'Label';
      media.append(field(label, input('text', item.media[index]?.label || '', {maxLength: 120}), value => {
        get().label = value;
        finishChange();
      }));
      media.append(field('URL', input('text', item.media[index]?.url || '', {maxLength: 2000}), value => {
        get().url = value.trim();
        finishChange();
      }));
      if (item.kind !== 'link') {
        const picker = input('file', '', {accept: item.kind === 'image' ? 'image/png,image/jpeg,image/webp' : 'audio/mpeg,audio/ogg,audio/wav,audio/flac,.flac'});
        picker.onchange = () => run(() => upload(picker.files[0], item, index));
        media.append(field('Upload file', picker));
      }
      form.append(media);
    }
  }

  function renderInspector() {
    const board = current.board;
    const item = board.items.find(card => card.id === selected);
    const milestone = board.groups.find(entry => entry.id === group);
    const groupChoices = [['', 'No milestone'], ...board.groups.map(entry => [entry.id, entry.title])];
    inspector.replaceChildren();
    const title = input('text', board.title, {maxLength: 120});
    inspector.append(field('Page title', title, value => { board.title = value; mark(); }));
    inspector.append(field('Milestone', select(groupChoices, group), value => {
      group = value;
      if (item) {
        item.group = value;
        finishChange();
      }
      renderInspector();
    }));
    if (milestone) {
      const name = input('text', milestone.title, {maxLength: 120});
      name.dataset.milestoneTitle = '';
      inspector.append(field('Milestone title', name, value => { milestone.title = value; mark(); render(); }));
      inspector.append(field('Date', input('date', milestone.date), value => { milestone.date = value; finishChange(); }));
      inspector.append(action('Remove milestone', () => {
        board.groups = board.groups.filter(entry => entry !== milestone);
        for (const card of board.items) if (card.group === milestone.id) card.group = '';
        group = '';
        mark();
        render();
      }));
    }

    inspector.append(field('Card', select([['', 'Choose a card'], ...board.items.map(card => [card.id, card.title])], selected), cardId => {
      selectCard(cardId);
      renderTabletop();
    }));
    if (!item) return;
    const form = node('div', undefined, 'history-card-form');
    const name = input('text', item.title, {maxLength: 120});
    name.dataset.cardTitle = '';
    form.append(field('Title', name, value => { item.title = value; mark(); render(); }));
    form.append(field('Text', input('textarea', item.text, {maxLength: 5000, rows: 4}), value => {
      item.text = value;
      finishChange();
    }));
    form.append(field('Type', select(Object.entries(KINDS), item.kind), value => {
      item.kind = value;
      item.media = [];
      mark();
      render();
    }));
    appendMedia(item, form);
    const geometry = node('div', undefined, 'history-geometry');
    const dimensions = [['x', 'Left', 0, 10000], ['y', 'Top', 0, 10000],
      ['width', 'Width', 210, 1100], ['height', 'Height', 140, 1100], ['layer', 'Layer', 0, 1000]];
    for (const [key, label, min, max] of dimensions) {
      const control = input('number', item[key], {min, max, step: 1});
      geometry.append(field(label, control, value => {
        item[key] = Math.min(max, Math.max(min, Math.round(Number(value) || 0)));
        control.value = item[key];
        finishChange();
      }));
    }
    form.append(geometry, action('Remove card', () => {
      board.items = board.items.filter(card => card !== item);
      selected = '';
      mark();
      render();
    }));
    inspector.append(form);
  }

  function render() {
    inspector.hidden = preview;
    workspace.classList.toggle('history-preview', preview);
    controls.hidden = preview;
    publicLink.href = current.public_url;
    renderTabletop();
    if (!preview) renderInspector();
    buttons();
  }

  toolbar.append(save, previewButton, publish, reload, latest, publicLink);
  controls.append(addGroup, addCard);
  workspace.append(tabletop, inspector);
  root.replaceChildren(toolbar, status, controls, workspace);
  buttons();

  return {
    open: () => current ? Promise.resolve() : run(() => load()),
    close: () => {if(!root.hidden&&!dirty)preferences?.write({selected,group});pauseHistory(tabletop);}
  };
}
