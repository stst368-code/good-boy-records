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
    return (json.loads(raw) if raw else {'captions':{},'bricks':[]}),tag

async def commit(studio,state,tag):
    raw=canonical(state).encode()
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
                          'template_source':'custom','template':path,'style_primary':record['version'] or record['root'],'version':record['version']}
    stream=io.StringIO(newline='');writer=csv.DictWriter(stream,fieldnames=fields,extrasaction='ignore')
    writer.writeheader();writer.writerows(rows.values())
    write_if_changed(base/'styles.csv',stream.getvalue())
    write_if_changed(base/'custom-components.json',canonical(bricks+state['bricks']))
    return base,rows

def document(state,identifier,revision=None):
    base,rows=folder(state);row=rows.get(identifier)
    if not row:raise KeyError('Caption not found')
    record=state['captions'].get(identifier)
    if record:
        current=record['current'];revision=revision or current;entry=record['versions'].get(revision)
        if not entry:raise KeyError('Caption version not found')
        return {'id':identifier,'current':current,'revision':revision,'caption':entry['caption'],
                'settings':imported_settings(entry['caption']),'designer':entry.get('designer'),'note':entry.get('note',''),
                'metadata':{'cluster':record['root'],'version':record['version'],'source':'custom','style':', '.join(v['label'] for v in (entry.get('designer') or {}).get('selected',{}).values() if v['kind']=='style') or record['root']},
                'versions':[{'id':k,'saved_at':v['saved_at']} for k,v in record['versions'].items() if k!=current]}
    path=base/row['template'].replace('\\','/');raw=path.read_bytes();current=sha(raw)
    if revision and revision!=current:raise Conflict('Caption reference changed')
    return {'id':identifier,'current':current,'revision':current,'caption':raw.decode('utf-8-sig'),
            'settings':imported_settings(raw.decode('utf-8-sig')),'designer':None,'note':'','versions':[],
            'metadata':{'cluster':row['cluster'],'version':row.get('version') or row['style_primary'],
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
        result.append({'id':identifier,'cluster':row['cluster'],'style':row['style_primary'],'version':row.get('version',''),
                       'source':'official' if row['template_source']=='minimax' else 'custom',
                       'version_count':len(record['versions']) if record else 1,
                       'revision':record['current'] if record else sha((base/row['template'].replace('\\','/')).read_bytes()),
                       'updated_at':record['versions'][record['current']]['saved_at'] if record else DATES.get(row['template'].replace('\\','/'))})
    return {'captions':result}

def router(studio,body):
    routes=APIRouter(prefix='/api/writing',dependencies=[Depends(staff_only)])
    @routes.get('/authoring')
    async def authoring(request:Request):
        state,_=await stored(studio(request));base,_=folder(state)
        return {'clusters':list(catalogue(base)),'sections':[{'name':name,'fields':[{'key':k,'label':v} for k,v in fields]} for name,fields in SECTIONS]}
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
    async def preview(request:Request):
        value=Recipe.model_validate(await body(request,1024**2));state,_=await stored(studio(request));base,_=folder(state)
        result=render(base,value);result['context']=context(base,value,result['selected']);return result
    @routes.get('/caption-library')
    async def captions(request:Request):
        state,_=await stored(studio(request));return listing(state)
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
        record['versions'][revision]={'caption':design['caption'],'designer':design,'note':'','saved_at':time.time()};record['current']=revision
        await commit(s,state,tag);return document(state,identifier)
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
        s=studio(request);state,_=await stored(s);wanted=' '.join(document(state,template_id,revision)['caption'].split())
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
