"""Cloud-backed caption designer using the desktop parser, catalogue and renderer."""
import csv
import json
from pathlib import Path
from functools import lru_cache
import tempfile
import time
import re

from fastapi import APIRouter, Depends, Request
from .history import staff_only
from .core import Conflict
from .codec import sha, canonical
from _gbr_writing.caption_components import catalogue, roots, library, page, add_custom_component
from _gbr_writing.caption_recipe import Recipe, render, imported_settings
from _gbr_writing.caption_fields import SECTIONS
from _gbr_writing.caption_context import context
from _gbr_writing.caption_import import review

KEY='gbr/studio/writing/caption-library.json'
LIMIT=12*1024**2

@lru_cache(maxsize=1)
def seed():
    try:
        from ._caption_seed import DATA
        import base64,zlib
        files=json.loads(zlib.decompress(base64.b64decode(DATA)))
    except ImportError:
        base=Path(__file__).resolve().parents[2]/'_01_writing/_references'
        files={p.relative_to(base).as_posix():p.read_bytes().decode('utf-8') for p in base.rglob('*')
               if p.is_file() and (p.suffix=='.txt' or p.name in ('styles.csv','custom-components.json'))}
    base=Path(tempfile.mkdtemp(prefix='gbr-caption-'))
    for path,text in files.items():
        target=base/path;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(text.encode('utf-8'))
    with (base/'styles.csv').open(encoding='utf-8-sig',newline='') as stream:
        reader=csv.DictReader(stream);rows=list(reader);fields=reader.fieldnames
    bricks=base/'custom-components.json'
    return base,rows,fields,json.loads(bricks.read_text()) if bricks.exists() else []

async def stored(studio):
    raw,tag=await studio.bucket.read_version(KEY,LIMIT)
    state=json.loads(raw) if raw else {'captions':{},'bricks':[]}
    state['identities']={r['caption_id']:r for r in await studio.db.all('SELECT * FROM gbr_catalogue_caption_identity')}
    return state,tag

async def commit(studio,state,tag):
    raw=canonical({k:v for k,v in state.items() if k!='identities'}).encode()
    if len(raw)>LIMIT:raise ValueError('Caption library exceeds its storage limit')
    if not await studio.bucket.compare_put(KEY,raw,tag):raise Conflict('The caption library changed. Reopen and retry.')

def write_if_changed(path,text):
    if not path.exists() or path.read_bytes()!=text.encode('utf-8'):path.write_bytes(text.encode('utf-8'))

def folder(state):
    # All file mutations and desktop catalogue operations are synchronous; no
    # request yields while the temporary reference view is being consulted.
    import io
    base,original,fields,bricks=seed()
    rows={r['ID']:dict(r) for r in original}
    generated=base/'_custom_templates';generated.mkdir(exist_ok=True)
    for identifier,record in state['captions'].items():
        path='_custom_templates/cloud-'+identifier+'.txt'
        current=record['versions'][record['current']]
        write_if_changed(base/path,current['caption'])
        rows[identifier]={**rows.get(identifier,{}),'ID':identifier,'cluster':record['root'],
                          'template_source':'custom','template':path,'style_primary':record.get('style') or record['version'] or record['root'],'version':record['version']}
    official_stems={}
    for identifier,row in rows.items():
        if row['template_source']=='minimax':
            stem=re.sub(r'_[0-9]+$','',identifier)
            official_stems[stem]=official_stems.get(stem,0)+1
    for identifier,row in rows.items():
        if row['template_source']=='minimax' and not row.get('version'):
            stem=re.sub(r'_[0-9]+$','',identifier)
            # The reference stylesheet is more informative than slug words:
            # preserve genre spelling (R&B, C-Pop, etc.) and identify variants by
            # their actual tempo, rather than an otherwise meaningless number.
            parts=[]
            for field in ('style_primary','style_secondary','style_tertiary'):
                part=' '.join((row.get(field) or '').split())
                if part and not any(part.casefold()==p.casefold() for p in parts):parts.append(part)
            label=' '.join(parts) or stem.replace('-',' ').replace('_',' ').title()
            number=re.search(r'_([0-9]+)$',identifier)
            if number and official_stems[stem]>1:
                label+=f' {int(number[1])}'
                tempo=' '.join((row.get('tempo') or '').split())
                if tempo:label+=' · '+tempo
            row['version']=label
            row['style_primary']=row['style_primary'].strip()
    for identifier,identity in state.get('identities',{}).items():
        if identifier in rows:rows[identifier].update(cluster=identity['root'],style_primary=identity['style'],version=identity['version'])
    stream=io.StringIO(newline='');writer=csv.DictWriter(stream,fieldnames=fields,extrasaction='ignore')
    writer.writeheader();writer.writerows(rows.values())
    write_if_changed(base/'styles.csv',stream.getvalue())
    write_if_changed(base/'custom-components.json',canonical(bricks+state['bricks']))
    return base,rows

def caption_catalogue_audit(state):
    """Review names and roots against the original official reference taxonomy.

    Custom roots are reported for review, not overwritten. Explicit saved
    identity changes are preserved, including intentional genre reclassification.
    """
    from _gbr_genre_roots import canonical_root
    _,original,_,_=seed()
    canonical={canonical_root(r['cluster']) for r in original if r['template_source']=='minimax'}
    _,rows=folder(state)
    issues=[];counts={};official=0
    for identifier,row in rows.items():
        root=row.get('cluster','');name=(row.get('version') or '').strip()
        is_official=row.get('template_source')=='minimax';official+=is_official
        count=counts.setdefault(root,{'official':0,'custom':0});count['official' if is_official else 'custom']+=1
        flags=[]
        if root!=canonical_root(root):flags.append('Legacy root label')
        if canonical_root(root) not in canonical:flags.append('Root outside official taxonomy; review intended custom root')
        if is_official and (not name or name==identifier or re.fullmatch(r'[a-z0-9_-]+_[0-9]+',name)):
            flags.append('Official display name missing or raw identifier')
        if flags:issues.append({'id':identifier,'name':name or row.get('style_primary') or identifier,'root':root,'source':'official' if is_official else 'custom','issues':flags})
    return {'official':official,'custom':len(rows)-official,'roots':counts,'issues':issues}


def _family(state,rows,identifier):
    record=state['captions'].get(identifier) or {}
    if record.get('family'):return record['family']
    row=rows.get(identifier)
    if not row:return identifier
    if row.get('template_source')=='minimax':
        return 'official:'+re.sub(r'_[0-9]+$','',identifier)
    # Historic named custom siblings such as shook-gremlin and
    # shook-gremlin-2 share a stable ID stem. Do not infer membership from
    # the editable display name or the newly introduced subgroup.
    if not re.fullmatch('[a-f0-9]{32}',identifier):
        stem=re.sub(r'[-_](?:variant[-_])?[0-9]+$','',identifier)
        siblings=[k for k,v in rows.items() if v['cluster']==row['cluster'] and v.get('template_source')=='custom'
                  and re.sub(r'[-_](?:variant[-_])?[0-9]+$','',k)==stem]
        if len(siblings)>1:return 'legacy:'+row['cluster']+':'+stem
    return identifier


def caption_family(state, identifier):
    """Explicit copy lineage and recognizable numbered template siblings."""
    return _family(state,folder(state)[1],identifier)


def excluded_family(state, identifier):
    if not identifier:return set()
    _,rows=folder(state)
    family=_family(state,rows,identifier)
    excluded={identifier}
    for key,row in rows.items():
        explicit=(state['captions'].get(key) or {}).get('family')
        if explicit:
            if explicit==family:excluded.add(key)
        elif row.get('template_source')=='minimax':
            if 'official:'+re.sub(r'_[0-9]+$','',key)==family:excluded.add(key)
        elif family.startswith('legacy:') and 'legacy:'+row['cluster']+':'+re.sub(r'[-_](?:variant[-_])?[0-9]+$','',key)==family:
            excluded.add(key)
    return excluded


def subgroup(state,identifier,style):
    return state.get('groups',{}).get(identifier) or style


async def caption_statistics(studio):
    # One aggregate query, not one query per tile. Include historical metadata
    # even when its recording audio is no longer available.
    from .identity_sql import joins
    join,fields=joins()
    return {row['caption_id']:row for row in await studio.db.all(f"""SELECT {fields['caption_id']} caption_id,
        count(DISTINCT g.id) generation_count,avg(r.average) average_score
        FROM generations g LEFT JOIN gbr_cloud_projects c ON c.generation_id=g.id
        LEFT JOIN gbr_cloud_review_takes t ON t.generation_id=g.id
        LEFT JOIN generation_metadata m ON m.generation_id=g.id
        LEFT JOIN (SELECT audio_id,avg(average) average FROM latest_reviewer_reviews GROUP BY audio_id) r ON r.audio_id=g.audio_id
        {join} WHERE {fields['caption_id']} IS NOT NULL GROUP BY 1""")}


def document(state,identifier,revision=None):
    base,rows=folder(state);row=rows.get(identifier)
    if not row:raise KeyError('Caption not found')
    record=state['captions'].get(identifier)
    if record:
        current=record['current'];revision=revision or current;entry=record['versions'].get(revision)
        if not entry:raise KeyError('Caption version not found')
        return {'id':identifier,'current':current,'revision':revision,'caption':entry['caption'],'sample_affinity':(entry.get('designer') or {}).get('sample_affinity'),
                'settings':imported_settings(entry['caption']),'designer':entry.get('designer') if (entry.get('designer') or {}).get('recipe',{}).get('root',record['root'])==row['cluster'] else None,'note':entry.get('note',''),
                'desktop_notes':entry.get('desktop_notes',[]),
                'metadata':{'cluster':row['cluster'],'subgroup':subgroup(state,identifier,row['style_primary']),'version':row['version'],'source':'custom','style':state.get('identities',{}).get(identifier,{}).get('style') or ', '.join(v['label'] for v in (entry.get('designer') or {}).get('selected',{}).values() if v['kind']=='style') or record.get('style') or record['root']},
                'versions':[{'id':k,'saved_at':v['saved_at']} for k,v in sorted(record['versions'].items(),key=lambda pair:pair[1]['saved_at'],reverse=True) if k!=current]}
    path=base/row['template'].replace('\\','/');raw=path.read_bytes();current=sha(raw)
    if revision and revision!=current:raise Conflict('Caption reference changed')
    return {'id':identifier,'current':current,'revision':current,'caption':raw.decode('utf-8-sig'),
            'settings':imported_settings(raw.decode('utf-8-sig')),'designer':None,'note':'','versions':[],
            'metadata':{'cluster':row['cluster'],'subgroup':subgroup(state,identifier,row['style_primary']),'version':row.get('version') or row['style_primary'],
                        'source':'official' if row['template_source']=='minimax' else 'custom','style':row['style_primary']}}

def listing(state):
    base,rows=folder(state)
    try:
        from ._caption_seed import DATES
    except ImportError:
        DATES={}
    result=[]
    for identifier,row in rows.items():
        record=state['captions'].get(identifier)
        result.append({'id':identifier,'cluster':row['cluster'],'style':row['style_primary'],'subgroup':subgroup(state,identifier,row['style_primary']),'version':row.get('version',''),
                       'source':'official' if row['template_source']=='minimax' else 'custom',
                       'version_count':len(record['versions']) if record else 1,
                       'revision':record['current'] if record else sha((base/row['template'].replace('\\','/')).read_bytes()),
                       'updated_at':record['versions'][record['current']]['saved_at'] if record else DATES.get(row['template'].replace('\\','/'))})
    return {'captions':result}


async def import_desktop(studio,value):
    """Merge verified desktop caption snapshots without replacing a cloud head."""
    from _gbr_genre_roots import canonical_root
    if not isinstance(value,dict):raise ValueError('Invalid desktop caption archive')
    state,tag=await stored(studio)
    before=canonical(state)
    base,rows=folder(state)
    if 'bricks' in value:
        bricks=value['bricks']
        if not isinstance(bricks,list) or len(bricks)>500:raise ValueError('Send up to 500 custom components')
        added=0
        for brick in bricks:
            root=canonical_root(brick['root'])
            result=add_custom_component(base,root,brick['kind'],brick['label'])
            if not result['existing']:
                state['bricks'].append({'root':root,'kind':result['kind'],'label':result['label']});added+=1
        if canonical(state)!=before:await commit(studio,state,tag)
        return {'added':added}
    identifier=value.get('id','');root=canonical_root(value.get('root',''));version=value.get('version','')
    if not isinstance(identifier,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,199}',identifier):raise ValueError('Invalid caption ID')
    if not isinstance(version,str) or len(version)>500 or root not in catalogue(base):raise ValueError('Invalid caption root or version')
    row=rows.get(identifier)
    if row and row['template_source']=='minimax':raise ValueError('Official templates are read-only')
    record=state['captions'].get(identifier)
    if (record and record['root']!=root) or (row and row['cluster']!=root):raise Conflict('Caption ID belongs to another root')
    revision=value.get('revision','');caption=value.get('caption','');note=value.get('note','')
    if not isinstance(caption,str) or not 1<=len(caption)<=200000 or sha(caption.encode())!=revision:
        raise ValueError('Caption revision checksum differs')
    if not isinstance(note,str) or len(note)>2000:raise ValueError('Invalid caption version note')
    stamp=value.get('saved_at')
    if type(stamp) not in (int,float) or not 0<=stamp<=time.time()+86400:raise ValueError('Invalid caption revision date')
    design=value.get('designer')
    if design is not None:
        if not isinstance(design,dict) or not isinstance(design.get('selected'),dict):raise ValueError('Invalid saved designer state')
        if Recipe.model_validate(design['recipe']).root!=root:raise ValueError('Saved designer root differs')
    if record is None:
        if not value.get('head'):raise Conflict('Import the desktop caption head first')
        record=state['captions'][identifier]={'root':root,'version':version,'style':str(value.get('style') or (row or {}).get('style_primary') or root)[:500],'current':revision,'versions':{}}
        if row:
            raw=(base/row['template'].replace('\\','/')).read_bytes()
            previous=sha(raw)
            if previous!=revision:
                try:
                    from ._caption_seed import DATES
                except ImportError:DATES={}
                record['versions'][previous]={'caption':raw.decode('utf-8'),'designer':None,'note':'Bundled catalogue snapshot','saved_at':DATES.get(row['template'].replace('\\','/'),0)}
    entry=record['versions'].get(revision)
    if entry is None:
        record['versions'][revision]={'caption':caption,'designer':design,'note':note,'saved_at':stamp}
    else:
        if entry['caption']!=caption:raise Conflict('Caption checksum collision')
        if entry.get('designer') is None and design:entry['designer']=design
        if note and not entry.get('note'):entry['note']=note
        elif note and note!=entry.get('note'):
            notes=entry.setdefault('desktop_notes',[])
            if note not in notes:notes.append(note)
    if canonical(state)!=before:await commit(studio,state,tag)
    return {'id':identifier,'revision':revision,'current':record['current'],'versions':len(record['versions'])}

def router(studio,body):
    routes=APIRouter(prefix='/api/writing',dependencies=[Depends(staff_only)])
    @routes.get('/authoring')
    async def authoring(request:Request):
        state,_=await stored(studio(request));base,_=folder(state)
        albums=await studio(request).db.all("SELECT DISTINCT json_extract(metadata_json,'$.album_name') name FROM catalogue_songs UNION SELECT DISTINCT json_extract(metadata_json,'$.album_name') name FROM catalogue_variants")
        return {'clusters':list(catalogue(base)),'albums':sorted({r['name'] for r in albums if isinstance(r['name'],str) and r['name']}),'sections':[{'name':name,'fields':[{'key':k,'label':v} for k,v in fields]} for name,fields in SECTIONS]}
    @routes.get('/caption-roots')
    async def caption_roots(request:Request):
        state,_=await stored(studio(request));return {'roots':roots(folder(state)[0])}
    @routes.get('/caption-components')
    async def components(request:Request,root:str,source:str='both',kind:str='',q:str='',offset:int=0,limit:int=60,review:bool=False,component:str=''):
        state,_=await stored(studio(request));return page(library(folder(state)[0],root,source),kind,q,max(0,offset),min(200,max(1,limit)),review,component)
    @routes.get('/caption-palette')
    async def palette(request:Request,root:str,source:str='both'):
        state,_=await stored(studio(request));data=library(folder(state)[0],root,source)
        return [dict(id=c['id'],kind=c['kind'],label=c['label'],sources=c['sources'],occurrences=len(c['evidence'])) for c in sorted(data['components'].values(),key=lambda c:(-len(c['evidence']),c['label'].casefold(),c['kind']))]
    @routes.post('/caption-import')
    async def import_caption(request:Request):
        value=await body(request,1024**2);state,_=await stored(studio(request))
        if not isinstance(value.get('text'),str) or not 1<=len(value['text'])<=200000:raise ValueError('Paste a caption up to 200,000 characters')
        return review(folder(state)[0],value['text'],value.get('root',''),value.get('source','both'),value.get('resolutions'))
    @routes.post('/caption-custom-component')
    async def custom_component(request:Request):
        value=await body(request,8192);s=studio(request);state,tag=await stored(s);base,_=folder(state)
        result=add_custom_component(base,value['root'],value['kind'],value['label'])
        if not result['existing']:
            state['bricks'].append({'root':value['root'],'kind':result['kind'],'label':result['label']});await commit(s,state,tag)
        return result
    @routes.post('/caption-recipes/preview')
    async def preview(request:Request,exclude_caption:str|None=None):
        value=Recipe.model_validate(await body(request,1024**2));s=studio(request);state,_=await stored(s);base,_=folder(state)
        disabled={r['identifier'] for r in await s.db.all("SELECT identifier FROM gbr_cloud_input_availability WHERE kind='caption' AND enabled=0")}
        result=render(base,value);result['context']=context(base,value,result['selected'],excluded_family(state,exclude_caption)|disabled);return result
    @routes.get('/caption-export')
    async def caption_export(request:Request,fields:str,history:bool=False,offset:int=0):
        from .writing_export import caption_page
        return await caption_page(studio(request),fields,history,offset)

    @routes.get('/caption-library')
    async def captions(request:Request):
        s=studio(request);state,_=await stored(s);result=listing(state)
        disabled={r['identifier'] for r in await s.db.all("SELECT identifier FROM gbr_cloud_input_availability WHERE kind='caption' AND enabled=0")}
        stats=await caption_statistics(s)
        for row in result['captions']:
            row['enabled']=row['id'] not in disabled
            item=stats.get(row['id'],{})
            row.update(average_score=item.get('average_score'),generation_count=item.get('generation_count',0))
        return result
    @routes.get('/caption-audit')
    async def caption_audit(request:Request):
        state,_=await stored(studio(request));return caption_catalogue_audit(state)
    @routes.get('/caption-library/{identifier}')
    async def open_caption(identifier:str,request:Request,revision:str|None=None):
        state,_=await stored(studio(request));return document(state,identifier,revision)
    @routes.post('/caption-recipes')
    async def create(request:Request):
        value=await body(request,1024**2);s=studio(request);state,tag=await stored(s)
        key=value.get('request_id','')
        if not re.fullmatch('[a-f0-9]{32}',key):raise ValueError('Caption requires a stable request ID')
        identifier=key
        if identifier in state['captions']:return {'id':identifier}
        base,_=folder(state);recipe=Recipe.model_validate(value['recipe']);design=render(base,recipe,value.get('edited_caption'))
        version=str(value.get('version','')).strip()[:500]
        revision=sha(design['caption'].encode())
        state['captions'][identifier]={'root':recipe.root,'version':version,'current':revision,'versions':{revision:{'caption':design['caption'],'designer':design,'note':'','saved_at':time.time()}}}
        parent=value.get('parent_caption_id')
        if parent:
            state['captions'][identifier]['family']=caption_family(state,parent)
        group=str(value.get('subgroup') or '').strip()
        if len(group)>500:raise ValueError('Subgroup name too long')
        if group:state.setdefault('groups',{})[identifier]=group
        await commit(s,state,tag);return {'id':identifier}
    @routes.post('/caption-recipes/{identifier}')
    async def revise(identifier:str,request:Request):
        value=await body(request,1024**2);s=studio(request);state,tag=await stored(s);old=document(state,identifier)
        if old['metadata']['source']=='official':raise ValueError('Save a custom copy of an official caption')
        if value.get('expected')!=old['current']:raise Conflict('Caption changed. Reload it before saving.')
        recipe=Recipe.model_validate(value['recipe'])
        if recipe.root!=old['metadata']['cluster']:raise ValueError('Keep the original caption root')
        design=render(folder(state)[0],recipe,value.get('edited_caption'));revision=sha(design['caption'].encode())
        if revision==old['current']:raise ValueError('Caption text is unchanged')
        record=state['captions'].setdefault(identifier,{'root':recipe.root,'version':old['metadata']['version'],'current':old['current'],'versions':{old['current']:{'caption':old['caption'],'designer':old['designer'],'note':old['note'],'saved_at':time.time()}}})
        record['root']=recipe.root
        record['versions'][revision]={'caption':design['caption'],'designer':design,'note':'','saved_at':time.time()};record['current']=revision
        await commit(s,state,tag);return document(state,identifier)
    @routes.post('/caption-groups')
    async def move_group(request:Request):
        value=await body(request,65536);s=studio(request);state,tag=await stored(s)
        ids=value.get('ids');group=str(value.get('subgroup') or '').strip()
        if not isinstance(ids,list) or not 1<=len(ids)<=200 or len(group)>500:raise ValueError('Choose up to 200 captions and a subgroup')
        _,rows=folder(state)
        if any(not isinstance(i,str) or i not in rows for i in ids):raise ValueError('Caption unavailable')
        if len({rows[i]['cluster'] for i in ids})!=1:raise ValueError('Choose captions within one genre root')
        groups=state.setdefault('groups',{})
        for identifier in ids:
            if group:groups[identifier]=group
            else:groups.pop(identifier,None)
        await commit(s,state,tag)
        from .catalogue_management import refresh_public
        return {'updated':len(set(ids)),**await refresh_public(s,captions=set(ids),genre_only=True)}

    @routes.post('/caption-groups/sync-player')
    async def sync_player(request:Request):
        from .catalogue_management import refresh_public
        return await refresh_public(studio(request),all_linked=True,genre_only=True)

    @routes.post('/caption-library/{identifier}/identity')
    async def identity(identifier:str,request:Request):
        from .catalogue_management import rename_caption
        value=await body(request,8192)
        s=studio(request)
        state,_=await stored(s);old=document(state,identifier)['metadata']
        group=str(value.get('subgroup') or '').strip()
        if len(group)>500:raise ValueError('Subgroup name too long')
        result={}
        if (value['root'],value['style'],value.get('version') or value['style'])!=(old['cluster'],old['style'],old['version']):
            result=await rename_caption(s,identifier,value['root'],value['style'],value.get('version'),sync=False)
        if 'subgroup' in value:
            group=str(value['subgroup'] or '').strip()
            if len(group)>500:raise ValueError('Subgroup name too long')
            state,tag=await stored(s);groups=state.setdefault('groups',{})
            if group:groups[identifier]=group
            else:groups.pop(identifier,None)
            await commit(s,state,tag)
        from .catalogue_management import refresh_public
        return {**result,**await refresh_public(s,caption=identifier,genre_only=True)}
    @routes.post('/caption-library/{identifier}/note')
    async def note(identifier:str,request:Request):
        value=await body(request,8192);s=studio(request);state,tag=await stored(s)
        old=document(state,identifier,value.get('revision'))
        if old['metadata']['source']=='official':raise ValueError('Save a custom copy before editing its note')
        if old['note']!=value.get('expected'):raise Conflict('The version note changed')
        record=state['captions'].setdefault(identifier,{'root':old['metadata']['cluster'],'version':old['metadata']['version'],'current':old['current'],'versions':{old['revision']:{'caption':old['caption'],'designer':old['designer'],'note':old['note'],'saved_at':time.time()}}})
        record['versions'][old['revision']]['note']=str(value['note'])[:2000]
        await commit(s,state,tag);return document(state,identifier,old['revision'])
    @routes.get('/caption-neighbor-take')
    async def neighbor(request:Request,template_id:str,revision:str):
        s=studio(request)
        if await s.one("SELECT 1 FROM gbr_cloud_input_availability WHERE kind='caption' AND identifier=? AND enabled=0",(template_id,)):return {'take':None}
        state,_=await stored(s);wanted=' '.join(document(state,template_id,revision)['caption'].split())
        rows=await s.db.all('''SELECT g.id,s.title,r.average,m.rowid __rid,m.parsed_json
          FROM generations g JOIN songs s ON s.id=g.song_id
          JOIN latest_reviews r ON r.audio_id=g.audio_id
          JOIN generation_metadata m ON m.generation_id=g.id
          JOIN gbr_cloud_projects p ON p.generation_id=g.id
          JOIN gbr_cloud_review_takes t ON t.generation_id=g.id
          JOIN gbr_cloud_assets a ON a.id=p.source_asset
          JOIN gbr_cloud_objects o ON o.sha256=a.sha256
          WHERE r.average IS NOT NULL ORDER BY r.average DESC,r.created_at DESC,g.id''')
        for row in rows:
            data=await s.hydrate('generation_metadata',row)
            caption=json.loads(data['parsed_json'] or '{}').get('caption')
            if isinstance(caption,str) and ' '.join(caption.split())==wanted:
                return {'take':{'id':row['id'],'title':row['title'],'score':row['average'],'playback_url':'/api/collaboration/takes/'+row['id']+'/audio'}}
        return {'take':None}
    return routes
