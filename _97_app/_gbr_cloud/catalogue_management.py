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
        page=await s.db.all("""SELECT v.*,m.rowid __rid,json_extract(m.parsed_json,'$.caption') caption_text,
            refs.reference_json caption_ref,
            coalesce(p.status,'not_selected') publication_status,g.title,coalesce(gen.generation_timestamp,gen.created_at) generated_at,
            (SELECT CASE WHEN count(DISTINCT b.payload_key)=1 THEN min(b.payload_key) END
              FROM generation_output_links l JOIN generation_runs r ON r.id=l.run_id
              JOIN gbr_cloud_generation_batches b ON b.id=r.batch_id WHERE l.review_generation_id=v.generation_id) frozen_ref,
            (SELECT json_extract(t.recipe_json,'$.track.artwork_url') FROM processing_tasks t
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
                ref=row['frozen_ref']
                if ref:
                    from .codec import get_json
                    if ref not in frozen_cache:
                        try:frozen_cache[ref]=(await get_json(s.bucket,json.loads(ref))).get('caption_selection',{}).get('id')
                        except (KeyError,ValueError,OSError):frozen_cache[ref]=None
                    if frozen_cache[ref] in catalogue:suggested=frozen_cache[ref]
                caption=row['caption_text']
                if not suggested and not caption and row['caption_ref']:
                    from .codec import unpack
                    try:
                        packed=json.loads(row['caption_ref'])
                        caption=json.loads(unpack(await s.bucket.read(packed['key'],MAX_JSON),packed)).get('caption')
                    except (KeyError,ValueError,OSError):pass
                if not suggested and isinstance(caption,str):
                    matches=index.get(sha(' '.join(caption.split()).encode()),set())
                    if len(matches)==1:suggested=next(iter(matches))
                if suggested:row['suggested_caption_id']=suggested
            for field in ('caption_text','caption_ref','frozen_ref','__rid'):row.pop(field,None)
            rows.append(row)
        if len(page)<150:break
    return catalogue,rows

async def repair_caption_links(s,limit=50):
    """Bounded, resumable linking pass. Never infer a caption from a style name."""
    from .hosted_writing import stored
    from .codec import get_json,unpack
    from .identity_sql import joins
    key='gbr/studio/maintenance/caption-link-cursor.json'
    raw,etag=await s.bucket.read_version(key,4096)
    cursor=json.loads(raw) if raw else {}
    # Start at the newest generations so recent Studio output is repaired first.
    date=cursor.get('date','9999');gid=cursor.get('id','')
    join,fields=joins()
    rows=await s.db.all(f"""SELECT g.id,coalesce(g.generation_timestamp,g.created_at) created_at,{fields['caption_id']} caption_id,
        json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{{}}' END,'$.caption') caption_text,
        refs.reference_json caption_ref,
        (SELECT CASE WHEN count(DISTINCT b.payload_key)=1 THEN min(b.payload_key) END
         FROM generation_output_links l JOIN generation_runs r ON r.id=l.run_id
         JOIN gbr_cloud_generation_batches b ON b.id=r.batch_id WHERE l.review_generation_id=g.id) frozen_ref
        FROM generations g JOIN gbr_cloud_projects c ON c.generation_id=g.id
        LEFT JOIN gbr_cloud_review_takes t ON t.generation_id=g.id
        LEFT JOIN generation_metadata m ON m.generation_id=g.id {join}
        LEFT JOIN _gbr_payload_refs refs ON refs.table_name='generation_metadata' AND refs.row_id=m.rowid AND refs.column_name='parsed_json'
        WHERE identity_caption.caption_id IS NULL AND (coalesce(g.generation_timestamp,g.created_at)<? OR (coalesce(g.generation_timestamp,g.created_at)=? AND g.id>?))
        ORDER BY coalesce(g.generation_timestamp,g.created_at) DESC,g.id LIMIT ?""",(date,date,gid,max(1,min(50,limit))))
    if not rows:
        await s.bucket.compare_put(key,b'{}',etag)
        return {'checked':0,'linked':0}
    state,_=await stored(s);catalogue,index=caption_index(state)
    statements=[];linked=0;cache={}
    for row in rows:
        cid=row['caption_id'] if row['caption_id'] in catalogue else None
        ref=row['frozen_ref']
        if not cid and ref:
            if ref not in cache:
                try:cache[ref]=(await get_json(s.bucket,json.loads(ref))).get('caption_selection',{}).get('id')
                except (KeyError,ValueError,OSError):cache[ref]=None
            if cache[ref] in catalogue:cid=cache[ref]
        if not cid:
            caption=row['caption_text']
            if not caption and row['caption_ref']:
                try:
                    packed=json.loads(row['caption_ref'])
                    caption=json.loads(unpack(await s.bucket.read(packed['key'],MAX_JSON),packed)).get('caption')
                except (KeyError,ValueError,OSError):pass
            matches=index.get(sha(' '.join(caption.split()).encode()),set()) if isinstance(caption,str) else set()
            if len(matches)==1:cid=next(iter(matches))
        if not cid:continue
        info=catalogue[cid]
        statements.append(('INSERT OR IGNORE INTO gbr_catalogue_caption_identity VALUES(?,?,?,?)',
            (cid,info['cluster'],info['style'],info['version'])))
        if row['caption_id']!=cid:
            statements.append(("""INSERT INTO gbr_catalogue_recording_assignments(generation_id,caption_id) VALUES(?,?)
              ON CONFLICT(generation_id) DO UPDATE SET caption_id=excluded.caption_id
              WHERE gbr_catalogue_recording_assignments.caption_id IS NULL""",(row['id'],cid)))
        linked+=1
    # Small writes; no existing explicit assignments are overwritten.
    for start in range(0,len(statements),40):await s.db.batch(statements[start:start+40])
    last=rows[-1]
    await s.bucket.compare_put(key,canonical({'date':last['created_at'],'id':last['id']}).encode(),etag)
    return {'checked':len(rows),'linked':linked}


async def rename_caption(s,identifier,root,style,version):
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
    return await refresh_public(s,caption=identifier)

async def refresh_public(s,*,song=None,caption=None,ids=None):
    try:return await _refresh_public(s,song=song,caption=caption,ids=ids)
    except (ValueError,KeyError,OSError,Conflict) as error:
        return {'published_updated':0,'publication_warning':'Catalogue saved; website synchronization needs retry: '+str(error)}

async def _refresh_public(s,*,song=None,caption=None,ids=None):
    """Update only verified publication identities, never replace media or frozen receipts."""
    if not s.public:return {'published_updated':0,'publication_warning':'Public catalogue storage unavailable'}
    from _gbr_preparation.release_catalogue import destination,display_title,release_genre
    rows=await s.db.all("""SELECT v.*,t.rowid __rid,t.recipe_json FROM gbr_catalogue_recordings v
      JOIN publishing_selection p USING(generation_id) LEFT JOIN processing_tasks t ON t.id=(
      SELECT id FROM processing_tasks WHERE generation_id=v.generation_id AND kind='release_prepare' AND status='done' ORDER BY completed_at DESC,rowid DESC LIMIT 1)
      WHERE p.status='published'""")
    rooms=defaultdict(dict);missing=[]
    for row in rows:
        if not ((song is not None and row['song_key']==song) or (caption is not None and row['caption_id']==caption) or (ids is not None and row['generation_id'] in ids)):continue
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
                found.add(track['id']);count+=1
                if row['catalogue_title']:
                    title=display_title(row['catalogue_title'])
                    track.update(title=title,displayTitle=title,group_title=title)
                track.update(composition=row['song_key'],song_id=row['song_key'])
                if row['variant_key']:track['variant_id']=row['variant_key']
                if row['variant_name']:track['variant_name']=row['variant_name']
                if row['caption_root']:
                    track['genre']=release_genre({'cluster':row['caption_root'],'style':row['caption_style']})
                    track['version']=track['variant']=row['caption_style']
            catalogue['generated_at']=now();encoded=(canonical(catalogue)+'\n').encode()
            await s.public.put(pointer.rsplit('/',1)[0]+'/catalogues/'+sha(encoded)+'.json',encoded,'application/json')
            if await s.public.compare_put(pointer,encoded,tag):
                changed+=count;missing.extend(mapping[k]['generation_id'] for k in mapping.keys()-found);break
        else:missing.extend(r['generation_id'] for r in mapping.values())
    return {'published_updated':changed,'publication_warning':f'{len(missing)} published recordings need release reconciliation' if missing else ''}
