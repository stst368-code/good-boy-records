"""Versioned Writing inputs that can be used with every desktop offline."""
import json
import math
import re

from fastapi import HTTPException

from .access import allowed, song_key
from _gbr_genre_roots import normalize_genres
from .codec import canonical, get_json, put_json, sha
from .core import Conflict, now

DEFAULTS={'model':'MiniMaxAI/MiniMax-Music3','dit':'auto','text_encoder':'auto','duration':360,
          'encoder_cfg':1.7,'top_k':50,'sampler':'euler','scheduler':'ddim_uniform',
          'sampler_cfg':1.7,'sampler_steps':35,'encoder_seed':'auto','sampler_seed':'auto'}
LIMITS={'duration':(.04,360),'encoder_cfg':(0,50),'sampler_cfg':(0,50),
        'top_k':(1,10000),'sampler_steps':(1,1000)}


def parameters(value):
    if not isinstance(value,dict) or set(value)-set(DEFAULTS):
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
    for name,limit in [('title',500),('caption',20000),('lyrics',40000),('cluster',240),('style',240),('language',40),('version_name',120),('version_note',2000)]:
        field=value.get(name,metadata.get(name)) or ''
        if not isinstance(field,str) or len(field)>limit:
            raise ValueError('Invalid '+name)
        if (name=='title' or name=='caption' and not allow_draft) and not field.strip():raise ValueError('Enter a '+name)
        if field or name not in ('version_name','version_note'):clean[name]=field if name in ('lyrics','caption') else field.strip()
    normalize_genres(clean)
    supplied=value.get('parameters') or {}
    if not isinstance(supplied,dict):raise ValueError('Invalid generation controls')
    controls=parameters({**{k:metadata[k] for k in DEFAULTS if k in metadata},**supplied})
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


async def access_input(studio,profile,row):
    if not row:raise HTTPException(404,'Generation input is unavailable')
    if profile['role'] in ('owner','studio'):return row
    if not await studio.one('SELECT 1 FROM gbr_cloud_member_tracks WHERE username=? AND song_key=?',
                            (profile['username'],row['song_key'])):
        raise HTTPException(404,'Generation input is unavailable')
    return row


async def read_input(studio,identifier,revision=None):
    row=await studio.one('SELECT * FROM gbr_cloud_writing_inputs WHERE id=?',(identifier,))
    if not row:return None,None
    if revision is not None and revision!=row['revision']:
        raise Conflict('This Writing input changed. Open the latest revision before submitting')
    return row,normalize_genres(await get_json(studio.bucket,json.loads(row['payload_key'])))


async def allocate_song(studio,title):
    # Reserve the identity in the existing catalogue before storing its first variant.
    row=await studio.one("""INSERT INTO catalogue_songs(song_id,title,metadata_json)
        SELECT CAST(coalesce(MAX(CAST(song_id AS INTEGER)),0)+1 AS TEXT),?,'{}'
        FROM catalogue_songs WHERE song_id NOT GLOB '*[^0-9]*' RETURNING song_id""",(title,))
    return song_key(row['song_id'])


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
    current=await studio.one('SELECT * FROM gbr_cloud_writing_inputs WHERE id=?',(identifier,))
    if seed and current:
        remote=json.loads(current['payload_key'])
        different=remote['sha256']!=sha(canonical(clean).encode())
        return {**current,'seed_state':'different' if different else 'same'}
    expected=0 if seed else value.get('expected_revision')
    if type(expected) is not int or expected<0:
        raise ValueError('Supply the Writing input version you edited')
    if expected!=(current['revision'] if current else 0):
        raise Conflict('This Writing input was saved elsewhere. Reopen the latest revision')
    title=clean['metadata']['title'];stamp=now();version=expected+1
    ref=canonical(await put_json(studio.bucket,clean))
    try:
        await studio.db.batch([
            ("""INSERT INTO gbr_cloud_guards SELECT CASE WHEN coalesce(
               (SELECT revision FROM gbr_cloud_writing_inputs WHERE id=?),0)=? THEN 1 ELSE 0 END""",(identifier,expected)),
            ("INSERT OR IGNORE INTO catalogue_songs VALUES(?,?,?)",(key,title,canonical({'cloud_studio':True}))),
            ("INSERT OR IGNORE INTO catalogue_variants VALUES(?,?,?,?)",(key,variant,key+'-'+variant+'.yaml',canonical({'cloud_studio':True}))),
            ("""INSERT INTO gbr_cloud_writing_inputs VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
               title=excluded.title,revision=excluded.revision,payload_key=excluded.payload_key,
               editor=excluded.editor,updated_at=excluded.updated_at""",(identifier,key,variant,title,version,ref,editor,stamp)),
            ("INSERT INTO gbr_cloud_writing_revisions VALUES(?,?,?,?,?)",(identifier,version,ref,editor,stamp)),
            ("DELETE FROM gbr_cloud_guards",()),
        ])
    except Exception as error:
        if 'CHECK constraint' not in str(error):raise
        if seed:
            raced=await studio.one('SELECT * FROM gbr_cloud_writing_inputs WHERE id=?',(identifier,))
            if raced:
                remote=json.loads(raced['payload_key'])
                return {**raced,'seed_state':'different' if remote['sha256']!=sha(canonical(clean).encode()) else 'same'}
        raise Conflict('This Writing input was saved elsewhere. Reopen the latest revision') from error
    return {'id':identifier,'song_key':key,'variant_key':variant,'title':title,'revision':version,
            'updated_at':stamp}
