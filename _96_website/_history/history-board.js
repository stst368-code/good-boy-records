export function node(tag, text, style) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (style) element.className = style;
  return element;
}

export function action(text, click, style) {
  const button = node('button', text, style);
  button.type = 'button';
  button.onclick = click;
  return button;
}

export function historyURL(reference, sources) {
  try {
    const colon = reference.indexOf(':');
    const prefix = reference.slice(0, colon);
    const target = reference.slice(colon + 1);
    if (prefix === 'asset') {
      if (!/^[a-f0-9]{64}\.(png|jpg|webp|mp3|wav|flac|ogg)$/.test(target)) return null;
      return new URL(target, sources.assets).href;
    }
    if (prefix === 'site' || prefix === 'showcase') {
      const root = new URL(sources[prefix]);
      const url = new URL(target, root);
      return url.origin === root.origin && url.pathname.startsWith(root.pathname) ? url.href : null;
    }
    const url = new URL(reference);
    if (url.protocol === 'https:' && !url.username && !url.password) return url.href;
  } catch {}
  return null;
}

function mediaLink(label, url) {
  const link = node('a', label);
  link.href = url;
  link.target = '_blank';
  link.rel = 'noreferrer';
  return link;
}

function position(card, item) {
  Object.assign(card.style, {
    left: item.x + 'px', top: item.y + 'px', width: item.width + 'px',
    height: item.height + 'px', zIndex: String(item.layer)
  });
}

function drag(handle, card, item, resize, changed, select) {
  handle.onpointerdown = event => {
    if (event.button !== 0) return;
    event.preventDefault();
    select(item.id);
    handle.focus({preventScroll: true});
    const start = {x: event.clientX, y: event.clientY, item: {...item}};
    const scale = card.getBoundingClientRect().width / item.width || 1;
    const clamp = (value, min, max) => Math.min(max, Math.max(min, Math.round(value)));
    handle.setPointerCapture(event.pointerId);
    handle.onpointermove = move => {
      const dx = (move.clientX - start.x) / scale;
      const dy = (move.clientY - start.y) / scale;
      if (resize) {
        item.width = clamp(start.item.width + dx, 210, 1100);
        item.height = clamp(start.item.height + dy, 140, 1100);
      } else {
        item.x = clamp(start.item.x + dx, 0, 10000);
        item.y = clamp(start.item.y + dy, 0, 10000);
      }
      position(card, item);
    };
    handle.onlostpointercapture = () => {
      handle.onpointermove = null;
      if (item.x !== start.item.x || item.y !== start.item.y ||
          item.width !== start.item.width || item.height !== start.item.height) changed(item);
    };
  };
}

function renderCard(item, group, options) {
  const {viewport, sources, edit, select, changed} = options;
  const card = node('article', undefined, 'history-card history-card-' + item.kind);
  card.dataset.card = item.id;
  position(card, item);
  const heading = node(edit ? 'h3' : 'h2', item.title);
  if (edit) {
    const grip = action('Move', () => select(item.id), 'history-grip');
    grip.setAttribute('aria-label', 'Select or move ' + item.title);
    heading.append(grip);
    const resize = action('↘', () => select(item.id), 'history-resize');
    resize.setAttribute('aria-label', 'Resize ' + item.title);
    drag(grip, card, item, false, changed, select);
    drag(resize, card, item, true, changed, select);
    card.append(resize);
  }
  const content = node('div', undefined, 'history-card-content');
  if (group) content.append(node('small', group.title, 'history-card-milestone'));
  content.append(heading);
  if (item.text) content.append(node('p', item.text));
  for (const [index, source] of item.media.entries()) {
    const url = historyURL(source.url, sources);
    if (!url) continue;
    const label = source.label || item.title + (item.media.length > 1 ? ' ' + (index + 1) : '');
    if (item.kind === 'link') {
      content.append(mediaLink(label, url));
    } else if (item.kind === 'image') {
      const image = node('img');
      image.alt = label;
      image.loading = 'lazy';
      image.referrerPolicy = 'no-referrer';
      image.addEventListener('error', () => image.replaceWith(mediaLink(label, url)), {once: true});
      image.src = url;
      content.append(image);
    } else {
      const audio = node('audio');
      audio.controls = true;
      audio.preload = 'none';
      audio.src = url;
      audio.setAttribute('aria-label', label);
      audio.onplay = () => {
        for (const other of viewport.querySelectorAll('audio')) if (other !== audio) other.pause();
      };
      audio.addEventListener('error', () => audio.replaceWith(mediaLink('Open audio · ' + label, url)), {once: true});
      const player = node('div', undefined, 'history-audio');
      player.append(node('span', label), audio);
      content.append(player);
    }
  }
  card.append(content);
  return card;
}

export function pauseHistory(root) {
  for (const audio of root.querySelectorAll('audio')) audio.pause();
}

export function mountHistory(root, board, options) {
  const previous = root.querySelector('.history-viewport');
  const scroll = {x: previous?.scrollLeft || 0, y: previous?.scrollTop || 0};
  pauseHistory(root);
  const toolbar = node('div', undefined, 'history-board-toolbar');
  const viewport = node('div', undefined, 'history-viewport');
  viewport.tabIndex = 0;
  viewport.setAttribute('aria-label', 'History ' + (options.edit ? 'layout editor' : 'tabletop'));
  const tabletop = node('div', undefined, 'history-tabletop');
  const chapters = node('nav', undefined, 'history-milestones');
  chapters.setAttribute('aria-label', 'Milestones');
  const range = node('input');
  range.type = 'range';
  range.min = '45';
  range.max = '125';
  range.step = '5';
  range.value = root.dataset.zoom || '100';
  const zoom = node('label', undefined, 'history-zoom');
  const scale = node('output');
  zoom.append(node('span', 'Zoom'), range, scale);
  const zoomBoard = () => {
    tabletop.style.zoom = String(Number(range.value) / 100);
    root.dataset.zoom = range.value;
    scale.textContent = range.value + '%';
  };
  range.oninput = zoomBoard;
  const byOrder = (a, b) => Math.floor(a.y / 150) - Math.floor(b.y / 150) || a.x - b.x || a.y - b.y;
  const ordered = [...board.items].sort(byOrder);
  const inGroup = group => ordered.filter(item => item.group === group.id);
  let list = !options.edit && (root.dataset.layout ? root.dataset.layout === 'list' : matchMedia('(max-width: 640px)').matches);
  const view = action('', () => { list = !list; render(); });
  const select = id => {
    for (const card of tabletop.querySelectorAll('[data-card]')) card.classList.toggle('history-card-selected', card.dataset.card === id);
    options.onSelect?.(id);
  };
  const sizing = () => {
    tabletop.style.setProperty('--table-width', Math.max(720, ...board.items.map(item => item.x + item.width + 40)) + 'px');
    tabletop.style.setProperty('--table-height', Math.max(430, ...board.items.map(item => item.y + item.height + 38)) + 'px');
  };
  const changed = item => {
    sizing();
    options.onGeometry?.(item);
  };

  function render() {
    root.dataset.layout = list ? 'list' : 'table';
    viewport.classList.toggle('history-reading', list);
    view.textContent = list ? 'View tabletop' : 'Read as list';
    zoom.hidden = list;
    chapters.replaceChildren();
    tabletop.replaceChildren();
    sizing();
    if (list) tabletop.style.zoom = '1';
    else zoomBoard();
    const configuration = {...options, viewport, select, changed};
    const add = (item, group, container) => container.append(renderCard(item, group, configuration));
    const jump = target => {
      if (list) {
        target.scrollIntoView({block: 'start', behavior: 'instant'});
        return;
      }
      const current = viewport.getBoundingClientRect(), mark = target.getBoundingClientRect();
      viewport.scrollTo({left: viewport.scrollLeft + mark.left - current.left - 12,
        top: viewport.scrollTop + mark.top - current.top - 12, behavior: 'instant'});
      viewport.focus({preventScroll: true});
    };
    for (const group of board.groups) {
      if (!inGroup(group).length) continue;
      const target = () => list ? tabletop.querySelector('[data-group="' + group.id + '"]') :
        tabletop.querySelector('[data-card="' + inGroup(group)[0].id + '"]');
      const link = action(group.title, () => jump(target()));
      if (group.date) link.title = new Intl.DateTimeFormat(undefined, {dateStyle: 'long', timeZone: 'UTC'}).format(new Date(group.date));
      chapters.append(link);
      if (list) {
        const section = node('section', undefined, 'history-chapter');
        section.dataset.group = group.id;
        section.append(node('h2', group.title));
        if (group.date) section.append(node('time', link.title));
        for (const item of inGroup(group)) add(item, null, section);
        tabletop.append(section);
      }
    }
    if (list) {
      for (const item of ordered.filter(item => !item.group)) add(item, null, tabletop);
    } else {
      for (const item of board.items) add(item, board.groups.find(group => group.id === item.group), tabletop);
    }
    if (!board.items.length) tabletop.append(node('p', options.edit ? 'Add a card to start the tabletop.' : 'No history cards yet.', 'history-empty'));
    for (const card of tabletop.querySelectorAll('[data-card]')) card.classList.toggle('history-card-selected', card.dataset.card === options.selected);
  }

  toolbar.append(chapters);
  if (!options.edit) toolbar.append(view);
  toolbar.append(zoom);
  viewport.append(tabletop);
  root.replaceChildren(toolbar, viewport);
  render();
  viewport.scrollTo(scroll.x, scroll.y);
}
