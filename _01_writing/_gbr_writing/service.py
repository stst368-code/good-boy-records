"""File-preserving writing drafts and journalled catalogue publication in the shared DB."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import csv
import difflib
import hashlib
import io
import json
import os
import re
from pathlib import Path
import threading
import time
import uuid

from _gbr_generation.catalogue import Catalogue, Styles, identifier as catalogue_id, title_key, validate_template_format
from _gbr_generation.yaml_document import YamlDocument, same_value
from _gbr_yaml_editor.document import Source, edit
from _gbr_worker.hardware import gpu_lock
from _gbr_worker.llama import LlamaClient, address
from _review.reviewers import Conflict
from _review.util import now
from .caption_components import component_id
from _gbr_genre_roots import canonical_root
from .references import retrieve, prompt
from .credits import Credits, members

FIELDS = {'title','lyrics','caption','story','language','cluster','style','explicit'}
KINDS = {'new':{'title','lyrics','caption','story'}, 'lyrics':{'lyrics'}, 'caption':{'caption'},
         'both':{'lyrics','caption'}, 'translate':{'lyrics'}}
DEFAULTS = {'endpoint':'http://127.0.0.1:8080', 'model':'', 'temperature':0.8, 'top_p':0.95, 'max_tokens':4096}


def read_design(path):
    """Translate root-scoped component IDs without changing the original revision."""
    if not path.exists():
        return None
    design = json.loads(path.read_text(encoding='utf8'))
    recipe = design['recipe']
    root = canonical_root(recipe['root'])
    if root == recipe['root']:
        return design

    selected = design['selected']
    ids = {uid: component_id(root, item['kind'], item['label']) for uid, item in selected.items()}

    def remap(value):
        if isinstance(value, list):
            return [remap(item) for item in value]
        if isinstance(value, dict):
            return {key: item if key in ('notes', 'direction') else remap(item)
                    for key, item in value.items()}
        return ids.get(value, value) if isinstance(value, str) else value

    design['recipe'] = {**remap(recipe), 'root': root}
    design['selected'] = {ids[uid]: item for uid, item in selected.items()}
    return design


def save_design(folder, identifier, digest, designer):
    """Match the caption history's content address, including on publication retries."""
    if designer is None:
        return
    path = folder/'.caption-history'/sha(identifier.encode())/(digest+'.json')
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.' + uuid.uuid4().hex + '.tmp')
    try:
        temp.write_text(packed({'recipe': designer['recipe'], 'selected': designer['selected']}),
                        encoding='utf8')
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def sha(raw):return hashlib.sha256(raw).hexdigest()
def packed(value):return json.dumps(value,ensure_ascii=False,allow_nan=False)


def patch_fields(raw, changes, template):
    order = [e.name for e in Source(template).entries]
    for key, value in changes.items():
        current = Source(raw)
        if current.one(key) and same_value(YamlDocument(raw).values.get(key), value):continue
        operation = {'kind':'set','key':key,'value':value}
        if not current.one(key):
            following = next((n for n in order[order.index(key)+1:] if current.one(n)), None) if key in order else None
            following = following or next((n for n in ('caption','lyrics') if n != key and current.one(n)), None)
            operation.update(position='before' if following else 'after',anchor=following or current.entries[-1].name)
            if key == 'style' and current.one('cluster'):operation.update(position='after',anchor='cluster')
        raw = edit(raw,[operation])
    return raw


def csv_bytes(original, row, replace_filename=None):
    bom = b'\xef\xbb\xbf' if original.startswith(b'\xef\xbb\xbf') else b''
    text = original.decode('utf-8-sig'); eol = '\r\n' if '\r\n' in text else '\n'
    reader = csv.DictReader(io.StringIO(text,newline='')); names = reader.fieldnames
    if not names or 'filename' not in names:raise ValueError('Catalogue requires a filename column')
    rows = list(reader)
    if any(None in r for r in rows):raise ValueError('Malformed catalogue row; fix it before publishing')
    handle = io.StringIO(newline=''); writer = csv.DictWriter(handle,names,lineterminator=eol)
    if replace_filename is None:
        writer.writerow({k:row.get(k,'') for k in names})
        return original + (eol.encode() if original and not original.endswith((b'\n',b'\r')) else b'') + handle.getvalue().encode('utf8')
    matches = [r for r in rows if Path(r['filename'].replace('\\','/')).name == replace_filename]
    if len(matches) != 1:raise ValueError('The source must have exactly one matching catalogue row')
    matches[0].update({k:v for k,v in row.items() if k in names})
    writer.writeheader();writer.writerows(rows)
    return bom + handle.getvalue().encode('utf8')


def unlink_caption_catalogue(folder):
    """Remove the obsolete template constraint, keeping every ID and revision path."""
    path = folder / 'styles.csv'
    if not path.exists():
        return
    original = path.read_bytes()
    reader = csv.DictReader(io.StringIO(original.decode('utf-8-sig'), newline=''))
    if 'song_id' not in (reader.fieldnames or []):
        return
    names = [name for name in reader.fieldnames if name != 'song_id']
    if len(set(reader.fieldnames)) != len(names) + 1 or 'ID' not in names:
        raise ValueError('Check the styles.csv header before migrating captions')
    out = io.StringIO(newline='')
    writer = csv.DictWriter(out, names, lineterminator='\r\n' if b'\r\n' in original else '\n')
    writer.writeheader()
    for row in reader:
        row.pop('song_id')
        if None in row or None in row.values():
            raise ValueError('Incomplete styles.csv row. The catalogue was left intact.')
        writer.writerow(row)
    history = folder / '.caption-history'
    history.mkdir(exist_ok=True)
    backup = history / ('before-unlink-' + sha(original) + '.csv')
    if not backup.exists():
        backup.write_bytes(original)
    if backup.read_bytes() != original or path.read_bytes() != original:
        raise Conflict('Caption catalogue changed during migration')
    temp = path.with_name('.styles.' + uuid.uuid4().hex + '.tmp')
    try:
        bom = b'\xef\xbb\xbf' if original.startswith(b'\xef\xbb\xbf') else b''
        temp.write_bytes(bom + out.getvalue().encode('utf8'))
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


class WritingService:
    def __init__(self, root, review):
        self.root, self.review = Path(root), review
        self.lock = threading.RLock();self.futures = {};self.pool = ThreadPoolExecutor(max_workers=1,thread_name_prefix='gbr-writing')
        self.ready = bool(review.db.one("SELECT 1 FROM sqlite_master WHERE name='worker_sessions'"))
        self.credits=Credits(self.root,review.db)
        if self.ready:
            with review.db.transaction() as connection:
                connection.executescript((Path(__file__).resolve().parents[2]/'_98_database/_gbr_database/writing.sql').read_text(encoding="utf-8"))
            folder = self.root / '_01_writing/_references'
            with gpu_lock('gbr-caption-catalogue:' + str(folder.resolve())):
                # An interrupted publication still needs the old catalogue checksum.
                path = folder / 'styles.csv'
                if path.exists() and b'song_id' in path.read_bytes().split(b'\n', 1)[0] and not review.db.one("""SELECT 1
                    FROM writing_tasks, json_each(result_json, '$.caption_templates') t
                    WHERE json_extract(t.value,'$.complete')=0 LIMIT 1"""):
                    unlink_caption_catalogue(folder)
            with gpu_lock('gbr-writing-catalogue:'+str(self.built.resolve())):
                # Pending writes still refer to the old CSV bytes and can finish first.
                if not review.db.one("SELECT 1 FROM writing_tasks WHERE status='publishing' LIMIT 1"):
                    self.credits.migrate(self.built,Path(__file__).resolve().parents[1]/'_references'/'catalogue-credits.csv')

    def close(self):self.pool.shutdown(wait=False,cancel_futures=True)
    @property
    def built(self):return self.root/'_01_writing/_built'
    @property
    def template(self):return (self.built/'track-template.yaml').read_bytes()

    def settings(self):
        saved = self.review.config.values.get('writing',{})
        return {**DEFAULTS, **saved, 'binary_directory':str(self.root/'_99_tools/_llama_cpp'), 'database_ready':self.ready}

    def save_settings(self, values):
        values = {**DEFAULTS,**values};values['endpoint'] = address(values['endpoint'])
        if set(values) != set(DEFAULTS):raise ValueError('Unsupported writing worker setting')
        if not isinstance(values['model'],str) or len(values['model']) > 1000:raise ValueError('Invalid model ID')
        if not 0 <= values['temperature'] <= 2 or not 0 < values['top_p'] <= 1 or not 256 <= values['max_tokens'] <= 32768:raise ValueError('Invalid writing sampling settings')
        packed(values)
        with self.review.config_lock:
            self.review.config.values['writing'] = values;self.review.config.save()
        return self.settings()

    def query(self):return LlamaClient(self.settings()['endpoint']).query()

    def catalogue(self):
        catalogue = Catalogue(self.built)
        return {'inputs':[{'file':str(i.path.relative_to(self.built)),'song_id':i.song_id,'variant_id':i.variant_id,
                         'title':i.metadata.get('song_name') or i.path.stem,'metadata':i.metadata,
                         'issues':[issue.message for issue in i.issues]} for i in catalogue.inputs], 'root':str(self.built)}

    def source(self, filename):
        path = (self.built/filename).resolve()
        if not path.is_relative_to(self.built.resolve()) or path.suffix.casefold() not in {'.yaml','.yml'} or path.name == 'track-template.yaml':
            raise ValueError('Choose a track YAML within _built')
        if not path.is_file():raise ValueError('Writing source was not found: '+filename)
        return path, path.read_bytes()

    def submit(self, request, reviewer=None):
        if not self.ready:raise ValueError('Writing drafts use the migrated shared database; launch GBR through _97_app')
        kind = request['kind']
        if kind not in KINDS:raise ValueError('Unknown writing operation')
        if kind=='new':self.credits.checked(request.get('label','gbr'),request.get('artists'))
        if not request.get('brief','').strip():raise ValueError('Enter a writing brief first')
        if kind == 'translate' and not request.get('language'):raise ValueError('Choose a target language for translation')
        files = request.get('files',[])
        if kind == 'new' and files or kind != 'new' and not files:raise ValueError('Select existing YAMLs for rewrites, or use New song with no source selected')
        if len(set(files)) != len(files):raise ValueError('A writing source was selected twice')
        prepared = []
        for filename in files or [None]:
            path,raw = self.source(filename) if filename else (None,self.template)
            source = YamlDocument(raw).values
            references,warnings = retrieve(self.root,request,source)
            messages = prompt(request,source,references)
            identifier = uuid.uuid4().hex
            frozen = {**request,'settings':{k:self.settings()[k] for k in DEFAULTS},'warnings':warnings,
                      'references':[{k:v for k,v in r.items() if k != 'text'} for r in references]}
            prepared.append((identifier,path,raw,frozen,messages))
        # Validate the complete selection before queueing any model request.
        with self.review.db.transaction() as connection:
            for identifier,path,raw,frozen,messages in prepared:
                connection.execute('INSERT INTO writing_tasks(id,kind,status,reviewer_id,source_path,source_sha256,source_yaml,request_json,prompt_json,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)',
                    (identifier,kind,'queued',reviewer,str(path) if path else None,sha(raw),raw,packed(frozen),packed(messages),now()))
        for identifier,*_ in prepared:self.futures[identifier] = self.pool.submit(self.run,identifier)
        return {'tasks':[i[0] for i in prepared]}

    def run(self, identifier):
        try:
            with self.lock, self.review.db.transaction() as connection:
                changed = connection.execute("UPDATE writing_tasks SET status='running' WHERE id=? AND status='queued'",(identifier,)).rowcount
            if not changed:return
            task = self.task(identifier);request = json.loads(task['request_json']);settings = request['settings']
            started = time.perf_counter()
            with gpu_lock('gbr-writing:'+settings['endpoint']):
                values,telemetry = LlamaClient(settings['endpoint']).complete(json.loads(task['prompt_json']),settings)
            if set(values) != KINDS[task['kind']] or any(not isinstance(v,str) or not v.strip() for v in values.values()):
                raise ValueError('Writing model returned missing or unrequested fields; the source was not changed')
            if 'caption' in values:validate_template_format(values['caption'],'llm')
            if request.get('language') and task['kind'] in {'new','translate'}:values['language'] = request['language']
            for field in ('cluster','style'):
                if request.get(field):values[field] = request[field]
            result = patch_fields(task['source_yaml'],values,self.template)
            telemetry['elapsed_seconds'] = time.perf_counter()-started
            environment = {'model':telemetry['model'],'reported_models':telemetry['worker'].get('model_details',[])}
            session = sha(packed({'address':settings['endpoint'],**environment}).encode())
            with self.review.db.transaction() as connection:
                connection.execute('INSERT OR IGNORE INTO worker_sessions VALUES(?,?,?,?,?,?,?,?,?,?)',
                    (session,settings['endpoint'],'llama_cpp',None,now(),None,None,None,packed({'measurement_coverage':'unavailable'}),packed(environment)))
                connection.execute("UPDATE writing_tasks SET status='ready',result_yaml=?,result_json=?,worker_session_id=?,completed_at=? WHERE id=?",
                    (result,packed({'telemetry':telemetry,'edits':[]}),session,now(),identifier))
        except Exception as error:
            with self.review.db.transaction() as connection:
                connection.execute("UPDATE writing_tasks SET status='failed',error=?,completed_at=? WHERE id=?",(str(error),now(),identifier))

    def task(self, identifier):
        task = self.review.db.one('SELECT * FROM writing_tasks WHERE id=?',(identifier,))
        if not task:raise ValueError('Writing draft was not found')
        return task

    def public(self, identifier):
        task = self.task(identifier);raw = task['result_yaml'] or task['source_yaml']
        return {'id':identifier,'kind':task['kind'],'status':task['status'],'source':task['source_path'], 'error':task['error'],
                'revision':task['revision'],'created_at':task['created_at'],'active':identifier in self.futures and not self.futures[identifier].done(),
                'values':YamlDocument(raw).values,'yaml':raw.decode('utf-8-sig'), 'warnings':json.loads(task['request_json']).get('warnings',[]),
                'diff':''.join(difflib.unified_diff(task['source_yaml'].decode('utf-8-sig').splitlines(True),raw.decode('utf-8-sig').splitlines(True),fromfile='source',tofile='draft')),
                'details':json.loads(task['result_json']),'publication':json.loads(task['publication_json'])}

    def tasks(self):
        if not self.ready:return []
        rows = self.review.db.all('SELECT id,kind,status,source_path,source_yaml,result_yaml,created_at,error FROM writing_tasks ORDER BY rowid DESC LIMIT 100')
        return [{'id':r['id'],'kind':r['kind'],'status':r['status'],'source':r['source_path'],'created_at':r['created_at'],
                 'title':YamlDocument(r['result_yaml'] or r['source_yaml']).values.get('title') or 'Untitled draft', 'error':r['error'],
                 'active':r['id'] in self.futures and not self.futures[r['id']].done()} for r in rows]

    def update(self, identifier, changes, revision, reviewer=None):
        if not changes or set(changes)-FIELDS or any(not isinstance(v,str) for v in changes.values()):raise ValueError('Edit only the displayed writing fields')
        if 'explicit' in changes and changes['explicit'] not in {'yes','no'}:raise ValueError('Explicit must be yes or no')
        with self.lock,self.review.db.transaction() as connection:
            task = dict(connection.execute('SELECT * FROM writing_tasks WHERE id=?',(identifier,)).fetchone() or {})
            if not task:raise ValueError('Draft was not found')
            if task['status'] != 'ready' or task['revision'] != revision:raise Conflict('This draft changed; reload it before saving')
            source = YamlDocument(task['result_yaml']).values
            result = patch_fields(task['result_yaml'],changes,self.template)
            details = json.loads(task['result_json']);details.setdefault('edits',[]).append({'at':now(),'reviewer_id':reviewer,'before':{k:source.get(k) for k in changes},'after':changes})
            connection.execute('UPDATE writing_tasks SET result_yaml=?,result_json=?,revision=revision+1 WHERE id=?',(result,packed(details),identifier))
        return self.public(identifier)

    def cancel(self, identifier):
        with self.review.db.transaction() as connection:
            if not connection.execute("UPDATE writing_tasks SET status='cancelled' WHERE id=? AND status='queued'",(identifier,)).rowcount:
                raise ValueError('Only a queued writing request can be cancelled')
        return self.public(identifier)

    def retry(self, identifier, reviewer=None):
        task = self.task(identifier)
        if identifier in self.futures and not self.futures[identifier].done():raise ValueError('The writing request is still running')
        request = json.loads(task['request_json'])
        request = {k:v for k,v in request.items() if k not in {'settings','warnings','references'}}
        request['files'] = [str(Path(task['source_path']).relative_to(self.built))] if task['source_path'] else []
        request['parent_task_id'] = identifier
        return self.submit(request,reviewer)

    def publish(self, identifier, mode, revision):
        with self.lock,gpu_lock('gbr-writing-catalogue:'+str(self.built.resolve())):
            task = self.task(identifier)
            if task['status'] == 'published':return self.public(identifier)
            if task['status'] == 'publishing':return self.finish_publication(identifier)
            if task['status'] != 'ready' or task['revision'] != revision:raise Conflict('Reload the current draft before publishing')
            raw = task['result_yaml'];values = YamlDocument(raw).values
            if not all(isinstance(values.get(k),str) and values[k].strip() for k in ('title','lyrics')):raise ValueError('Title and lyrics are required before publishing')
            if values.get('caption') and values['caption'] != YamlDocument(task['source_yaml']).values.get('caption'):
                validate_template_format(values['caption'],'llm')
            master = self.built/'track_list.csv';variant = self.built/'variant_list.csv'
            masters = list(csv.DictReader(io.StringIO(master.read_bytes().decode('utf-8-sig'))))
            variants = list(csv.DictReader(io.StringIO(variant.read_bytes().decode('utf-8-sig'))))
            source = Path(task['source_path']) if task['source_path'] else None
            if source and (not source.is_file() or sha(source.read_bytes()) != task['source_sha256']):raise Conflict('Source YAML changed; review a fresh draft before publishing')
            if source:
                base = YamlDocument(task['source_yaml']).values
                try:song = int(catalogue_id(base.get('song_id')));old_variant = int(catalogue_id(base.get('variant_id')))
                except ValueError:raise ValueError('Fix source song/variant IDs before publishing a rewrite') from None
                matches = [r for r in masters if str(r['song_id']) == str(song)]
                if len(matches) != 1:raise ValueError('Source requires one master track record')
                if mode == 'archive_replace':
                    number = old_variant;catalogue = master if number == 1 else variant;target = source
                elif mode == 'keep':
                    numbers = [int(r['variant_id']) for r in variants if r['song_id'] == str(song) and str(r['variant_id']).isdigit()]
                    numbers += [int(r['variant_id']) for r in self.review.db.all('SELECT variant_id FROM catalogue_variants WHERE song_id=?',(str(song),)) if str(r['variant_id']).isdigit()]
                    for pending in self.review.db.all("SELECT publication_json FROM writing_tasks WHERE status='publishing'"):
                        saved=json.loads(pending['publication_json'])
                        if str(saved.get('song_id'))==str(song):numbers.append(int(saved['variant_id']))
                    number = max([1,*numbers])+1;catalogue = variant
                    target = source.with_name((title_key(values['title']) or 'song')+'__v'+str(number)+'.yaml')
                else:raise ValueError('Choose keep-original or archive-and-replace')
                records = masters if old_variant == 1 else variants
                source_rows = [r for r in records if r['song_id'] == str(song) and Path(r['filename'].replace('\\','/')).name == source.name and (old_variant == 1 or r.get('variant_id') == str(old_variant))]
                if len(source_rows) != 1:raise ValueError('Source IDs and filename must match one catalogue record')
                row = dict(source_rows[0])
            else:
                reserved = [int(r['song_id']) for r in self.review.db.all('SELECT song_id FROM catalogue_songs') if str(r['song_id']).isdigit()]
                for pending in self.review.db.all("SELECT publication_json FROM writing_tasks WHERE status='publishing'"):
                    value=json.loads(pending['publication_json']).get('song_id')
                    if value:reserved.append(int(value))
                song = max([0,*reserved,*[int(r['song_id']) for r in masters+variants if str(r['song_id']).isdigit()]])+1
                number = 1;catalogue = master;target = self.built/'_yaml'/((title_key(values['title']) or 'song')+'.yaml');row = {}
            if target.exists() and target != source:raise ValueError('Destination YAML already exists; choose another title or fix the catalogue')
            raw = patch_fields(raw,{'song_id':song,'variant_id':number},self.template)
            row.update(song_id=str(song),variant_id=str(number),filename=str(target.relative_to(self.built)).replace('\\','/'),
                       song_name=values['title'])
            draft=json.loads(task['request_json'])
            supplied=draft.get('catalogue_metadata',{})
            row.update(supplied)
            inherited=self.credits.assignment(song,old_variant if source else '1')
            label=row.get('label') or draft.get('label') or (inherited or {}).get('label') or 'gbr'
            artist=members(row.get('artist') if row.get('label') else draft.get('artists') or (inherited or {}).get('artists'))
            label,artist=self.credits.checked(label,artist)
            row.update(label=label,artist=', '.join(artist))
            original_values = YamlDocument(task['source_yaml']).values
            if not source or any(values.get(k) != original_values.get(k) for k in ('cluster','style')):
                cluster,style = values.get('cluster') or '',values.get('style') or ''
                if bool(cluster) != bool(style):raise ValueError('Set both cluster and style, or leave both blank')
                matches = Styles(self.root/'_01_writing/_references/styles.csv').candidates(cluster,style) if cluster else []
                if cluster and not matches:raise ValueError('Cluster/style must match styles.csv; save the caption as an LLM template first for a new style')
                selected = draft.get('template_ids',[])
                preferred = next((r for r in matches if r['ID'] in selected), matches[0] if matches else None)
                row.update(original_cluster=canonical_root(cluster),original_style=preferred['ID'] if preferred else '')
            before = catalogue.read_bytes();after = csv_bytes(before,row,source.name if source and mode == 'archive_replace' else None)
            plan = {'target':str(target),'catalogue':str(catalogue),'before_sha':sha(before),'after_csv':after.decode('utf8'),
                    'archive':str(self.root/'_01_writing/_archive'/identifier/source.name) if source and mode == 'archive_replace' else None,
                    'source':str(source) if source else None,'mode':mode,'song_id':song,'variant_id':number,
                    'credits':{'label':label,'artists':artist,'template':row.get('original_style')}}
            with self.review.db.transaction() as connection:
                connection.execute("UPDATE writing_tasks SET status='publishing',publication_json=?,result_yaml=? WHERE id=?",(packed(plan),raw,identifier))
            return self.finish_publication(identifier)

    def finish_publication(self, identifier):
        task = self.task(identifier);plan = json.loads(task['publication_json']);target = Path(plan['target']);catalogue = Path(plan['catalogue'])
        raw = task['result_yaml'];after = plan['after_csv'].encode('utf8')
        if sha(catalogue.read_bytes()) not in {plan['before_sha'],sha(after)}:raise Conflict('Catalogue changed during publication; files were retained for inspection')
        if plan.get('archive'):
            archive = Path(plan['archive']);source = Path(plan['source'])
            if archive.exists():
                if sha(archive.read_bytes()) != task['source_sha256']:raise Conflict('Archived source changed; publication stopped')
            else:
                if not source.is_file() or sha(source.read_bytes()) != task['source_sha256']:raise Conflict('Source changed before archival')
                archive.parent.mkdir(parents=True,exist_ok=True);source.rename(archive)
        if target.exists():
            if target.read_bytes() != raw:raise Conflict('Destination changed; publication did not overwrite it')
        else:
            target.parent.mkdir(parents=True,exist_ok=True);temporary = target.with_name('.'+target.name+'.'+identifier+'.tmp')
            try:
                with temporary.open('wb') as handle:handle.write(raw);handle.flush();os.fsync(handle.fileno())
                os.link(temporary,target)  # Exclusive install; never clobber an existing recipe.
            finally:temporary.unlink(missing_ok=True)
        if target.read_bytes() != raw:raise ValueError('Published YAML failed verification')
        if catalogue.read_bytes() != after:
            if sha(catalogue.read_bytes()) != plan['before_sha']:raise Conflict('Catalogue changed before commit')
            temporary = catalogue.with_name('.'+catalogue.name+'.'+identifier+'.tmp')
            try:
                with temporary.open('wb') as handle:handle.write(after);handle.flush();os.fsync(handle.fileno())
                temporary.replace(catalogue)
            finally:temporary.unlink(missing_ok=True)
        with self.review.db.transaction() as connection:
            # Register the published recipe in the existing central catalogue tables.
            # CSV and YAML are verified first; an interrupted commit can be resumed.
            masters=list(csv.DictReader(io.StringIO((self.built/'track_list.csv').read_bytes().decode('utf-8-sig'))))
            variants=list(csv.DictReader(io.StringIO((self.built/'variant_list.csv').read_bytes().decode('utf-8-sig'))))
            master=next(r for r in masters if str(r['song_id'])==str(plan['song_id']))
            connection.execute('INSERT INTO catalogue_songs VALUES(?,?,?) ON CONFLICT(song_id) DO UPDATE SET title=excluded.title,metadata_json=excluded.metadata_json',
                               (str(plan['song_id']),master.get('song_name',''),packed(master)))
            connection.execute('INSERT INTO catalogue_variants VALUES(?,?,?,?) ON CONFLICT(song_id,variant_id) DO UPDATE SET filename=excluded.filename,metadata_json=excluded.metadata_json',
                               (str(plan['song_id']),'1',master['filename'],packed(master)))
            record=next(r for r in (masters if plan['variant_id']==1 else variants) if str(r['song_id'])==str(plan['song_id']) and (plan['variant_id']==1 or str(r['variant_id'])==str(plan['variant_id'])))
            connection.execute('INSERT INTO catalogue_variants VALUES(?,?,?,?) ON CONFLICT(song_id,variant_id) DO UPDATE SET filename=excluded.filename,metadata_json=excluded.metadata_json',
                               (str(plan['song_id']),str(plan['variant_id']),record['filename'],packed(record)))
            credits=plan.get('credits')
            if credits:self.credits.store(connection,plan['song_id'],plan['variant_id'],credits['label'],credits['artists'],credits.get('template'))
            plan.pop('after_csv',None)
            plan['published_at'] = now()
            connection.execute("UPDATE writing_tasks SET status='published',publication_json=? WHERE id=?",(packed(plan),identifier))
        return self.public(identifier)

    def caption_library(self):
        folder = self.root/'_01_writing/_references'
        captions=[]
        for row in Styles(folder/'styles.csv').rows:
            versions=list((folder/'.caption-history'/sha(row['ID'].encode())).glob('*.txt'));current=None
            if versions:
                path=(folder/row['template'].replace(chr(92),'/')).resolve()
                if path.is_relative_to(folder.resolve()) and path.is_file():current=sha(path.read_bytes())
            captions.append(dict(id=row['ID'],cluster=row['cluster'],style=row['style_primary'],
                                 source='official' if row.get('template_source')=='minimax' else 'custom',
                                 version=row.get('version') or row.get('template_version'),
                                 version_count=1+sum(item.stem!=current for item in versions),version_key=current))
        return {'captions':captions}

    def caption_revision(self, identifier, revision=None, replacement=None, expected=None, designer=None):
        folder = (self.root/'_01_writing/_references').resolve()
        with self.lock, gpu_lock('gbr-caption-catalogue:'+str(folder)):
            row = Styles(folder/'styles.csv').by_id.get(identifier)
            if row is None:
                raise ValueError('Caption is absent from styles.csv')
            path = (folder/row['template'].replace(chr(92), '/')).resolve()
            if not path.is_relative_to(folder):
                raise ValueError('Invalid caption template path')
            history = folder/'.caption-history'/sha(identifier.encode())
            raw = path.read_bytes()
            current = sha(raw)
            if replacement is not None and expected != current:
                raise Conflict('Caption changed. Reload it before saving.')
            if replacement is not None and row.get('template_source') == 'minimax':
                raise ValueError('Save a custom copy of an official template')
            if designer is not None:
                if designer['recipe']['root'] != row['cluster']:
                    raise ValueError('A caption revision must keep its original root')
                if not (designer['recipe'].get('source_text') or designer['recipe'].get('imported')) and not any(v for k, v in designer['fields'].items() if k != 'basic'):
                    raise ValueError('Add musical detail before saving the recipe')
                if replacement.encode('utf-8') == raw:
                    raise ValueError('Caption text is unchanged')
            if replacement is not None and replacement.encode('utf-8') != raw:
                if not replacement.strip():
                    raise ValueError('Caption cannot be empty')
                validate_template_format(replacement, row.get('template_source'))
                history.mkdir(parents=True, exist_ok=True)
                snapshot = history/(current+'.txt')
                if not snapshot.exists():
                    snapshot.write_bytes(raw)
                save_design(folder, identifier, sha(replacement.encode('utf8')), designer)
                temporary = path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
                try:
                    temporary.write_text(replacement, encoding='utf-8', newline='\n')
                    temporary.replace(path)
                finally:
                    temporary.unlink(missing_ok=True)
                raw = path.read_bytes()
                current = sha(raw)
            versions = sorted(history.glob('*.txt'), key=lambda item: item.stat().st_mtime, reverse=True)
            if revision and revision != current:
                snapshot = next((item for item in versions if item.stem == revision), None)
                if snapshot is None:
                    raise ValueError('Caption revision was not found')
                raw = snapshot.read_bytes()
            from _gbr_database.caption_notes import notes
            design = history / ((revision or current) + '.json')
            from .caption_recipe import imported_settings
            caption = raw.decode('utf-8-sig')
            return {'designer': read_design(design), 'settings': imported_settings(caption),
                    'id':identifier,'current':current,'revision':revision or current,
                    'caption':caption,'note':notes(self.review.db).get((identifier,revision or current),''),
                    'metadata':{'cluster':row['cluster'],'version':row.get('version') or row.get('template_version') or
                                ('' if row.get('template_source')=='custom' and row['style_primary']==row['cluster'] else row['style_primary']),
                                'source':'official' if row.get('template_source')=='minimax' else 'custom'},
                    'versions':[{'id':item.stem,'saved_at':item.stat().st_mtime}
                                for item in versions if item.stem != current]}

    def save_caption_note(self, identifier, revision, note, expected):
        from _gbr_database.caption_notes import save
        self.caption_revision(identifier,revision)
        if not save(self.review.db,identifier,revision,note.strip(),expected):
            raise Conflict('This caption note changed. Reload the version before saving.')
        return {'id':identifier,'revision':revision,'note':note.strip()}

    def save_caption_template(self, identifier, template_id, source='llm', extra=None):
        if not re.fullmatch('[a-z0-9][a-z0-9_-]{1,119}',template_id):raise ValueError('Use a unique lowercase template ID with letters, digits, underscores or hyphens')
        folder = self.root/'_01_writing/_references';catalogue = folder/'styles.csv'
        with self.lock,gpu_lock('gbr-caption-catalogue:'+str(folder.resolve())):
            task = self.task(identifier)
            if task['status'] not in {'ready','published'}:raise ValueError('Save a completed draft first')
            values = YamlDocument(task['result_yaml']).values;caption = values.get('caption') or ''
            validate_template_format(caption,source)
            if not values.get('cluster') or not values.get('style'):raise ValueError('Set cluster and style on this draft before saving a template')
            extra = {k:v for k,v in (extra or {}).items() if k != 'song_id'}
            designer = json.loads(task['request_json']).get('designer')
            if designer:
                # The YAML draft can normalise newlines. Publish the exact preview.
                caption = designer['caption']
                validate_template_format(caption, source)
            details = json.loads(task['result_json']);plans = details.setdefault('caption_templates',{})
            plan = plans.get(template_id)
            if plan and plan.get('complete'):
                if plan['caption_sha256'] != sha(caption.encode()):raise ValueError('This template ID already contains an earlier caption; use another ID')
                return plan
            template_folder='_custom_templates' if source=='custom' else '_llm_templates'
            target = folder/template_folder/(template_id+'.txt')
            if not plan:
                before = catalogue.read_bytes();rows = list(csv.DictReader(io.StringIO(before.decode('utf-8-sig'))))
                if any(r['ID'] == template_id for r in rows) or target.exists():raise ValueError('Template ID or file already exists')
                row = {'ID':template_id,'cluster':canonical_root(values['cluster']),'style_primary':values['style'],
                       'template':template_folder+'/'+template_id+'.txt','template_source':source,**(extra or {})}
                # Styles uses ID rather than filename; retain every existing row byte.
                names = next(csv.reader(io.StringIO(before.decode('utf-8-sig'))));out = io.StringIO(newline='')
                eol = '\r\n' if b'\r\n' in before else '\n'
                if 'template_source' not in names:raise ValueError('styles.csv requires template_source before adding LLM templates')
                missing=[key for key in (extra or {}) if key not in names]
                if missing:
                    # Extend the shared index once, retaining every original row and column.
                    names+=missing
                    writer=csv.DictWriter(out,names,lineterminator=eol);writer.writeheader();writer.writerows(rows)
                    bom=b'\xef\xbb\xbf' if before.startswith(b'\xef\xbb\xbf') else b''
                    prefix=bom+out.getvalue().encode('utf8');out=io.StringIO(newline='')
                else:prefix=before+(eol.encode() if not before.endswith((b'\r',b'\n')) else b'')
                csv.DictWriter(out,names,lineterminator=eol).writerow({k:row.get(k,'') for k in names})
                after = prefix + out.getvalue().encode()
                plan = {'id':template_id,'path':str(target),'caption':caption,'caption_sha256':sha(caption.encode()),'before_sha':sha(before),'after_csv':after.decode('utf8'),'complete':False}
                plans[template_id] = plan
                with self.review.db.transaction() as connection:connection.execute('UPDATE writing_tasks SET result_json=? WHERE id=?',(packed(details),identifier))
            raw = plan['caption'].encode();after = plan['after_csv'].encode()
            if sha(catalogue.read_bytes()) not in {plan['before_sha'],sha(after)}:raise Conflict('Style catalogue changed during publication; retained for inspection')
            if target.exists() and target.read_bytes() != raw:raise Conflict('Caption template file changed; it was not overwritten')
            save_design(folder, template_id, plan['caption_sha256'], designer)
            temporary = target.with_name('.'+target.name+'.'+identifier+'.tmp')
            try:
                if not target.exists():
                    target.parent.mkdir(parents=True,exist_ok=True)
                    with temporary.open('wb') as handle:handle.write(raw);handle.flush();os.fsync(handle.fileno())
                    os.link(temporary,target)
            finally:temporary.unlink(missing_ok=True)
            temporary = catalogue.with_name('.styles.'+identifier+'.tmp')
            try:
                if catalogue.read_bytes() != after:
                    if sha(catalogue.read_bytes()) != plan['before_sha']:raise Conflict('Style catalogue changed before commit')
                    with temporary.open('wb') as handle:handle.write(after);handle.flush();os.fsync(handle.fileno())
                    temporary.replace(catalogue)
            finally:temporary.unlink(missing_ok=True)
            plan.pop('caption',None);plan.pop('after_csv',None);plan['complete'] = True;plan['saved_at'] = now()
            with self.review.db.transaction() as connection:connection.execute('UPDATE writing_tasks SET result_json=? WHERE id=?',(packed(details),identifier))
            return plan
