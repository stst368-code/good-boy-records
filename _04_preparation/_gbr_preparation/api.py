"""Preparation inside GBR, protected by the app's existing authentication."""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, StrictInt,StrictBool
from typing import Literal
from pathlib import Path
from .service import Preparation
from .mastering import preset_catalogue
from starlette.concurrency import run_in_threadpool


class Job(BaseModel):
    model_config=ConfigDict(extra='forbid')
    kind: Literal['mix_preview','mix_master','visuals','lyric_alignment']
    stem_task_id: str | None=None
    input_artifact_id: str | None=None
    song_project_id: str | None=None
    language: str | None=None
    force:StrictBool=False
    refine:StrictBool=False
    stems_only:StrictBool=False
    alignment_window_seconds:StrictInt=Field(default=24,ge=6,le=48)
    device:Literal['auto','cpu']='auto'
    mix: dict=Field(default_factory=dict)
    start: float=Field(default=0,ge=0,allow_inf_nan=False)
    seconds: StrictInt=Field(default=30,ge=1,le=60)


class Artwork(BaseModel):
    model_config=ConfigDict(extra='forbid')
    family: Literal['comfyui','qwen-2.1','moss-image','flux']='comfyui'
    direction: str=Field(default='',max_length=5000)
    references: list[str]=Field(default_factory=list,max_length=10)
    seed: StrictInt=Field(default=0,ge=0,lt=2**63)


class ArtworkImport(BaseModel):
    model_config=ConfigDict(extra='forbid')
    content:str=Field(max_length=14*1024**2)


class RecordingIdentity(BaseModel):
    model_config=ConfigDict(extra='forbid')
    song_id:StrictInt=Field(gt=0)
    variant_id:StrictInt=Field(gt=0)
    expected_sha256:str=Field(pattern=r'^[a-f0-9]{64}$')


class SongProject(BaseModel):
    model_config=ConfigDict(extra='forbid')
    parent_revision_id:str|None=None
    source_sha256:str=Field(pattern=r'^[a-f0-9]{64}$')
    input_artifact_id:str|None=None
    project:dict
    label:str=Field(default='Song edit',max_length=160)


class SoundDetails(BaseModel):
    model_config=ConfigDict(extra='forbid')
    name:str=Field(max_length=160)
    category:str=Field(default='Imported',max_length=80)


class AlignmentPreview(BaseModel):
    model_config=ConfigDict(extra='forbid')
    source_sha256:str=Field(pattern=r'^[a-f0-9]{64}$')
    input_artifact_id:str|None=Field(default=None,max_length=100)
    task_id:str|None=Field(default=None,max_length=100)
    language:str=Field(min_length=2,max_length=500)
    words:list[dict]=Field(max_length=20000)


def router(root,review,local):
    service=Preparation(root,review)
    def host(request: Request):
        if not local(request):raise HTTPException(403,'Pair this device in Settings for Studio access')
    routes=APIRouter(prefix='/api/preparation',dependencies=[Depends(host)])

    @routes.get('/lyric-assets/{name}')
    def lyric_asset(name:Literal['lyric-presentation.js','lyric-view.css','lighting.js']):
        path=Path(__file__).resolve().parents[2]/'_96_website'/name
        return FileResponse(path,media_type='text/css' if name.endswith('.css') else 'text/javascript',headers={'Cache-Control':'no-cache'})

    @routes.get('/projects')
    def projects(published:bool=False, focused:str|None=None, flagged_only:bool=True):
        return service.projects(include_completed=published, focused=focused, published_only=published, flagged_only=flagged_only)

    @routes.post('/sync')
    def sync():
        service.sync_selection()
        return service.projects()

    @routes.get('/references')
    def references():return {'references':service.reference_list()}

    @routes.get('/effects')
    def effects():return preset_catalogue()

    @routes.get('/sounds')
    def sounds():return service.sounds.list()

    @routes.get('/sounds/{identifier}/audio')
    def sound_audio(identifier:str):
        return FileResponse(service.sounds.audio(identifier),media_type='audio/wav')

    @routes.post('/sounds/{identifier}/details')
    def sound_details(identifier:str,body:SoundDetails):
        return service.sounds.rename(identifier,body.name,body.category)

    @routes.post('/sounds/import')
    async def sound_import(request:Request,name:str='Imported sound',category:str='Imported'):
        from .sounds import MAX_UPLOAD
        raw=bytearray()
        async for chunk in request.stream():
            if len(raw)+len(chunk)>MAX_UPLOAD:raise HTTPException(413,'Import an audio clip up to 32 MiB')
            raw.extend(chunk)
        return await run_in_threadpool(service.sounds.import_audio,bytes(raw),name,category)

    @routes.get('/projects/{gid}/song-project')
    def song_project(gid:str,revision:str|None=None,artifact:str|None=None):
        return service.song_projects.get(gid,revision,artifact)

    @routes.post('/projects/{gid}/song-project')
    def save_song_project(gid:str,body:SongProject):
        return service.song_projects.save(gid,body.model_dump())

    @routes.get('/projects/{gid}/track-censorship')
    def track_censorship(gid: str):
        from .track_censorship import get_rules
        return {'phrases':get_rules(service.db,gid)}

    @routes.post('/projects/{gid}/track-censorship')
    def change_track_censorship(gid: str, body: dict):
        from .track_censorship import change_rules
        return {'phrases':change_rules(service.db,gid,body)}

    @routes.get('/processing')
    def processing(flagged_only:bool=False):return service.processing.status(flagged_only=flagged_only)

    @routes.post('/processing/resume')
    def resume_processing():return service.processing.resume()

    @routes.post('/processing/pair')
    def pair_worker():return {'token':service.remote.pair()}

    @routes.post('/processing/unpair')
    def unpair_worker():
        service.remote.revoke()
        return {'removed':True}

    @routes.post('/projects/{gid}/jobs')
    def job(gid: str,body: Job):return service.submit(gid,body.kind,body.model_dump(exclude={'kind'}))

    @routes.post('/projects/{gid}/artwork')
    def artwork(gid: str,body: Artwork):return service.artwork(gid,body.model_dump())

    @routes.post('/projects/{gid}/artwork/import')
    def import_artwork(gid:str,body:ArtworkImport):
        import base64,binascii
        try:raw=base64.b64decode(body.content,validate=True)
        except (ValueError,binascii.Error):raise ValueError('Invalid image upload') from None
        return service.import_artwork(gid,raw)

    @routes.post('/projects/{gid}/cleanup-previews')
    def cleanup(gid: str):
        service.require()
        return service.clean_previews(gid)

    @routes.post('/tasks/{identifier}/retry')
    def retry(identifier: str):return service.retry(identifier)

    @routes.get('/r2-plan')
    def storage_plan():
        service.require()
        from .storage_plan import plan
        return plan(service.db)

    @routes.get('/projects/{gid}/editorial')
    def editorial(gid: str,artifact: str | None=None,alignment_only:bool=False,language:str|None=None,task:str|None=None):
        return service.editorial(gid,artifact,alignment_only=alignment_only,alignment_language=language,alignment_task=task)
    @routes.post('/projects/{gid}/syllables')
    def syllables(gid:str,body:dict):
        from _gbr_syllables import apply_syllables
        result={}
        for word in body.get('words',[]):
            updated=apply_syllables(word,explicit=True)
            if not word.get('parts') and updated.get('parts'):result[word['id']]=updated['parts']
        return {'parts':result}

    @routes.post('/projects/{gid}/alignment-preview')
    def alignment_preview(gid:str,body:AlignmentPreview):return service.preview_alignment(gid,body.model_dump())
    @routes.get('/projects/{gid}/alignment-review')
    def alignment_review(gid:str):return service.alignment_review(gid)
    @routes.get('/projects/{gid}/waveform')
    def waveform(gid: str,artifact: str | None=None):
        from .waveform import waveform as build_waveform
        return build_waveform(service,gid,artifact)
    @routes.get('/projects/{gid}/yaml')
    def yaml_details(gid:str):
        return {k:v for k,v in service.metadata.read(gid).items() if not k.startswith('_')}

    @routes.get('/projects/{gid}/identity')
    def identity(gid:str):return service.metadata.catalogue(gid)

    @routes.post('/projects/{gid}/identity')
    def save_identity(gid:str,body:RecordingIdentity):
        try:return {k:v for k,v in service.metadata.set_identity(gid,**body.model_dump()).items() if not k.startswith('_')}
        except OSError as exc:raise HTTPException(409,'Cannot update the Preparation YAML; close any application holding the file and retry. '+str(exc)) from exc

    @routes.post('/projects/{gid}/editorial/{kind}')
    def save_editorial(gid: str,kind: Literal['lyric_edit','visual_edit'],body: dict):return service.save_editorial(gid,kind,body)

    @routes.get('/audio/{gid}')
    def audio(gid: str,artifact: str | None=None):
        service.require();_,source=service.source(gid,artifact_id=artifact)
        return FileResponse(source,media_type='audio/flac')

    @routes.get('/artifacts/{identifier}')
    def artifact(identifier: str):
        service.require()
        return FileResponse(service.artifact(identifier))

    return routes,service
