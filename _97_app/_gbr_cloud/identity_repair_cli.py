"""Run on the existing paired desktop; no D1/R2 credentials or audio uploads."""
import json
import hashlib
import sqlite3
import time
from pathlib import Path
from contextlib import closing
from .client import CloudError, digest
from .identity_repair import clean, tag_evidence, source_yaml, merge_evidence


def local_evidence(database,item):
    gid=item['generation_id']
    if not Path(database).is_file():return None
    with closing(sqlite3.connect(Path(database).resolve().as_uri()+'?mode=ro',uri=True)) as db:
        db.row_factory=sqlite3.Row
        rows=db.execute("""SELECT g.audio_id,m.path,m.original_path,m.sha256,s.yaml_path,s.original_yaml_path,gm.yaml_archive_path
            FROM generations g JOIN generation_sources s ON s.generation_id=g.id JOIN media_files m ON m.id=s.media_id
            LEFT JOIN generation_metadata gm ON gm.generation_id=g.id WHERE g.id=? ORDER BY m.id DESC""",(gid,)).fetchall()
        for row in rows:
            if row['audio_id']!=item.get('audio_id'):continue
            path=next((Path(x) for x in (row['path'],row['original_path']) if x and Path(x).suffix.lower()=='.flac' and Path(x).is_file() and digest(Path(x))==row['sha256']),None)
            if path is None:continue
            if item.get('source_sha256') and row['sha256']!=item['source_sha256']:continue
            # Never match only by filename or PCM: two tag variants of the same
            # PCM may contain different authoring metadata.
            from mutagen.flac import FLAC
            sources=[];issues=[]
            for name in (row['original_yaml_path'],row['yaml_archive_path'],row['yaml_path'],str(path.with_suffix('.yaml')),str(path.with_suffix('.yml'))):
                if name and Path(name).is_file() and Path(name).stat().st_size<=8*1024**2:
                    sources.append(source_yaml(Path(name).read_text(encoding='utf-8-sig',errors='strict')))
                    if sources[-1]:break
            tags=FLAC(path).tags or {}
            embedded,disagreements=tag_evidence({k:v[0] for k,v in tags.items() if len(v)==1})
            sources.append(embedded);data,conflicts=merge_evidence(sources)
            for key in set(conflicts+disagreements):
                data.pop(key,None);issues.append('Conflicting local '+key)
            return {'generation_id':gid,'audio_id':row['audio_id'],'sha256':row['sha256'],'metadata':clean(data),'issues':issues,'conflicts':sorted(set(conflicts+disagreements))}
    return None


def save(path,data):
    temp=path.with_name(path.name+'.tmp')
    temp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    temp.replace(path)


def preview_page(client,prefix,cursor,size):
    """Retry read-only requests without advancing a checkpoint on failure."""
    while True:
        for attempt in range(3 if size==1 else 2):
            try:return client.request(prefix+'/preview',{'after':cursor,'limit':size}),size
            except (CloudError,OSError) as error:
                if isinstance(error,CloudError) and error.status not in (408,429,500,502,503,504):raise
                print(f'Preview request failed at page size {size}: {error}; retrying',flush=True)
                time.sleep(1+attempt*2)
        if size==1:
            # Isolate the recording using a lightweight candidate request.
            # If the service itself is unavailable, leave the saved cursor
            # untouched. Never infer an ID or skip a range of recordings.
            page=client.request(prefix+'/preview',{'after':cursor,'limit':1,'ids_only':True})
            if not page['rows']:return page,1
            row,=page['rows']
            if set(row)!={'generation_id'}:raise RuntimeError('Server requires the current identity repair API; checkpoint preserved')
            gid=row['generation_id']
            try:
                item,=client.request(prefix+'/preview',{'generation_id':gid})['rows']
            except (CloudError,OSError) as error:
                if isinstance(error,CloudError) and error.status not in (408,429,500,502,503,504):raise
                item={'generation_id':gid,'actions':[],'issues':['Preview request failed: '+str(error)],
                      'preview_failed':True,'needs_local':False}
            return {'rows':[item],'next':page['next']},1
        size=max(1,size//2)
        print('Reducing preview page size to',size,flush=True)


def run_repair(client,database,report_path,*,apply=False,limit=None,page_size=5):
    path=Path(report_path);prefix='/api/cloud/identity-repair'
    if apply:
        report=json.loads(path.read_text(encoding='utf-8'))
        if not report.get('complete') or report.get('format')!='gbr-identity-repair-v1':raise ValueError('Complete the preview before applying')
        applied=path.with_name(path.stem+'-applied.json')
        result=json.loads(applied.read_text(encoding='utf-8')) if applied.exists() else {'format':'gbr-identity-repair-v1','rows':{},'complete':False}
        preview_hash=hashlib.sha256(path.read_bytes()).hexdigest()
        if result.get('preview_sha256') not in (None,preview_hash):raise ValueError('Existing apply report belongs to a different preview; use a new report filename')
        result['preview_sha256']=preview_hash
        for item in report['rows']:
            gid=item['generation_id']
            if gid in result['rows'] and not result['rows'][gid].get('error'):continue
            if not item.get('actions'):continue
            try:
                local=local_evidence(database,item) if item.get('used_local') else None
                response=client.request(prefix+'/apply',{'generation_id':gid,'preview':item,'local':local})
                result['rows'][gid]=response
            except Exception as error:result['rows'][gid]={'error':str(error)}
            save(applied,result)
            print('Applied/check',gid[:16],result['rows'][gid].get('error') or result['rows'][gid].get('actions'),flush=True)
        result['complete']=True;save(applied,result)
        errors=sum('error' in v for v in result['rows'].values())
        print(json.dumps({'attempted':len(result['rows']),'errors':errors,'report':str(applied)},indent=2))
        return int(bool(errors))
    report={'format':'gbr-identity-repair-v1','rows':[],'complete':False,'cursor':''}
    if path.exists():
        previous=json.loads(path.read_text(encoding='utf-8'))
        if previous.get('format')=='gbr-identity-repair-v1' and not previous.get('complete'):report=previous
    while True:
        remaining=limit-len(report['rows']) if limit else page_size
        if remaining<=0:break
        page,page_size=preview_page(client,prefix,report['cursor'],min(page_size,remaining))
        for item in page['rows']:
            if item.get('needs_local'):
                try:
                    local=local_evidence(database,item)
                    if local:
                        item=client.request(prefix+'/preview',{'generation_id':item['generation_id'],'local':local})['rows'][0]
                        item['used_local']=True
                except Exception as error:item.setdefault('warnings',[]).append('Local fallback: '+str(error))
            report['rows'].append(item)
        report['cursor']=page['next'] or ''
        report['complete']=not page['next'] or bool(limit and len(report['rows'])>=limit)
        save(path,report)
        print('Previewed',len(report['rows']),'exceptions',flush=True)
        if report['complete']:break
    report['complete']=True;save(path,report)
    print(json.dumps({'checked':len(report['rows']),'actionable':sum(bool(r.get('actions')) for r in report['rows']),
        'unresolved':sum(bool(r.get('issues')) for r in report['rows']),
        'preview_failed':sum(bool(r.get('preview_failed')) for r in report['rows']),'report':str(path)},indent=2))
    return 0
