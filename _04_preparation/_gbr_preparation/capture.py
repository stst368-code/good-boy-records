"""Turn archived recordings into reviewed vocal clips without preparing a release."""
from collections import defaultdict
import hashlib
import json
import math
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
from urllib.parse import urlsplit
import uuid

from .editorial import lyric_words
from .publishing import encoded
from .release_catalogue import release_genre
from .service import canonical, digest, now


KIND = 'capture_alignment'
CATALOGUE = 'gbr/v2/soundbites/catalogue.json'
FORMAT = 'gbr-soundbites-v1'


def recording_genre(metadata):
    return release_genre({**metadata, 'style': metadata.get('style') or metadata.get('style_primary') or metadata.get('genre')})


def line_candidates(words, duration):
    by_line = defaultdict(list)
    for word in words:
        if not word.get('omitted'):
            by_line[word['line']].append(word)

    found = []
    for line, group in by_line.items():
        anchors = [word for word in group if not word.get('estimated')
                   and isinstance(word.get('start'), (int, float)) and isinstance(word.get('end'), (int, float))
                   and 0 <= word['start'] < word['end'] <= duration]
        if anchors:
            found.append({'line': line, 'section': group[0]['section'],
                          'text': ' '.join(word['text'] for word in group),
                          'start': min(word['start'] for word in anchors),
                          'end': max(word['end'] for word in anchors),
                          'matched_words': len(anchors), 'word_count': len(group)})
    starts = [clip['start'] for clip in found]
    ends = [clip['end'] for clip in found]
    for index, clip in enumerate(found):
        before = ends[index - 1] if index else 0
        after = starts[index + 1] if index + 1 < len(found) else duration
        clip['start'] = min(starts[index], max(before, starts[index] - .08))
        clip['end'] = max(ends[index], min(after, ends[index] + .12))
    return found


class Capture:
    def __init__(self, prep):
        self.prep, self.db = prep, prep.db
        self.directory = prep.root / '_97_app/_runtime/capture'
        self.lock = threading.RLock()

    def recording(self, gid):
        row = self.db.one('''SELECT g.id generation_id, g.audio_id, g.original_filename, s.title,
                            a.duration, m.parsed_json FROM generations g JOIN songs s ON s.id=g.song_id
                            JOIN audio a ON a.id=g.audio_id LEFT JOIN generation_metadata m ON m.generation_id=g.id
                            WHERE g.id=?''', (gid,))
        if not row:
            raise KeyError('Recording not found')
        return row

    def source(self, gid):
        row = self.recording(gid)
        source = self.prep.review.archiver.available(row['audio_id'])
        if not source:
            raise FileNotFoundError('Recording unavailable')
        return row, source

    def mark(self, gid):
        self.prep.require()
        self.recording(gid)
        self.db.execute('INSERT OR IGNORE INTO capture_sources VALUES(?,?)', (gid, now()))
        return self.details(gid)

    def import_bookmarks(self, title, reviewer_id):
        self.prep.require()
        title = title.strip()
        if not title:
            raise ValueError('Enter a song title')
        with self.db.transaction() as db:
            return db.execute('''INSERT OR IGNORE INTO capture_sources(generation_id,created_at)
                SELECT g.id,? FROM bookmarks b JOIN generations g ON g.id=b.generation_id
                JOIN songs s ON s.id=g.song_id LEFT JOIN publishing_selection p ON p.generation_id=g.id
                WHERE b.reviewer_id=? AND s.title=? COLLATE NOCASE
                  AND coalesce(p.status,'') NOT IN ('selected','published')''', (now(), reviewer_id, title)).rowcount

    def list(self):
        self.prep.require()
        return [self.details(row['generation_id'], include_clips=False) for row in self.db.all(
            'SELECT generation_id FROM capture_sources ORDER BY created_at DESC, generation_id')]

    def details(self, gid, *, include_clips=True):
        self.prep.require()
        if not self.db.one('SELECT 1 FROM capture_sources WHERE generation_id=?', (gid,)):
            raise KeyError('Recording has not been flagged for Capture')
        row = self.recording(gid)
        metadata = json.loads(row.pop('parsed_json') or '{}')
        row.pop('audio_id')
        row['genre'] = recording_genre(metadata)
        task = self.db.one('''SELECT id,status,error,telemetry_json FROM processing_tasks
                            WHERE generation_id=? AND kind=? ORDER BY rowid DESC LIMIT 1''', (gid, KIND))
        row['task'] = task
        row['clips'] = []
        if task:
            telemetry = json.loads(task.pop('telemetry_json') or '{}')
            task['message'] = telemetry.get('message')
            if include_clips and task['status'] == 'done':
                row['clips'] = self.db.all('SELECT * FROM capture_clips WHERE task_id=? ORDER BY line', (task['id'],))
        return row

    def start(self, gid, *, cpu=False):
        self.details(gid, include_clips=False)
        with self.lock:
            if not self.prep.alignment_python().is_file():
                raise ValueError('Install the processing environment on the desktop to use Capture.')
            row, source = self.source(gid)
            meta = json.loads(row['parsed_json'] or '{}')
            from _gbr_lyrics import language_value
            lyrics = meta.get('lyrics', '')
            language = language_value(meta.get('language'), lyrics)
            words = lyric_words(lyrics, language)
            if not words:
                raise ValueError('This generation has no saved lyrics to align')
            recipe = {'version': 1, 'language': language, 'words': words, 'genre': recording_genre(meta),
                      'execution_device': 'cpu' if cpu else 'auto', 'vocals_only': True}
            source_hash = digest(source)
            with self.db.transaction() as db:
                existing = db.execute('''SELECT id,status FROM processing_tasks WHERE generation_id=? AND kind=?
                    AND status IN ('waiting','queued','running','done') ORDER BY rowid DESC LIMIT 1''', (gid, KIND)).fetchone()
                if existing:
                    return dict(existing)
                identifier = uuid.uuid4().hex
                fingerprint = hashlib.sha256(canonical([gid, KIND, recipe, source_hash]).encode()).hexdigest()
                db.execute('''INSERT INTO processing_tasks(id,generation_id,kind,status,fingerprint,recipe_json,input_sha256,created_at)
                              VALUES(?,?,?,'waiting',?,?,?,?)''', (identifier, gid, KIND, fingerprint, canonical(recipe), source_hash, now()))
            return self.prep.launch_waiting(self.db.one('SELECT * FROM processing_tasks WHERE id=?', (identifier,)))

    def register(self, connection, task, processed, duration):
        result = next(path for kind, _, path in processed if kind == 'lyric_alignment')
        words = json.loads(result.read_text(encoding='utf-8'))['words']
        clips = line_candidates(words, duration)
        for clip in clips:
            clip_id = hashlib.sha256(f"{task['id']}:{clip['line']}".encode()).hexdigest()
            connection.execute('''INSERT OR IGNORE INTO capture_clips
                (id,task_id,line,section,text,start,end,matched_words,word_count) VALUES(?,?,?,?,?,?,?,?,?)''',
                (clip_id, task['id'], clip['line'], clip['section'], clip['text'], clip['start'], clip['end'],
                 clip['matched_words'], clip['word_count']))

    def clip(self, gid, clip_id):
        row = self.db.one('''SELECT clips.*, t.recipe_json, a.duration FROM capture_clips clips
                            JOIN processing_tasks t ON t.id=clips.task_id AND t.status='done' AND t.kind=?
                            JOIN generations g ON g.id=t.generation_id JOIN audio a ON a.id=g.audio_id
                            WHERE g.id=? AND clips.id=?''', (KIND, gid, clip_id))
        if not row:
            raise KeyError('Capture clip not found')
        return row

    @staticmethod
    def bounds(clip, start, end):
        if not all(math.isfinite(value) for value in (start, end)) or not 0 <= start < end <= clip['duration']:
            raise ValueError('Choose a start and end within the vocal recording')
        if end - start < .02:
            raise ValueError('Choose a clip at least 20 milliseconds long')
        return start, end

    def save(self, gid, clip_id, start, end, state, version):
        with self.lock:
            clip = self.clip(gid, clip_id)
            self.bounds(clip, start, end)
            if not self.db.execute('''UPDATE capture_clips SET start=?,end=?,state=?,version=version+1
                WHERE id=? AND version=? AND state IN ('candidate','approved','rejected')''',
                (start, end, state, clip_id, version)):
                raise ValueError('This clip changed or is being uploaded. Refresh Capture to continue.')
            return next(row for row in self.details(gid)['clips'] if row['id'] == clip_id)

    def render(self, clip, start=None, end=None):
        start, end = self.bounds(clip, clip['start'] if start is None else start, clip['end'] if end is None else end)
        row = self.db.one('''SELECT uri,sha256 FROM generation_artifacts WHERE kind='stem_vocals'
                            AND json_extract(metadata_json,'$.processing_task_id')=?''', (clip['task_id'],))
        if not row:
            raise FileNotFoundError('Separated vocals unavailable')
        source = Path(row['uri']).resolve()
        if not source.is_relative_to((self.directory / 'derived').resolve()) or not source.is_file():
            raise FileNotFoundError('Separated vocals unavailable')
        signature = hashlib.sha256(canonical([row['sha256'], start, end, 1]).encode()).hexdigest()
        directory = self.directory / 'clips'
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / f'{signature}.mp3'
        if target.is_file():
            return target
        if digest(source) != row['sha256']:
            raise ValueError('The separated vocal audio changed after alignment')
        ffmpeg = shutil.which('ffmpeg')
        if not ffmpeg:
            raise ValueError('Install FFmpeg on the desktop to preview vocal clips')
        with tempfile.TemporaryDirectory(prefix='render-', dir=directory) as temporary:
            output = Path(temporary) / 'clip.mp3'
            length = end - start
            fade = min(.012, length / 4)
            try:
                subprocess.run([ffmpeg, '-nostdin', '-v', 'error', '-ss', f'{start:.6f}', '-i', str(source), '-t', f'{length:.6f}',
                                '-map', '0:a:0', '-map_metadata', '-1', '-af',
                                f'afade=t=in:d={fade:.6f},afade=t=out:st={length-fade:.6f}:d={fade:.6f}',
                                '-codec:a', 'libmp3lame', '-b:a', '192k', str(output)], check=True, capture_output=True, timeout=120)
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
                raise ValueError('FFmpeg could not encode this vocal clip. Check the trim and retry.') from error
            if not output.is_file() or not output.stat().st_size:
                raise ValueError('The vocal clip could not be encoded')
            output.replace(target)
        return target

    def upload(self, gid, publisher):
        document = self.details(gid)
        if not any(clip['state'] in ('approved', 'uploading') for clip in document['clips']):
            return document
        with self.lock:
            store = publisher.store()
            settings = publisher.settings()
            with self.db.transaction() as db:
                db.execute('''UPDATE capture_clips SET state='uploading',version=version+1 WHERE state='approved'
                              AND task_id IN (SELECT id FROM processing_tasks WHERE generation_id=? AND kind=? AND status='done')''', (gid, KIND))
                ids = [row[0] for row in db.execute('''SELECT c.id FROM capture_clips c JOIN processing_tasks t ON t.id=c.task_id
                                      WHERE t.generation_id=? AND t.kind=? AND c.state='uploading' ''', (gid, KIND))]
            if not ids:
                return self.details(gid)
            site = urlsplit(settings['website_url'])
            origin = f'{site.scheme}://{site.netloc}'
            entries = {}
            for clip_id in ids:
                clip = self.clip(gid, clip_id)
                path = self.render(clip)
                sha = digest(path)
                key = f'gbr/v2/soundbites/audio/{sha}.mp3'
                url = f"{settings['public_base']}/{key}"
                store.upload({'path': str(path), 'sha256': sha, 'key': key, 'size': path.stat().st_size, 'content_type': 'audio/mpeg'})
                store.public_check(url, origin)
                entries[clip_id] = {'id': clip_id, 'source_generation_id': gid, 'url': url, 'text': clip['text'],
                                    'section': clip['section'], 'seconds': clip['end'] - clip['start'],
                                    'genre': json.loads(clip['recipe_json'])['genre']}

            raw, etag = store.read(CATALOGUE)
            catalogue = json.loads(raw) if raw else {'format': FORMAT, 'clips': []}
            if catalogue.get('format') != FORMAT or not isinstance(catalogue.get('clips'), list):
                raise ValueError('The soundbite catalogue has an unknown format')
            clips = {item['id']: item for item in catalogue['clips']}
            if any(clips.get(key) != item for key, item in entries.items()):
                clips.update(entries)
                try:
                    store.compare_put(CATALOGUE, encoded({**catalogue, 'clips': list(clips.values())}), etag=etag)
                except Exception:
                    # A retry after an interrupted response must reconcile already indexed clips.
                    committed, _ = store.read(CATALOGUE)
                    saved = {item['id']: item for item in json.loads(committed or '{}').get('clips', [])}
                    if any(saved.get(key) != item for key, item in entries.items()):
                        raise
            store.public_check(f"{settings['public_base']}/{CATALOGUE}", origin)
            with self.db.transaction() as db:
                db.executemany("UPDATE capture_clips SET state='uploaded',version=version+1 WHERE id=? AND state='uploading'",
                               ((clip_id,) for clip_id in ids))
            return self.details(gid)
