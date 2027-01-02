"""Versioned Writing inputs that can be used with every desktop offline."""
import json
import math
import re
from datetime import datetime, timezone

from fastapi import HTTPException

from .access import allowed, song_key
from _gbr_genre_roots import normalize_genres
from _gbr_roster import key as roster_key
from .codec import canonical, get_json, put_json, sha
from .core import Conflict, now

DEFAULTS={'model':'MiniMaxAI/MiniMax-Music3','dit':'auto','text_encoder':'auto','vae':'auto','duration':360,
          'encoder_cfg':1.7,'top_k':50,'sampler':'euler','scheduler':'ddim_uniform',
          'sampler_cfg':1.7,'sampler_steps':35,'encoder_seed':'auto','sampler_seed':'auto'}
SUPPORTED=set(DEFAULTS)|{'vae'}
LIMITS={'duration':(.04,360),'encoder_cfg':(0,50),'sampler_cfg':(0,50),
        'top_k':(1,10000),'sampler_steps':(1,1000)}


def parameters(value):
    if not isinstance(value,dict) or set(value)-SUPPORTED:
        raise ValueError('Choose supported music generation controls')
    result={}
    for key,raw in value.items():
        if raw in ('',None):continue
        if key in LIMITS:
            try:
                number=float(raw)
                lower,upper=LIMITS[key]
                if type(raw) is bool or not math.isfinite(number) or not lower<=number<=upper:
                    raise ValueError()
                if key in ('top_k','sampler_steps'):
                    if number!=int(number):raise ValueError()
                    number=int(number)
                result[key]=number
            except (ValueError,TypeError,OverflowError):
                raise ValueError('Invalid '+key.replace('_',' ')) from None
        elif key.endswith('_seed'):
            if raw!='auto' and (not re.fullmatch('[0-9]{1,20}',str(raw)) or int(raw)>=2**64):
                raise ValueError('Use auto or an unsigned 64-bit seed')
            result[key]='auto' if raw=='auto' else str(int(raw))
        elif not isinstance(raw,str) or len(raw)>240:
            raise ValueError('Invalid '+key.replace('_',' '))
        else:
            result[key]=raw.strip()
    return result


def recipe(value,key,variant,*,allow_draft=False):
    if not isinstance(value,dict):
        raise ValueError('Enter a track title, lyrics and a caption')
    metadata=value.get('metadata') or {}
    if not isinstance(metadata,dict):raise ValueError('Invalid Writing metadata')
    clean={'song_id':key,'variant_id':variant}
    if 'do_not_release' in value or 'do_not_release' in metadata:
        flag=value.get('do_not_release',metadata.get('do_not_release'))
        if type(flag) is not bool:raise ValueError('Do Not Release must be true or false')
        clean['do_not_release']=flag
    for name,limit in [('title',500),('caption',20000),('lyrics',40000),('cluster',240),('style',240),('language',40),('version_name',120),('version_note',2000)]:
        field=value.get(name,metadata.get(name)) or ''
        if not isinstance(field,str) or len(field)>limit:
            raise ValueError('Invalid '+name)
        if (name=='title' or name=='caption' and not allow_draft) and not field.strip():raise ValueError('Enter a '+name)
        if field or name=='version_name' and (name in value or name in metadata) or name not in ('version_name','version_note'):clean[name]=field if name in ('lyrics','caption') else field.strip()
    for name,limit in [('label',128),('album_name',500),('inspiration_author',500),('inspiration_track',500)]:
        if name not in value and name not in metadata:continue
        field=value.get(name,metadata.get(name)) or ''
        if not isinstance(field,str) or len(field)>limit:raise ValueError('Invalid '+name)
        clean[name]=roster_key(field) if name=='label' else field.strip()
    if 'artists' in value or 'artists' in metadata:
        artists=value.get('artists',metadata.get('artists')) or []
        if not isinstance(artists,list) or len(artists)>50 or any(not isinstance(a,str) or len(a)>128 for a in artists):raise ValueError('Invalid artists')
        clean['artists']=list(dict.fromkeys(roster_key(a) for a in artists if roster_key(a)))
        if clean['artists'] and not clean.get('label'):raise ValueError('Choose a label for these artists')
    if 'album_position' in value or 'album_position' in metadata:
        position=value.get('album_position',metadata.get('album_position'))
        if position in ('',None):clean['album_position']=None
        elif not re.fullmatch(r'[1-9][0-9]{0,5}',str(position)):raise ValueError('Album position must be a positive whole number')
        else:
            if not clean.get('album_name'):raise ValueError('Choose an album before assigning its position')
            clean['album_position']=int(position)
    if 'album_name' in clean:clean['album_bool']='t' if clean['album_name'] else 'f'
    ignores=value.get('censor_ignores',metadata.get('censor_ignores',[]))
    from _gbr_censorship import normalise
    if not isinstance(ignores,list) or len(ignores)>500 or any(not isinstance(t,str) or len(t)>200 or not normalise(t) for t in ignores):
        raise ValueError('Invalid lyric censorship exceptions')
    if ignores:clean['censor_ignores']=list(dict.fromkeys(normalise(t) for t in ignores))
    normalize_genres(clean)
    supplied=value.get('parameters') or {}
    if not isinstance(supplied,dict):raise ValueError('Invalid generation controls')
    controls=parameters({**{k:metadata[k] for k in SUPPORTED if k in metadata},**supplied})
    raw=value.get('yaml')
    if raw is not None and (not isinstance(raw,str) or len(raw.encode())>192*1024):
        raise ValueError('Generation YAML exceeds the source size limit')
    # A YAML block mapping keeps the native byte-preserving generation writer usable.
    generated=''.join(name+': '+json.dumps(field,ensure_ascii=False)+'\n' for name,field in {**clean,**controls}.items())
    return {'metadata':clean,'parameters':controls,'yaml':raw or generated}


def generation_user(request,*,staff=False):
    profile=request.state.profile
    if not profile or not allowed(profile,'generate') or (staff and not request.state.staff):
        raise HTTPException(403,'This account cannot manage these generation inputs')
    return profile


BENCH_INPUT='__gbr_bench_input__'
BENCH_SONG='__gbr_bench__'


async def access_input(studio,profile,row):
    if not row or row['song_key']==BENCH_SONG:raise HTTPException(404,'Generation input is unavailable')
    if profile['role'] in ('owner','studio'):return row
    if not await studio.one('SELECT 1 FROM gbr_cloud_member_tracks WHERE username=? AND song_key=?',
                            (profile['username'],row['song_key'])):
        raise HTTPException(404,'Generation input is unavailable')
    return row


async def read_input(studio,identifier,revision=None):
    row=await studio.one('SELECT i.*,coalesce(m.title,i.title) AS canonical_title FROM gbr_cloud_writing_inputs i LEFT JOIN catalogue_songs m ON m.song_id=i.song_key WHERE i.id=?',(identifier,))
    if not row or row['song_key']==BENCH_SONG:return None,None
    row['title']=row.pop('canonical_title')
    if revision is not None and revision!=row['revision']:
        raise Conflict('This Writing input changed. Open the latest revision before submitting')
    value=normalize_genres(await get_json(studio.bucket,json.loads(row['payload_key'])))
    # Older cloud snapshots predate these metadata controls. Expose existing
    # catalogue assignments without silently changing any saved revision.
    current=await catalogue_metadata(studio,row['song_key'],row['variant_key'])
    value['metadata']={**current,**value['metadata'],'title':row['title']}
    if 'version_name' in current:value['metadata']['version_name']=current['version_name']
    # Viewing/restoring an old revision must never clear the current privacy flag.
    value['metadata']['do_not_release']=current.get('do_not_release',False)
    return row,value


async def catalogue_metadata(studio,song,variant):
    fields=('label','artists','album_name','album_position','inspiration_author','inspiration_track','version_name','version_note')
    result={}
    for sql,args in [('SELECT metadata_json FROM catalogue_songs WHERE song_id=?',(song,)),
                     ('SELECT metadata_json FROM catalogue_variants WHERE song_id=? AND variant_id=?',(song,variant))]:
        row=await studio.one(sql,args)
        if not row:continue
        meta=json.loads(row['metadata_json'] or '{}')
        if 'catalogue_variants' in sql:result['do_not_release']=meta.get('do_not_release') is True
        for field in fields:
            if field in meta:result[field]=meta[field]
        if 'artists' not in meta and meta.get('artist'):
            result['artists']=[roster_key(v) for v in str(meta['artist']).split(',') if roster_key(v)]
    return result


async def current_authoring_metadata(studio,song,variant):
    value=await catalogue_metadata(studio,song,variant)
    identifier=sha(canonical([song,variant]).encode())
    row=await studio.one('SELECT payload_key FROM gbr_cloud_writing_inputs WHERE id=?',(identifier,))
    if row:
        meta=(await get_json(studio.bucket,json.loads(row['payload_key'])))['metadata']
        for k in ('label','artists','album_name','album_position','inspiration_author','inspiration_track','version_name','version_note'):
            if k in meta and (k!='version_name' or k not in value):value[k]=meta[k]
    return value


async def allocate_song(studio,title):
    # Reserve the identity in the existing catalogue before storing its first variant.
    row=await studio.one("""INSERT INTO catalogue_songs(song_id,title,metadata_json)
        SELECT CAST(coalesce(MAX(CAST(song_id AS INTEGER)),0)+1 AS TEXT),?,'{}'
        FROM (SELECT song_id FROM catalogue_songs UNION SELECT CAST(json_extract(spec,'$.source.song_id') AS TEXT) FROM gbr_lyric_migration_stage JOIN gbr_lyric_migration_applied USING(plan_id)) WHERE song_id NOT GLOB '*[^0-9]*' RETURNING song_id""",(title,))
    return song_key(row['song_id'])


def desktop_stamp(value):
    try:
        stamp=datetime.fromisoformat(str(value.get('desktop_saved_at','')).replace('Z','+00:00'))
        if stamp.tzinfo is not None:return stamp.astimezone(timezone.utc).isoformat()
    except (ValueError,TypeError):pass
    return now()


async def save_input(studio,value,editor,*,seed=False):
    variant=song_key(value.get('variant_id') or '1')
    if seed or value.get('song_id'):
        key=song_key(value.get('song_id'))
        clean=recipe(value,key,variant,allow_draft=True)
    else:
        clean=recipe(value,'1',variant,allow_draft=True)
        key=await allocate_song(studio,clean['metadata']['title'])
        clean=recipe(value,key,variant,allow_draft=True)
    identifier=sha(canonical([key,variant]).encode())
    # Known historical desktop YAMLs must not recreate retired inputs.
    if seed:
        from .lyric_migration import resolve_legacy
        alias=await resolve_legacy(studio,key,variant,clean['metadata']['lyrics'])
        if alias:
            mapped=sha(canonical(list(alias)).encode())
            existing=await studio.one('SELECT * FROM gbr_cloud_writing_inputs WHERE id=?',(mapped,))
            if existing:return {**existing,'seed_state':'migrated'}
        retired=await studio.one('''SELECT 1 FROM gbr_lyric_migration_stage m JOIN gbr_lyric_migration_applied a USING(plan_id)
          WHERE m.source_id=? AND NOT EXISTS(SELECT 1 FROM gbr_lyric_migration_stage t WHERE t.plan_id=m.plan_id AND t.target_id=m.source_id AND t.head=1)''',(identifier,))
        if retired:raise ValueError('Retired lyric identity: use the migrated Writing catalogue')
    from .lyric_migration import retired_projection
    if await retired_projection(studio,'catalogue_variants',{'song_id':key,'variant_id':variant}):
        raise ValueError('Retired lyric identity: choose a new variant number')
    current=await studio.one('SELECT * FROM gbr_cloud_writing_inputs WHERE id=?',(identifier,))
    if seed and current:
        # Never replace an existing cloud head with a desktop snapshot.
        ref=canonical(await put_json(studio.bucket,clean))
        found=await studio.one('SELECT revision FROM gbr_cloud_writing_revisions WHERE input_id=? AND payload_key=?',(identifier,ref))
        if found:return {**current,'seed_state':'same' if ref==current['payload_key'] else 'historical','imported_revision':found['revision']}
        await studio.db.batch([("""INSERT INTO gbr_cloud_writing_revisions
            SELECT ?,coalesce((SELECT max(revision) FROM gbr_cloud_writing_revisions WHERE input_id=?),0)+1,?,?,?
            WHERE NOT EXISTS(SELECT 1 FROM gbr_cloud_writing_revisions WHERE input_id=? AND payload_key=?)""",
            (identifier,identifier,ref,editor,desktop_stamp(value),identifier,ref))])
        saved=await studio.one('SELECT revision FROM gbr_cloud_writing_revisions WHERE input_id=? AND payload_key=?',(identifier,ref))
        return {**current,'seed_state':'historical','imported_revision':saved['revision']}
    expected=0 if seed else value.get('expected_revision')
    if type(expected) is not int or expected<0:
        raise ValueError('Supply the Writing input version you edited')
    if expected!=(current['revision'] if current else 0):
        raise Conflict('This Writing input was saved elsewhere. Reopen the latest revision')
    latest=await studio.one('SELECT coalesce(max(revision),0) latest FROM gbr_cloud_writing_revisions WHERE input_id=?',(identifier,))
    high=latest['latest'];version=max(expected,high)+1
    title=clean['metadata']['title'];parent=await studio.one('SELECT title FROM catalogue_songs WHERE song_id=?',(key,))
    rename=not seed and bool(parent) and parent['title']!=title
    expected_title=value.get('expected_title')
    if not seed and expected_title is not None and parent and expected_title!=parent['title']:
        raise Conflict('The parent song was renamed elsewhere. Reopen this lyric set.')
    stamp=desktop_stamp(value) if seed else now()
    if not seed and 'label' in clean['metadata']:
        from .roster import state
        from _gbr_roster import find_profile
        labels,*_=await state(studio)
        meta=clean['metadata'];label=meta['label'];artists=meta.get('artists',[])
        prior={}
        if current:prior={**await catalogue_metadata(studio,key,variant),**(await get_json(studio.bucket,json.loads(current['payload_key'])))['metadata']}
        if label:
            profile=find_profile(labels,label)
            if (not profile or profile.get('archived')) and label!=prior.get('label'):raise ValueError('Choose an active record label')
            available={a['id'] for a in (profile or {}).get('artists',[]) if not a.get('archived')}
            if label==prior.get('label'):available.update(prior.get('artists',[]))
            if set(artists)-available:raise ValueError('Choose artists belonging to the record label')
        elif artists:raise ValueError('Choose a record label')
    catalogue_meta={k:v for k,v in clean['metadata'].items() if k in ('title','cluster','style','label','artists','album_name','album_position','album_bool','inspiration_author','inspiration_track','version_name','version_note')}
    if 'artists' in catalogue_meta:catalogue_meta['artist']=', '.join(catalogue_meta['artists'])
    catalogue_meta['cloud_studio']=True
    patch=canonical(catalogue_meta)
    # Store the variant flag separately from the parent metadata patch.
    variant_patch=canonical({**catalogue_meta,**({'do_not_release':clean['metadata']['do_not_release']} if 'do_not_release' in clean['metadata'] and not seed else {})})
    from .release_restriction import ACTIVE
    setting=clean['metadata'].get('do_not_release') is True and not seed
    if setting and await studio.one('SELECT 1 WHERE '+ACTIVE,(key,variant)):
        raise Conflict('Withdraw existing website releases and cancel active publication jobs before setting Do Not Release.')
    ref=canonical(await put_json(studio.bucket,clean))
    try:
        await studio.db.batch([
            ("""INSERT INTO gbr_cloud_guards SELECT CASE WHEN coalesce(
               (SELECT revision FROM gbr_cloud_writing_inputs WHERE id=?),0)=? AND coalesce((SELECT max(revision) FROM gbr_cloud_writing_revisions WHERE input_id=?),0)=? THEN 1 ELSE 0 END""",(identifier,expected,identifier,high)),
            *([("INSERT INTO gbr_cloud_guards SELECT CASE WHEN (SELECT title FROM catalogue_songs WHERE song_id=?)=? THEN 1 ELSE 0 END",(key,parent['title']))] if rename else []),
            ("INSERT OR IGNORE INTO catalogue_songs VALUES(?,?,?)",(key,title,patch)),
            ("UPDATE catalogue_songs SET title=?,metadata_json=json_patch(metadata_json,?) WHERE song_id=? AND ?='1'",(title,patch,key,variant)),
            ("INSERT OR IGNORE INTO catalogue_variants VALUES(?,?,?,?)",(key,variant,key+'-'+variant+'.yaml',variant_patch)),
            ("UPDATE catalogue_variants SET metadata_json=json_patch(metadata_json,?) WHERE song_id=? AND variant_id=?",(variant_patch,key,variant)),
            *([("INSERT INTO gbr_cloud_guards SELECT CASE WHEN NOT "+ACTIVE+" THEN 1 ELSE 0 END",(key,variant))] if setting else []),
            ("""INSERT INTO gbr_cloud_writing_inputs VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
               title=excluded.title,revision=excluded.revision,payload_key=excluded.payload_key,
               editor=excluded.editor,updated_at=excluded.updated_at""",(identifier,key,variant,title,version,ref,editor,stamp)),
            ("INSERT INTO gbr_cloud_writing_revisions VALUES(?,?,?,?,?)",(identifier,version,ref,editor,stamp)),
            *([
                ("UPDATE catalogue_songs SET title=?,metadata_json=json_set(metadata_json,'$.title',?) WHERE song_id=?",(title,title,key)),
                ("UPDATE catalogue_variants SET metadata_json=json_set(metadata_json,'$.title',?) WHERE song_id=?",(title,key)),
                ('UPDATE gbr_cloud_writing_inputs SET title=? WHERE song_key=?',(title,key)),
                ('UPDATE generation_runs SET title=? WHERE song_id=?',(title,key)),
            ] if rename else []),
            ("DELETE FROM gbr_cloud_guards",()),
        ])
    except Exception as error:
        if 'CHECK constraint' not in str(error):raise
        if seed:
            raced=await studio.one('SELECT * FROM gbr_cloud_writing_inputs WHERE id=?',(identifier,))
            if raced:
                return await save_input(studio,value,editor,seed=True)
        raise Conflict('This Writing input was saved elsewhere. Reopen the latest revision') from error
    public={}
    if not seed:
        from .catalogue_management import refresh_public
        public=await refresh_public(studio,song=key) if rename or 'version_name' in clean['metadata'] else {}
        if setting:
            from .research import redact_research_snapshot
            try:await redact_research_snapshot(studio,key,variant)
            except Exception:
                # The D1 publication lock is already committed. Surface a
                # clear warning if immediate research redaction could not finish.
                public['publication_warning']='Do Not Release saved; public research redaction could not finish. Retry saving this variant or refresh the public research snapshot.'
    return {**public,'id':identifier,'song_key':key,'variant_key':variant,'title':title,'revision':version,
            'updated_at':stamp}
