"""Explicit publication copies verified assets; private preparation never enters a catalogue."""
import json
from _gbr_render_policy import current_release_tempo
from _gbr_generation_lineage import LEDGER_ROWS, projection, rank_history
from .codec import canonical,sha,MAX_JSON
from .core import Conflict,now
from _gbr_preparation.release_catalogue import (FIRST_PUBLICATION_SQL,destination,display_title,
                                                generation_inputs,release_genre,retain_release_date,share_token)
from _gbr_preparation.project_model import raw_lyrics,duration
from _gbr_preparation.project_annotations import rendered_words
from _gbr_preparation.project_tempo import TempoMap

PUBLIC_BASE='https://pub-a5c11159f6144ae885f7795a5bf7086a.r2.dev'
LAYER_ROLES=('background','middle','foreground')


async def backfill_story_inputs(studio):
    if not studio.public:raise ValueError('Public release storage is unavailable')
    path,fmt=destination('public')
    for _ in range(4):
        raw,etag=await studio.public.read_version(path,MAX_JSON)
        if not raw:return {'updated':0,'remaining':0}
        catalogue=json.loads(raw)
        if catalogue.get('format')!=fmt or not isinstance(catalogue.get('tracks'),list):raise ValueError('Unknown release catalogue format')
        tracks=[track for track in catalogue['tracks'] if not track.get('generation_inputs') and track.get('release_id')]
        rows=await studio.db.all('''SELECT m.rowid __rid,m.parsed_json,t.id release_id FROM generation_metadata m
            JOIN processing_tasks t USING(generation_id) WHERE t.kind='release_prepare' AND t.status='done'
            AND t.id IN (SELECT value FROM json_each(?))''',(canonical([track['release_id'] for track in tracks]),))
        by_release={row['release_id']:row for row in rows}
        updated=0
        for track in tracks:
            row=by_release.get(track['release_id'])
            if row and (inputs:=generation_inputs((await studio.hydrate('generation_metadata',row))['parsed_json'])):
                track['generation_inputs']=inputs;updated+=1
        if not updated:return {'updated':0,'remaining':len(tracks)}
        catalogue['generated_at']=now()
        encoded=(canonical(catalogue)+'\n').encode()
        await studio.public.put('gbr/v2/catalogues/'+sha(encoded)+'.json',encoded,'application/json')
        if await studio.public.compare_put(path,encoded,etag):return {'updated':updated,'remaining':len(tracks)-updated}
    raise Conflict('The public catalogue changed during the update. Try again.')


async def release_listing(studio,gid,metadata,recording):
    """Resolve the listing from current catalogue and Writing metadata without publication."""
    from .hosted_inputs import current_authoring_metadata
    meta=dict(metadata)
    identity=await studio.one('SELECT * FROM gbr_catalogue_recordings WHERE generation_id=?',(gid,)) or {}
    if identity.get('catalogue_title'):meta.update(title=identity['catalogue_title'],song_id=identity['song_key'])
    if identity.get('variant_key'):meta['variant_id']=identity['variant_key']
    if identity.get('caption_root'):
        from .hosted_writing import stored
        state,_=await stored(studio)
        meta.update(cluster=identity['caption_root'],style=identity['caption_style'],subgroup=state.get('groups',{}).get(identity['caption_id']))
    title=display_title(meta.get('title') or recording.get('title'))
    authoring=await current_authoring_metadata(studio,str(meta.get('song_id') or ''),str(meta.get('variant_id') or ''))
    meta={**meta,**authoring}
    previous=await studio.one("SELECT rowid __rid,* FROM processing_tasks WHERE generation_id=? AND kind='release_prepare' AND status='done' ORDER BY rowid DESC LIMIT 1",(gid,))
    previous=await studio.hydrate('processing_tasks',previous)
    old=json.loads(previous['recipe_json']).get('track',{}) if previous else {}
    name=await studio.one("SELECT recipe_json FROM processing_tasks WHERE generation_id=? AND kind='recording_metadata' AND status='done' ORDER BY rowid DESC LIMIT 1",(gid,))
    display=json.loads(name['recipe_json']).get('display_name') if name else None
    listing={'title':display or title,'group_title':title if identity.get('catalogue_title') else old.get('group_title') or title,
             'song_id':meta.get('song_id'),'variant_id':meta.get('variant_id'),
             'variant_name':identity.get('variant_name'),
             'album':{'name':meta.get('album_name'),'position':meta.get('album_position')}}
    credit=await studio.one('''SELECT json_extract(input.value,'$.credits') credit
        FROM gbr_desktop_host d JOIN gbr_desktop_catalogue c USING(device_id), json_each(c.inputs_json) input
        WHERE d.slot=1 AND json_extract(input.value,'$.song_key')=?
        AND json_extract(input.value,'$.variant_id') IN (?,'1') AND json_type(input.value,'$.credits')='object'
        ORDER BY json_extract(input.value,'$.variant_id')=? DESC LIMIT 1''',
        (str(meta.get('song_id') or ''),str(meta.get('variant_id') or ''),str(meta.get('variant_id') or '')))
    if 'label' in authoring:
        if authoring['label']:listing['credits']={'label':authoring['label'],'artists':authoring.get('artists',[])}
    elif meta.get('label'):
        listing['credits']={'label':meta['label'],'artists':meta.get('artists',[])}
    elif credit:listing['credits']=json.loads(credit['credit'])
    return listing,meta,old,identity


async def options(studio,gid,value):
    from .release_restriction import require_release_allowed
    await require_release_allowed(studio,gid)
    current=await studio.project(gid);head,manifest=await studio.manifest(gid)
    if manifest['recording'].get('bookmarked') and not await studio.one(
        "SELECT 1 FROM publishing_selection WHERE generation_id=? AND status IN ('selected','published')",(gid,)
    ):
        raise ValueError('Flag this recording for publishing in Review first')
    selection=await studio.one('SELECT status FROM publishing_selection WHERE generation_id=?',(gid,))
    if (not selection or selection['status']!='published') and current['project'].get('poi') is None:
        raise ValueError('Set and save the Point of Interest in the Preparation timeline before publishing')
    master=await studio.one("SELECT * FROM gbr_cloud_assets WHERE id=? AND generation_id=? AND kind='master_candidate'",(value.get('master_id'),gid))
    if not master:raise ValueError('Render and select a master for the latest saved timeline')
    task=await studio.task(json.loads(master['metadata_json']).get('processing_task_id'))
    if not task or task['status']!='done' or task['recipe'].get('song_project_id')!=current['revision_id'] or not current_release_tempo(current['project'],task['recipe']):raise Conflict('Render and select the latest saved timeline before publishing')
    art=value.get('artwork_id') or current['project'].get('artwork_id')
    if art and not await studio.one("SELECT 1 FROM gbr_cloud_assets WHERE id=? AND generation_id=? AND kind IN ('cover_artwork','album_artwork')",(art,gid)):raise ValueError('Choose this recording’s artwork')
    visibility=value.get('visibility','public');destination(visibility)
    layers=current['project'].get('artwork_layers',{})
    if layers:
        if set(layers)!=set(LAYER_ROLES):raise ValueError('Attach all three artwork layers, or clear the layers before publishing')
        dimensions=set()
        for role,identifier in layers.items():
            asset=await studio.one("SELECT metadata_json FROM gbr_cloud_assets WHERE id=? AND generation_id=? AND kind='artwork_layer'",(identifier,gid))
            metadata=json.loads(asset['metadata_json']) if asset else {}
            if metadata.get('layer_role')!=role:raise ValueError('Artwork layer is no longer available')
            dimensions.add((metadata.get('width'),metadata.get('height')))
        if len(dimensions)!=1:raise ValueError('Use the same image dimensions for all three artwork layers')
    if value.get('timed_lyrics') and not current['project']['approved']:raise ValueError('Approve saved lyric timings before publishing')
    meta=manifest['yaml']['metadata']
    await require_release_allowed(studio,gid,meta)
    if not all(str(meta.get(k,'')).isdigit() and int(meta[k])>0 for k in ('song_id','variant_id')):raise ValueError('Set the master song and variant IDs in Track details before publishing')
    study=None
    if value.get('timed_lyrics') and current['project'].get('alignment_task_id'):
        from _gbr_alignment_study import comparison
        automatic=await studio.alignment(gid,identifier=current['project']['alignment_task_id'])
        study,_=comparison(automatic,current['project'],current['source_duration'])
    lineage=projection(manifest.get('generation_lineage'))
    if lineage is None:
        rows=await studio.db.all(LEDGER_ROWS)
        lineage=rank_history(rows,scope='synced',through=now()[:10]).get(manifest['recording']['audio_id'])
    return {'master_id':master['id'],'song_project_id':current['revision_id'],'artwork_id':art,'artwork_layers':layers,'alignment_analysis':study,'include_flac':value.get('include_flac',True) is True,
        'timed_lyrics':value.get('timed_lyrics') is True,'visibility':visibility,'metadata':meta,
        'recording':manifest['recording'],'source_master_sha256':master['sha256'],'master_task_id':task['id'],
        'track_censor_phrases':await studio.track_censor_rules(gid) if value.get('timed_lyrics') is True else [],'generation_lineage':lineage}


async def publish(studio,public,task,assets,device,token):
    recipe=task['recipe'];settings=recipe['release_options'];gid=task['generation_id'];project=recipe['song_project']
    from .release_restriction import require_release_allowed
    await require_release_allowed(studio,gid,settings.get('metadata'))
    track_rules=settings.get('track_censor_phrases',[])
    if settings['timed_lyrics'] and track_rules!=await studio.track_censor_rules(gid):
        raise Conflict('Track censorship changed. Prepare the release again.')
    roles={};types={'audio.mp3':'audio/mpeg','audio.flac':'audio/flac','cover.jpg':'image/jpeg'}
    layers=settings.get('artwork_layers') or {};depth_files={role:'depth-'+role+'.webp' for role in layers}
    types.update({logical:'image/webp' for logical in depth_files.values()})
    for asset in assets:
        logical=asset.get('metadata',{}).get('logical')
        if logical not in types or logical in roles:raise ValueError('Unexpected or duplicate public asset')
        if (logical=='audio.flac' and not settings['include_flac']) or (logical=='cover.jpg' and not (settings['artwork_id'] or layers)):raise ValueError('Unrequested public asset')
        roles[logical]=asset
    required={'audio.mp3'}|({'audio.flac'} if settings['include_flac'] else set())|({'cover.jpg'} if settings['artwork_id'] or layers else set())|set(depth_files.values())
    if roles.keys()!=required:raise ValueError('Public encoding is incomplete')
    urls={}
    for logical,asset in roles.items():
        obj=await studio.one('SELECT * FROM gbr_cloud_objects WHERE sha256=?',(asset['sha256'],))
        suffix='.'+logical.rsplit('.',1)[-1];key='gbr/v2/objects/'+asset['sha256'][:2]+'/'+asset['sha256']+suffix
        await public.copy_from(studio.bucket,obj['key'],key,types[logical],asset['sha256'])
        await studio.progress(task['id'],device,token,{'phase':'publishing','message':'Verified public '+logical})
        urls[logical]=PUBLIC_BASE+'/'+key
    master_duration=TempoMap(project.get('tempo')).output(duration(project))
    words=rendered_words(project,master_duration)
    if project.get('tempo'):
        words=(await studio.sidecar(settings['master_task_id'],'project_lyrics'))['words']
    async def sidecar(logical,data):
        raw=(canonical(data)+'\n').encode();digest=sha(raw);key='gbr/v2/objects/'+digest[:2]+'/'+digest+'.json'
        await public.put(key,raw,'application/json');urls[logical]=PUBLIC_BASE+'/'+key
    if settings['timed_lyrics']:
        from _gbr_vocals import public_lines
        from _gbr_preparation.track_censorship import apply_rules
        await sidecar('lyrics.json',{'format':'gbr-lyrics-public-v1','language':project['language'],'vocal_version':1,'lines':public_lines(apply_rules(words,track_rules))})
    try:
        lights=await studio.sidecar(settings['master_task_id'],'project_lighting')
        master_duration=lights['duration']
        await sidecar('playback.json',{k:lights[k] for k in ('format','duration','dance')})
    except KeyError:pass
    recording=settings['recording']
    listing,meta,old,identity=await release_listing(studio,gid,settings['metadata'],recording)
    identifier=old.get('id') or 'gbr-'+str(meta['song_id'])+'-'+str(meta['variant_id'])+'-'+str(recording['audio_id'])[:16]
    track={'id':identifier,'displayTitle':listing['title'],'title':listing['title'],'group_title':listing['group_title'],
        'composition':str(meta['song_id']),'song_id':meta['song_id'],'variant_id':meta['variant_id'],
        'shareToken':old.get('shareToken') or share_token(identifier,'release'),'variant':str(meta.get('style') or meta.get('style_primary') or ''),
        'version':str(meta.get('style') or meta.get('style_primary') or ''),'language':project['language'],'explicit':meta.get('explicit'),
        'duration':master_duration,'album':listing['album'],'genre':release_genre(meta),
        'audio':{'sources':{'mp3':urls['audio.mp3'],'flac':urls.get('audio.flac')}},'artwork_url':urls.get('cover.jpg'),
        'lyrics':{'raw':raw_lyrics(words)},'lyrics_url':urls.get('lyrics.json'),'playback_url':urls.get('playback.json'),
        'release_id':task['id'],'generation_datetime':meta.get('generation_datetime'),'visibility':settings['visibility']}
    if identity.get('variant_name'):track['variant_name']=identity['variant_name']
    track['lyric_contrast']=project.get('lyric_contrast',1)
    if 'poi' in project:track['poi']=min(master_duration-.001,TempoMap(project.get('tempo')).output(project['poi']))
    if 'poi' not in track and old.get('poi') is not None:track['poi']=old['poi']
    if layers:track['artwork_layers']={role:urls[logical] for role,logical in depth_files.items()}
    original=await studio.one('SELECT rowid __rid,* FROM generation_metadata WHERE generation_id=?',(gid,))
    original=await studio.hydrate('generation_metadata',original)
    if original and (inputs:=generation_inputs(original.get('parsed_json'))):track['generation_inputs']=inputs
    if 'credits' in listing:track['credits']=listing['credits']
    if study:=settings.get('alignment_analysis'):track['alignment_analysis']=study
    lineage=projection(settings.get('generation_lineage'))
    previous_lineage=projection(old.get('generation_lineage'))
    if previous_lineage and (not lineage or previous_lineage['scope']=='studio' and lineage['scope']!='studio'):
        lineage=previous_lineage
    if lineage:track['generation_lineage']=lineage
    for key in ('legacy_id','story','provenance','model','generation'):
        if key in old:track[key]=old[key]
    if 'model' not in track:
        checkpoint=lambda value:str(value or '').replace('\\','/').rsplit('/',1)[-1]
        track['model']={'name':checkpoint(meta.get('model')),'dit':checkpoint(meta.get('dit')),'textEncoder':checkpoint(meta.get('text_encoder'))}
        track['generation']={key:meta.get(field) for key,field in [('encoderCfg','encoder_cfg'),('topK','top_k'),('samplerCfg','sampler_cfg'),('steps','sampler_steps')]}
        track['generation'].update({key:str(meta[field]) if meta.get(field) is not None else None for key,field in [('encoderSeed','encoder_seed'),('samplerSeed','sampler_seed'),('sampler','sampler'),('scheduler','scheduler')]})
    desktop_history=await studio.one(FIRST_PUBLICATION_SQL,(gid,))
    cloud_history=await studio.one("""SELECT MIN(COALESCE(json_extract(t.recipe_json,'$.track.release_date'),t.completed_at)) first_at FROM processing_tasks t
        JOIN gbr_cloud_dispatch d ON d.task_id=t.id WHERE t.generation_id=? AND t.kind='release_prepare' AND t.status='done'""",(gid,))
    recorded_at=(desktop_history['first_at'],cloud_history['first_at'])
    selection=await studio.one('SELECT status FROM publishing_selection WHERE generation_id=?',(gid,))
    first_release=not (selection and selection['status']=='published') and not track.get('legacy_id')
    retain_release_date(track,old,recorded_at=recorded_at)
    target=settings['visibility'];pointer,format_name=destination(target)
    # Assets are present before the catalogue changes. Conditional writes preserve unrelated concurrent releases.
    async def change(room,include):
        nonlocal first_release
        if include:await require_release_allowed(studio,gid,meta)
        await studio.lease(task['id'],device,token)
        path,fmt=destination(room)
        for attempt in range(5):
            await studio.lease(task['id'],device,token)
            raw,etag=await public.read_version(path,MAX_JSON)
            catalogue=json.loads(raw) if raw else {'format':fmt,'tracks':[],'withdrawn':[]}
            if catalogue.get('format')!=fmt or not isinstance(catalogue.get('tracks'),list):raise ValueError('Unknown website catalogue format; retained it')
            present=next((t for t in catalogue['tracks'] if t['id']==identifier),None)
            if present and present.get('release_id') not in {None,task['id'],old.get('release_id')}:raise Conflict('Another release replaced this public recording; reload before retrying')
            if present:
                if 'poi' not in track and present.get('poi') is not None:track['poi']=present['poi']
                first_release=False
                retain_release_date(track,present,recorded_at=recorded_at)
            catalogue['tracks']=[t for t in catalogue['tracks'] if t['id']!=identifier]
            candidate={**track}
            stamp=now()
            if include:
                retain_release_date(candidate,old,recorded_at=recorded_at,first_publish_at=stamp if first_release else None)
                catalogue['tracks'].append(candidate)
            withdrawn=set(catalogue.get('withdrawn',[]));withdrawn.discard(identifier) if include else withdrawn.add(identifier)
            catalogue.update(withdrawn=sorted(withdrawn),generated_at=stamp)
            encoded=(canonical(catalogue)+'\n').encode();snapshot=path.rsplit('/',1)[0]+'/catalogues/'+sha(encoded)+'.json'
            await public.put(snapshot,encoded,'application/json')
            if await public.compare_put(path,encoded,etag):
                if include:track.update(candidate)
                return
        raise Conflict('Website catalogue changed repeatedly; retry publication. Saved recordings are retained')
    # Preserve the existing room unless the owner explicitly chose to move it.
    old_room=old.get('visibility')
    if old_room and old_room!=target:await change(old_room,False)
    if target not in {'public','easter'} and old_room!='public':await change('public',False)
    await change(target,True)
    return track


async def save_poi(studio,gid,value,visibility):
    from _gbr_preparation.release_catalogue import update_preview_point

    if not studio.public:raise ValueError('Public release storage is unavailable')
    if not await studio.one("SELECT 1 FROM publishing_selection WHERE generation_id=? AND status='published'",(gid,)):
        raise ValueError('Choose a published Library recording')
    receipts=await studio.db.all("""SELECT rowid __rid,id,recipe_json FROM processing_tasks
        WHERE generation_id=? AND kind='release_prepare' AND status='done' ORDER BY rowid DESC LIMIT 25""",(gid,))
    identities=set()
    for receipt in receipts:
        row=await studio.hydrate('processing_tasks',receipt)
        identities.add(row['id'])
        if identifier:=json.loads(row['recipe_json']).get('track',{}).get('id'):identities.add(identifier)
    pointer,format_name=destination(visibility)
    for _ in range(4):
        raw,etag=await studio.public.read_version(pointer,MAX_JSON)
        if not raw:raise ValueError('Choose the recording’s current website destination')
        catalogue=json.loads(raw)
        if catalogue.get('format')!=format_name:raise ValueError('Unknown website catalogue format')
        track=update_preview_point(catalogue,identities,value)
        encoded=(canonical({**catalogue,'generated_at':now()})+'\n').encode()
        if await studio.public.compare_put(pointer,encoded,etag):
            await studio.db.batch([("INSERT INTO review_history(generation_id,action,details_json,created_at) VALUES(?,'published_poi_changed',?,?)",
                                   (gid,canonical({'track':track['id'],'poi':track['poi']}),now()))])
            return {'poi':track['poi']}
    raise Conflict('The catalogue changed during the update. Try again.')


async def withdraw_recording(studio,gid):
    """Remove one verified release from its current website room; keep all assets."""
    if not studio.public:raise ValueError('Public release storage is unavailable')
    selection=await studio.one('SELECT status FROM publishing_selection WHERE generation_id=?',(gid,))
    if not selection or selection['status']!='published':raise ValueError('Choose a published recording')
    pending=await studio.one("SELECT 1 FROM processing_tasks WHERE generation_id=? AND kind IN ('release_prepare','release_publish') AND status IN ('waiting','queued','running')",(gid,))
    if pending:raise Conflict('Wait for active publication before retiring this recording')
    receipt=await studio.one("SELECT rowid __rid,id,recipe_json FROM processing_tasks WHERE generation_id=? AND kind='release_prepare' AND status='done' ORDER BY completed_at DESC,rowid DESC LIMIT 1",(gid,))
    if not receipt:raise Conflict('No verified publication receipt for this recording')
    receipt=await studio.hydrate('processing_tasks',receipt)
    recipe=json.loads(receipt['recipe_json'])
    track=recipe.get('track') or {}
    identifier=track.get('id')
    room=track.get('visibility') or recipe.get('release_options',{}).get('visibility') or recipe.get('published_visibility')
    if not identifier or not room:raise Conflict('Publication identity or room is missing; repair the release receipt before retiring')
    pointer,format_name=destination(room)
    removed=None
    for _ in range(5):
        raw,etag=await studio.public.read_version(pointer,MAX_JSON)
        if not raw:raise Conflict('Website catalogue is unavailable')
        catalogue=json.loads(raw)
        if catalogue.get('format')!=format_name or not isinstance(catalogue.get('tracks'),list):raise ValueError('Unknown website catalogue format')
        matches=[t for t in catalogue['tracks'] if t.get('id')==identifier]
        if len(matches)>1:raise Conflict('Duplicate publication identity; repair the catalogue first')
        if matches and matches[0].get('release_id') not in {receipt['id'],track.get('release_id')}:
            raise Conflict('A newer release replaced this recording; refresh before retiring')
        if not matches:
            if identifier not in catalogue.get('withdrawn',[]):raise Conflict('Recording not found in the recorded website room')
            break
        removed=matches[0]
        catalogue['tracks']=[t for t in catalogue['tracks'] if t.get('id')!=identifier]
        catalogue['withdrawn']=sorted(set(catalogue.get('withdrawn',[]))|{identifier})
        catalogue['generated_at']=now()
        encoded=(canonical(catalogue)+'\n').encode()
        await studio.public.put(pointer.rsplit('/',1)[0]+'/catalogues/'+sha(encoded)+'.json',encoded,'application/json')
        if await studio.public.compare_put(pointer,encoded,etag):break
    else:raise Conflict('Website catalogue changed during retirement; retry')
    await studio.db.batch([("UPDATE publishing_selection SET status='withdrawn',updated_at=? WHERE generation_id=? AND status='published'",(now(),gid)),
                           ("INSERT INTO review_history(generation_id,action,details_json,created_at) VALUES(?,'published_withdrawn',?,?)",(gid,canonical({'track':identifier,'visibility':room}),now()))])
    return {'withdrawn':True,'media_retained':True,'release':{'room':room,'track':removed} if removed else None}


async def restore_withdrawn(studio,release,gid):
    """Restore exactly the previously withdrawn release, never a replacement."""
    if not studio.public or not release or not release.get('track'):
        raise Conflict('Original website release snapshot is unavailable; republish through Preparation')
    track=release['track'];identifier=track['id'];path,fmt=destination(release['room'])
    from .release_restriction import require_release_allowed
    await require_release_allowed(studio,gid,track)
    for _ in range(5):
        raw,etag=await studio.public.read_version(path,MAX_JSON)
        if not raw:raise Conflict('Website catalogue is unavailable')
        catalogue=json.loads(raw)
        if catalogue.get('format')!=fmt or not isinstance(catalogue.get('tracks'),list):raise ValueError('Unknown website catalogue format')
        matches=[t for t in catalogue['tracks'] if t.get('id')==identifier]
        if matches:
            if len(matches)==1 and matches[0]==track:return
            raise Conflict('A newer release occupies this identity; cannot undo')
        if identifier not in catalogue.get('withdrawn',[]):raise Conflict('This release is no longer marked withdrawn')
        catalogue['tracks'].append(track)
        catalogue['withdrawn']=[v for v in catalogue['withdrawn'] if v!=identifier]
        catalogue['generated_at']=now()
        encoded=(canonical(catalogue)+'\n').encode()
        await studio.public.put(path.rsplit('/',1)[0]+'/catalogues/'+sha(encoded)+'.json',encoded,'application/json')
        if await studio.public.compare_put(path,encoded,etag):return
    raise Conflict('Website catalogue changed during undo; retry')
