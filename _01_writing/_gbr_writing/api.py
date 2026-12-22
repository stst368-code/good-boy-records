from _gbr_roster import ProfileEdit
import re
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from .service import WritingService
from .authoring import Authoring
from .caption_components import library, page, roots
from .caption_recipe import Recipe, render
from .caption_context import context


class Body(BaseModel):
    model_config = ConfigDict(extra='forbid')

class Settings(Body):
    endpoint: str = Field(max_length=2000)
    model: str = Field(default='',max_length=1000)
    temperature: float = Field(default=0.8,ge=0,le=2,allow_inf_nan=False)
    top_p: float = Field(default=0.95,gt=0,le=1,allow_inf_nan=False)
    max_tokens: int = Field(default=4096,ge=256,le=32768,strict=True)

class Submit(Body):
    kind: Literal['new','lyrics','caption','both','translate']
    brief: str = Field(min_length=1,max_length=16000)
    files: list[str] = Field(default_factory=list,max_length=100)
    language: str = Field(default='',max_length=100)
    cluster: str = Field(default='',max_length=1000)
    style: str = Field(default='',max_length=1000)
    use_lore: StrictBool = True
    use_styles: StrictBool = True
    use_lyrics: StrictBool = True
    template_ids: list[str] = Field(default_factory=list,max_length=3)
    label: str = Field(default='gbr',max_length=120)
    artists: list[str] = Field(default_factory=list,max_length=30)

class Edit(Body):
    changes: dict[str,str]
    revision: int = Field(ge=0,strict=True)

class Publish(Body):
    mode: Literal['keep','archive_replace'] = 'keep'
    revision: int = Field(ge=0,strict=True)

class Template(Body):
    template_id: str = Field(min_length=2,max_length=120)

class Action(Body):
    action: Literal['retry','cancel']

class VersionDetails(Body):
    version_name: str = Field(default='',max_length=120)
    version_note: str = Field(default='',max_length=2000)

class VersionEdit(VersionDetails):
    file: str = Field(min_length=1,max_length=2000)

class BaseSave(VersionDetails):
    request_id: str = Field(pattern=r'^[a-f0-9]{32}$')
    file: str = Field(default='',max_length=2000)
    source_sha256: str = Field(default='',max_length=64)
    title: str = Field(min_length=1,max_length=500)
    lyrics: str = Field(min_length=1,max_length=200000)
    preserve_case: bool = Field(default=False,strict=True)
    language: str | None = Field(default=None,max_length=500)
    author: str = Field(default='gbr',max_length=1000)
    label: str | None = Field(default=None,max_length=120)
    artists: list[str] | None = Field(default=None,max_length=30)
    inspiration_author: str = Field(default='',max_length=1000)
    inspiration_track: str = Field(default='',max_length=1000)
    album_name: str = Field(default='',max_length=1000)
    album_position: int | None = Field(default=None,ge=1,strict=True)

class CaptionSave(Body):
    request_id: str = Field(pattern=r'^[a-f0-9]{32}$')
    cluster: str = Field(min_length=1,max_length=500)
    version: str = Field(default='',max_length=500)
    fields: dict[str,str] = Field(max_length=12)

class CaptionImport(Body):
    text: str = Field(min_length=1,max_length=200000)
    root: str = Field(default='',max_length=500)
    source: Literal['official','custom','both'] = 'both'
    resolutions: dict[str,str] = Field(default_factory=dict,max_length=1000)


class CustomComponent(Body):
    root: str = Field(min_length=1,max_length=500)
    kind: str = Field(min_length=1,max_length=100)
    label: str = Field(min_length=1,max_length=500)


class RecipeSave(Body):
    request_id: str = Field(pattern=r'^[a-f0-9]{32}$')
    version: str = Field(default='', max_length=500)
    recipe: Recipe
    edited_caption: str | None = Field(default=None, min_length=1, max_length=200000)


class RecipeRevision(Body):
    expected: str = Field(pattern=r'^[a-f0-9]{64}$')
    recipe: Recipe
    edited_caption: str | None = Field(default=None, min_length=1, max_length=200000)


class TrackCredits(Body):
    file: str = Field(min_length=1,max_length=2000)
    label: str = Field(min_length=1,max_length=120)
    artists: list[str] = Field(default_factory=list,max_length=30)

class CaptionRevision(Body):
    caption: str = Field(min_length=1,max_length=200000)
    expected: str = Field(pattern=r'^[a-f0-9]{64}$')


class CaptionNote(Body):
    revision: str = Field(pattern=r'^[a-f0-9]{64}$')
    note: str = Field(max_length=2000)
    expected: str = Field(max_length=2000)


def router(root, review, local, reviewer_id):
    service = WritingService(root,review)
    authoring = Authoring(service)
    def host_only(request: Request):
        if not local(request):raise HTTPException(403,'Pair this device in Settings for Studio access')
    routes = APIRouter(prefix='/api/writing',dependencies=[Depends(host_only)])

    @routes.get('/authoring')
    def options():return authoring.options()
    @routes.get('/base')
    def source(file: str):return authoring.source(file)
    @routes.post('/base')
    def save_base(body: BaseSave,request: Request):
        data=body.model_dump()
        for field in ('version_name','version_note'):
            if not data[field]:data.pop(field)
        return authoring.save_base(data,reviewer_id(request))
    @routes.post('/base/version')
    def save_version(body:VersionEdit):return authoring.save_version(**body.model_dump())

    @routes.post('/base/credits')
    def save_credits(body:TrackCredits):return authoring.save_credits(**body.model_dump())
    @routes.get('/roster')
    def roster():return {'labels':service.credits.roster()}
    @routes.post('/roster')
    def profile(body:ProfileEdit):return {'labels':service.credits.profile(body.model_dump())}
    @routes.get('/roster/image/{name}')
    def profile_image(name:str):
        if not re.fullmatch(r'[a-f0-9]{64}\.(?:png|jpg|webp)',name):raise HTTPException(404,'Profile image unavailable')
        file=service.credits.images/name
        if not file.is_file():raise HTTPException(404,'Profile image unavailable')
        return FileResponse(file)
    def references():
        return service.root / '_01_writing/_references'

    @routes.get('/caption-roots')
    def caption_roots():
        return {'roots': roots(references())}

    @routes.get('/caption-components')
    def caption_components(root: str, source: Literal['official', 'custom', 'both'] = 'both',
                           kind: str = '', q: str = Query('', max_length=300),
                           offset: int = Query(0, ge=0), limit: int = Query(60, ge=1, le=200),
                           review: bool = False, component: str = ''):
        return page(library(references(), root, source), kind, q, offset, limit, review, component)

    @routes.get('/caption-palette')
    def palette(root: str, source: Literal['official', 'custom', 'both'] = 'both'):
        data = library(references(), root, source)
        return [dict(id=c['id'], kind=c['kind'], label=c['label'], sources=c['sources'],
                     occurrences=len(c['evidence'])) for c in sorted(data['components'].values(),
                        key=lambda c: (-len(c['evidence']), c['label'].casefold(), c['kind']))]

    @routes.post('/caption-import')
    def import_caption(body: CaptionImport):
        from .caption_import import review
        return review(references(),body.text,body.root,body.source,body.resolutions)

    @routes.post('/caption-custom-component')
    def create_component(body: CustomComponent):
        from .caption_components import add_custom_component
        with service.lock:
            return add_custom_component(references(),body.root,body.kind,body.label)

    @routes.post('/caption-recipes/preview')
    def preview_recipe(body: Recipe, exclude_caption: str | None = None):
        result = render(references(), body)
        result['context'] = context(references(), body, result['selected'], {exclude_caption} if exclude_caption else ())
        return result

    @routes.post('/caption-recipes')
    def save_recipe(body: RecipeSave, request: Request):
        return authoring.save_caption(body.model_dump(), reviewer_id(request))

    @routes.post('/caption-recipes/{identifier}')
    def revise_recipe(identifier: str, body: RecipeRevision):
        preview = render(references(), body.recipe, body.edited_caption)
        return service.caption_revision(identifier, replacement=preview['caption'],
                                        expected=body.expected, designer=preview)

    @routes.get('/caption-examples')
    def examples(field: str, q: str = '', cluster: str = '',
                 source: Literal['official', 'custom', 'both'] = 'both'):
        return authoring.examples(field, q, cluster, source)
    @routes.get('/caption-neighbor-take')
    def neighbor_take(template_id: str, revision: str):
        return authoring.neighbor_take(template_id, revision)

    @routes.get('/caption-auditions')
    def auditions(field:str,template_id:str):return authoring.auditions(field,template_id)
    @routes.post('/captions')
    def save_caption(body: CaptionSave,request: Request):return authoring.save_caption(body.model_dump(),reviewer_id(request))

    @routes.get('/caption-library')
    def caption_library():return service.caption_library()

    @routes.get('/caption-library/{identifier}')
    def caption_revision(identifier:str,revision:str|None=None):
        return service.caption_revision(identifier,revision)

    @routes.post('/caption-library/{identifier}')
    def save_caption_revision(identifier:str,body:CaptionRevision):
        return service.caption_revision(identifier,replacement=body.caption,expected=body.expected)

    @routes.post('/caption-library/{identifier}/note')
    def save_caption_note(identifier:str,body:CaptionNote):
        return service.save_caption_note(identifier,**body.model_dump())

    @routes.get('/settings')
    def settings():return service.settings()
    @routes.post('/settings')
    def save_settings(body: Settings):return service.save_settings(body.model_dump())
    @routes.post('/query')
    def query():return service.query()
    @routes.get('/catalogue')
    def catalogue():return service.catalogue()
    @routes.post('/tasks')
    def submit(body: Submit,request: Request):return service.submit(body.model_dump(),reviewer_id(request))
    @routes.get('/tasks')
    def tasks():return {'tasks':service.tasks()}
    @routes.get('/tasks/{identifier}')
    def task(identifier: str):return service.public(identifier)
    @routes.post('/tasks/{identifier}/edit')
    def update(identifier: str,body: Edit,request: Request):return service.update(identifier,body.changes,body.revision,reviewer_id(request))
    @routes.post('/tasks/{identifier}/publish')
    def publish(identifier: str,body: Publish):return service.publish(identifier,body.mode,body.revision)
    @routes.post('/tasks/{identifier}/template')
    def template(identifier: str,body: Template):return service.save_caption_template(identifier,body.template_id)
    @routes.post('/tasks/{identifier}/action')
    def action(identifier: str,body: Action,request: Request):
        return service.retry(identifier,reviewer_id(request)) if body.action == 'retry' else service.cancel(identifier)
    return routes,service
