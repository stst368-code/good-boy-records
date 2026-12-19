"""Validated, ordered designer input and a deterministic MiniMax text preview."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .caption_components import evidence, library
from .caption_fields import LABELS, compose


class Model(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True, frozen=True)


BPM = Annotated[int, Field(strict=True, ge=1, le=999)]
Id = Annotated[str, Field(pattern=r'^[0-9a-f]{24}$')]
Ids = Annotated[list[Id], Field(max_length=24)]
Note = Annotated[str, Field(max_length=3000, pattern=r'^[^\r\n]*$')]


class Tempo(Model):
    mode: Literal['fixed', 'range']
    bpm: BPM
    upper: BPM | None = None

    @model_validator(mode='after')
    def check_range(self):
        if self.mode == 'fixed' and self.upper is not None:
            raise ValueError('Fixed tempo has one BPM value')
        if self.mode == 'range' and (self.upper is None or self.upper <= self.bpm):
            raise ValueError('The upper BPM must exceed the lower BPM')
        return self


class Instrument(Model):
    instrument: Id
    role: Literal['primary', 'secondary']
    techniques: Ids = Field(default_factory=list)
    lifecycle: Id | None = None
    enters: Id | None = None
    exits: Id | None = None
    direction: Note = ''


class Singer(Model):
    role: Literal['lead', 'backing', 'duet', 'choir']
    gender: Id | None = None
    register: Id | None = None
    timbre: Ids = Field(default_factory=list)
    delivery: Ids = Field(default_factory=list)
    effects: Ids = Field(default_factory=list)
    direction: Note = ''


class Passage(Model):
    section: Id
    instruments: Ids = Field(default_factory=list)
    groove: Ids = Field(default_factory=list)
    direction: Note = ''


class Recipe(Model):
    schema_version: Literal[1] = 1
    root: str = Field(min_length=1, max_length=500)
    tempo: Tempo | None = None
    key: str | None = Field(default=None, pattern=r'^[A-G][#b]?$')
    scale: str | None = Field(default=None, max_length=40, pattern=r'^[A-Za-z][A-Za-z -]*$')
    meter: str | None = Field(default=None, pattern=r'^[1-9][0-9]?/(2|4|8|16|32)$')
    styles: Ids = Field(default_factory=list)
    moods: Ids = Field(default_factory=list)
    production: Ids = Field(default_factory=list)
    effects: Ids = Field(default_factory=list)
    backing: Ids = Field(default_factory=list)
    instrumental: bool = False
    singers: list[Singer] = Field(default_factory=list, max_length=16)
    instruments: list[Instrument] = Field(default_factory=list, max_length=64)
    secondary_layer: Id | None = None
    arrangement: list[Passage] = Field(default_factory=list, max_length=64)
    phrases: dict[str, Ids] = Field(default_factory=dict, max_length=11)
    notes: dict[str, Note] = Field(default_factory=dict, max_length=11)

    @model_validator(mode='after')
    def check_structure(self):
        fields = set(self.phrases) | set(self.notes)
        if fields - (set(LABELS) - {'basic'}):
            raise ValueError('Basic attributes are derived from the root and musical settings')
        if self.instrumental and (self.singers or self.backing or fields & {'timbre','harmony','vocal_style','vocal_fx'}):
            raise ValueError('Instrumental captions cannot contain vocal parts')
        instruments = {part.instrument for part in self.instruments}
        if any(set(p.instruments) - instruments for p in self.arrangement):
            raise ValueError('An arrangement can only refer to selected instruments')
        return self


def render(folder, recipe):
    # The source filter affects discovery only. Existing selections can mix both.
    data = library(folder, recipe.root)
    selected = {}

    def label(uid, kind):
        item = data['components'].get(uid)
        if not item or item['kind'] != kind:
            raise ValueError(f'Invalid {kind} component for {recipe.root}: {uid}')
        if uid not in selected:
            selected[uid] = dict(kind=kind, label=item['label'], sources=item['sources'],
                                 example=evidence(data, item['evidence'][0]))
        return item['label']

    def labels(ids, kind):
        return ', '.join(label(uid, kind) for uid in ids)

    parts = {k: [] for k in LABELS}

    def put(key, text):
        text = text.strip()
        if text:
            parts[key].append(text if text.endswith(('.', '!', '?')) else text + '.')

    put('basic', ' / '.join(filter(None, [recipe.root, labels(recipe.styles, 'style')])))
    if recipe.tempo:
        tempo = recipe.tempo
        put('basic', f'{tempo.bpm}–{tempo.upper} BPM' if tempo.upper else f'{tempo.bpm} BPM')
    if recipe.key or recipe.scale:
        put('basic', ' '.join(filter(None, [recipe.key, recipe.scale])))
    if recipe.meter:
        put('basic', recipe.meter + ' time')
    if recipe.moods:
        arc = [label(i, 'mood') for i in recipe.moods]
        put('emotion', 'The mood starts ' + arc[0] + ''.join(', then becomes ' + m for m in arc[1:]))
    put('sonics', labels(recipe.production, 'production'))
    put('textures', labels(recipe.effects, 'effect'))
    if recipe.instrumental:
        put('timbre', 'Instrumental throughout, without vocals')
    for i, singer in enumerate(recipe.singers):
        name = f'Singer {chr(65+i)} ({singer.role})'
        voice = [label(singer.gender, 'gender') if singer.gender else '',
                 label(singer.register, 'register') if singer.register else '', labels(singer.timbre, 'timbre')]
        put('timbre', ' '.join([name, *filter(None, voice)]))
        for key, value in [('vocal_style', labels(singer.delivery, 'delivery')),
                           ('vocal_style', singer.direction), ('vocal_fx', labels(singer.effects, 'effect'))]:
            if value:
                put(key, f'{name}: {value}')
    put('harmony', labels(recipe.backing, 'backing'))
    for part in recipe.instruments:
        description = [label(part.instrument, 'instrument'), labels(part.techniques, 'technique')]
        if part.lifecycle:
            description.append(label(part.lifecycle, 'lifecycle'))
        if part.enters:
            description.append('enters in the ' + label(part.enters, 'section'))
        if part.exits:
            description.append('drops out in the ' + label(part.exits, 'section'))
        put(part.role, ', '.join(filter(None, description)))
        put(part.role, part.direction)
    if recipe.secondary_layer:
        layer = label(recipe.secondary_layer, 'layer')
        if layer == 'No secondary instruments' and any(p.role == 'secondary' for p in recipe.instruments):
            raise ValueError('Remove secondary instruments before choosing no secondary layer')
        put('secondary', layer)
    for passage in recipe.arrangement:
        items = [labels(passage.instruments, 'instrument'), labels(passage.groove, 'groove'), passage.direction]
        section = label(passage.section, 'section').capitalize()
        put('groove', section + (': ' + ', '.join(filter(None, items)) if any(items) else ''))
    for key, ids in recipe.phrases.items():
        for uid in ids:
            put(key, label(uid, 'phrase.' + key))
    for key, text in recipe.notes.items():
        put(key, text)
    fields = {k: ' '.join(values) for k, values in parts.items()}
    caption = compose(fields)
    if len(caption) > 200000:
        raise ValueError('Caption exceeds 200,000 characters')
    return {'recipe': recipe.model_dump(mode='json'), 'selected': selected, 'caption': caption,
            'fields': fields, 'word_count': len(caption.split()), 'empty': [k for k in fields if not fields[k]]}
