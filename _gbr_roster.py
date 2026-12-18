"""Profile identities and catalogue merging shared by the two Studio apps."""
import base64
from hashlib import sha256
import json
import re
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, StrictBool

FORMAT = 'gbr-roster-v1'
POINTER = 'gbr/v2/roster.json'
IMAGES = 'gbr/v2/profiles/'
IMAGE_PATTERN = r'[a-f0-9]{64}\.(?:jpg|png|webp)'
MIME = {'jpg': 'image/jpeg', 'png': 'image/png', 'webp': 'image/webp'}
IMAGE_LIMIT = 8 * 1024**2


class ProfileEdit(BaseModel):
    model_config = ConfigDict(extra='forbid')
    label: str = Field(min_length=1, max_length=120)
    artist: str = Field(default='', max_length=120)
    name: str | None = Field(default=None, min_length=1, max_length=120)
    caption: str = Field(default='', max_length=5000)
    image: str = Field(default='', max_length=12 * 1024**2)
    remove_image: StrictBool = False
    create: StrictBool = False


class ProfileArchive(BaseModel):
    model_config = ConfigDict(extra='forbid')
    label: str = Field(min_length=1, max_length=120)
    artist: str = Field(default='', max_length=120)
    archived: StrictBool


def key(value):
    return ' '.join(str(value or '').strip().casefold().split())


def display(value):
    return re.sub(r'\b[^\W\d_]+\b', lambda m: m[0].upper() if m[0].casefold() in {'gbr', 'dj', 'mc'} else m[0].title(), value)


def identity(label, artist=''):
    label, artist = key(label), key(artist)
    if not label or len(label) > 120 or len(artist) > 120 or ',' in label or ',' in artist:
        raise ValueError('Use a label and artist name of up to 120 characters')
    return label, artist


def edited_fields(edit):
    if edit.name is not None and not edit.name.strip():
        raise ValueError('Enter a display name')
    if edit.image and edit.remove_image:
        raise ValueError('Choose either a replacement image or Remove image')
    fields = {'caption': edit.caption.strip()}
    if edit.name is not None:
        fields['name'] = edit.name.strip()
    if edit.remove_image:
        fields['image'] = None
    return fields


def decode_image(encoded, validate):
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, TypeError) as exc:
        raise ValueError('Choose a valid PNG, JPEG or WebP image') from exc
    if not 0 < len(raw) <= IMAGE_LIMIT:
        raise ValueError('Choose a profile image up to 8 MiB')
    validate(raw)
    extension = 'png' if raw.startswith(b'\x89PNG') else 'jpg' if raw.startswith(b'\xff\xd8') else 'webp'
    return sha256(raw).hexdigest() + '.' + extension, raw


def image_name(value):
    if not isinstance(value, str):
        return None
    if re.fullmatch(IMAGE_PATTERN, value):
        return value
    address = urlsplit(value)
    path = address.path
    if address.scheme == 'https' and path.startswith('/' + IMAGES):
        tail = path.rsplit('/', 1)[-1]
        if re.fullmatch(IMAGE_PATTERN, tail):
            return tail
    return None


def image_type(name):
    if not isinstance(name, str) or not re.fullmatch(IMAGE_PATTERN, name):
        raise ValueError('Profile image not found')
    return MIME[name.rsplit('.', 1)[1]]


def find_profile(labels, label, artist=''):
    parent = next((row for row in labels if row['id'] == label), None)
    if not artist or parent is None:
        return parent if not artist else None
    return next((row for row in parent.get('artists', []) if row['id'] == artist), None)


def qualified(labels):
    for label in labels:
        yield label['id'], '', label
        for artist in label.get('artists', []):
            yield label['id'], artist['id'], artist


def merge_labels(*sources):
    parents = {}
    for labels in sources:
        for label in labels:
            parent = parents.setdefault(label['id'], {'id': label['id'], 'artists': {}})
            parent.update({field: value for field, value in label.items() if field != 'artists'})
            for artist in label.get('artists', []):
                parent['artists'].setdefault(artist['id'], {}).update(artist)
    return [{**label, 'artists': sorted(label['artists'].values(), key=profile_sort)}
            for label in sorted(parents.values(), key=profile_sort)]


def profile_sort(row):
    return (row.get('name') or row['id']).casefold(), row['id']


def overlay(label, artist, fields):
    return {'id': label, 'artists': [{'id': artist, **fields}]} if artist else {'id': label, **fields}


def profile_document(raw=None):
    result = json.loads(raw) if raw else {'format': FORMAT, 'labels': [], 'tracks': {}}
    if result.get('format') != FORMAT or not isinstance(result.get('labels'), list) or not isinstance(result.get('tracks'), dict):
        raise ValueError('The live roster has an unsupported format')
    return result
