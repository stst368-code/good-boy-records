"""Staff history editing against the private and public R2 buckets."""
import json
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse, Response

import _gbr_history as history

from .core import Conflict
from .publication import PUBLIC_BASE

try:
    from ._history_seed import BOARD
except ImportError:
    BOARD = history.initial(Path(__file__).resolve().parents[2] / '_96_website/_data/history.json')

SITE = 'https://stst368-code.github.io/good-boy-records/'


def staff_only(request: Request):
    if not request.state.staff:
        raise HTTPException(403, 'Staff sign-in required')


def state(draft, public):
    return {**draft, 'public_url': SITE + 'history/', 'site': SITE, 'showcase': PUBLIC_BASE + '/showcase/',
            'public_revision': history.published_revision(public), 'assets': PUBLIC_BASE + '/' + history.PUBLIC_ASSETS}


async def stored(studio):
    raw, etag = await studio.bucket.read_version(history.DRAFT_KEY, history.MAX_DRAFT)
    return (json.loads(raw) if raw else None), etag


async def public_board(studio):
    if studio.public is None:
        return None, None
    return await studio.public.read_version(history.POINTER, history.MAX_BOARD)


def router(studio, body):
    routes = APIRouter(prefix='/api/releases/history', dependencies=[Depends(staff_only)])

    @routes.get('')
    async def open_board(request: Request, published: bool = False):
        s = studio(request)
        draft, _ = await stored(s)
        public, _ = await public_board(s) if draft is None or published else (None, None)
        current = history.draft_state(draft, public, BOARD)
        return state(history.published_copy(current, public, BOARD) if published else current, public)

    @routes.post('')
    async def save_board(request: Request):
        s = studio(request)
        value = await body(request, history.MAX_DRAFT)
        if not isinstance(value, dict):
            raise ValueError('Choose a GBR history board')
        draft, etag = await stored(s)
        public, _ = await public_board(s) if draft is None or value.get('restore_published') else (None, None)
        try:
            updated = history.save_draft(value, history.draft_state(draft, public, BOARD), uuid4().hex, public)
        except history.HistoryConflict as exc:
            raise Conflict(str(exc)) from exc
        if not await s.bucket.compare_put(history.DRAFT_KEY, history.encoded(updated), etag):
            raise Conflict('This history draft changed. Open the latest version before saving')
        return state(updated, public)

    @routes.post('/publish')
    async def publish_board(request: Request):
        s = studio(request)
        value = await body(request, 4096)
        if not isinstance(value, dict):
            raise ValueError('Save the current history draft before publishing')
        if s.public is None:
            raise ValueError('Public bucket binding is missing')
        current, draft_etag = await stored(s)
        public, etag = await public_board(s)
        try:
            raw, needed = history.publish_document(current, value.get('revision'), public)
        except history.HistoryConflict as exc:
            raise Conflict(str(exc)) from exc
        for name in needed:
            await s.public.copy_from(s.bucket, history.DRAFT_ASSETS + name, history.PUBLIC_ASSETS + name,
                                     history.asset_type(name), name.split('.')[0])
        if raw != public and not await s.public.compare_put(history.POINTER, raw, etag):
            raise Conflict('Public history changed in another Studio. Open the current public board before publishing')
        published = {**current, 'base_revision': history.published_revision(raw)}
        await s.bucket.compare_put(history.DRAFT_KEY, history.encoded(published), draft_etag)
        return state(published, raw)

    @routes.post('/assets')
    async def put_asset(request: Request):
        raw = bytearray()
        async for block in request.stream():
            if len(raw) + len(block) > history.MAX_MEDIA:
                raise HTTPException(413, 'Choose a history attachment up to 16 MiB')
            raw.extend(block)
        name = history.encode_asset(raw)
        await studio(request).bucket.put(history.DRAFT_ASSETS + name, raw, history.asset_type(name))
        return {'url': 'asset:' + name}

    @routes.get('/assets/{name}')
    async def get_asset(name: str, request: Request):
        try:
            mime = history.asset_type(name)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc
        raw, _ = await studio(request).bucket.read_version(history.DRAFT_ASSETS + name, history.MAX_MEDIA)
        if raw is None:
            return RedirectResponse(PUBLIC_BASE + '/' + history.PUBLIC_ASSETS + name)
        return Response(raw, media_type=mime)

    return routes
