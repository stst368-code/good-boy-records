import {mountHistory} from './history-board.js';

async function read(url, options) {
  const response = await fetch(url, options);
  if (!response.ok) throw Error('History unavailable');
  const board = await response.json();
  if (board.format !== 'gbr-history-v1' || !Array.isArray(board.groups) || !Array.isArray(board.items)) {
    throw Error('History unavailable');
  }
  return board;
}

async function show() {
  const status = document.getElementById('historyStatus');
  const site = new URL('../', location.href);
  const catalogue = window.GBR_RELEASE_CATALOGUE;
  const sources = {site, showcase: window.GBR_SHOWCASE_ROOT || new URL('showcase/', site),
    assets: catalogue ? new URL('history-assets/', catalogue) : new URL('./', location.href)};
  const bundled = read('./board.json').catch(() => null);
  const published = catalogue ? read(new URL('history.json', catalogue), {
    cache: 'no-cache', signal: AbortSignal.timeout(2500)
  }).catch(() => null) : Promise.resolve(null);
  const board = await published || await bundled;
  if (!board) {
    status.textContent = 'History is unavailable. Reload the page to try again.';
    return;
  }
  document.getElementById('historyTitle').textContent = board.title;
  mountHistory(document.getElementById('historyBoard'), board, {sources});
  status.textContent = '';
}

void show();
