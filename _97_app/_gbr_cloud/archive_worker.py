"""Inventory and copy lossless archives from an existing Studio database."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import gzip
import shutil
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
import time

from .client import CloudError
from .local_media import inventory, source_bundle, source_entry
from .source_manifest import MAX_GZIP_SOURCE

UNCOMPRESSED={'.wav','.aif','.aiff'}


class ReadOnlyCatalogue:
    def __init__(self,connection):
        self.connection=connection

    def all(self,sql,args=()):
        return [dict(row) for row in self.connection.execute(sql,args)]

    def one(self,sql,args=()):
        row=self.connection.execute(sql,args).fetchone()
        return dict(row) if row is not None else None


def eligible(row,cutoff,*,rejected_only=False):
    if row['publication_status'] in ('selected','published') or row['bookmarked'] or row.get('released_audio'):
        return False
    if rejected_only:return row['publication_status']=='rejected'
    if row['rejected']:
        return True
    try:
        created=datetime.fromisoformat(row['generation_timestamp'] or row['created_at'])
    except (TypeError,ValueError):
        return False
    return (created if created.tzinfo else created.replace(tzinfo=timezone.utc))<=cutoff


def encode_original(path,destination,size):
    if path.suffix.casefold() not in UNCOMPRESSED or size>MAX_GZIP_SOURCE:
        return path,'original'
    with path.open('rb') as original,destination.open('wb') as target:
        with gzip.GzipFile(fileobj=target,filename='',mode='wb',compresslevel=9,mtime=0) as archive:
            shutil.copyfileobj(original,archive,length=1024**2)
    return (destination,'gzip') if destination.stat().st_size<size else (path,'original')


def archive_recordings(database,*,older_days=30,samples=12,limit=None,client=None,rejected_only=False):
    cutoff=datetime.now(timezone.utc)-timedelta(days=older_days)
    path=Path(database).resolve(strict=True)
    result={'dry_run':client is None,'older_than_days':older_days,'rejected_only':rejected_only,'eligible_takes':0,'unavailable_takes':0,
            'protected_in_cloud':0,'original_bytes':0,'unique_original_bytes':0,'unique_compressible_bytes':0,'archived':0,
            'archive_bytes':0,'sample_original_bytes':0,'sample_archive_bytes':0,'sample_restore_seconds':0.,
            'sample_count':0,'errors':[]}
    originals=set();stored=set();samples_remaining=samples
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as conn,TemporaryDirectory(prefix='gbr-archive-') as temporary:
        conn.row_factory=sqlite3.Row
        conn.execute('PRAGMA query_only=ON')
        db=ReadOnlyCatalogue(conn);temporary=Path(temporary)
        for row,location in inventory(db):
            if not eligible(row,cutoff,rejected_only=rejected_only):
                continue
            if limit is not None and result['eligible_takes']>=limit:
                break
            result['eligible_takes']+=1
            gid=row['generation_id']
            if location is None:
                result['unavailable_takes']+=1
                continue
            file,registered=location
            try:
                source=source_entry(row,file,registered)
                raw_size,checksum=source['size'],source['sha256']
                unique=checksum not in originals
                originals.add(checksum);result['original_bytes']+=raw_size
                if unique:
                    result['unique_original_bytes']+=raw_size
                    if file.suffix.casefold() in UNCOMPRESSED and raw_size<=MAX_GZIP_SOURCE:result['unique_compressible_bytes']+=raw_size
                if client is not None:
                    indexed=client.request('/api/local-media/catalogue',{'takes':[source]})
                    if indexed['conflicts']:raise ValueError(indexed['conflicts'][0]['error'])
                    url='/api/local-media/archive/'+gid
                    status=client.request(url)
                    if status['archived']:
                        result['archived']+=1
                        continue
                    if status['protected']:
                        result['protected_in_cloud']+=1
                        continue
                    encoded,encoding=encode_original(file,temporary/'original.gz',raw_size)
                    uploaded=client.upload(encoded)
                    manifest=source_bundle(db,row,source)
                    saved=client.request(url,{'object_sha256':uploaded['sha256'],'encoding':encoding,'manifest':manifest})
                    if not saved['archived'] or saved['original_sha256']!=checksum:
                        raise ValueError('Cloud Studio did not confirm this original')
                    result['archived']+=1
                    if uploaded['sha256'] not in stored:
                        result['archive_bytes']+=saved['stored_bytes'];stored.add(uploaded['sha256'])
                elif unique and samples_remaining and file.suffix.casefold() in UNCOMPRESSED and raw_size<=MAX_GZIP_SOURCE:
                    encoded,encoding=encode_original(file,temporary/'sample.gz',raw_size)
                    raw_stream=gzip.open if encoding=='gzip' else open
                    started=time.monotonic()
                    with raw_stream(encoded,'rb') as stream:
                        while stream.read(1024**2):
                            pass
                    result['sample_restore_seconds']+=time.monotonic()-started
                    result['sample_original_bytes']+=raw_size
                    result['sample_archive_bytes']+=encoded.stat().st_size
                    result['sample_count']+=1
                    samples_remaining-=1
            except (OSError,ValueError,KeyError,CloudError) as error:
                result['errors'].append({'generation_id':gid,'error':str(error)})
    result['sample_restore_seconds']=round(result['sample_restore_seconds'],3)
    ratio=result['sample_archive_bytes']/result['sample_original_bytes'] if result['sample_original_bytes'] else 1
    result['estimated_archive_bytes']=round(result['unique_original_bytes']-result['unique_compressible_bytes']*(1-ratio))
    return result
