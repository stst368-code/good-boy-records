"""Writing catalogue credits and profiles, keyed by song and variant."""
import base64
import csv
from hashlib import sha256
import io
import json
from pathlib import Path
import re

from _review.util import atomic_text


def key(value):
    return ' '.join(str(value or '').strip().casefold().split())


def display(value):
    return re.sub(r'\b[^\W\d_]+\b',lambda m:m[0].upper() if m[0].casefold() in {'gbr','dj','mc'} else m[0].title(),value)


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

    def checked(self,label,artists):
        label=key(label);artists=members(artists)
        roster=self.db.one('SELECT id FROM record_labels WHERE id=?',(label,))
        if not roster:raise ValueError('Choose a label')
        allowed={row['id'] for row in self.db.all('SELECT id FROM record_artists WHERE label_id=?',(label,))}
        if not set(artists).issubset(allowed):raise ValueError('Choose artists who belong to the label')
        return label,artists

    def roster(self):
        labels=self.db.all('SELECT * FROM record_labels ORDER BY name COLLATE NOCASE')
        artists=self.db.all('SELECT * FROM record_artists ORDER BY name COLLATE NOCASE')
        for label in labels:label['artists']=[artist for artist in artists if artist['label_id']==label['id']]
        return labels

    def profile(self,value):
        label=key(value.get('label'));artist=key(value.get('artist'))
        caption=value.get('caption','')
        name=value.get('name')
        if name is not None and (not isinstance(name,str) or not name.strip() or len(name)>120):
            raise ValueError('Use a display name of up to 120 characters')
        if name is not None:
            name=name.strip()
        if not label or len(label)>120 or len(artist)>120 or ',' in label or ',' in artist:
            raise ValueError('Use a label and artist name of up to 120 characters')
        if not isinstance(caption,str) or len(caption)>5000:raise ValueError('Use a profile caption up to 5,000 characters')
        image=None
        if value.get('image'):
            raw=base64.b64decode(value['image'],validate=True)
            if not 0<len(raw)<=8*1024**2:raise ValueError('Choose an image up to 8 MiB')
            from _gbr_cloud.images import dimensions
            dimensions(raw)
            suffix=('.png' if raw.startswith(b'\x89PNG') else '.jpg' if raw.startswith(b'\xff\xd8') else '.webp')
            image=sha256(raw).hexdigest()+suffix
            self.images.mkdir(parents=True,exist_ok=True)
            (self.images/image).write_bytes(raw)
        with self.db.transaction() as connection:
            self.register(connection,label,[artist] if artist else [])
            if artist:
                connection.execute('UPDATE record_artists SET name=coalesce(?,name),caption=?,image=coalesce(?,image) WHERE label_id=? AND id=?',
                                   (name,caption.strip(),image,label,artist))
            else:
                connection.execute('UPDATE record_labels SET name=coalesce(?,name),caption=?,image=coalesce(?,image) WHERE id=?',
                                   (name,caption.strip(),image,label))
        return self.roster()
