"""Writing catalogue credits and profiles, keyed by song and variant."""
import csv
from contextlib import closing
import io
import json
from pathlib import Path
import re
from uuid import uuid4

from _review.util import atomic_text


from _gbr_roster import (ProfileArchive, ProfileEdit, decode_image, display, edited_fields, find_profile,
                         identity, image_name, key, qualified)


def members(value):
    names=value.split(',') if isinstance(value,str) else value or []
    return list(dict.fromkeys(key(name) for name in names if key(name)))


def filename(value):
    return value.replace('\\','/').lstrip('./').casefold()


class Credits:
    def __init__(self,root,db):
        self.root,self.db=Path(root),db
        self.images=self.root/'_01_writing'/'_runtime'/'profiles'

    @staticmethod
    def register(connection,label,artists):
        connection.execute('INSERT OR IGNORE INTO record_labels(id,name) VALUES(?,?)',(label,display(label)))
        connection.executemany('INSERT OR IGNORE INTO record_artists(label_id,id,name) VALUES(?,?,?)',
                               [(label,artist,display(artist)) for artist in artists])

    @staticmethod
    def store(connection,song,variant,label,artists,template=None):
        connection.execute('''INSERT INTO record_credits VALUES(?,?,?,?,?) ON CONFLICT(song_id,variant_id) DO UPDATE SET
            label_id=excluded.label_id,artists_json=excluded.artists_json,
            caption_template=coalesce(excluded.caption_template,record_credits.caption_template)''',
            (str(song),str(variant),label,json.dumps(artists,ensure_ascii=False),template or None))

    @staticmethod
    def catalogue_metadata(connection,song,variant,label,artists):
        if variant=='1':
            connection.execute('''UPDATE catalogue_songs SET metadata_json=json_set(json_remove(metadata_json,
                '$.author','$.styles_linked','$.original_cluster','$.original_style'),'$.label',?,'$.artist',?) WHERE song_id=?''',
                (label,', '.join(artists),song))
        connection.execute('''UPDATE catalogue_variants SET metadata_json=json_set(json_remove(metadata_json,
            '$.author','$.styles_linked','$.original_cluster','$.original_style'),'$.label',?,'$.artist',?) WHERE song_id=? AND variant_id=?''',
            (label,', '.join(artists),song,variant))

    def migrate(self,built,seed_path):
        """Apply workbook assignments to matching master rows and preserve the old template hints."""
        seeds={}
        if seed_path.is_file():
            with seed_path.open(encoding='utf-8-sig',newline='') as stream:
                seeds={(row['song_id'],filename(row['filename'])):row for row in csv.DictReader(stream)}
        changes=[]
        with self.db.transaction() as connection:
            self.register(connection,'gbr',[])
            for catalogue in ('track_list.csv','variant_list.csv'):
                path=built/catalogue
                if not path.is_file():continue
                raw=path.read_bytes()
                reader=csv.DictReader(io.StringIO(raw.decode('utf-8-sig'),newline=''))
                rows=list(reader)
                if not reader.fieldnames or not {'song_id','filename'}<=set(reader.fieldnames) or any(None in row for row in rows):
                    continue
                names=list(dict.fromkeys('label' if column=='author' else column for column in reader.fieldnames
                            if column not in {'styles_linked','original_cluster','original_style'}))
                for column in ('label','artist'):
                    if column not in names:names.append(column)
                updated=False
                for row in rows:
                    song=row['song_id'];variant=row.get('variant_id') or '1'
                    if not song or not song.isdigit() or not variant.isdigit():continue
                    seed=seeds.get((song,filename(row['filename']))) if variant=='1' and 'label' not in reader.fieldnames else None
                    label=key(row.get('label') or (seed or {}).get('label') or (row.get('author') if variant=='1' else ''))
                    artists=members((seed or row).get('artist'))
                    if variant=='1' and not label:label='gbr'
                    artist_field=', '.join(artists) if label else ''
                    updated|=(row.get('label') or '')!=label or (row.get('artist') or '')!=artist_field
                    row.update(label=label,artist=artist_field)
                    if label:
                        self.register(connection,label,artists)
                        self.store(connection,song,variant,label,artists,row.get('original_style'))
                        self.catalogue_metadata(connection,song,variant,label,artists)
                    elif row.get('original_style'):
                        parent=connection.execute("SELECT label_id,artists_json FROM record_credits WHERE song_id=? AND variant_id='1'",(song,)).fetchone()
                        if parent:self.store(connection,song,variant,parent[0],json.loads(parent[1]),row['original_style'])
                if names==reader.fieldnames and not updated:continue
                out=io.StringIO(newline='')
                writer=csv.DictWriter(out,fieldnames=names,extrasaction='ignore',lineterminator='\r\n' if b'\r\n' in raw else '\n')
                writer.writeheader();writer.writerows(rows)
                changes.append((path,raw,('\ufeff' if raw.startswith(b'\xef\xbb\xbf') else '')+out.getvalue()))
        for path,raw,updated in changes:
            if path.read_bytes()!=raw:raise ValueError('The catalogue changed while importing credits')
            atomic_text(path,updated)

    def assignment(self,song,variant='1'):
        row=self.db.one('''SELECT c.label_id,l.name,c.artists_json FROM record_credits c JOIN record_labels l ON l.id=c.label_id
            WHERE c.song_id=? AND c.variant_id IN (?, '1') ORDER BY c.variant_id=? DESC LIMIT 1''',
            (str(song),str(variant),str(variant)))
        if not row:return None
        ids=json.loads(row['artists_json'])
        names={a['id']:a['name'] for a in self.db.all('SELECT id,name FROM record_artists WHERE label_id=?',(row['label_id'],))}
        return {'label':row['label_id'],'label_name':row['name'],'artists':ids,
                'artist_names':[names.get(identifier,display(identifier)) for identifier in ids]}

    def assignments(self):
        return {(row['song_id'],row['variant_id']):{'label':row['label_id'],'artists':json.loads(row['artists_json'])}
                for row in self.db.all('SELECT song_id,variant_id,label_id,artists_json FROM record_credits')}

    def checked(self, label, artists, existing=None):
        label, artists = key(label), members(artists)
        previous = existing or {}
        profile = find_profile(self.roster(include_archived=True), label)
        if not profile or profile['archived'] and label != previous.get('label'):
            raise ValueError('Choose an active label')
        allowed = {row['id'] for row in profile['artists'] if not row['archived']}
        if label == previous.get('label'):
            allowed.update(previous.get('artists', []))
        if not set(artists).issubset(allowed):
            raise ValueError('Choose active artists who belong to the label')
        return label, artists

    def roster(self, include_archived=False):
        with closing(self.db.connect()) as connection:
            labels = self._roster(connection)
        if include_archived:
            return labels
        return [{**label, 'artists': [artist for artist in label['artists'] if not artist['archived']]}
                for label in labels if not label['archived']]

    @staticmethod
    def _roster(connection):
        labels = [dict(row) for row in connection.execute('''SELECT label.*, coalesce(state.archived,0) archived
            FROM record_labels label LEFT JOIN record_profile_state state ON state.label_id=label.id AND state.artist_id=''
            ORDER BY label.name COLLATE NOCASE''')]
        artists = [dict(row) for row in connection.execute('''SELECT artist.*, coalesce(state.archived,0) archived
            FROM record_artists artist LEFT JOIN record_profile_state state ON state.label_id=artist.label_id AND state.artist_id=artist.id
            ORDER BY artist.name COLLATE NOCASE''')]
        for row in [*labels, *artists]:
            row['archived'] = bool(row['archived'])
        for label in labels:
            label['artists'] = [artist for artist in artists if artist['label_id'] == label['id']]
        return labels

    @staticmethod
    def _write_state(connection, label, artist, archived, edit_id):
        connection.execute('''INSERT INTO record_profile_state VALUES(?,?,?,?)
            ON CONFLICT(label_id,artist_id) DO UPDATE SET archived=excluded.archived,edit_id=excluded.edit_id''',
            (label, artist, int(archived), edit_id))

    @staticmethod
    def _write_fields(connection, label, artist, fields):
        if artist:
            query, args = 'record_artists WHERE label_id=? AND id=?', (label, artist)
        else:
            query, args = 'record_labels WHERE id=?', (label,)
        table, condition = query.split(' WHERE ', 1)
        current = connection.execute('SELECT name,caption,image FROM ' + query, args).fetchone()
        values = [fields.get(column, current[column]) for column in ('name', 'caption', 'image')]
        connection.execute('UPDATE ' + table + ' SET name=?,caption=?,image=? WHERE ' + condition, (*values, *args))

    def profile(self, value, include_archived=False):
        from _gbr_cloud.images import dimensions
        edit = ProfileEdit.model_validate(value)
        label, artist = identity(edit.label, edit.artist)
        fields = edited_fields(edit)
        if edit.image:
            name, raw = decode_image(edit.image, dimensions)
            self.images.mkdir(parents=True, exist_ok=True)
            path = self.images / name
            if not path.is_file():
                from tempfile import NamedTemporaryFile
                with NamedTemporaryFile(dir=self.images, delete=False) as stream:
                    temporary = Path(stream.name)
                    stream.write(raw)
                try:
                    temporary.replace(path)
                finally:
                    temporary.unlink(missing_ok=True)
            fields['image'] = name
        with self.db.transaction() as connection:
            labels = self._roster(connection)
            current = find_profile(labels, label, artist)
            parent = find_profile(labels, label)
            if edit.create and current:
                raise ValueError('This profile already exists. Select it to edit or restore it.')
            if edit.create and artist and (not parent or parent['archived']):
                raise ValueError('Choose an active label for this artist')
            self.register(connection, label, [artist] if artist else [])
            self._write_fields(connection, label, artist, fields)
            self._write_state(connection, label, artist, current['archived'] if current else False, uuid4().hex)
        return self.roster(include_archived=include_archived)

    def archive(self, value):
        change = ProfileArchive.model_validate(value)
        label, artist = identity(change.label, change.artist)
        with self.db.transaction() as connection:
            current = find_profile(self._roster(connection), label, artist)
            if not current:
                raise ValueError('Choose an existing profile')
            if current['archived'] != change.archived:
                self._write_state(connection, label, artist, change.archived, uuid4().hex)
        return self.roster(include_archived=True)

    def merge_published(self, labels):
        """Import published Cloud profiles while keeping any desktop drafts."""
        with self.db.transaction() as connection:
            local = {(label, artist): row for label, artist, row in qualified(self._roster(connection))}
            states = {(row['label_id'], row['artist_id']): row['edit_id']
                      for row in connection.execute('SELECT label_id,artist_id,edit_id FROM record_profile_state')}
            for label, artist, public in qualified(labels):
                current = local.get((label, artist))
                if states.get((label, artist)):
                    continue
                defaults = {'name': display(artist or label), 'caption': '', 'image': None}
                incoming = {'name': public.get('name') or defaults['name'],
                            'caption': public.get('caption', ''), 'image': image_name(public.get('image'))}
                if current and (label, artist) not in states and any(
                    current[field] != default and current[field] != incoming[field] for field, default in defaults.items()
                ):
                    self._write_state(connection, label, artist, current['archived'], uuid4().hex)
                    continue
                self.register(connection, label, [artist] if artist else [])
                self._write_fields(connection, label, artist, incoming)
                self._write_state(connection, label, artist, public.get('archived', False), None)

    def publish_snapshot(self):
        with self.db.transaction() as connection:
            labels = self._roster(connection)
            edits = {(row['label_id'], row['artist_id']): row['edit_id']
                     for row in connection.execute('SELECT label_id,artist_id,edit_id FROM record_profile_state WHERE edit_id IS NOT NULL')}
        return labels, edits

    def mark_published(self, edits):
        with self.db.transaction() as connection:
            connection.executemany('UPDATE record_profile_state SET edit_id=NULL WHERE label_id=? AND artist_id=? AND edit_id=?',
                                   [(label, artist, revision) for (label, artist), revision in edits.items()])
