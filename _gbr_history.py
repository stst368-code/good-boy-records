"""Shared draft validation and publication rules for the GBR history page."""
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit

FORMAT = 'gbr-history-v1'
POINTER = 'gbr/v2/history.json'
DRAFT_KEY = 'history/draft.json'
DRAFT_ASSETS = 'history/draft-assets/'
PUBLIC_ASSETS = 'gbr/v2/history-assets/'
MAX_BOARD = 512 * 1024
MAX_DRAFT = MAX_BOARD + 4096
MAX_MEDIA = 16 * 1024 * 1024
ASSET_PATTERN = r'[0-9a-f]{64}\.(?:png|jpg|webp|mp3|flac|ogg|wav)'
MIME = {'png':'image/png','jpg':'image/jpeg','webp':'image/webp','mp3':'audio/mpeg',
        'flac':'audio/flac','ogg':'audio/ogg','wav':'audio/wav'}
MEDIA_COUNT = {'note':0,'image':1,'audio':1,'comparison':2,'link':1}



class HistoryConflict(ValueError):
    pass


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)+'\n').encode()


def identifier(value):
    if not isinstance(value,str) or not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,63}',value):
        raise ValueError('Invalid history item ID')
    return value


def text(value, limit, *, required=False):
    if not isinstance(value,str) or len(value)>limit or (required and not value.strip()):
        raise ValueError('Enter a title or description within the field limit' if not required else 'Enter a title')
    return value.strip()


def coord(value, low, high):
    if type(value) is not int or not low<=value<=high:
        raise ValueError('Keep history cards inside the tabletop')
    return value


def media_url(value):
    value=text(value,2000)
    scheme,_,rest=value.partition(':')
    if value and scheme in {'asset','site','showcase'}:
        if scheme=='asset':
            if not re.fullmatch(ASSET_PATTERN,rest):
                raise ValueError('Invalid history attachment')
        else:
            path=urlsplit(unquote(rest))
            if not path.path or path.netloc or path.scheme or path.path.startswith('/') or '\\' in path.path or '..' in path.path.split('/'):
                raise ValueError('Choose a path inside the public GBR site')
        return value
    address=urlsplit(value)
    if value and (address.scheme!='https' or not address.hostname or address.username or address.password):
        raise ValueError('Use an HTTPS link or upload a media file')
    return value


def validate(board, *, publishing=False):
    if not isinstance(board,dict) or board.get('format')!=FORMAT:
        raise ValueError('Choose a GBR history board')
    groups,items=board.get('groups'),board.get('items')
    if not isinstance(groups,list) or not isinstance(items,list) or len(groups)>32 or len(items)>120:
        raise ValueError('Use up to 32 milestones and 120 history cards')
    clean_groups=[]
    for group in groups:
        if not isinstance(group,dict):raise ValueError('Invalid milestone')
        day=text(group.get('date',''),10)
        if day and date.fromisoformat(day).isoformat()!=day:raise ValueError('Use a calendar date for the milestone')
        clean_groups.append({'id':identifier(group.get('id')),'title':text(group.get('title'),120,required=True),'date':day})
    group_ids={group['id'] for group in clean_groups}
    if len(group_ids)!=len(groups):raise ValueError('Milestones must have unique IDs')
    clean_items=[]
    for item in items:
        if not isinstance(item,dict):raise ValueError('Invalid history card')
        kind=item.get('kind')
        if not isinstance(kind,str) or kind not in MEDIA_COUNT:raise ValueError('Choose a history card type')
        group=item.get('group','')
        if not isinstance(group,str):raise ValueError('Choose an existing milestone')
        if group:identifier(group)
        if group and group not in group_ids:raise ValueError('Choose an existing milestone')
        media=item.get('media',[])
        limit=MEDIA_COUNT[kind]
        if not isinstance(media,list) or len(media)>limit:raise ValueError('Invalid media for this type of card')
        sources=[]
        for source in media:
            if not isinstance(source,dict):raise ValueError('Invalid history media')
            url=media_url(source.get('url',''))
            if url.startswith('asset:'):
                mime=MIME[url.rsplit('.',1)[1]]
                expected='image/' if kind=='image' else 'audio/' if kind in {'audio','comparison'} else None
                if not expected or not mime.startswith(expected):raise ValueError('The attachment does not match this card type')
            sources.append({'label':text(source.get('label',''),120),'url':url})
        title=text(item.get('title',''),120,required=True)
        if publishing and (len(sources)!=limit or any(not source['url'] for source in sources)):
            raise ValueError('Add the media for '+title+' before publishing')
        if publishing and kind=='image' and not sources[0]['label']:
            raise ValueError('Describe the image for '+title+' before publishing')
        clean_items.append({
            'id':identifier(item.get('id')), 'group':group, 'kind':kind, 'title':title,
            'text':text(item.get('text',''),5000), 'media':sources,
            'x':coord(item.get('x'),0,10000), 'y':coord(item.get('y'),0,10000),
            'width':coord(item.get('width'),210,1100), 'height':coord(item.get('height'),140,1100),
            'layer':coord(item.get('layer',0),0,1000),
        })
    if len({item['id'] for item in clean_items})!=len(items):raise ValueError('History cards must have unique IDs')
    board={'format':FORMAT,'title':text(board.get('title'),120,required=True),
           'groups':clean_groups,'items':clean_items}
    if len(encoded(board))>MAX_BOARD:raise ValueError('This history board is too large')
    return board


def initial(path):
    path=Path(path)
    return validate(json.loads(path.read_bytes())) if path.is_file() else {'format':FORMAT,'title':'GBR history','groups':[],'items':[]}


def published_revision(raw):
    return sha256(raw).hexdigest() if raw else None


def draft_state(saved, published, seed):
    if saved:return saved
    board=validate(json.loads(published)) if published else seed
    return {'revision':None,'base_revision':published_revision(published),'board':board}


def save_draft(request, current, new_id, published=None):
    base = published_revision(published) if request.get('restore_published') else current['base_revision']
    if request.get('revision') != current['revision'] or request.get('base_revision') != base:
        raise HistoryConflict('This history draft changed. Open the latest version before saving')
    return {'revision': new_id, 'base_revision': base, 'board': validate(request.get('board'))}


def published_copy(current, published, seed):
    return {**draft_state(None, published, seed), 'revision': current['revision']}


def attachments(board):
    return {source['url'][6:] for card in board['items'] for source in card['media'] if source['url'].startswith('asset:')}


def publish_document(current, revision, published):
    if not current or not revision or current['revision'] != revision:
        raise HistoryConflict('Save the current history draft before publishing')
    board = validate(current['board'], publishing=True)
    raw = encoded(board)
    if current['base_revision'] != published_revision(published) and raw != published:
        raise HistoryConflict('Public history changed in another Studio. Open the current public board before publishing')
    existing = attachments(validate(json.loads(published))) if published else set()
    return raw, sorted(attachments(board) - existing)


def asset_type(identifier):
    if not isinstance(identifier,str) or not re.fullmatch(ASSET_PATTERN,identifier):raise ValueError('Invalid history attachment')
    return MIME[identifier.rsplit('.',1)[1]]


def encode_asset(raw):
    if not 0<len(raw)<=MAX_MEDIA:raise ValueError('Choose a history attachment up to 16 MiB')
    if raw.startswith(b'\x89PNG\r\n\x1a\n'):extension='png'
    elif raw.startswith(b'\xff\xd8\xff'):extension='jpg'
    elif raw[:4]==b'RIFF' and raw[8:12]==b'WEBP':extension='webp'
    elif raw[:4]==b'RIFF' and raw[8:12]==b'WAVE':extension='wav'
    elif raw.startswith(b'fLaC'):extension='flac'
    elif raw.startswith(b'OggS'):extension='ogg'
    elif raw.startswith(b'ID3') or (len(raw)>4 and raw[0]==255 and raw[1]&0xe0==0xe0):extension='mp3'
    else:raise ValueError('Choose an image or an MP3, WAV, FLAC or Ogg audio file')
    return sha256(raw).hexdigest()+'.'+extension
