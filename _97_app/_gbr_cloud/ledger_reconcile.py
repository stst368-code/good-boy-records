"""Compare and import missing legacy history without replacing live D1 edits."""
import base64
from contextlib import closing
import json
import sys
import time
from pathlib import Path

from .codec import canonical, pack, sha

TABLES=frozenset({
    'songs','audio','generations','generation_metadata','reviewers','assessments','reviews','bookmarks',
    'publishing_selection','catalogue_songs','catalogue_variants','source_documents','generation_batches',
    'generation_batch_inputs','generation_runs','worker_sessions','generation_attempts',
    'generation_timing_spans','generation_resource_measurements','generation_artifacts','generation_output_links',
    'analyses','audio_events','segments','legacy_import_sources','legacy_generation_jobs',
    'legacy_generation_timings','legacy_generation_hardware','legacy_output_links',
})
DECISION_TABLES=frozenset({'songs','audio','generations','generation_metadata','reviewers','assessments','reviews','bookmarks','publishing_selection','catalogue_songs','catalogue_variants'})
LOCAL_FIELDS={
    'audio':{'archive_path':None,'archive_stem':None,'archive_bucket':None},
    'generations':{'original_directory':'Paired worker'},
    'generation_metadata':{'yaml_archive_path':None},
    'analyses':{'preview_path':'','spectrogram_path':''},
    'source_documents':{'source_path':None},
    'legacy_import_sources':{'original_path':'Paired worker'},
}


def quote(identifier):
    return '"'+identifier.replace('"','""')+'"'


def encoded(value):
    return {'bytes_base64':base64.b64encode(value).decode()} if isinstance(value,bytes) else value


def decoded(value):
    if isinstance(value,dict):
        if set(value)!={'bytes_base64'}:raise ValueError('Invalid binary ledger value')
        return base64.b64decode(value['bytes_base64'],validate=True)
    if isinstance(value,list):raise ValueError('Invalid ledger value')
    return value


def fingerprint(values,ignored,refs=None):
    result={}
    for key,value in values.items():
        if key in ignored:continue
        if refs and key in refs:
            ref=refs[key]
            result[key]={'payload_sha256':ref['sha256'],'payload_type':ref['type']}
        elif isinstance(value,(bytes,bytearray,memoryview,list)):
            result[key]={'payload_sha256':sha(bytes(value)),'payload_type':'bytes'}
        elif isinstance(value,str):
            result[key]={'payload_sha256':sha(value.encode()),'payload_type':'text'}
        elif isinstance(value,float) and value.is_integer():
            result[key]=int(value)
        else:
            result[key]=value
    return sha(canonical(result).encode())


async def compare(studio,table,rows,apply,probe=False):
    from .recording_sources import HEX256

    info=await studio.db.all('PRAGMA table_info('+quote(table)+')')
    columns={r['name'] for r in info}
    keys=[r['name'] for r in sorted(info,key=lambda r:r['pk']) if r['pk']]
    if not keys:raise ValueError('This ledger table has no stable primary key')
    where=' AND '.join(quote(k)+' IS ?' for k in keys)
    skip=LOCAL_FIELDS.get(table,{})
    results=[];prepared=[]
    for row in rows:
        if not isinstance(row,dict):raise ValueError('Invalid ledger record')
        if probe:
            selected=row.get('columns');checksum=row.get('fingerprint');identity=row.get('key')
            if (not isinstance(selected,list) or not selected or any(not isinstance(k,str) for k in selected)
                or len(selected)!=len(set(selected)) or set(selected)-columns or not set(keys)<=set(selected)
                or not isinstance(identity,list) or len(identity)!=len(keys)
                or not isinstance(checksum,str) or not HEX256.fullmatch(checksum)):
                raise ValueError('Invalid ledger fingerprint request')
            identity=list(map(decoded,identity))
            values=dict.fromkeys(selected)
        elif not isinstance(row,dict) or set(row)-columns or not set(keys)<=set(row):
            raise ValueError('The source ledger schema differs for '+table)
        else:
            values={k:decoded(v) for k,v in row.items()}
            identity=[values[k] for k in keys]
            checksum=fingerprint(values,skip)
        prepared.append((values,identity,checksum))
    # Compare in bounded SQL batches rather than two D1 round trips per record.
    selected=list(dict.fromkeys(k for values,_,_ in prepared for k in values))
    current_by_index={};refs_by_id={}
    chunk_size=min(24,80//(len(keys)+1))
    for start in range(0,len(prepared),chunk_size):
        chunk=prepared[start:start+chunk_size]
        names=['ordinal',*['k'+str(i) for i in range(len(keys))]]
        params=[v for i,(_,identity,_) in enumerate(chunk,start) for v in (i,*identity)]
        placeholders=','.join('('+','.join('?' for _ in names)+')' for _ in chunk)
        match=' AND '.join('t.'+quote(k)+' IS q.k'+str(i) for i,k in enumerate(keys))
        fields=','.join('t.'+quote(k) for k in selected)
        found=await studio.db.all('WITH q('+','.join(names)+') AS (VALUES '+placeholders+') SELECT q.ordinal AS __gbr_index,t.rowid AS __gbr_rowid,'+fields+' FROM q JOIN '+quote(table)+' t ON '+match,params)
        for current in found:current_by_index[current.pop('__gbr_index')]=current
        ids=list({current['__gbr_rowid'] for current in found})
        if ids:
            for ref in await studio.db.all('SELECT row_id,column_name,reference_json FROM _gbr_payload_refs WHERE table_name=? AND row_id IN (SELECT value FROM json_each(?))',(table,canonical(ids))):
                refs_by_id.setdefault(ref['row_id'],{})[ref['column_name']]=json.loads(ref['reference_json'])
    for index,(values,identity,checksum) in enumerate(prepared):
        field_sql=','.join(map(quote,values))
        current=current_by_index.get(index)
        if current is not None:
            refs=refs_by_id.get(current['__gbr_rowid'],{})
            state='same' if checksum==fingerprint({k:current[k] for k in values},skip,refs) else 'conflict'
            results.append({'key':identity,'status':state})
            continue
        if table in ('catalogue_songs','catalogue_variants'):
            from .lyric_migration import retired_projection
            if await retired_projection(studio,table,dict(zip(keys,identity))):
                results.append({'key':identity,'status':'conflict','reason':'Retired by approved lyric migration'})
                continue
        if not apply:
            results.append({'key':identity,'status':'missing'})
            continue
        values.update({k:v for k,v in skip.items() if k in values})
        parameters=[];refs={}
        for column,value in values.items():
            raw=value if isinstance(value,bytes) else value.encode() if isinstance(value,str) else None
            if raw is not None and len(raw)>16000 and column not in keys:
                ref,compressed=pack(raw,'bytes' if isinstance(value,bytes) else 'text')
                await studio.bucket.put(ref['key'],compressed,'application/gzip')
                refs[column]=ref
                value=canonical({'payload':ref}) if isinstance(value,str) else b''
            parameters.append(value)
        placeholders=','.join('?' for _ in values)
        insert='INSERT INTO '+quote(table)+'('+field_sql+') VALUES('+placeholders+')'
        statements=[(insert,parameters)]
        for column,ref in refs.items():
            statements.append(('INSERT INTO _gbr_payload_refs SELECT ?,rowid,?,? FROM '+quote(table)+' WHERE '+where,
                               (table,column,canonical(ref),*identity)))
        try:
            await studio.db.batch(statements)
        except Exception as error:
            reason=str(error)
            if 'constraint' not in reason.lower():raise
            results.append({'key':identity,'status':'conflict','reason':'A parent key or uniqueness rule differs in D1'})
        else:
            results.append({'key':identity,'status':'imported'})
    return {'rows':results}


def router(studio,body):
    from fastapi import APIRouter, Request

    from .recording_sources import paired

    routes=APIRouter(prefix='/api/cloud/ledger')

    @routes.post('/reconcile')
    async def reconcile(request:Request):
        paired(request);value=await body(request)
        table=value.get('table');rows=value.get('rows')
        if not isinstance(table,str) or table not in TABLES or not isinstance(rows,list) or not 1<=len(rows)<=(24 if value.get('apply') else 72):
            raise ValueError('Send up to 72 comparison records or 24 import records from a supported history table')
        if type(value.get('apply',False)) is not bool or (value.get('apply') and value.get('probe')):
            raise ValueError('Specify a history comparison or an additive import')
        return await compare(studio(request),table,rows,value.get('apply',False),value.get('probe',False) is True)

    return routes


def probe_request(client,route,payload):
    for retry in range(4):
        try:return client.request(route,payload)['rows']
        except Exception as error:
            if getattr(error,"status",None) not in (429,500,502,503,504):raise
            if retry==1 and len(payload['rows'])>1:
                # Resource-limit failures can be specific to this batch, not D1 as a whole.
                mid=len(payload['rows'])//2
                return probe_request(client,route,{**payload,'rows':payload['rows'][:mid]})+probe_request(client,route,{**payload,'rows':payload['rows'][mid:]})
            if retry==3:raise
            time.sleep(2**retry)


def reconcile_snapshot(client,database,*,apply=False,limit=None,decisions_only=False,checkpoint=None):
    import sqlite3
    from _gbr_database.d1_export import table_order
    from _gbr_payloads import PayloadStore, restore_audit

    database=Path(database).resolve(strict=True)
    store=PayloadStore.for_database(database)
    report={'applied':apply,'decisions_only':decisions_only,'complete':False,'tables':{},'conflicts':[]}
    if checkpoint:checkpoint(report)
    with closing(sqlite3.connect(database.as_uri()+'?mode=ro',uri=True)) as conn:
        conn.row_factory=sqlite3.Row;conn.execute('BEGIN')
        for table in table_order(conn):
            if table not in (DECISION_TABLES if decisions_only else TABLES):continue
            counts=dict.fromkeys(['same','missing','imported','conflict'],0)
            report['tables'][table]=counts
            print('Comparing '+table,file=sys.stderr,flush=True)
            query='SELECT * FROM '+quote(table)+' ORDER BY rowid'
            if limit is not None:query+=' LIMIT '+str(limit)
            rows=[];size=0
            keys=[row['name'] for row in sorted(conn.execute('PRAGMA table_info('+quote(table)+')'),key=lambda item:item['pk']) if row['pk']]
            if not keys:continue

            def flush():
                route='/api/cloud/ledger/reconcile'
                probes=[{'key':[row[k] for k in keys],'columns':list(row),
                         'fingerprint':fingerprint({k:decoded(v) for k,v in row.items()},LOCAL_FIELDS.get(table,{}))}
                        for row in rows]
                try:
                    results=probe_request(client,route,{'table':table,'rows':probes,'probe':True})
                    if len(results)!=len(probes) or any(r['key']!=p['key'] for r,p in zip(results,probes)):
                        raise ValueError('Unexpected ledger comparison response')
                except Exception as error:
                    report['error']={'table':table,'first_key':probes[0]['key'],'message':str(error)}
                    if checkpoint:checkpoint(report)
                    raise
                if apply:
                    positions=[i for i,row in enumerate(results) if row['status']=='missing']
                    if positions:
                        inserted=client.request(route,{'table':table,'rows':[rows[i] for i in positions],'apply':True})['rows']
                        for index,value in zip(positions,inserted):results[index]=value
                for row in results:
                    counts[row['status']]+=1
                    if row['status']=='conflict' and (decisions_only or len(report['conflicts'])<100):
                        report['conflicts'].append({'table':table,**row})
                if checkpoint:checkpoint(report)

            for row in conn.execute(query):
                values={key:encoded(restore_audit(value,store)) for key,value in dict(row).items()}
                length=len(canonical(values).encode())
                if rows and (len(rows)>=(24 if apply else 72) or size+length>8*1024**2):
                    flush();rows=[];size=0
                rows.append(values);size+=length
            if rows:flush()
    report['complete']=limit is None
    if checkpoint:checkpoint(report)
    return report


def audit_decisions(client,database,preview):
    """Read actual decision differences via existing fingerprint endpoint.

    No cloud deployment or writes needed. The previous report identifies
    identity conflicts; publication status probes deliberately exclude dates.
    """
    import sqlite3
    from collections import Counter

    path=Path(database).resolve(strict=True)
    previous=json.loads(Path(preview).read_bytes())
    if previous.get('applied') or not previous.get('decisions_only') or previous.get('complete') is False:
        raise ValueError('Use the original read-only decisions-only preview')
    result={'read_only':True,'publishing':[], 'missing_bookmarks':[], 'identity_differences':[]}
    route='/api/cloud/ledger/reconcile'

    def probes(table,records):
        for start in range(0,len(records),72):
            batch=records[start:start+72]
            payload=[{'key':identity,'columns':list(values),'fingerprint':fingerprint(values,{})}
                     for identity,values in batch]
            replies=probe_request(client,route,{'table':table,'rows':payload,'probe':True})
            if len(replies)!=len(batch) or any(r['key']!=identity for r,(identity,_) in zip(replies,batch)):
                raise ValueError('Unexpected ledger comparison response')
            for (identity,values),reply in zip(batch,replies):
                yield identity,values,reply['status']

    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as conn:
        conn.row_factory=sqlite3.Row
        conn.execute('BEGIN')
        rows=[dict(r) for r in conn.execute('SELECT generation_id,status,updated_at FROM publishing_selection ORDER BY generation_id')]
        by_id={r['generation_id']:r for r in rows}
        initial=[([r['generation_id']],{'generation_id':r['generation_id'],'status':r['status']}) for r in rows]
        previous_conflicts={x['key'][0] for x in previous['conflicts'] if x['table']=='publishing_selection'}
        changed=[]
        for identity,values,state in probes('publishing_selection',initial):
            gid=identity[0];local=by_id[gid]
            if state=='missing':result['publishing'].append({**local,'cloud_status':None,'difference':'missing_row'})
            elif state=='conflict':changed.append(local)
            elif gid in previous_conflicts:
                result['publishing'].append({**local,'cloud_status':local['status'],'difference':'non_status_fields'})
        allowed={'not_selected','rejected','selected','published','withdrawn'}|{r['status'] for r in rows}
        candidates=[([r['generation_id']],{'generation_id':r['generation_id'],'status':status})
                    for r in changed for status in sorted(allowed-{r['status']})]
        cloud={}
        for identity,values,state in probes('publishing_selection',candidates):
            if state=='same':cloud[identity[0]]=values['status']
        result['publishing'].extend({**r,'cloud_status':cloud.get(r['generation_id']),
                                     'difference':'status_changed' if r['generation_id'] in cloud else 'status_unverified'} for r in changed)
        bookmarks=[dict(r) for r in conn.execute('SELECT generation_id,reviewer_id,created_at,updated_at FROM bookmarks')]
        lookup={(r['generation_id'],r['reviewer_id']):r for r in bookmarks}
        for identity,_,state in probes('bookmarks',[([r['generation_id'],r['reviewer_id']],
                     {k:r[k] for k in ('generation_id','reviewer_id')}) for r in bookmarks]):
            if state=='missing':result['missing_bookmarks'].append(lookup[tuple(identity)])
        for table,fields in [('audio',('pcm_sha256','duration','sample_rate','channels')),
                             ('generations',('audio_id','song_id','metadata_key'))]:
            pairs=[]
            for entry in previous['conflicts']:
                if entry['table']!=table:continue
                identity=entry['key']
                row=conn.execute('SELECT id,'+','.join(fields)+' FROM '+table+' WHERE id=?',identity).fetchone()
                if row:pairs.append((identity,dict(row)))
            for identity,values,state in probes(table,pairs):
                if state!='same':result['identity_differences'].append({'table':table,'key':identity,'status':state,'local':values})
    result['summary']={'publishing_differences':dict(Counter(r['difference'] for r in result['publishing'])),
                       'missing_publication_statuses':dict(Counter(r['status'] for r in result['publishing'] if r['difference']=='missing_row')),
                       'status_transitions':dict(Counter(r['status']+' -> '+str(r['cloud_status']) for r in result['publishing'] if r['difference']=='status_changed')),
                       'missing_bookmarks':len(result['missing_bookmarks']),
                       'identity_differences':dict(Counter(r['table'] for r in result['identity_differences']))}
    return result
