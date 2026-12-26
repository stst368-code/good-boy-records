"""Read-only paged Writing export; never modify R2 or catalogue relationships."""
import asyncio
import json
from datetime import datetime, timezone
from .codec import get_json, sha
from .hosted_inputs import BENCH_SONG

LYRIC_FIELDS={'song_id','title','variant_id','version_name','input_id','revision','is_current','enabled',
              'version_note','updated_at','editor','language','label','artists','album_name','album_position',
              'inspiration_author','inspiration_track','cluster','style','lyrics','caption'}
CAPTION_FIELDS={'caption_id','cluster','subgroup','style','version','source','revision','is_current','enabled',
                'version_count','note','desktop_notes','updated_at','caption'}

def fields_for(fields, allowed):
    names=fields.split(',') if fields else []
    if not names or set(names)-allowed:
        raise ValueError('Choose valid export fields')
    return list(dict.fromkeys(names))

def project(row,fields):
    return {name:row.get(name) for name in fields}

async def lyric_page(studio,profile,staff,fields,history,offset):
    fields=fields_for(fields,LYRIC_FIELDS)
    offset=max(0,offset)
    # Small pages bound R2 request concurrency and payload size. Include disabled,
    # and retain the normal generation account's song-access restriction.
    limit=20
    join='r.input_id=i.id'+('' if history else ' AND r.revision=i.revision')
    rows=await studio.db.all(f"""SELECT i.id input_id,i.song_key song_id,i.variant_key variant_id,
      coalesce(m.title,i.title) title,coalesce(r.revision,i.revision) revision,i.revision current_revision,
      coalesce(r.payload_key,i.payload_key) payload_key,coalesce(r.created_at,i.updated_at) updated_at,r.editor,
      m.metadata_json song_metadata,v.metadata_json variant_metadata,
      coalesce((SELECT enabled FROM gbr_cloud_input_availability WHERE kind='lyrics' AND identifier=i.id),1) enabled
      FROM gbr_cloud_writing_inputs i LEFT JOIN gbr_cloud_writing_revisions r ON {join}
      LEFT JOIN catalogue_songs m ON m.song_id=i.song_key
      LEFT JOIN catalogue_variants v ON v.song_id=i.song_key AND v.variant_id=i.variant_key
      WHERE i.song_key<>? AND (?=1 OR EXISTS(SELECT 1 FROM gbr_cloud_member_tracks mt WHERE mt.username=? AND mt.song_key=i.song_key))
      ORDER BY i.id,coalesce(r.revision,i.revision) LIMIT ? OFFSET ?""",
      (BENCH_SONG,staff,profile['username'],limit+1,offset))
    identity={'song_id','title','variant_id','input_id','revision','is_current','enabled','updated_at','editor'}
    # Metadata and text requests read the exact saved revision payload; ID-only
    # exports need only the catalogue query.
    async def entry(row):
        current=row['revision']==row['current_revision']
        catalogue={**json.loads(row['song_metadata'] or '{}'),**json.loads(row['variant_metadata'] or '{}')}
        meta={}
        if set(fields)-identity:
            payload=await get_json(studio.bucket,json.loads(row['payload_key']))
            meta=payload['metadata']
        # Historical metadata is the frozen revision; current uses the same
        # identity/metadata precedence as the Writing editor.
        merged={**catalogue,**meta} if current else meta
        if current and 'version_name' in catalogue:merged['version_name']=catalogue['version_name']
        if 'artists' not in merged and merged.get('artist'):merged['artists']=[a.strip() for a in merged['artist'].split(',') if a.strip()]
        return project({**merged,**row,'enabled':bool(row['enabled']),'is_current':current},fields)
    result=[]
    for i in range(0,min(limit,len(rows)),4):
        result.extend(await asyncio.gather(*(entry(row) for row in rows[i:min(i+4,limit)])))
    return {'rows':result,'next_offset':offset+limit if len(rows)>limit else None}

async def caption_page(studio,fields,history,offset):
    from .hosted_writing import stored,folder,subgroup
    fields=fields_for(fields,CAPTION_FIELDS)
    offset=max(0,offset)
    state,_=await stored(studio)
    base,rows=folder(state)
    disabled={r['identifier'] for r in await studio.db.all("SELECT identifier FROM gbr_cloud_input_availability WHERE kind='caption' AND enabled=0")}
    try:
        from ._caption_seed import DATES
    except ImportError:
        DATES={}
    # Page over current or historical revisions, not over individual fields or
    # the filtered library. Read the shared caption state only once per page.
    entries=[]
    for identifier,row in sorted(rows.items()):
        record=state['captions'].get(identifier)
        if record:
            revisions=sorted(record['versions']) if history else [record['current']]
            entries.extend((identifier,row,record,revision) for revision in revisions)
        else:entries.append((identifier,row,None,None))
    limit=40
    result=[]
    for identifier,row,record,revision in entries[offset:offset+limit]:
        if record:
            current=record['current']==revision
            entry=record['versions'][revision]
            note=entry.get('note','')
            raw=entry['caption'] if 'caption' in fields else None
            saved=entry.get('saved_at')
            desktop_notes=entry.get('desktop_notes',[])
            count=len(record['versions'])
        else:
            path=row['template'].replace('\\','/')
            content=(base/path).read_bytes()
            revision=sha(content);current=True;count=1;note='';desktop_notes=[]
            raw=content.decode('utf-8-sig') if 'caption' in fields else None
            saved=DATES.get(path)
        result.append(project({'caption_id':identifier,'cluster':row['cluster'],'subgroup':subgroup(state,identifier,row['style_primary']),
          'style':row['style_primary'],'version':row.get('version',''),'source':'official' if row.get('template_source')=='minimax' and not record else 'custom',
          'revision':revision,'is_current':current,'enabled':identifier not in disabled,'version_count':count,'note':note,
          'desktop_notes':desktop_notes,'updated_at':datetime.fromtimestamp(saved,timezone.utc).isoformat() if isinstance(saved,(int,float)) else saved,'caption':raw},fields))
    return {'rows':result,'next_offset':offset+limit if len(entries)>offset+limit else None}
