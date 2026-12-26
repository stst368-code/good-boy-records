"""One-time, evidence-based identity restoration; original audio/YAML are read-only."""
import io
import logging
import json
import re
import zlib
from collections import defaultdict
from datetime import datetime, timezone

from .codec import canonical, get_json, sha
from .core import Conflict, now
from .exception_recovery import lyric_key, title_key, historical_date
from .recording_settings import obj
from .hosted_inputs import save_input, allocate_song
from .hosted_writing import stored, folder, import_desktop
from .catalogue_management import caption_index
from _gbr_genre_roots import canonical_root
from _gbr_writing.caption_components import catalogue as root_catalogue

MAX_TAGS = 8 * 1024 * 1024
FIELDS = ('title','song_id','variant_id','lyrics','caption','cluster','style','language','caption_template_id','caption_revision')
ALIASES = {'song':'title','song_title':'title','song_key':'song_id','variant_key':'variant_id',
           'canonical_song_id':'song_id','caption_id':'caption_template_id','style_primary':'style','parent_genre':'cluster'}
ROOT_ALIASES = {'rock':'Pop & Alternative Rock','pop':'General Pop & Ballad'}


def numeric(value):
    return str(value) if type(value) in (str,int) and re.fullmatch('[1-9][0-9]{0,15}',str(value)) else None


def clean(value):
    if not isinstance(value,dict):return {}
    result={}
    for key in FIELDS:
        v=value.get(key)
        if key in ('song_id','variant_id'):v=numeric(v)
        if isinstance(v,str) and len(v)<=200000 and (v.strip() or key=='lyrics'):result[key]=v
    for alias,key in ALIASES.items():
        if key not in result and alias in value:
            v=value[alias]
            if key in ('song_id','variant_id'):v=numeric(v)
            if isinstance(v,str) and v.strip() and len(v)<=200000:result[key]=v
    if 'caption_template_id' not in result and isinstance(value.get('template_id'),str) and value['template_id']!='gbr-music-full':
        result['caption_template_id']=value['template_id'][:200]
    return result


def comparable(key,value):
    if key=='lyrics':return lyric_key(value)
    if key=='caption':return ' '.join(value.split())
    if key=='title':return title_key(value)
    return value


def source_yaml(text):
    """Read simple generated YAML mappings on Workers without a YAML dependency.
    The desktop additionally uses safe_load for legacy YAML syntax."""
    if not isinstance(text,str) or len(text)>MAX_TAGS:return {}
    try:
        import yaml
        value=yaml.safe_load(text)
        return clean(value)
    except ImportError:pass
    except Exception:return {}
    try:
        value=json.loads(text)
        if isinstance(value,dict):return clean(value)
    except ValueError:pass
    result={};lines=text.splitlines();i=0
    while i<len(lines):
        match=re.match(r'^([A-Za-z_][A-Za-z0-9_]*):\s*(.*)$',lines[i]);i+=1
        if not match:continue
        key,value=match.groups()
        if key not in FIELDS and key not in ALIASES:continue
        if value in ('|','|-','|+'):
            block=[]
            while i<len(lines) and (not lines[i].strip() or lines[i][0].isspace()):
                block.append(lines[i]);i+=1
            indent=min((len(line)-len(line.lstrip()) for line in block if line.strip()),default=0)
            result[key]='\n'.join(line[indent:] for line in block)
        else:
            try:result[key]=json.loads(value)
            except ValueError:result[key]=value.strip("'\"")
    return clean(result)


def graph_text(graph):
    """Accept the actual MiniMax text encoder inputs, never another arbitrary node.
    Multiple distinct encoder pairs (e.g. a multi-song graph) are ambiguous."""
    if not isinstance(graph,dict):return {}
    if isinstance(graph.get('prompt'),dict):graph=graph['prompt']
    pairs=set()
    for node in graph.values():
        if not isinstance(node,dict) or node.get('class_type')!='MiniMaxMusic3TextEncode':continue
        inputs=node.get('inputs') or {}
        if isinstance(inputs,dict) and isinstance(inputs.get('lyrics'),str) and isinstance(inputs.get('caption'),str) and inputs['caption'].strip():
            pairs.add((inputs['lyrics'],inputs['caption']))
    if len(pairs)==1:
        lyrics,caption=next(iter(pairs));return clean({'lyrics':lyrics,'caption':caption})
    # Comfy UI workflow JSON (as opposed to API prompt). Only use named inputs
    # mapped to widgets, rather than guessing the positions of arbitrary strings.
    if not pairs and isinstance(graph.get('nodes'),list):
        for node in graph['nodes']:
            if not isinstance(node,dict) or node.get('type')!='MiniMaxMusic3TextEncode':continue
            widgets=node.get('widgets_values')
            if isinstance(widgets,dict):
                data=clean(widgets)
                if 'lyrics' in data and data.get('caption'):pairs.add((data['lyrics'],data['caption']))
            elif isinstance(widgets,list) and len(widgets)>=2 and all(isinstance(v,str) for v in widgets[:2]):
                # This exact class has caption then lyrics as its first two widgets.
                pairs.add((widgets[1],widgets[0]))
        if len(pairs)==1:
            lyrics,caption=next(iter(pairs));return clean({'lyrics':lyrics,'caption':caption})
    return {}


def tag_evidence(tags):
    values={str(k).lower():v for k,v in tags.items()}
    candidates=[]
    for key in ('generation_yaml','gbr_yaml','yaml','prompt_yaml','gbr_metadata','generation_metadata','metadata','comment','description'):
        v=values.get(key)
        if isinstance(v,str):candidates.append(source_yaml(v))
    candidates.append(clean(values))
    for key in ('prompt','workflow'):
        v=values.get(key)
        if isinstance(v,str):
            try:v=json.loads(v)
            except ValueError:continue
        candidates.append(graph_text(v))
    # Multiple independent embedded sources must agree on text.
    return merge_evidence(candidates)


def flac_tags(raw):
    """Decode only the FLAC metadata blocks; audio is neither decoded nor copied."""
    from mutagen.flac import FLAC
    from mutagen import MutagenError
    if not raw.startswith(b'fLaC'):return {}
    try:tags=FLAC(io.BytesIO(raw)).tags or {}
    except MutagenError as error:raise ValueError('Malformed original FLAC metadata') from error
    return {k.lower():v[0] for k,v in tags.items() if len(v)==1}


async def r2_evidence(s,gid):
    row=await s.one("""SELECT o.key,o.size_bytes,'original' encoding FROM gbr_cloud_projects p
        JOIN gbr_cloud_objects o ON o.sha256=p.source_sha256 WHERE p.generation_id=? AND o.mime IN ('audio/flac','audio/x-flac')""",(gid,))
    if not row:
        row=await s.one("""SELECT o.key,o.size_bytes,a.encoding FROM gbr_recording_archives a
            JOIN gbr_cloud_objects o ON o.sha256=a.object_sha256 WHERE a.generation_id=? AND a.encoding IN ('original','gzip') AND a.mime IN ('audio/flac','audio/x-flac')""",(gid,))
    if not row:return {},[]
    # Read at most the complete metadata header (bounded to 8 MiB). A typical
    # prompt is a few KiB; never download a full FLAC merely to read its tags.
    if row['encoding']=='gzip':
        decoder=zlib.decompressobj(31);prefix=bytearray()
        for offset in range(0,min(row['size_bytes'],MAX_TAGS),256*1024):
            async for part in s.bucket.chunks(row['key'],offset,min(256*1024,row['size_bytes']-offset,MAX_TAGS-offset)):
                prefix.extend(decoder.decompress(part,MAX_TAGS-len(prefix)))
            end=4
            while end+4<=len(prefix) and prefix[:4]==b'fLaC':
                last=prefix[end]&128;end+=4+int.from_bytes(prefix[end+1:end+4],'big')
                if end>len(prefix):break
                if last:return tag_evidence(flac_tags(bytes(prefix[:end])))
            if len(prefix)>=MAX_TAGS or decoder.eof:break
        return {},['Archived FLAC metadata missing or exceeds safe read limit']
    size=min(row['size_bytes'],MAX_TAGS)
    prefix=bytearray()
    async for part in s.bucket.chunks(row['key'],0,min(size,256*1024)):
        prefix.extend(part)
    offset=4
    if prefix[:4]!=b'fLaC':return {},[]
    while offset+4<=size:
        need=offset+4
        if need>len(prefix):
            async for part in s.bucket.chunks(row['key'],len(prefix),min(size-len(prefix),max(need-len(prefix),256*1024))):prefix.extend(part)
        if len(prefix)<need:break
        header=prefix[offset:offset+4];end=offset+4+int.from_bytes(header[1:4],'big')
        if end>size:break
        if end>len(prefix):
            async for part in s.bucket.chunks(row['key'],len(prefix),end-len(prefix)):prefix.extend(part)
        if len(prefix)<end:break
        if header[0]&128:return tag_evidence(flac_tags(bytes(prefix[:end])))
        offset=end
    return {},['FLAC metadata header missing or exceeds safe read limit']


def merge_evidence(sources):
    result={};conflicts=set()
    for source in sources:
        for key,value in clean(source).items():
            if key in result and comparable(key,result[key])!=comparable(key,value):
                if key in ('lyrics','caption','song_id','variant_id','caption_template_id'):conflicts.add(key)
            else:result.setdefault(key,value)
    return result,sorted(conflicts)


async def evidence(s,gid,local=None,*,force_flac=False):
    row=await s.one("""SELECT g.id,g.audio_id,g.original_filename,coalesce(g.generation_timestamp,g.created_at) generated_at,
        songs.title,songs.cluster,songs.genre,m.rowid __rid,m.parsed_json,m.embedded_json,m.raw_yaml,
        c.source_sha256,c.source_json,c.manifest_key
        FROM generations g JOIN songs ON songs.id=g.song_id LEFT JOIN generation_metadata m ON m.generation_id=g.id
        LEFT JOIN gbr_cloud_projects c ON c.generation_id=g.id WHERE g.id=?""",(gid,))
    if not row:raise KeyError('Recording unavailable')
    sources=[];labels=[];warnings=[];embedded_conflicts=set()
    def add(value,label):
        value=clean(value)
        if value:sources.append(value);labels.append(label)
    links=await s.db.all("""SELECT r.song_id,r.variant_id,r.title,r.cluster,r.style,r.source_sha256,b.payload_key,rc.caption_id
        FROM generation_output_links l JOIN generation_runs r ON r.id=l.run_id
        LEFT JOIN gbr_cloud_generation_batches b ON b.id=r.batch_id LEFT JOIN gbr_catalogue_run_captions rc ON rc.run_id=r.id
        WHERE l.review_generation_id=? AND r.status='succeeded'""",(gid,))
    if len(links)==1:
        link=links[0]
        if link['payload_key']:
            try:
                frozen=await get_json(s.bucket,json.loads(link['payload_key']))
                add({**obj(frozen.get('metadata')),**({'caption_template_id':frozen['caption_selection']['id']} if (frozen.get('caption_selection') or {}).get('id') else {})},'frozen generation')
            except (ValueError,KeyError,OSError):warnings.append('Frozen generation unavailable')
        add(link,'run lineage')
        if link.get('source_sha256'):
            try:
                source=await s.hydrate('source_documents',await s.one('SELECT rowid __rid,raw_bytes FROM source_documents WHERE sha256=?',(link['source_sha256'],)))
                raw=source.get('raw_bytes') if source else None
                if isinstance(raw,str):raw=raw.encode()
                if isinstance(raw,bytes) and sha(raw)==link['source_sha256']:add(source_yaml(raw.decode('utf-8-sig')),'immutable run YAML')
            except (ValueError,KeyError,OSError):warnings.append('Immutable run YAML unavailable')
    elif len(links)>1:warnings.append('Multiple linked generation runs; no run identity inferred')
    try:row=await s.hydrate('generation_metadata',row)
    except (ValueError,KeyError,OSError):warnings.append('External metadata unavailable')
    add(obj(row.get('parsed_json')),'generation metadata')
    add(source_yaml(row.get('raw_yaml')),'original YAML')
    try:
        manifest=await get_json(s.bucket,json.loads(row['manifest_key'])) if row.get('manifest_key') else None
        if not manifest:
            from .recording_archive import archived_manifest
            manifest=await archived_manifest(s,gid)
        if manifest:
            yaml=obj(manifest.get('yaml'))
            if not yaml.get('editable') and not (manifest.get('cloud_overrides') or {}).get('yaml'):
                add(obj(yaml.get('metadata')),'source manifest')
            add(source_yaml(yaml.get('original_yaml')),'original manifest YAML')
    except (ValueError,KeyError,OSError):warnings.append('Source manifest unavailable')
    # Summary contains identity, not edited lyric text.
    add(obj(obj(row.get('source_json')).get('recording')),'recording summary')
    if local:
        if not isinstance(local,dict):raise ValueError('Invalid local recording evidence')
        if row.get('source_sha256') and local.get('sha256')!=row['source_sha256']:
            raise ValueError('Local FLAC checksum differs from registered original')
        if local.get('generation_id')!=gid or local.get('audio_id')!=row['audio_id']:
            raise ValueError('Local file is not associated with this generation')
        add(local.get('metadata'),'verified local sidecar/FLAC')
        warnings.extend(str(x)[:200] for x in local.get('issues',[])[:10])
        embedded_conflicts.update(x for x in local.get('conflicts',[]) if x in FIELDS)
    data,conflicts=merge_evidence(sources)
    if force_flac or conflicts or not data.get('caption') or 'lyrics' not in data:
        embedded,errors=tag_evidence(obj(row.get('embedded_json')))
        add(embedded,'indexed embedded tags');warnings.extend(errors);embedded_conflicts.update(x for x in errors if x in FIELDS)
        try:
            embedded,errors=await r2_evidence(s,gid)
            add(embedded,'original R2 FLAC');warnings.extend(errors);embedded_conflicts.update(x for x in errors if x in FIELDS)
        except (ValueError,KeyError,OSError,zlib.error):warnings.append('Original R2 FLAC tags unavailable')
        data,conflicts=merge_evidence(sources)
    conflicts=sorted(set(conflicts)|embedded_conflicts)
    data.setdefault('title',row['title'])
    if row.get('cluster'):data.setdefault('cluster',row['cluster'])
    if row.get('genre'):data.setdefault('style',row['genre'])
    return row,data,conflicts,labels,warnings


def root_for(data,valid):
    root=canonical_root(data.get('cluster') or '')
    if root in valid:return root
    root=ROOT_ALIASES.get(str(root or data.get('style') or '').casefold())
    return root if root in valid else None


async def ensure_caption(s,text,root,style,*,stamp=None,selected=None):
    """Every full generation has a real caption identity before queuing."""
    state,_=await stored(s);catalogue,index=caption_index(state)
    matches=index.get(sha(' '.join(text.split()).encode()),set())
    if selected in matches:cid=selected
    elif len(matches)==1:cid=next(iter(matches))
    elif matches:raise ValueError('Caption text matches multiple entries; select the intended caption explicitly')
    else:
        root=root_for({'cluster':root,'style':style},set(root_catalogue(folder(state)[0])))
        if not root:raise ValueError('Choose a valid genre root for this custom caption')
        cid='recovered-'+sha((root+'\0'+' '.join(text.split())).encode())[:32]
        await import_desktop(s,{'id':cid,'root':root,'style':style or root,'version':style or root,'revision':sha(text.encode()),
            'caption':text,'note':'Recovered exact generation caption','saved_at':(stamp or datetime.now(timezone.utc)).timestamp(),'head':True})
        state,_=await stored(s);catalogue,index=caption_index(state)
    return cid,catalogue[cid]


async def variant_matches(s,parent,lyrics,cache=None):
    if lyrics is None:return set(),False
    key=lyric_key(lyrics)
    if cache is not None and parent in cache:
        matches,complete=cache[parent]
        return set(matches.get(key,())),complete
    rows=await s.db.all("""SELECT i.variant_key,r.payload_key FROM gbr_cloud_writing_inputs i
        JOIN gbr_cloud_writing_revisions r ON r.input_id=i.id WHERE i.song_key=?""",(parent,))
    matches=defaultdict(set);complete=True
    for row in rows:
        try:
            value=(await get_json(s.bucket,json.loads(row['payload_key'])))['metadata'].get('lyrics')
            if isinstance(value,str):matches[lyric_key(value)].add(row['variant_key'])
        except (ValueError,KeyError,OSError):complete=False
    # Local catalogue snapshots sometimes embed the actual lyric text too.
    for row in await s.db.all('SELECT variant_id,metadata_json FROM catalogue_variants WHERE song_id=?',(parent,)):
        value=obj(row['metadata_json']).get('lyrics')
        if isinstance(value,str):matches[lyric_key(value)].add(row['variant_id'])
    if cache is not None:cache[parent]=(matches,complete)
    return set(matches.get(key,())),complete

async def plan(s,gid,local=None,*,catalogue=None,index=None,valid=None,force_flac=False,variant_cache=None):
    if variant_cache is None:variant_cache={}
    identity=await s.one('SELECT * FROM gbr_catalogue_recordings WHERE generation_id=?',(gid,))
    if not identity:raise KeyError('Recording unavailable')
    if catalogue is None:
        state,_=await stored(s);catalogue,index=caption_index(state);valid=set(root_catalogue(folder(state)[0]))
    old={key:identity[key] for key in ('song_key','variant_key','caption_id','parent_exists','variant_exists','caption_root')}
    row,data,conflicts,sources,warnings=await evidence(s,gid,local,force_flac=force_flac)
    issues=[];actions=[];parent=identity['song_key'] if identity['parent_exists'] else None
    variant=identity['variant_key'] if identity['variant_exists'] else None
    cid=identity['caption_id'] if identity['caption_id'] in catalogue else None
    # Historical YAML/FLAC IDs may now belong to another variant. Require exact lyrics.
    if (not parent or not variant) and not set(conflicts)&{'lyrics','song_id','variant_id'}:
        from .lyric_migration import resolve_legacy,resolve_missing_variant
        migrated=await resolve_legacy(s,data.get('song_id'),data.get('variant_id'),data.get('lyrics'))
        if not migrated:migrated=await resolve_missing_variant(s,data.get('song_id') or parent,data.get('lyrics'))
        if migrated and migrated!=(parent,variant):
            parent,variant=migrated
            actions.extend(('parent','variant'))
    if not parent:
        explicit=numeric(data.get('song_id'))
        parents=await s.db.all('SELECT song_id,title FROM catalogue_songs')
        if 'song_id' in conflicts:issues.append('Conflicting original song IDs')
        elif explicit and any(p['song_id']==explicit for p in parents):parent=explicit
        else:
            candidates=[p for p in parents if title_key(p['title']) and title_key(p['title'])==title_key(data.get('title'))]
            if len(candidates)>1:
                exact=[]
                if 'lyrics' in data and 'lyrics' not in conflicts:
                    for candidate in candidates:
                        matches,complete=await variant_matches(s,candidate['song_id'],data['lyrics'],variant_cache)
                        if matches and complete:exact.append(candidate)
                if len(exact)==1:parent=exact[0]['song_id']
                else:issues.append('Duplicate parent title; exact lyric evidence not unique')
            elif len(candidates)==1:
                # Explicit missing IDs are not silently redirected to unrelated
                # same-title songs. Require an exact lyric or no original ID.
                candidate=candidates[0]['song_id']
                matches,complete=await variant_matches(s,candidate,data.get('lyrics'),variant_cache)
                if not explicit or (matches and complete):parent=candidate
                else:issues.append('Original song ID and existing title disagree')
            elif title_key(data.get('title')) and 'lyrics' in data and 'lyrics' not in conflicts:
                parent=explicit or '__new__';actions.append('create parent')
            else:issues.append('Original title or lyrics unavailable; parent not created')
        if parent:actions.append('parent')
        variant=None
    if parent and not variant:
        if 'lyrics' in conflicts or 'variant_id' in conflicts:
            issues.append('Recorded lyric or variant evidence conflicts')
        else:
            lyrics=data.get('lyrics')
            explicit=numeric(data.get('variant_id')) if numeric(data.get('song_id')) in (None,parent) else None
            matches,complete=await variant_matches(s,parent,lyrics,variant_cache) if parent!='__new__' else (set(),True)
            existing=await s.one('SELECT 1 FROM catalogue_variants WHERE song_id=? AND variant_id=?',(parent,explicit)) if explicit else None
            writing=await s.one('SELECT 1 FROM gbr_cloud_writing_inputs WHERE song_key=? AND variant_key=?',(parent,explicit)) if explicit else None
            if explicit and explicit in matches:variant=explicit
            elif len(matches)==1:variant=next(iter(matches))
            elif len(matches)>1:issues.append('Identical lyrics match multiple variants without a unique recorded ID')
            elif not complete:issues.append('Some Writing revisions unreadable; cannot prove a new variant')
            elif explicit and (existing or writing):
                # Frozen lineage identifies the exact Writing ID even if older
                # revisions were not retained. Do not replace its lyrics.
                if 'frozen generation' in sources or 'run lineage' in sources:variant=explicit
                else:issues.append('Existing variant has no exact matching lyric revision')
            elif lyrics is None:issues.append('Original lyrics unavailable')
            elif len(lyrics)>40000:issues.append('Recorded lyric exceeds Writing input limit')
            else:
                variant=explicit or '__new__';actions.append('create variant')
            if variant:
                if variant!='__new__' and 'create variant' not in actions and not await s.one('SELECT 1 FROM catalogue_variants WHERE song_id=? AND variant_id=?',(parent,variant)):
                    actions.append('restore variant projection')
                actions.append('variant')
    if cid and canonical_root(catalogue[cid]['cluster']) not in valid:
        issues.append('Existing caption root requires review')
    elif cid and not identity['caption_root']:
        actions.append('caption')
    elif not cid:
        caption=data.get('caption')
        matches=index.get(sha(' '.join(caption.split()).encode()),set()) if caption else set()
        recorded=data.get('caption_template_id')
        if 'caption' in conflicts or 'caption_template_id' in conflicts:
            issues.append('Original caption evidence conflicts')
        elif recorded in matches:cid=recorded
        elif not caption and recorded in catalogue and ('frozen generation' in sources or 'run lineage' in sources):cid=recorded
        elif len(matches)==1:cid=next(iter(matches))
        elif len(matches)>1:issues.append('Exact caption matches multiple catalogue entries')
        elif caption and root_for(data,valid) and len(caption)<=200000:
            cid='recovered-'+sha((root_for(data,valid)+'\0'+' '.join(caption.split())).encode())[:32]
            actions.append('create caption')
        else:issues.append('Original caption or valid genre root unavailable')
        if cid:actions.append('caption')
    # If a catalogue match is still uncertain, consult the FLAC even when the
    # shared files contain some usable fields. Never use a similarity score.
    if issues and not force_flac and not any(x.startswith('original R2 FLAC') for x in sources):
        return await plan(s,gid,local,catalogue=catalogue,index=index,valid=valid,force_flac=True,variant_cache=variant_cache)
    token=sha(canonical({'generation_id':gid,'data':data,'conflicts':conflicts}).encode())
    output={'generation_id':gid,'audio_id':row['audio_id'],'source_sha256':row.get('source_sha256'),'title':data.get('title'),
        'generated_at':row['generated_at'],'before':old,'target':{'song_key':parent,'variant_key':variant,'caption_id':cid},
        'actions':actions,'issues':issues,'evidence':sources,'warnings':warnings,'evidence_sha256':token,
        'force_flac':force_flac,'needs_local':bool(issues and (not data.get('caption') or 'lyrics' not in data or conflicts or not any('FLAC' in x for x in sources)))}
    return output,data


async def apply(s,gid,preview,local=None):
    if not isinstance(preview,dict) or preview.get('generation_id')!=gid:raise ValueError('Apply requires the reviewed recording preview')
    report,data=await plan(s,gid,local,force_flac=bool(preview.get('force_flac')))
    if report['evidence_sha256']!=preview.get('evidence_sha256'):
        raise Conflict('Original recording evidence changed; generate a new preview')
    # A previous apply may have resolved the same record. Never overwrite its
    # newly-valid identity just to replay an earlier preview.
    if not report['actions']:return {**report,'applied':False}
    for k in ('song_key','variant_key','caption_id'):
        if report['before'][k]!=preview.get('before',{}).get(k):
            raise Conflict('Recording identity changed since preview; run a new preview')
    parent,variant,cid=(report['target'][k] for k in ('song_key','variant_key','caption_id'))
    actions=report['actions'];stamp=historical_date(report['generated_at']) or datetime.now(timezone.utc)
    if 'create parent' in actions:
        if parent=='__new__':parent=await allocate_song(s,data['title'])
        else:
            await s.db.batch([('INSERT OR IGNORE INTO catalogue_songs VALUES(?,?,?)',(parent,data['title'],'{}'))])
            existing=await s.one('SELECT title FROM catalogue_songs WHERE song_id=?',(parent,))
            if title_key(existing['title'])!=title_key(data['title']):raise Conflict('Song ID allocated concurrently; preview again')
    if 'create variant' in actions:
        if variant=='__new__':
            # Writing and catalogue IDs are both reserved. A recovered set
            # cannot reuse a historical Writing ID hidden from the catalogue.
            row=await s.one("""SELECT coalesce(max(CAST(v AS INTEGER)),0)+1 n FROM
                (SELECT variant_id v FROM catalogue_variants WHERE song_id=? UNION SELECT variant_key FROM gbr_cloud_writing_inputs WHERE song_key=?)""",(parent,parent))
            variant=str(row['n'])
        existing=await s.one('SELECT title FROM catalogue_songs WHERE song_id=?',(parent,))
        if await s.one('SELECT 1 FROM gbr_cloud_writing_inputs WHERE song_key=? AND variant_key=?',(parent,variant)):
            raise Conflict('Writing variant allocated concurrently; preview again')
        saved=await save_input(s,{'song_id':parent,'variant_id':variant,'title':existing['title'],'lyrics':data['lyrics'],
            'caption':'','language':data.get('language') or 'en','version_note':'Recovered from generation '+gid,
            'desktop_saved_at':stamp.isoformat()},'identity-repair',seed=True)
        if saved.get('seed_state')=='historical':raise Conflict('Writing variant changed concurrently; preview again')
    if 'restore variant projection' in actions:
        writing=await s.one('SELECT title,payload_key FROM gbr_cloud_writing_inputs WHERE song_key=? AND variant_key=?',(parent,variant))
        metadata={'title':data['title'],'cloud_studio':True}
        if writing:
            original=(await get_json(s.bucket,json.loads(writing['payload_key'])))['metadata']
            metadata={k:v for k,v in original.items() if k not in ('lyrics','caption')}
        await s.db.batch([('INSERT OR IGNORE INTO catalogue_variants VALUES(?,?,?,?)',(parent,variant,parent+'-'+variant+'.yaml',canonical(metadata)))])
    info=None
    if 'caption' in actions:
        if 'create caption' in actions:
            cid,info=await ensure_caption(s,data['caption'],data.get('cluster'),data.get('style'),stamp=stamp)
        else:
            state,_=await stored(s);catalogue,_=caption_index(state);info=catalogue[cid]
    before=report['before'];statements=[("""INSERT INTO gbr_cloud_guards SELECT CASE WHEN EXISTS(
        SELECT 1 FROM gbr_catalogue_recordings WHERE generation_id=? AND song_key IS ? AND variant_key IS ? AND caption_id IS ?) THEN 1 ELSE 0 END""",
        (gid,before['song_key'],before['variant_key'],before['caption_id']))]
    if 'parent' in actions:
        statements.extend([('UPDATE gbr_cloud_review_takes SET song_key=?,shared=0 WHERE generation_id=?',(parent,gid)),
            ('''INSERT INTO gbr_catalogue_recording_parents VALUES(?,?) ON CONFLICT(generation_id) DO UPDATE SET song_key=excluded.song_key''',(gid,parent))])
    if 'variant' in actions or 'parent' in actions or 'caption' in actions:
        statements.append(("""INSERT INTO gbr_catalogue_recording_assignments VALUES(?,?,?)
            ON CONFLICT(generation_id) DO UPDATE SET variant_key=coalesce(excluded.variant_key,variant_key),caption_id=coalesce(excluded.caption_id,caption_id)""",
            (gid,variant if 'variant' in actions else '__unassigned__' if 'parent' in actions else None,cid if 'caption' in actions else None)))
    if info:statements.append(('INSERT OR IGNORE INTO gbr_catalogue_caption_identity VALUES(?,?,?,?)',(cid,info['cluster'],info['style'],info['version'])))
    statements.extend([('INSERT INTO gbr_catalogue_identity_repair_log(generation_id,applied_at,before_json,after_json,evidence_sha256) VALUES(?,?,?,?,?)',
        (gid,now(),canonical(before),canonical({'song_key':parent,'variant_key':variant,'caption_id':cid,'actions':actions}),report['evidence_sha256'])),
        ('DELETE FROM gbr_cloud_guards',())])
    try:await s.db.batch(statements)
    except Exception as e:
        if 'CHECK constraint' in str(e):raise Conflict('Recording identity changed concurrently; preview again') from e
        raise
    return {**report,'target':{'song_key':parent,'variant_key':variant,'caption_id':cid},'applied':True}


async def candidates(s,after='',limit=20):
    state,_=await stored(s);catalogue,index=caption_index(state)
    valid=set(root_catalogue(folder(state)[0]))
    known=[cid for cid,info in catalogue.items() if canonical_root(info['cluster']) in valid]
    rows=await s.db.all("""SELECT generation_id FROM gbr_catalogue_recordings WHERE generation_id>?
        AND (NOT parent_exists OR NOT variant_exists OR caption_id IS NULL OR caption_root IS NULL
        OR caption_id NOT IN (SELECT value FROM json_each(?))) ORDER BY generation_id LIMIT ?""",(after,canonical(known),limit))
    return rows,catalogue,index,valid


def router(studio,body):
    from fastapi import APIRouter,HTTPException,Request
    routes=APIRouter(prefix='/api/cloud/identity-repair')
    def authorize(request):
        if not (request.state.device or request.state.staff):raise HTTPException(403,'Use a paired Studio workstation or staff account')
    @routes.post('/preview')
    async def preview(request:Request):
        authorize(request);value=await body(request,512*1024);s=studio(request)
        if value.get('generation_id'):
            item,_=await plan(s,value['generation_id'],value.get('local'))
            return {'rows':[item],'next':None}
        limit=value.get('limit',10)
        if type(limit) is not int or not 1<=limit<=20:raise ValueError('Preview at most 20 recordings per page')
        rows,catalogue,index,valid=await candidates(s,str(value.get('after','')),limit)
        results=[];variant_cache={}
        if value.get('ids_only') is True:
            return {'rows':rows,'next':rows[-1]['generation_id'] if len(rows)==limit else None}
        for row in rows:
            try:
                item,_=await plan(s,row['generation_id'],catalogue=catalogue,index=index,valid=valid,variant_cache=variant_cache)
            except (ValueError,KeyError,OSError,Conflict) as error:
                item={'generation_id':row['generation_id'],'actions':[],'issues':[str(error)[:500]],'needs_local':False}
            except Exception as error:
                # A legacy object or unexpected metadata shape must not hide
                # the remainder of the catalogue. Do not convert a runtime
                # failure into a proposed identity assignment.
                message=str(error).lower()
                if any(x in message for x in ('overloaded','too many resources','subrequest','cpu time')):
                    raise
                logging.getLogger(__name__).exception('Identity preview failed for %s',row['generation_id'])
                item={'generation_id':row['generation_id'],'actions':[],
                      'issues':['Preview failed; recording requires retry or original metadata inspection'],
                      'needs_local':False,'preview_failed':True}
            results.append(item)
        return {'rows':results,'next':rows[-1]['generation_id'] if len(rows)==limit else None}
    @routes.post('/apply')
    async def apply_route(request:Request):
        authorize(request);value=await body(request,512*1024)
        return await apply(studio(request),value.get('generation_id'),value.get('preview'),value.get('local'))
    return routes
