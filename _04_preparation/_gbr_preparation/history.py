"""History drafts and verified publication from desktop Studio."""
import json
import os
import tempfile
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool

import _gbr_history as history
from _review.util import now

from .publishing import error_text

STATE_KEY = 'history-draft-v1'


def router(publisher):
    routes = APIRouter(prefix='/history')
    assets = publisher.root / '_97_app/_runtime/history-assets'
    seed = history.initial(publisher.root / '_96_website/_data/history.json')

    def saved(connection=None):
        query = 'SELECT value_json FROM platform_settings WHERE key=?'
        row = connection.execute(query, (STATE_KEY,)).fetchone() if connection else publisher.db.one(query, (STATE_KEY,))
        return json.loads(row['value_json']) if row else None

    def write(connection, draft):
        connection.execute('''INSERT INTO platform_settings(key,value_json,updated_at) VALUES(?,?,?)
            ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json,updated_at=excluded.updated_at''',
            (STATE_KEY, history.encoded(draft).decode(), now()))

    def state(draft, public):
        settings = publisher.settings()
        base = settings['public_base'].rstrip('/') + '/'
        return {**draft, 'public_url': settings['website_url'].rstrip('/') + '/history/',
                'site': settings['website_url'].rstrip('/') + '/', 'showcase': base + 'showcase/',
                'public_revision': history.published_revision(public), 'assets': base + history.PUBLIC_ASSETS}

    def read_public():
        if not publisher.configuration()['configured']:
            return None
        return publisher.store().read(history.POINTER)[0]

    @routes.get('')
    def open_board(published: bool = False):
        draft = saved()
        try:
            public = read_public() if draft is None or published else None
            current = history.draft_state(draft, public, seed)
            if published:
                current = history.published_copy(current, public, seed)
            return state(current, public)
        except Exception as exc:
            raise HTTPException(400, error_text(exc)) from exc

    @routes.post('')
    def save_board(body: dict):
        try:
            public = read_public() if saved() is None or body.get('restore_published') else None
            with publisher.db.transaction() as connection:
                current = history.draft_state(saved(connection), public, seed)
                draft = history.save_draft(body, current, uuid4().hex, public)
                write(connection, draft)
            return state(draft, public)
        except history.HistoryConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except Exception as exc:
            raise HTTPException(400, error_text(exc)) from exc

    @routes.post('/publish')
    def publish_board(body: dict):
        try:
            store = publisher.store()
            current = saved()
            public, etag = store.read(history.POINTER)
            raw, needed = history.publish_document(current, body.get('revision'), public)
            for name in needed:
                path = assets / name
                if not path.is_file():
                    raise ValueError('A history attachment is missing. Upload it again before publishing')
                store.upload({'path': path, 'key': history.PUBLIC_ASSETS + name, 'size': path.stat().st_size,
                              'sha256': name.split('.')[0], 'content_type': history.asset_type(name)})
            if raw != public:
                store.compare_put(history.POINTER, raw, etag)
            published = {**current, 'base_revision': history.published_revision(raw)}
            with publisher.db.transaction() as connection:
                if saved(connection)['revision'] == current['revision']:
                    write(connection, published)
            return state(published, raw)
        except history.HistoryConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except Exception as exc:
            raise HTTPException(400, error_text(exc)) from exc

    def save_asset(raw):
        name = history.encode_asset(raw)
        assets.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=assets, delete=False) as stream:
            scratch = stream.name
            stream.write(raw)
        try:
            os.replace(scratch, assets / name)
        finally:
            if os.path.exists(scratch):
                os.unlink(scratch)
        return {'url': 'asset:' + name}

    @routes.post('/assets')
    async def put_asset(request: Request):
        raw = bytearray()
        async for block in request.stream():
            if len(raw) + len(block) > history.MAX_MEDIA:
                raise HTTPException(413, 'Choose a history attachment up to 16 MiB')
            raw.extend(block)
        try:
            return await run_in_threadpool(save_asset, raw)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @routes.get('/assets/{name}')
    def get_asset(name: str):
        try:
            mime = history.asset_type(name)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc
        path = assets / name
        if path.is_file():
            return FileResponse(path, media_type=mime)
        base = publisher.settings()['public_base'].rstrip('/') + '/'
        return RedirectResponse(base + history.PUBLIC_ASSETS + name)

    return routes
