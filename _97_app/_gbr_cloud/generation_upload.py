"""Deliver opted-in output to private R2 before removing the desktop staging audio."""
import base64
import json
from pathlib import Path
import time

from _gbr_genre_roots import normalize_genres
from .client import digest
from .codec import sha
from .core import now
from .ingest_fields import scalar_metadata


def bundle(path,row):
    from _gbr_preparation.editorial import lyric_words, position_lyrics
    from _gbr_preparation.mastering import DEFAULT_MIX
    from _gbr_preparation.metadata import lyric_hash
    from _gbr_preparation.waveform import source_waveform
    from _gbr_lyrics import language_value
    from _review.indexer import audio_identity, as_text, first, metadata_for
    from _review.util import dumps

    _,raw,yaml,metadata,embedded,status,error=metadata_for(path)
    if not raw or status not in ('valid','embedded') or metadata.get('gbr_run_id')!=row['run_id']:
        raise ValueError('The staged take is missing its completed generation metadata')
    key=str(first(metadata,'song_id','canonical_song_id'))
    if key!=str(row['song_id']):raise ValueError('The staged take belongs to a different track')
    pcm,info=audio_identity(path);checksum=row['sha256'];stamp=row['completed_at'] or now()
    yaml_digest=sha(raw);metadata_key=sha(dumps({'yaml':yaml_digest,'metadata':metadata}).encode())
    gid=sha((pcm+metadata_key).encode());song=sha(key.encode())
    # The recording ID is based on the unmodified source.
    metadata=normalize_genres(dict(metadata))
    title=str(metadata.get('title') or row['title'])
    style=as_text(first(metadata,'style_primary','style','genre')) or 'Genre unspecified'
    cluster=as_text(metadata.get('cluster'))
    language=language_value(metadata.get('language'),metadata.get('lyrics',''))
    words=lyric_words(metadata.get('lyrics',''),language);lyrics_digest=lyric_hash(metadata)
    audio={**info,'id':pcm,'pcm_sha256':pcm,'created_at':stamp}
    records=[
        {'table':'songs','values':{'id':song,'title':title,'genre':style,'cluster':cluster}},
        {'table':'audio','values':audio},
        {'table':'generations','values':{'id':gid,'audio_id':pcm,'song_id':song,'metadata_key':metadata_key,
            'generation_timestamp':stamp,'original_filename':path.name,'original_directory':'Cloud Review',
            'source':as_text(metadata.get('generation_source')),'created_at':stamp}},
        {'table':'generation_metadata','values':{'generation_id':gid,'yaml_sha256':yaml_digest,'raw_yaml':yaml,
            'raw_yaml_bytes':{'bytes_base64':base64.b64encode(raw).decode('ascii')},
            'parsed_json':dumps(metadata),'embedded_json':dumps(embedded),'metadata_status':status,'error':error,
            **scalar_metadata(metadata)}},
    ]
    duration=info['duration']
    project={'version':1,'segments':[{'id':gid[:32],'kind':'audio','start':0,'end':duration,'mode':'normal',
                'gain_db':0,'effects':[],'effect_offset':0,'label':'Original music'}],
             'sounds':[],'words':position_lyrics(words,duration),'approved':False,'language':language,
             'artwork_id':None,'stem_task_id':None,'mix':{**DEFAULT_MIX,'limiter_db':-1},
             'lighting':{'sensitivity':1,'cues':[]}}
    return {'recording':{'generation_id':gid,'audio_id':pcm,'title':title,'style':style,'cluster':cluster,
                         'song_key':key,'song_id':row['song_id'],'variant_id':row['variant_id'],'cloud_review':True},
            'source':{'sha256':checksum,'size':row['size_bytes'],'duration':duration,
                      'sample_rate':info['sample_rate'],'channels':info['channels']},
            'song':{'project':project,'input_artifact_id':None,'lyrics_sha256':lyrics_digest},
            'waveform':source_waveform(path,checksum),
            'editorial':{'words':words,'approved':False,'language':language,'duration':duration,
                         'sensitivity':1,'sections':[],'features':None,'lyric_task_id':None},
            'yaml':{'metadata':metadata,'yaml':yaml,'original_yaml':yaml,'sha256':yaml_digest,'editable':False},
            'assets':[],'records':records}


def upload_pending(db,client,root,stop):
    """The ledger retains the verified R2 URI, and a restart can finish staging cleanup."""
    if not root.is_dir():return []
    rows=db.all('''SELECT a.*,r.song_id,r.variant_id,r.title,r.completed_at FROM generation_artifacts a
        JOIN generation_runs r ON r.id=a.run_id JOIN generation_batches b ON b.id=r.batch_id
        WHERE a.kind='audio' AND r.status='succeeded'
          AND EXISTS(SELECT 1 FROM generation_attempts attempt WHERE attempt.id=json_extract(a.metadata_json,'$.attempt_id')
                     AND attempt.status='succeeded')
          AND json_extract(b.policy_json,'$.cloud_review_origin')=?
          AND (a.uri NOT GLOB 'r2://*' OR json_extract(a.metadata_json,'$.cloud_staging') IS NOT NULL)
          AND coalesce(json_extract(a.metadata_json,'$.cloud_retry_at'),0)<=?
        ORDER BY r.completed_at,a.id LIMIT 8''',(client.url,time.time()))
    errors=[]
    for row in rows:
        if stop.is_set():break
        try:
            info=json.loads(row['metadata_json'])
            path=Path(info.get('cloud_staging') or row['uri'])
            if path.is_symlink() or path.suffix.lower()!='.flac' or not path.resolve().is_relative_to(root.resolve()):
                raise ValueError('Cloud review audio must be in the generation staging folder')
            if 'cloud_staging' not in info:
                if digest(path)!=row['sha256']:raise ValueError('The staged FLAC changed after generation')
                payload=bundle(path,row)
                try:
                    from .signal_worker import analyse
                    from .signal_analysis import clean
                    payload['audio_analysis']=clean(analyse(path,row['sha256']),payload['source'])
                except Exception as error:
                    print('Original audio analysis deferred: '+str(error),flush=True)
                uploaded=client.upload(path)
                if uploaded!={'sha256':row['sha256'],'size':row['size_bytes']}:
                    raise ValueError('The uploaded FLAC does not match the generation ledger')
                saved=client.request('/api/collaboration/ingest',payload)
                if saved.get('source_sha256')!=row['sha256'] or saved.get('generation_id')!=payload['recording']['generation_id']:
                    raise ValueError('Cloud Studio did not confirm this take')
                uri='r2://gbr-studio-data/'+saved['key']
                if not db.execute('''UPDATE generation_artifacts SET uri=?,metadata_json=json_set(metadata_json,
                    '$.cloud_staging',?,'$.cloud_generation_id',?) WHERE id=? AND uri=?''',
                    (uri,str(path),saved['generation_id'],row['id'],row['uri'])):continue
            # The guarded upload and recorded receipt precede any local deletion.
            if path.is_file():
                if digest(path)!=row['sha256']:raise ValueError('The staged FLAC changed and was retained')
                path.unlink(missing_ok=True)
            db.execute('''UPDATE generation_artifacts SET metadata_json=json_remove(metadata_json,
                '$.cloud_staging','$.cloud_retry_at','$.cloud_upload_error') WHERE id=?''',(row['id'],))
        except (KeyError,OSError,RuntimeError,ValueError) as error:
            message=str(error)[:500]
            db.execute('''UPDATE generation_artifacts SET metadata_json=json_set(metadata_json,
                '$.cloud_retry_at',?,'$.cloud_upload_error',?) WHERE id=?''',(time.time()+60,message,row['id']))
            errors.append(row['run_id'][:12]+': '+message)
    return errors
