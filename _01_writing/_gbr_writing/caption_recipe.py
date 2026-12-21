"""Validated, ordered designer input and a deterministic MiniMax text preview."""
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .caption_components import evidence, library
from .caption_fields import LABELS, SECTIONS, compose, split_caption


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


class SourceSpan(Model):
    field: str
    start: int = Field(ge=0,le=200000)
    end: int = Field(ge=0,le=200000)


class ImportedSource(Model):
    model_config = ConfigDict(str_strip_whitespace=False)
    original: str = Field(max_length=200000)
    blocks: list[SourceSpan] = Field(max_length=2000)
    matches: list[SourceSpan] = Field(max_length=10000)
    baseline: dict[str,str] = Field(max_length=12)

    @model_validator(mode='after')
    def validate_ranges(self):
        for span in [*self.blocks,*self.matches]:
            if span.field not in LABELS or not 0<=span.start<=span.end<=len(self.original):
                raise ValueError('Invalid original caption range')
        return self


class Recipe(Model):
    # Preserve whitespace in imported documents, including the final newline.
    model_config = ConfigDict(str_strip_whitespace=False)
    source_text: str = Field(default='', max_length=200000)
    imported: ImportedSource | None = None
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

    @model_validator(mode='before')
    @classmethod
    def seed_settings(cls, data):
        if isinstance(data, dict) and isinstance(data.get('source_text'), str) and data['source_text']:
            return {**imported_settings(data['source_text']), **data}
        return data

    @model_validator(mode='after')
    def check_structure(self):
        fields = {k for k,v in (*self.phrases.items(), *self.notes.items()) if v}
        if (set(self.phrases) | set(self.notes)) - (set(LABELS) - {'basic'}):
            raise ValueError('Basic attributes are derived from the root and musical settings')
        if self.instrumental and (self.singers or self.backing or fields & {'timbre','harmony','vocal_style','vocal_fx'}):
            raise ValueError('Instrumental captions cannot contain vocal parts')
        instruments = {part.instrument for part in self.instruments}
        if any(set(p.instruments) - instruments for p in self.arrangement):
            raise ValueError('An arrangement can only refer to selected instruments')
        return self


# Only lift unambiguous controls out of existing prose. Keep the rest verbatim.
BASIC = re.compile(r'(?im)^[ \t#]*(?:\d+[.)]?\s+)?Basic Attributes[ \t]*:[^\r\n]*')
TEMPO = re.compile(r'\bbpm is (\d{1,3})(?:\s*[-–]\s*(\d{1,3}))?\b|\b(\d{1,3})(?:\s*[-–]\s*(\d{1,3}))? bpm\b', re.I)
TONALITY = re.compile(r'\b(?:key is )?([A-G][b#]?)(?:, and scale is)? (major|minor)\b', re.I)
METER = re.compile(r'\b(?:[2-9]|1[012])/(?:2|4|8|16)\b')


def imported_settings(text):
    match = BASIC.search(text)
    line = match[0] if match else ''
    settings = {}
    tempo = TEMPO.search(line)
    if tempo:
        bpm = int(tempo[1] or tempo[3])
        upper = int(tempo[2] or tempo[4] or 0)
        if bpm and (not upper or upper > bpm):
            settings['tempo'] = dict(mode='range' if upper else 'fixed', bpm=bpm, upper=upper or None)
    key = TONALITY.search(line)
    if key:
        settings.update(key=key[1].capitalize(), scale=key[2].lower())
    meter = METER.search(line)
    if meter:
        settings['meter'] = meter[0]
    return settings


def extend_source(recipe, fields):
    text = recipe.source_text
    original = imported_settings(text)
    if recipe.instrumental:
        # Switching back to vocals restores the original block from source_text.
        text = re.sub(r'(?ims)(^[ \t#]*Vocal Details:?[ \t]*\r?\n).*?(?=^[ \t#]*Arrangement:?[ \t]*\r?$)',
                      r'\1', text, count=1)
    additions = dict(fields)
    basic = [fields['basic']] if recipe.styles else []
    tempo = recipe.tempo
    settings = recipe.model_dump()
    for keys, pattern, value in [
        (('tempo',), TEMPO, (f'{tempo.bpm}–{tempo.upper} BPM' if tempo.upper else f'{tempo.bpm} BPM') if tempo else ''),
        (('key', 'scale'), TONALITY, ' '.join(filter(None, [recipe.key, recipe.scale]))),
        (('meter',), METER, recipe.meter or ''),
    ]:
        if all(original.get(k) == settings[k] for k in keys):
            continue
        if keys[0] in original:
            text = BASIC.sub(lambda line: pattern.sub(value, line[0], count=1), text, count=1)
        elif value:
            basic.append(value + '.')
    additions['basic'] = ' '.join(basic)
    newline = '\r\n' if '\r\n' in text else '\n'
    for heading, items in SECTIONS:
        for key, label in items:
            extra = additions[key]
            if not extra:
                continue
            # Append at the recognised label, without rebuilding unknown paragraphs.
            line = re.search(r'(?im)^[ \t#]*(?:(?:\d+|[AB])[.)]?[ \t]+)?' +
                             re.escape(label) + r'[ \t]*:[^\r\n]*', text)
            if line:
                at = line.end()
                text = text[:at] + ' ' + extra + text[at:]
            else:
                marker = re.search(r'(?im)^[ \t#]*' + re.escape(heading) + r':?[ \t]*(?=\r?$)', text)
                if not marker:
                    raise ValueError('Missing caption heading ' + heading)
                at = marker.end()
                text = text[:at] + newline + label + ': ' + extra + text[at:]
    return text



def render_imported(data, fields):
    """Keep original wording until a mapped field changes; replace only matched spans."""
    original=data.original
    changed={k for k in LABELS if fields[k]!=data.baseline.get(k,'')}
    from .caption_import import normalize_caption
    if not changed:return normalize_caption(original)
    edits=[]
    for field in changed:
        blocks=[s for s in data.blocks if s.field==field]
        if not blocks:
            if fields[field]:
                edits.append((len(original),len(original),'\n'+LABELS[field]+': '+fields[field]))
            continue
        first=True
        for block in blocks:
            ranges=sorted((m.start,m.end) for m in data.matches if m.field==field and block.start<=m.start<=m.end<=block.end)
            pieces=[];cursor=block.start
            for lo,hi in ranges:
                if lo<cursor:continue
                pieces.append(original[cursor:lo]);cursor=hi
            pieces.append(original[cursor:block.end])
            remaining=''.join(pieces).strip(' ,;')
            if ranges:
                # Builder-authored scaffolding is not independent caption content.
                residual=re.sub(r'(?i)\bSinger [A-P]\s*\((?:lead|backing|duet|choir)\)\s*:?','',remaining)
                residual=re.sub(r'(?i)\b(?:the mood starts|then becomes)\b','',residual)
                if not re.search(r'\w',residual):remaining=''
                elif residual!=remaining and fields[field]:
                    # Retain unknown words; the regenerated field supplies its own speaker/mood prefix.
                    remaining=residual.strip(' ,;')
            if not re.search(r'\w',remaining):remaining=''
            # Preserve even awkward residual prose; never silently drop unknown words.
            addition=fields[field] if first else ''
            replacement=' '.join(v for v in (remaining,addition) if v)
            edits.append((block.start,block.end,replacement))
            first=False
    for lo,hi,value in sorted(edits,key=lambda e:(e[0],e[1]),reverse=True):
        original=original[:lo]+value+original[hi:]
    return normalize_caption(original)

def render(folder, recipe, edited_caption=None):
    # The source filter affects discovery only. Existing selections can mix both.
    data = library(folder, recipe.root)
    selected = {}

    def label(uid, kind):
        item = data['components'].get(uid)
        if not item or item['kind'] != kind:
            raise ValueError(f'Invalid {kind} component for {recipe.root}: {uid}')
        if uid not in selected:
            selected[uid] = dict(kind=kind, label=item['label'], sources=item['sources'],
                                 example=evidence(data, item['evidence'][0]) if item['evidence'] else None)
        return item['label']

    def labels(ids, kind):
        return ', '.join(label(uid, kind) for uid in ids)

    parts = {k: [] for k in LABELS}

    def put(key, text):
        text = text.strip()
        if text:
            parts[key].append(text if text.endswith(('.', '!', '?')) else text + '.')

    put('basic', ' / '.join(filter(None, [recipe.root, labels(recipe.styles, 'style')])))
    if recipe.tempo and not recipe.source_text:
        tempo = recipe.tempo
        put('basic', f'{tempo.bpm}–{tempo.upper} BPM' if tempo.upper else f'{tempo.bpm} BPM')
    if not recipe.source_text and (recipe.key or recipe.scale):
        put('basic', ' '.join(filter(None, [recipe.key, recipe.scale])))
    if recipe.meter and not recipe.source_text:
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
    caption = render_imported(recipe.imported,fields) if recipe.imported else extend_source(recipe, fields) if recipe.source_text else compose(fields)
    if edited_caption is not None:
        if not edited_caption.strip():
            raise ValueError('Caption cannot be empty')
        caption = edited_caption
    if recipe.source_text or recipe.imported or edited_caption is not None:
        fields = split_caption(caption)
    if len(caption) > 200000:
        raise ValueError('Caption exceeds 200,000 characters')
    from .caption_components import sample_affinity
    return {'sample_affinity':sample_affinity(folder,recipe.root,caption),'recipe': recipe.model_dump(mode='json'), 'selected': selected, 'caption': caption,
            'fields': fields, 'word_count': len(caption.split()), 'empty': [k for k in fields if not fields[k]]}
