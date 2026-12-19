"""Upload reviewed Preparation bundles without moving or deleting local files."""
import base64
from contextlib import closing
import gzip
import json
import mimetypes
from pathlib import Path
import sqlite3

from .client import digest,CloudError
from .codec import canonical, MAX_JSON


def related_records(database,gid,*,bookmark=False):
    """Copy the recording's FK closure, parent-first, retaining exact typed BLOBs."""
    with closing(sqlite3.connect(Path(database).resolve().as_uri()+'?mode=ro',uri=True)) as connection:
        connection.row_factory=sqlite3.Row;connection.execute('BEGIN')
        pending={};ordered=[];visiting=set()
        quoted=lambda value:'"'+value.replace('"','""')+'"'
        def add(table,row):
            values=dict(row);key=(table,values.pop('__rid'))
            if key in pending:return
            pending[key]=True
            info=list(connection.execute('PRAGMA table_info('+quoted(table)+')'))
            keys=[c['name'] for c in sorted(info,key=lambda c:c['pk']) if c['pk']]
            foreign={}
            for fk in connection.execute('PRAGMA foreign_key_list('+quoted(table)+')'):
                foreign.setdefault(fk['id'],[]).append(fk)
            for group in foreign.values():
                parent=group[0]['table'];parent_info=list(connection.execute('PRAGMA table_info('+quoted(parent)+')'))
                pk=[c['name'] for c in sorted(parent_info,key=lambda c:c['pk']) if c['pk']]
                columns=[f['to'] or pk[f['seq']] for f in group];args=[values[f['from']] for f in group]
                if any(v is None for v in args):continue
                query='SELECT rowid __rid,* FROM '+quoted(parent)+' WHERE '+' AND '.join(quoted(c)+' IS ?' for c in columns)
                match=connection.execute(query,args).fetchone()
                if match:add(parent,match)
            clean={k:{'bytes_base64':base64.b64encode(v).decode()} if isinstance(v,bytes) else v for k,v in values.items()}
            ordered.append({'table':table,'values':clean})
        for table,where,args in [('generations','id=?',(gid,)),('generation_metadata','generation_id=?',(gid,)),
                                 ('publishing_selection','generation_id=?',(gid,)),
                                 ('reviews','audio_id=(SELECT audio_id FROM generations WHERE id=?)',(gid,)),
                                 ('processing_tasks',"generation_id=? AND status='done'",(gid,))]:
            if bookmark and table=='publishing_selection':continue
            for row in connection.execute('SELECT rowid __rid,* FROM '+table+' WHERE '+where,args):add(table,row)
        return ordered


def bundle(prep,gid,*,bookmark=False,include_library=True):
    from _gbr_generation_lineage import LEDGER_ROWS,rank_history
    from _gbr_preparation.waveform import waveform
    from .core import now
    import soundfile as sf
    if bookmark:
        row=prep.capture.recording(gid)
        fields=json.loads(row.pop('parsed_json') or '{}')
        row.update(title=fields.get('title') or row['title'], cluster=fields.get('cluster'),
                   style=fields.get('style') or fields.get('style_primary') or fields.get('genre'), bookmarked=True)
    else:
        row=next(r for r in prep.projects(include_completed=True,focused=gid)['projects'] if r['generation_id']==gid)
    song=prep.song_projects.get(gid,ready=not bookmark)
    source_id=song.get('source_artifact_id')
    _,source=prep.source(gid,ready=not bookmark,artifact_id=source_id)
    info=sf.info(source);checksum=digest(source)
    source_info={'sha256':checksum,'size':source.stat().st_size,'duration':info.duration,'sample_rate':info.samplerate,'channels':info.channels}
    assets=[];paths={checksum:source}
    clips={sound['clip_id'] for sound in song['project']['sounds']}
    for item in prep.db.all('''SELECT DISTINCT a.* FROM generation_artifacts a LEFT JOIN processing_tasks t
         ON t.id=json_extract(a.metadata_json,'$.processing_task_id')
         WHERE t.generation_id=? OR json_extract(a.metadata_json,'$.source_generation_id')=? OR a.kind='sound_clip' ''',(gid,gid)):
        if not include_library and item['kind']=='sound_clip' and item['id'] not in clips:continue
        path=Path(item['uri'])
        if not path.is_file():continue
        checksum=digest(path)
        if checksum!=item['sha256']:raise ValueError('Preparation artifact changed: '+item['id'])
        assets.append({'id':item['id'],'kind':item['kind'],'sha256':checksum,'size':path.stat().st_size,'metadata':json.loads(item['metadata_json'])})
        paths[checksum]=path
    # Seeded clips are ordinary library assets, included once by their content hash.
    for sound in prep.sounds.list()['sounds'] if include_library or clips else []:
        if not include_library and sound['id'] not in clips:continue
        if any(a['id']==sound['id'] for a in assets):continue
        path=prep.sounds.audio(sound['id']);checksum=digest(path);paths[checksum]=path
        assets.append({'id':sound['id'],'kind':'sound_clip','sha256':checksum,'size':path.stat().st_size,'metadata':{k:v for k,v in sound.items() if not k.startswith('_')}})
    meta={k:v for k,v in prep.metadata.read(gid).items() if not k.startswith('_') and k!='path'}
    recording={k:v for k,v in row.items() if k not in {'archive_path','tasks','masters','artworks'}}
    summaries=prep.tasks(gid)
    for task in summaries:
        task['recipe']={k:v for k,v in task['recipe'].items() if k not in {'project','song_project','words','clips','files'}}
    payload={'recording':recording,'source':source_info,'song':{**song,'input_artifact_id':song.get('source_artifact_id')},'task_summaries':summaries,
             'initial_revision_id':song['revision_id'],'assets':assets,'waveform':waveform(prep,gid,source_id,ready=not bookmark),
             'editorial':prep.editorial(gid,source_id,ready=not bookmark),'yaml':meta,'identity':prep.metadata.catalogue(gid),'records':related_records(prep.db.path,gid,bookmark=bookmark)}
    if not bookmark:
        lineage=rank_history(prep.db.all(LEDGER_ROWS),scope='studio',through=now()[:10]).get(recording['audio_id'])
        if lineage:
            payload['generation_lineage']=lineage
    return payload,paths


def sync_recording(prep,client,gid,*,expected_head=None,bookmark=False,packed=False):
    payload,paths=bundle(prep,gid,bookmark=bookmark)
    for path in paths.values():client.upload(path)
    payload['expected_head_id']=expected_head
    route='/api/cloud/bookmarks/sync' if bookmark else '/api/cloud/sync'
    if packed:
        raw=canonical(payload).encode()
        if len(raw)>MAX_JSON:
            if len(raw)>3*MAX_JSON:
                raise ValueError('Recording history exceeds the bounded sync payload limit')
            compressed=gzip.compress(raw,mtime=0)
            if len(compressed)>MAX_JSON:
                raise ValueError('Compressed recording history exceeds the sync upload limit')
            return client.request(route,compressed,headers={'Content-Type':'application/vnd.gbr.sync+gzip'})
    return client.request(route,payload)
