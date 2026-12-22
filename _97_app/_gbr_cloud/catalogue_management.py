"""Current catalogue assignments; original recording and revision blobs remain immutable."""
import json
from collections import defaultdict
from .codec import canonical,sha,MAX_JSON
from .core import Conflict,now

def name(value,limit=500):
    if not isinstance(value,str) or not value.strip() or len(value)>limit:
        raise ValueError('Enter a valid name')
    return value.strip()

def caption_index(state):
    from .hosted_writing import folder,listing
    base,rows=folder(state); index=defaultdict(set)
    def add(text,identifier):
        if text.strip():index[sha(' '.join(text.split()).encode())].add(identifier)
    for identifier,row in rows.items():
        add((base/row['template'].replace('\\','/')).read_text(encoding='utf-8-sig'),identifier)
        for entry in state['captions'].get(identifier,{}).get('versions',{}).values():
            add(entry['caption'],identifier)
    return {r['id']:r for r in listing(state)['captions']},index

async def caption_matches(s,state,*,include_missing=False):
    """Only exact, unique text matches are inferred; no title/style guessing."""
    catalogue,index=caption_index(state)
    rows=[];cursor='';frozen_cache={}
    while True:
        page=await s.db.all("""SELECT v.*,m.rowid __rid,json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.caption') caption_text,
            refs.reference_json caption_ref,
            coalesce(p.status,'not_selected') publication_status,g.title,coalesce(gen.generation_timestamp,gen.created_at) generated_at,
            (SELECT CASE WHEN count(DISTINCT b.payload_key)=1 THEN min(b.payload_key) END
              FROM generation_output_links l JOIN generation_runs r ON r.id=l.run_id
              JOIN gbr_cloud_generation_batches b ON b.id=r.batch_id WHERE l.review_generation_id=v.generation_id) frozen_ref,
            (SELECT json_extract(CASE WHEN json_valid(t.recipe_json) THEN t.recipe_json ELSE '{}' END,'$.track.artwork_url') FROM processing_tasks t
              WHERE t.generation_id=v.generation_id AND t.kind='release_prepare' AND t.status='done' ORDER BY t.rowid DESC LIMIT 1) artwork_url
            FROM gbr_catalogue_recordings v JOIN generations gen ON gen.id=v.generation_id JOIN songs g ON g.id=gen.song_id
            LEFT JOIN generation_metadata m ON m.generation_id=v.generation_id LEFT JOIN publishing_selection p ON p.generation_id=v.generation_id
            LEFT JOIN _gbr_payload_refs refs ON refs.table_name='generation_metadata' AND refs.row_id=m.rowid AND refs.column_name='parsed_json'
            WHERE v.generation_id>? ORDER BY v.generation_id LIMIT 150""",(cursor,))
        if not page:break
        cursor=page[-1]['generation_id']
        for row in page:
            cid=row['caption_id'];suggested=None
            if not cid or cid not in catalogue:
                metadata,frozen_id=await original_caption_evidence(s,row,frozen_cache,manifest=False) if include_missing else ({'caption':row.get('caption_text')},None)
                suggested=exact_caption(catalogue,index,row,metadata,frozen_id)
                if suggested:row['suggested_caption_id']=suggested
            for field in ('caption_text','caption_ref','frozen_ref','__rid'):row.pop(field,None)
            rows.append(row)
        if len(page)<150:break
    return catalogue,rows

async def original_caption_evidence(s,row,cache,*,manifest=True):
    """Read frozen job and original recording metadata, never current edited lyrics."""
    from .codec import get_json,unpack
    from .recording_settings import obj
    metadata={}
    ref=row.get('caption_ref')
    if ref:
        try:
            packed=json.loads(ref)
            metadata=obj(unpack(await s.bucket.read(packed['key'],MAX_JSON),packed))
        except (KeyError,ValueError,OSError):pass
    if row.get('caption_text') and not metadata.get('caption'):
        metadata['caption']=row['caption_text']
    if row.get('original_root') and not metadata.get('cluster'):
        metadata['cluster']=row['original_root']
    if row.get('original_style') and not metadata.get('style'):
        metadata['style']=row['original_style']
    frozen={}
    if row.get('frozen_ref'):
        ref=row['frozen_ref']
        if ref not in cache:
            try:cache[ref]=await get_json(s.bucket,json.loads(ref))
            except (KeyError,ValueError,OSError):cache[ref]={}
        frozen=cache[ref]
        metadata={**metadata,**{k:v for k,v in obj(frozen.get('metadata')).items() if v is not None and v!=''}}
    if manifest and not metadata.get('caption') and row.get('manifest_ref'):
        try:
            document=await get_json(s.bucket,json.loads(row['manifest_ref']))
            yaml=obj(document.get('yaml'))
            if not yaml.get('editable'):
                metadata={**obj(yaml.get('metadata')),**{k:v for k,v in metadata.items() if v}}
        except (KeyError,ValueError,OSError):pass
    return metadata, obj(frozen.get('caption_selection')).get('id')


def exact_caption(catalogue,index,row,metadata,frozen_id):
    """Stable recorded ID wins when valid, otherwise a unique text match."""
    recorded={identifier for identifier in (row.get('caption_id'),frozen_id,metadata.get('caption_template_id'),metadata.get('template_id')) if isinstance(identifier,str) and identifier in catalogue}
    if len(recorded)==1:return next(iter(recorded))
    if len(recorded)>1:return None
    text=metadata.get('caption')
    matches=index.get(sha(' '.join(text.split()).encode()),set()) if isinstance(text,str) and text.strip() else set()
    return next(iter(matches)) if len(matches)==1 else None


async def repair_caption_links(s,limit=50,*,restart=False,create=False):
    """Bounded, resumable pass over all generation history, not only playable audio.
    No media transfers and no changes to scores, publication decisions or original YAML.
    Unknown/ambiguous evidence is left for manual review.
    """
    from .hosted_writing import stored,commit,folder
    from .identity_sql import joins
    from .exception_recovery import historical_date
    from _gbr_genre_roots import canonical_root
    from _gbr_writing.caption_components import catalogue as root_catalogue
    key='gbr/studio/maintenance/caption-link-cursor-v3-'+('recover' if create else 'link')+'.json'
    raw,etag=await s.bucket.read_version(key,4096)
    cursor=json.loads(raw) if raw and not restart else {}
    date=cursor.get('date','');gid=cursor.get('id','')
    join,fields=joins()
    rows=await s.db.all(f"""SELECT g.id,coalesce(g.generation_timestamp,g.created_at,'') created_at,
        {fields['caption_id']} caption_id,identity_assignment.caption_id assignment_id,identity_caption.caption_id known_id,
        json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{{}}' END,'$.caption') caption_text,
        coalesce(json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{{}}' END,'$.cluster'),json_extract(CASE WHEN json_valid(c.source_json) THEN c.source_json ELSE '{{}}' END,'$.recording.cluster')) original_root,
        coalesce(json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{{}}' END,'$.style'),json_extract(CASE WHEN json_valid(c.source_json) THEN c.source_json ELSE '{{}}' END,'$.recording.style')) original_style,
        refs.reference_json caption_ref,coalesce(nullif(c.manifest_key,''),op.manifest_key,ar.manifest_key) manifest_ref,
        (SELECT CASE WHEN count(DISTINCT b.payload_key)=1 THEN min(b.payload_key) END
         FROM generation_output_links l JOIN generation_runs r ON r.id=l.run_id
         JOIN gbr_cloud_generation_batches b ON b.id=r.batch_id WHERE l.review_generation_id=g.id) frozen_ref
        FROM generations g LEFT JOIN gbr_cloud_projects c ON c.generation_id=g.id
        LEFT JOIN gbr_cloud_review_takes t ON t.generation_id=g.id
        LEFT JOIN generation_metadata m ON m.generation_id=g.id {join}
        LEFT JOIN gbr_recording_opus op ON op.generation_id=g.id
        LEFT JOIN gbr_recording_archives ar ON ar.generation_id=g.id
        LEFT JOIN _gbr_payload_refs refs ON refs.table_name='generation_metadata' AND refs.row_id=m.rowid AND refs.column_name='parsed_json'
        WHERE (coalesce(g.generation_timestamp,g.created_at,'')>? OR (coalesce(g.generation_timestamp,g.created_at,'')=? AND g.id>?))
        ORDER BY coalesce(g.generation_timestamp,g.created_at,'') ASC,g.id LIMIT ?""",(date,date,gid,max(1,min(50,limit))))
    if not rows:
        await s.bucket.compare_put(key,b'{}',etag)
        return {'checked':0,'linked':0,'created':0,'unresolved':0,'more':False}
    state,tag=await stored(s);catalogue,index=caption_index(state)
    valid_roots=set(root_catalogue(folder(state)[0])) if create else set()
    statements=[];linked=created=already=0;cache={}
    for row in rows:
        cid=row['caption_id'] if row['caption_id'] in catalogue else None
        if cid and row['known_id']==cid:
            already+=1;continue
        if not cid:
            metadata,frozen_id=await original_caption_evidence(s,row,cache)
            cid=exact_caption(catalogue,index,row,metadata,frozen_id)
            if not cid and create and len({i for i in (frozen_id,metadata.get('caption_template_id'),metadata.get('template_id')) if isinstance(i,str) and i in catalogue})<2:
                caption=metadata.get('caption')
                root=canonical_root(metadata.get('cluster') or '')
                stamp=historical_date(row['created_at'])
                if isinstance(caption,str) and caption.strip() and len(caption)<=200000 and root in valid_roots and stamp:
                    digest=sha(' '.join(caption.split()).encode())
                    if not index.get(digest):
                        # Stable content-derived ID prevents duplicates within or across batches.
                        cid='recovered-'+sha((root+'\0'+' '.join(caption.split())).encode())[:32]
                        revision=sha(caption.encode());style=str(metadata.get('style') or root)[:500]
                        if cid not in state['captions']:
                            state['captions'][cid]={'root':root,'style':style,'version':style,'current':revision,'versions':{revision:{
                                'caption':caption,'note':'Recovered from original generation '+row['id'],'designer':None,'saved_at':stamp.timestamp()}}}
                            created+=1
                        catalogue[cid]={'id':cid,'cluster':root,'style':style,'version':style}
                        index[digest].add(cid)
        if not cid:continue
        info=catalogue[cid]
        statements.append(('INSERT OR IGNORE INTO gbr_catalogue_caption_identity VALUES(?,?,?,?)',
            (cid,info['cluster'],info['style'],info['version'])))
        if row['caption_id']!=cid:
            # Only overwrite the exact stale/missing assignment observed by this pass.
            statements.append(("""INSERT INTO gbr_catalogue_recording_assignments(generation_id,caption_id) VALUES(?,?)
              ON CONFLICT(generation_id) DO UPDATE SET caption_id=excluded.caption_id
              WHERE gbr_catalogue_recording_assignments.caption_id IS ?""",(row['id'],cid,row['assignment_id'])))
        linked+=1
    # Save new captions before committing linkage; a concurrent edit retries the same page.
    if created:await commit(s,state,tag)
    for start in range(0,len(statements),40):await s.db.batch(statements[start:start+40])
    last=rows[-1]
    if not await s.bucket.compare_put(key,canonical({'date':last['created_at'],'id':last['id']}).encode(),etag):
        raise Conflict('Another caption recovery pass advanced the cursor; resume')
    return {'checked':len(rows),'linked':linked,'created':created,'already':already,'unresolved':len(rows)-linked-already,'more':True}


async def rename_caption(s,identifier,root,style,version,*,sync=True):
    from .hosted_writing import stored,document
    from _gbr_genre_roots import canonical_root
    from _gbr_writing.caption_components import roots
    from .hosted_writing import folder
    state,_=await stored(s);document(state,identifier)
    root=canonical_root(root);style=name(style);version=name(version or style)
    from _gbr_writing.caption_components import catalogue as root_catalogue
    if root not in root_catalogue(folder(state)[0]):raise ValueError('Choose a catalogue root')
    _,rows=await caption_matches(s,state)
    ids=[r['generation_id'] for r in rows if r.get('suggested_caption_id')==identifier]
    # Link uniquely identified legacy captions before changing their labels.
    for offset in range(0,len(ids),50):
        await s.db.batch([("""INSERT INTO gbr_catalogue_recording_assignments(generation_id,caption_id) VALUES(?,?)
            ON CONFLICT(generation_id) DO UPDATE SET caption_id=excluded.caption_id WHERE gbr_catalogue_recording_assignments.caption_id IS NULL""",(gid,identifier)) for gid in ids[offset:offset+50]])
    from .codec import get_json
    pending=await s.db.all("""SELECT DISTINCT b.id,b.payload_key FROM gbr_cloud_generation_batches b JOIN generation_runs r ON r.batch_id=b.id
        WHERE r.status IN ('queued','running') AND NOT EXISTS(SELECT 1 FROM gbr_catalogue_run_captions rc WHERE rc.run_id=r.id)""")
    for batch in pending:
        try:frozen=await get_json(s.bucket,json.loads(batch['payload_key']))
        except (ValueError,KeyError,OSError):continue
        if (frozen.get('caption_selection') or {}).get('id')==identifier:
            await s.db.batch([('INSERT OR IGNORE INTO gbr_catalogue_run_captions SELECT id,? FROM generation_runs WHERE batch_id=?',(identifier,batch['id']))])
    await s.db.batch([
        ('INSERT INTO gbr_catalogue_caption_identity VALUES(?,?,?,?) ON CONFLICT(caption_id) DO UPDATE SET root=excluded.root,style=excluded.style,version=excluded.version',(identifier,root,style,version)),
        ('UPDATE generation_runs SET cluster=?,style=? WHERE id IN (SELECT run_id FROM gbr_catalogue_run_captions WHERE caption_id=?) OR template_id=?',(root,style,identifier,identifier))
    ])
    return await refresh_public(s,caption=identifier) if sync else {}

async def refresh_public(s,*,song=None,caption=None,ids=None,captions=None,all_linked=False,genre_only=False):
    try:return await _refresh_public(s,song=song,caption=caption,ids=ids,captions=captions,all_linked=all_linked,genre_only=genre_only)
    except (ValueError,KeyError,OSError,Conflict) as error:
        return {'published_updated':0,'publication_warning':'Catalogue saved; website synchronization needs retry: '+str(error)}

async def _refresh_public(s,*,song=None,caption=None,ids=None,captions=None,all_linked=False,genre_only=False):
    """Update only verified publication identities, never replace media or frozen receipts."""
    if not s.public:return {'published_updated':0,'publication_warning':'Public catalogue storage unavailable'}
    from _gbr_preparation.release_catalogue import destination,display_title,release_genre
    rows=await s.db.all("""SELECT v.*,t.rowid __rid,t.recipe_json FROM gbr_catalogue_recordings v
      JOIN publishing_selection p USING(generation_id) LEFT JOIN processing_tasks t ON t.id=(
      SELECT id FROM processing_tasks WHERE generation_id=v.generation_id AND kind='release_prepare' AND status='done' ORDER BY completed_at DESC,rowid DESC LIMIT 1)
      WHERE p.status='published'""")
    from .hosted_writing import stored
    state,_=await stored(s);groups=state.get('groups',{})
    # The current linked catalogue identity is authoritative; group is separate from caption title.
    rooms=defaultdict(dict);missing=[]
    for row in rows:
        if not ((song is not None and row['song_key']==song) or (caption is not None and row['caption_id']==caption) or (ids is not None and row['generation_id'] in ids) or (captions is not None and row['caption_id'] in captions) or (all_linked and row['caption_root'])):continue
        recipe=json.loads((await s.hydrate('processing_tasks',row)).get('recipe_json') or '{}') if row['__rid'] is not None else {}
        track=recipe.get('track') or {};room=track.get('visibility') or recipe.get('release_options',{}).get('visibility') or recipe.get('published_visibility')
        if not track.get('id') or not room:missing.append(row['generation_id']);continue
        rooms[room][track['id']]=row
    changed=0
    for room,mapping in rooms.items():
        pointer,fmt=destination(room)
        for _ in range(5):
            raw,tag=await s.public.read_version(pointer,MAX_JSON)
            if not raw:missing.extend(r['generation_id'] for r in mapping.values());break
            catalogue=json.loads(raw)
            if catalogue.get('format')!=fmt:raise Conflict('Unrecognized public catalogue; retained it')
            count=0;found=set()
            for track in catalogue['tracks']:
                row=mapping.get(track.get('id'))
                if not row:continue
                found.add(track['id']);before=canonical(track)
                if not genre_only and row['catalogue_title']:
                    title=display_title(row['catalogue_title'])
                    track.update(title=title,displayTitle=title,group_title=title)
                if not genre_only:
                    track.update(composition=row['song_key'],song_id=row['song_key'])
                    if row['variant_key']:track['variant_id']=row['variant_key']
                    if row['variant_name']:track['variant_name']=row['variant_name']
                if row['caption_root']:
                    track['genre']={**(track.get('genre') or {}),**release_genre({'cluster':row['caption_root'],'style':row['caption_style'],'subgroup':groups.get(row['caption_id'])})}
                    track['version']=track['variant']=row['caption_style']
                count+=canonical(track)!=before
            if not count:
                missing.extend(mapping[k]['generation_id'] for k in mapping.keys()-found);break
            catalogue['generated_at']=now();encoded=(canonical(catalogue)+'\n').encode()
            await s.public.put(pointer.rsplit('/',1)[0]+'/catalogues/'+sha(encoded)+'.json',encoded,'application/json')
            if await s.public.compare_put(pointer,encoded,tag):
                changed+=count;missing.extend(mapping[k]['generation_id'] for k in mapping.keys()-found);break
        else:missing.extend(r['generation_id'] for r in mapping.values())
    return {'published_updated':changed,'publication_warning':f'{len(missing)} published recordings need release reconciliation' if missing else ''}
