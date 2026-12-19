import json
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse,RedirectResponse,Response
from pydantic import BaseModel,ConfigDict,Field,StrictBool
from typing import Literal
from .publishing import Publisher
from _gbr_roster import IMAGES, ProfileArchive, ProfileEdit, identity, image_type


class Prepare(BaseModel):
    model_config=ConfigDict(extra='forbid')
    master_id:str|None=None
    artwork_id:str|None=None
    include_flac:StrictBool=True
    timed_lyrics:StrictBool=False
    visibility:str=Field(default='public',pattern=r'^[a-z][a-z0-9-]{0,63}$')


class Publish(BaseModel):
    model_config=ConfigDict(extra='forbid')
    visibility:str|None=Field(default=None,pattern=r'^[a-z][a-z0-9-]{0,63}$')


class CoverTrigger(BaseModel):
    model_config=ConfigDict(extra='forbid')
    track_id:str|None=Field(default=None,max_length=200)


class Settings(BaseModel):
    model_config=ConfigDict(extra='forbid')
    endpoint:str=Field(max_length=300)
    bucket:str=Field(max_length=63)
    public_base:str=Field(max_length=2000)
    website_url:str=Field(max_length=2000)
    access_key:str=Field(default='',max_length=500)
    secret_key:str=Field(default='',max_length=500)
    profile:str=Field(default='',max_length=100)


class RcloneSettings(BaseModel):
    model_config=ConfigDict(extra='forbid')
    remote:str=Field(default='r2',min_length=1,max_length=64)
    bucket:str|None=Field(default=None,max_length=63)
    public_base:str|None=Field(default=None,max_length=2000)
    website_url:str|None=Field(default=None,max_length=2000)


class LegacyPreview(BaseModel):
    model_config=ConfigDict(extra='forbid')
    directory:str=Field(max_length=2000)


class LibraryImportRequest(LegacyPreview):
    synchronise:StrictBool=True


class LegacyApply(BaseModel):
    model_config=ConfigDict(extra='forbid')
    token:str=Field(max_length=64)
    generations:list[str]=Field(max_length=10000)
    synchronise:StrictBool=True


def router(root,review,preparation,local):
    service=Publisher(root,review,preparation)
    def host(request:Request):
        if not local(request):raise HTTPException(403,'Pair this device in Settings for Studio access')
    routes=APIRouter(prefix='/api/releases',dependencies=[Depends(host)])
    from .history import router as history_router
    routes.include_router(history_router(service))
    @routes.get('/activity')
    def activity():return service.studio.activity()
    @routes.post('/activity/{identifier}/retry')
    def retry_activity(identifier:str):return service.studio.retry(identifier)
    @routes.post('/vocal-backfill')
    def vocal_backfill():return service.studio.backfill(repeat=True)
    @routes.get('/roster')
    def read_roster(sync:bool=False):return service.roster_profiles(sync)
    @routes.post('/roster')
    def save_roster(body:ProfileEdit):
        label,artist=identity(body.label,body.artist)
        return {'labels':service.review.writing.credits.profile(body.model_dump(),include_archived=True),
                'profile':{'label':label,'artist':artist}}
    @routes.post('/roster/archive')
    def archive_profile(body:ProfileArchive):
        return {'labels':service.review.writing.credits.archive(body.model_dump())}
    @routes.get('/roster/images/{name}')
    def roster_image(name:str):
        try:kind=image_type(name)
        except ValueError as exc:raise HTTPException(404,str(exc)) from exc
        path=service.review.writing.credits.images/name
        if path.is_file():return FileResponse(path,media_type=kind)
        return RedirectResponse(service.settings()['public_base']+'/'+IMAGES+name)
    @routes.post('/roster/publish')
    def publish_roster():
        try:return service.publish_roster()
        except Exception as exc:
            from .publishing import error_text
            raise HTTPException(400,error_text(exc)) from exc
    @routes.post('/stories/publish')
    def publish_stories():
        try:return service.publish_story_inputs()
        except Exception as exc:
            from .publishing import error_text
            raise HTTPException(400,error_text(exc)) from exc
    @routes.get('/projects/{gid}/display-name')
    def recording_name(gid:str):return service.studio.name(gid)
    @routes.post('/projects/{gid}/display-name')
    def save_recording_name(gid:str,body:dict):return service.studio.save_name(gid,body)
    @routes.get('/settings')
    def settings():return service.configuration()
    @routes.post('/settings')
    def save(body:Settings):return service.save_settings(body.model_dump())
    @routes.post('/settings/rclone')
    def use_rclone(body:RcloneSettings):return service.use_rclone(**body.model_dump())
    @routes.post('/check')
    def check():
        try:return service.check()
        except Exception as exc:
            from .publishing import error_text
            raise HTTPException(400,error_text(exc)) from exc
    @routes.get('/projects')
    def projects():return service.projects()
    @routes.get('/library')
    def library():
        result = service.library.projects()
        if not result['items']:
            return result
        prepared_ids = json.dumps([item['prepared_id'] for item in result['items']])
        assets = service.db.all("""SELECT task.id, asset.key AS file_index, json_extract(asset.value,'$.path') AS path
            FROM processing_tasks task, json_each(task.recipe_json,'$.files') asset
            WHERE task.id IN (SELECT value FROM json_each(?))
              AND task.kind='release_prepare' AND task.status='done'
              AND json_extract(asset.value,'$.content_type')='audio/mpeg'
            ORDER BY asset.key""", (prepared_ids,))
        audio = {}
        for asset in assets:
            if asset['path'] and Path(asset['path']).is_file():
                audio.setdefault(asset['id'], asset['file_index'])
        for item in result['items']:
            prepared_id = item['prepared_id']
            index = audio.get(prepared_id)
            item['playback_url'] = f'/api/releases/{prepared_id}/assets/{index}' if index is not None else None
        return result
    @routes.get('/library/settings')
    def library_settings():return service.library.configuration()
    @routes.post('/library/settings')
    def save_library_settings(body:dict):return service.library.save_settings(body)
    @routes.post('/library/settings/sync')
    def sync_library_settings():return service.library.sync_settings()
    @routes.get('/library/import')
    def import_state():return service.library_import.state()
    @routes.post('/library/import')
    def import_showcase(body:LibraryImportRequest):return service.library_import.start(body.directory,body.synchronise)
    @routes.get('/library/import/{job}/{index}')
    def import_review(job:str,index:int):return service.library_import.review(job,index)
    @routes.post('/library/import/{job}/{index}')
    def resolve_import(job:str,index:int,body:dict):return service.library_import.resolve(job,index,body)
    @routes.post('/library/import/pause')
    def pause_import():return service.library_import.pause()
    @routes.post('/library/import/finish')
    def finish_import():return service.library_import.finish()
    @routes.get('/library/recordings/{gid}')
    def library_recording(gid:str):return service.library.detail(gid)
    @routes.post('/library/recordings/{gid}')
    def save_library_recording(gid:str,body:dict):return service.library.save(gid,body)
    @routes.post('/library/recordings/{gid}/poi')
    def save_poi(gid:str,body:dict):return service.library.save_poi(gid,body.get('poi'))
    @routes.post('/library/recordings/{gid}/prepare')
    def prepare_revision(gid:str,body:dict):return service.library.prepare_revision(gid,body)
    @routes.get('/easter-egg')
    def easter_egg():return service.easter.configuration()
    @routes.post('/easter-egg')
    def save_easter_egg(body:CoverTrigger):return service.easter.save(body.track_id)
    @routes.get('/easter-egg/covers/{track_id}')
    def cover_preview(track_id:str):return Response(service.easter.cover(track_id),media_type='image/jpeg',headers={'Cache-Control':'private,max-age=300'})
    @routes.get('/legacy')
    def legacy():return service.legacy.configuration()
    @routes.post('/legacy/preview')
    def preview_legacy(body:LegacyPreview):return service.legacy.preview(body.directory)
    @routes.post('/legacy/apply')
    def apply_legacy(body:LegacyApply):return service.legacy.start(body.token,body.generations,body.synchronise)
    @routes.post('/legacy/{identifier}/retry')
    def retry_legacy(identifier:str):return service.legacy.retry(identifier)
    @routes.post('/research')
    def research():
        try:return service.publish_research()
        except Exception as exc:
            from .publishing import error_text
            raise HTTPException(400,error_text(exc)) from exc
    @routes.post('/projects/{gid}/prepare')
    def prepare(gid:str,body:Prepare):return service.start_prepare(gid,body.model_dump())
    @routes.post('/projects/{gid}/complete')
    def complete(gid:str,body:Prepare):
        service.require_poi(gid);return service.start_complete(gid,body.model_dump())
    @routes.post('/projects/{gid}/finish')
    def finish(gid:str,body:Prepare):
        service.require_poi(gid);return service.finish_preparation(gid,body.model_dump())
    @routes.post('/projects/{gid}/reset-completion')
    def reset(gid:str):return service.showcase.reset(gid)
    @routes.post('/{identifier}/publish')
    def publish(identifier:str,body:Publish|None=None):
        service.prep.require()
        task=service.db.one("SELECT generation_id,recipe_json FROM processing_tasks WHERE id=? AND kind='release_prepare' AND status='done'",(identifier,))
        if task:
            service.require_poi(task['generation_id'])
            if service.eligible(task['generation_id'])['status']!='published' and not service.legacy.identity(task['generation_id']) and json.loads(task['recipe_json']).get('track',{}).get('poi') is None:
                raise ValueError('Prepare a new release preview with the saved Point of Interest')
        return service.start_publish(identifier,body.visibility if body else None)
    @routes.post('/tasks/{identifier}/retry')
    def retry(identifier:str):return service.retry(identifier)
    @routes.post('/{identifier}/discard')
    def discard(identifier:str):return service.discard(identifier)
    @routes.post('/{identifier}/retry-archive')
    def retry_archive(identifier:str):return service.retry_archive(identifier)
    @routes.post('/{identifier}/withdraw')
    def withdraw(identifier:str):
        try:return service.start_withdraw(identifier)
        except Exception as exc:
            from .publishing import error_text
            raise HTTPException(400,error_text(exc)) from exc
    @routes.get('/{identifier}/assets/{index}')
    def asset(identifier:str,index:int):
        path,mime=service.asset(identifier,index);return FileResponse(path,media_type=mime)
    return routes,service
