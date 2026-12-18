"""Private roster edits and publication for signed-in Studio staff."""
import json
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse, Response

from _gbr_roster import (FORMAT, IMAGES, IMAGE_LIMIT, POINTER, ProfileArchive, ProfileEdit, decode_image, display,
                        edited_fields, find_profile, identity, image_name, image_type, merge_labels, overlay,
                        profile_document, qualified)

from .codec import MAX_JSON, canonical
from .core import Conflict
from .images import dimensions
from .publication import PUBLIC_BASE

try:
    from ._roster_seed import ROSTER
except ImportError:
    ROSTER = profile_document((Path(__file__).resolve().parents[2] / '_96_website/_data/roster.json').read_bytes())

DRAFT = 'roster/draft.json'
PRIVATE_IMAGES = 'roster/images/'


def require_staff(request: Request):
    if not request.state.staff:
        raise HTTPException(403, 'Staff sign-in required')


async def state(studio):
    raw, draft_etag = await studio.bucket.read_version(DRAFT, MAX_JSON)
    draft = json.loads(raw)['labels'] if raw else []
    public_raw, public_etag = await studio.public.read_version(POINTER, MAX_JSON) if studio.public else (None, None)
    published = profile_document(public_raw)
    labels = merge_labels(ROSTER['labels'], published['labels'], draft)
    return labels, draft, draft_etag, published, public_etag


def editor_labels(labels):
    result = []
    for label in labels:
        def profile(row):
            return {**row, 'image': image_name(row.get('image')), 'archived': bool(row.get('archived'))}
        result.append({**profile(label), 'artists': [profile(artist) for artist in label['artists']]})
    return result


async def change_draft(studio, draft, etag, patch):
    updated = merge_labels(draft, [patch])
    if not await studio.bucket.compare_put(DRAFT, canonical({'labels': updated}).encode(), etag):
        raise Conflict('The roster changed in another session. Reload the current profiles before saving')


def router(studio, body):
    routes = APIRouter(prefix='/api/releases/roster', dependencies=[Depends(require_staff)])

    @routes.get('')
    async def roster(request: Request):
        labels, *_ = await state(studio(request))
        return {'labels': editor_labels(labels)}

    @routes.post('')
    async def save(request: Request):
        s = studio(request)
        edit = ProfileEdit.model_validate(await body(request))
        label, artist = identity(edit.label, edit.artist)
        fields = edited_fields(edit)
        labels, draft, etag, *_ = await state(s)
        parent = find_profile(labels, label)
        current = find_profile(labels, label, artist)
        if edit.create:
            if current:
                raise ValueError('This profile already exists. Select it to edit or restore it.')
            if artist and (not parent or parent.get('archived')):
                raise ValueError('Choose an active label for this artist')
        elif not current:
            raise ValueError('Choose an existing profile')
        if edit.image:
            name, raw = decode_image(edit.image, dimensions)
            await s.bucket.put(PRIVATE_IMAGES + name, raw, image_type(name))
            fields['image'] = name
        if not current:
            fields.setdefault('name', display(artist or label))
        patch = overlay(label, artist, fields)
        await change_draft(s, draft, etag, patch)
        return {'labels': editor_labels(merge_labels(labels, [patch])), 'profile': {'label': label, 'artist': artist}}

    @routes.post('/archive')
    async def archive(request: Request):
        s = studio(request)
        edit = ProfileArchive.model_validate(await body(request, 4096))
        label, artist = identity(edit.label, edit.artist)
        labels, draft, etag, *_ = await state(s)
        if not find_profile(labels, label, artist):
            raise ValueError('Choose an existing profile')
        patch = overlay(label, artist, {'archived': edit.archived})
        await change_draft(s, draft, etag, patch)
        return {'labels': editor_labels(merge_labels(labels, [patch]))}

    @routes.post('/publish')
    async def publish(request: Request):
        s = studio(request)
        if s.public is None:
            raise ValueError('Public bucket binding is missing')
        labels, draft, draft_etag, published, etag = await state(s)
        for label, artist, row in qualified(draft):
            name = image_name(row.get('image'))
            if not name:
                continue
            previous = find_profile(published['labels'], label, artist)
            if not previous or image_name(previous.get('image')) != name:
                await s.public.copy_from(s.bucket, PRIVATE_IMAGES + name, IMAGES + name,
                                         image_type(name), name.split('.')[0])
            # Store the public asset URL only in the published directory.
            find_profile(labels, label, artist)['image'] = PUBLIC_BASE + '/' + IMAGES + name
        credits = published['tracks'] if etag else ROSTER['tracks']
        result = {'format': FORMAT, 'labels': labels, 'tracks': credits}
        if not await s.public.compare_put(POINTER, canonical(result).encode(), etag):
            raise Conflict('The public roster changed in another Studio. Reload and publish your draft again')
        if draft:
            await s.bucket.compare_put(DRAFT, canonical({'labels': []}).encode(), draft_etag)
        return {'labels': len(labels), 'profiles': editor_labels(labels), 'tracks': len(credits)}

    @routes.get('/images/{name}')
    async def profile_image(name: str, request: Request):
        try:
            kind = image_type(name)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc
        raw, _ = await studio(request).bucket.read_version(PRIVATE_IMAGES + name, IMAGE_LIMIT)
        if raw is None:
            return RedirectResponse(PUBLIC_BASE + '/' + IMAGES + name)
        return Response(raw, media_type=kind)

    return routes
