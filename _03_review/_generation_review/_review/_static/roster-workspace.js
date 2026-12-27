const ENDPOINT = '/releases/roster';
const IMAGE_LIMIT = 8 * 1024 ** 2;

function button(label, activate, className = '') {
  const element = document.createElement('button');
  element.type = 'button';
  element.textContent = label;
  element.className = className;
  element.onclick = activate;
  return element;
}

function readImage(file) {
  if (file.size > IMAGE_LIMIT) throw Error('Choose a profile image up to 8 MiB.');
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(Error('The profile image could not be read.'));
    reader.readAsDataURL(file);
  });
}

export function initRosterWorkspace({root, api, preferences=null}) {
  root.innerHTML = `<div class="roster-workspace">
    <header class="roster-heading"><h1>Labels &amp; artists</h1>
      <button type="button" data-roster-publish>Publish profiles</button>
    </header>
    <p class="roster-status" role="status"></p>
    <div class="roster-layout">
      <aside class="roster-sidebar" aria-label="Roster">
        <div class="roster-actions"><button type="button" data-new-label>New label</button>
          <button type="button" data-new-artist>New artist</button>
        </div>
        <label>Find a profile<input type="search" data-roster-search></label>
        <label class="roster-check"><input type="checkbox" data-roster-archived> Show archived</label>
        <div data-roster-directory aria-label="Labels and artists"></div>
      </aside>
      <form class="roster-profile-form" hidden>
        <h2 data-profile-heading></h2>
        <label>Display name<input name="name" maxlength="120" required></label>
        <label>Caption<textarea name="caption" rows="6" maxlength="5000"></textarea></label>
        <div class="roster-image-row">
          <img alt="Profile image" hidden width="128" height="128">
          <div><label>Profile image<input name="image" type="file" accept="image/png,image/jpeg,image/webp"></label>
            <button type="button" data-remove-image hidden>Remove image</button></div>
        </div>
        <div class="roster-actions">
          <button type="submit" class="primary">Save profile</button>
          <button type="button" data-archive-profile>Archive profile</button>
        </div>
      </form>
    </div>
  </div>`;
  const q = selector => root.querySelector(selector);
  const form = q('form'), fields = form.elements;
  const message = q('.roster-status'), directory = q('[data-roster-directory]');
  const archived = q('[data-roster-archived]'), search = q('[data-roster-search]');
  const addLabel = q('[data-new-label]'), addArtist = q('[data-new-artist]');
  const publish = q('[data-roster-publish]'), save = q('[type=submit]');
  const archive = q('[data-archive-profile]'), removeImage = q('[data-remove-image]');
  const preview = q('img');
  let labels = [], selection = preferences?.read().selection||{}, loaded = false, busy = false, dirty = false;
  let newImage = '', clearImage = false, previewFile;

  const parent = () => labels.find(row => row.id === selection.label);
  const current = () => selection.artist ?
    parent()?.artists.find(row => row.id === selection.artist) : parent();
  const normal = value => value.trim().toLowerCase().replace(/\s+/g, ' ');
  const caption = value => String(value || '').trim();

  function controls() {
    addLabel.disabled = !loaded || busy;
    addArtist.disabled = !loaded || busy || !parent() || parent().archived;
    publish.disabled = !loaded || busy || dirty;
    save.disabled = busy || (!dirty && !selection.create);
    archive.disabled = busy;
    form.inert = busy;
    directory.inert = busy;
  }

  function mark() {
    dirty = true;
    message.textContent = 'Unsaved profile changes';
    controls();
  }

  async function run(work) {
    if (busy) return;
    busy = true;
    controls();
    try {
      await work();
    } catch (error) {
      message.textContent = error.message;
    } finally {
      busy = false;
      controls();
    }
  }

  function discard() {
    return !dirty || window.confirm('Discard the unsaved changes to this profile?');
  }

  function imagePreview() {
    const name = !selection.create && current()?.image;
    const source = newImage || (!clearImage && name && '/api' + ENDPOINT + '/images/' + encodeURIComponent(name));
    preview.hidden = !source;
    if (source) preview.src = source;
    else preview.removeAttribute('src');
    removeImage.hidden = !source;
  }

  function showProfile() {
    const row = current();
    form.hidden = !row && !selection.create;
    q('[data-profile-heading]').textContent = selection.create ?
      selection.type === 'artist' ? 'New artist under ' + parent().name : 'New label' :
      selection.artist ? row?.name + ' · ' + parent().name : row?.name || '';
    fields.name.value = selection.create ? '' : row?.name || '';
    fields.caption.value = selection.create ? '' : row?.caption || '';
    fields.image.value = '';
    newImage = '';
    previewFile = null;
    clearImage = false;
    archive.hidden = Boolean(selection.create);
    archive.textContent = (row?.archived ? 'Restore ' : 'Archive ') + (selection.artist ? 'artist' : 'label');
    imagePreview();
    controls();
  }

  function rememberSelection(){if(!selection.create)preferences?.write({selection:{label:selection.label,artist:selection.artist}});}
  function select(next) {
    if (!discard()) return;
    selection = next;rememberSelection();
    dirty = false;
    message.textContent = '';
    paintDirectory();
    showProfile();
    if (selection.create) fields.name.focus();
  }

  function paintDirectory() {
    const query = normal(search.value);
    const matches = item => !query || normal(item.name).includes(query);
    const entries = [];
    for (const label of labels) {
      if (label.archived && !archived.checked) continue;
      const artists = label.artists.filter(artist => (!artist.archived || archived.checked) &&
        (!query || matches(label) || matches(artist)));
      if (!matches(label) && !artists.length) continue;
      const group = document.createElement('div');
      group.className = 'roster-label-group';
      const labelButton = button(label.name + (label.archived ? ' · archived' : ''),
        () => select({label: label.id}), 'roster-label-choice');
      const expanded = Boolean(query) || selection.label === label.id;
      labelButton.setAttribute('aria-pressed', String(selection.label === label.id && !selection.artist && !selection.create));
      group.append(labelButton);
      if (expanded) {
        for (const artist of artists) {
          const choice = button(artist.name + (artist.archived ? ' · archived' : ''),
            () => select({label: label.id, artist: artist.id}), 'roster-artist-choice');
          choice.setAttribute('aria-pressed', String(selection.label === label.id && selection.artist === artist.id));
          group.append(choice);
        }
      }
      entries.push(group);
    }
    directory.replaceChildren(...entries);
    if (!entries.length && loaded) {
      const empty = document.createElement('p');
      empty.textContent = query ? 'No matching profiles' : 'No active labels';
      directory.append(empty);
    }
  }

  function apply(data) {
    labels = data.labels;
    loaded = true;
    paintDirectory();
    controls();
  }

  addLabel.onclick = () => select({create: true, type: 'label'});
  addArtist.onclick = () => select({label: parent().id, create: true, type: 'artist'});
  const browseFields={search,archived};
  preferences?.restoreFields(Object.keys(browseFields),key=>browseFields[key]);
  preferences?.bindFields(Object.keys(browseFields),key=>browseFields[key]);
  archived.onchange = paintDirectory;
  search.oninput = paintDirectory;
  fields.name.oninput = fields.caption.oninput = mark;
  fields.image.onchange = async () => {
    const file = fields.image.files[0];
    if (!file) return;
    previewFile = file;
    try {
      const source = await readImage(file);
      if (previewFile !== file) return;
      newImage = source;
      clearImage = false;
      imagePreview();
      mark();
    } catch (error) {
      if (previewFile === file) {
        message.textContent = error.message;
        fields.image.value = '';
        newImage = '';
        imagePreview();
      }
    }
  };
  removeImage.onclick = () => {
    newImage = '';
    previewFile = null;
    fields.image.value = '';
    clearImage = Boolean(!selection.create && current()?.image);
    imagePreview();
    mark();
  };
  form.onsubmit = event => {
    event.preventDefault();
    void run(async () => {
      const name = fields.name.value.trim();
      if (!name) throw Error('Enter a display name.');
      const label = selection.type === 'label' ? name : selection.label;
      const artist = selection.type === 'artist' ? name : selection.artist || '';
      const file = fields.image.files[0];
      const image = file ? (await readImage(file)).split(',')[1] : '';
      const result = await api(ENDPOINT, {label, artist, name: selection.create ? undefined : name,
        caption: caption(fields.caption.value), image, remove_image: clearImage, create: Boolean(selection.create)});
      labels = result.labels;
      selection = result.profile;rememberSelection();
      dirty = false;
      message.textContent = 'Profile saved. Publish profiles to update the website.';
      paintDirectory();
      showProfile();
    });
  };
  archive.onclick = () => {
    if (!discard()) return;
    void run(async () => {
      const removing = !current().archived;
      const result = await api(ENDPOINT + '/archive', {label: selection.label, artist: selection.artist || '',
        archived: removing});
      dirty = false;
      if (removing) archived.checked = true;
      apply(result);
      showProfile();
      message.textContent = removing ? 'Profile archived. Existing track credits are retained.' : 'Profile restored.';
    });
  };
  publish.onclick = () => run(async () => {
    message.textContent = 'Publishing profiles…';
    const result = await api(ENDPOINT + '/publish', {});
    apply({labels: result.profiles});
    showProfile();
    message.textContent = 'Profiles published to the website.';
  });

  controls();
  return {
    async open() {
      if (dirty) return;
      await run(async () => {
        message.textContent = 'Opening labels and artists…';
        const data = await api(ENDPOINT);
        if (!data.labels.some(row => row.id === selection.label)) {
          selection = {label: data.labels.find(row => !row.archived)?.id};
        }
        const label=data.labels.find(row=>row.id===selection.label);
        if(selection.artist&&!label?.artists.some(row=>row.id===selection.artist))delete selection.artist;
        rememberSelection();apply(data);
        showProfile();
        message.textContent = '';
        if (data.refresh_public) {
          const loadedLabels = labels;
          void api(ENDPOINT + '?sync=true').then(result => {
            if (busy || dirty || previewFile || result.sync_error || labels !== loadedLabels) return;
            apply(result);
            showProfile();
          }).catch(() => {});
        }
      });
    }
  };
}
