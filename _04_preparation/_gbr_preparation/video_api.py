"""Host-only video studio routes, under GBR's existing session/CSRF protection."""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from starlette.concurrency import run_in_threadpool


class SaveVideo(BaseModel):
    model_config=ConfigDict(extra='forbid')
    parent_revision_id:str|None=None
    input_artifact_id:str|None=None
    artwork_id:str
    project:dict


class Generate(BaseModel):
    model_config=ConfigDict(extra='forbid')
    zone_ids:list[str]=Field(min_length=1,max_length=200)
    worker_id:str
    prompt_reviewed:StrictBool=False


class Review(BaseModel):
    model_config=ConfigDict(extra='forbid')
    approved:StrictBool


class Render(BaseModel):
    model_config=ConfigDict(extra='forbid')
    preview:StrictBool=False
    start:float=Field(default=0,ge=0,allow_inf_nan=False)
    seconds:float=Field(default=10,ge=1,le=30,allow_inf_nan=False)
    zone_id:str|None=None


def router(preparation, generation, local):
    studio=preparation.video;studio.generation=generation
    def host(request:Request):
        if not local(request):raise HTTPException(403,'Pair this device in Settings for Studio access')
    routes=APIRouter(prefix='/api/preparation/projects/{gid}/video',dependencies=[Depends(host)])

    @routes.get('')
    def get(gid:str,artifact:str|None=None,artwork:str|None=None):return studio.get(gid,artifact,artwork)

    @routes.post('')
    def save(gid:str,body:SaveVideo):return studio.save(gid,body.model_dump())

    @routes.get('/status')
    def status(gid:str):return {'jobs':studio.jobs(gid)}

    @routes.post('/generate')
    def generate(gid:str,body:Generate):return studio.generate(gid,body.zone_ids,body.worker_id,body.prompt_reviewed)

    @routes.post('/zones/{zone_id}/review')
    def review(gid:str,zone_id:str,body:Review):return studio.review(gid,zone_id,body.approved)

    @routes.post('/zones/{zone_id}/import')
    async def import_clip(gid:str,zone_id:str,request:Request):
        from .video import MAX_IMPORT
        raw=bytearray()
        async for chunk in request.stream():
            if len(raw)+len(chunk)>MAX_IMPORT:raise HTTPException(413,'Import a video up to 128 MiB')
            raw.extend(chunk)
        return await run_in_threadpool(studio.import_clip,gid,zone_id,bytes(raw))

    @routes.post('/render')
    def render(gid:str,body:Render):return studio.render(gid,**body.model_dump())

    @routes.post('/resume')
    def resume(gid:str):return studio.resume(gid)

    @routes.post('/tasks/{identifier}/cancel')
    def cancel(gid:str,identifier:str):return studio.cancel(gid,identifier)

    @routes.get('/download/{identifier}')
    def download(gid:str,identifier:str):
        path=studio.download(gid,identifier)
        return FileResponse(path,filename=('gbr-animation.webm' if path.suffix=='.webm' else 'gbr-video.mp4'))

    @routes.get('/manifest')
    def manifest(gid:str):
        from fastapi.responses import Response
        from .service import canonical
        saved=studio.revision(gid)
        if not saved:raise KeyError('Video project not found')
        return Response(canonical(saved['recipe']),media_type='application/json',headers={'Content-Disposition':'attachment; filename="gbr-video-project.json"'})

    return routes
