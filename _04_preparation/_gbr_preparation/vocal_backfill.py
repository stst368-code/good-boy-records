"""Idempotent annotation migration; no audio decoding, inference or resampling."""
from pathlib import Path
from copy import deepcopy
import hashlib
import json
import os
import sqlite3
from datetime import datetime, timezone
from _gbr_vocals import annotate

KEY='vocal-lanes-v1'


def convert(value):
    if not isinstance(value,dict):return value
    result=deepcopy(value)
    if isinstance(result.get('words'),list) and all(isinstance(w,dict) for w in result['words']):
        result['words']=annotate(result['words'])
    for key in ('project','song_project'):
        if isinstance(result.get(key),dict):result[key]=convert(result[key])
    return result


def run(database,root,repeat=False,dry_run=False):
    """Write changed JSON to new files; retain originals and a rollback journal."""
    root=Path(root);report={'status':'done','tasks':0,'files':0,'missing':[],'errors':[]}
    with sqlite3.connect(database,timeout=60) as db:
        db.row_factory=sqlite3.Row
        previous=db.execute("SELECT value_json FROM platform_settings WHERE key=?",(KEY,)).fetchone()
        if previous and not repeat:return {**json.loads(previous[0]),'already_applied':True}
        folder=root/'_97_app/_runtime/migrations'/KEY
        if not dry_run:folder.mkdir(parents=True,exist_ok=True)
        journal=folder/(datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f')+'.jsonl')
        def record(value):
            if not dry_run:
                with journal.open('a',encoding='utf-8') as f:f.write(json.dumps(value,ensure_ascii=False)+'\n')
        # One transaction keeps references and the receipt coherent. Old files
        # are retained; an interruption can only leave an unreferenced new JSON.
        with db:
            for row in db.execute("SELECT id,recipe_json FROM processing_tasks WHERE status NOT IN ('queued','running')"):
                try:
                    before=json.loads(row['recipe_json']);after=convert(before)
                    if after==before:continue
                    record({'table':'processing_tasks','id':row['id'],'recipe_json':row['recipe_json']})
                    if not dry_run:db.execute('UPDATE processing_tasks SET recipe_json=? WHERE id=?',(json.dumps(after,ensure_ascii=False,separators=(',',':')),row['id']))
                    report['tasks']+=1
                except (ValueError,TypeError) as exc:report['errors'].append({'id':row['id'],'error':str(exc)})
            rows=db.execute("SELECT * FROM generation_artifacts WHERE kind IN ('lyric_alignment','lyric_edit','project_lyrics')").fetchall()
            for row in rows:
                try:
                    from _gbr_layout import relocated_path
                    path=Path(relocated_path(row['uri']))
                    if not path.is_file():report['missing'].append(row['id']);continue
                    raw=path.read_bytes()
                    if hashlib.sha256(raw).hexdigest()!=row['sha256']:raise ValueError('Existing JSON checksum differs; retained original')
                    before=json.loads(raw);after=convert(before)
                    if after==before:continue
                    encoded=(json.dumps(after,ensure_ascii=False,sort_keys=True,separators=(',',':'))+'\n').encode()
                    sha=hashlib.sha256(encoded).hexdigest();destination=path.with_name(sha+'.json')
                    record({'table':'generation_artifacts','id':row['id'],'uri':row['uri'],'sha256':row['sha256'],'size_bytes':row['size_bytes']})
                    if not dry_run:
                        if destination.exists() and destination.read_bytes()!=encoded:raise ValueError('Annotation hash collision')
                        temporary=destination.with_suffix('.tmp');temporary.write_bytes(encoded);os.replace(temporary,destination)
                        db.execute('UPDATE generation_artifacts SET uri=?,sha256=?,size_bytes=? WHERE id=?',(str(destination),sha,len(encoded),row['id']))
                    report['files']+=1
                except (OSError,ValueError,TypeError) as exc:report['errors'].append({'id':row['id'],'error':str(exc)})
            report['journal']=str(journal);report['completed_at']=datetime.now(timezone.utc).isoformat()
            if report['errors'] or report['missing']:report['status']='attention'
            if not dry_run:db.execute("INSERT INTO platform_settings(key,value_json,updated_at) VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json,updated_at=excluded.updated_at",(KEY,json.dumps(report),report['completed_at']))
    return report
