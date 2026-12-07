"""Capture is available to the desktop and paired Studio browsers."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt


class BookmarkedSong(BaseModel):
    model_config = ConfigDict(extra='forbid')
    title: str = Field(min_length=1, max_length=240)


class ProcessCapture(BaseModel):
    model_config = ConfigDict(extra='forbid')
    cpu: StrictBool = False


class ReviewClip(BaseModel):
    model_config = ConfigDict(extra='forbid')
    start: float = Field(ge=0, allow_inf_nan=False, strict=True)
    end: float = Field(gt=0, allow_inf_nan=False, strict=True)
    state: Literal['candidate', 'approved', 'rejected']
    version: StrictInt = Field(ge=0)


def router(capture, publisher, allowed, reviewer_id):
    def paired(request: Request):
        if not allowed(request):
            raise HTTPException(403, 'Connect to the desktop with a paired Studio browser')

    routes = APIRouter(prefix='/api/capture', dependencies=[Depends(paired)])

    @routes.get('/recordings')
    def recordings():
        return capture.list()

    @routes.post('/bookmarks')
    def bookmarks(body: BookmarkedSong, request: Request):
        return {'added': capture.import_bookmarks(body.title, reviewer_id(request))}

    @routes.post('/recordings/{gid}')
    def flag(gid: str):
        return capture.mark(gid)

    @routes.get('/recordings/{gid}')
    def details(gid: str):
        return capture.details(gid)

    @routes.post('/recordings/{gid}/process')
    def process(gid: str, body: ProcessCapture):
        return capture.start(gid, cpu=body.cpu)

    @routes.get('/recordings/{gid}/clips/{clip_id}/audio')
    def audio(gid: str, clip_id: str, start: float | None = None, end: float | None = None):
        return FileResponse(capture.render(capture.clip(gid, clip_id), start, end), media_type='audio/mpeg',
                            headers={'Cache-Control': 'private, no-store'})

    @routes.post('/recordings/{gid}/clips/{clip_id}')
    def review(gid: str, clip_id: str, body: ReviewClip):
        return capture.save(gid, clip_id, **body.model_dump())

    @routes.post('/recordings/{gid}/upload')
    def upload(gid: str):
        return capture.upload(gid, publisher)

    return routes
