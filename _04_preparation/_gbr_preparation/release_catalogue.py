"""Public identity and separate main/hidden release catalogues."""
import hashlib
import json
import re
import unicodedata
from datetime import date, datetime, timezone
from pathlib import Path

POINTER = 'gbr/v2/catalogue.json'
HIDDEN_POINTER = 'gbr/v2/hidden/catalogue.json'
ROSTER_POINTER = 'gbr/v2/roster.json'


def generation_inputs(parsed):
    """Public Story fields from the immutable generation metadata row."""
    if isinstance(parsed, str):parsed=json.loads(parsed)
    if not isinstance(parsed, dict):return {}
    return {key:parsed[key] for key in ('caption','lyrics')
            if isinstance(parsed.get(key),str) and parsed[key].strip()}

# A library import records when an old release was imported into Studio.
# Only completed publication receipts are evidence of when the website release went live.
FIRST_PUBLICATION_SQL = """SELECT MIN(COALESCE(json_extract(p.recipe_json,'$.track.release_date'),t.completed_at)) AS first_at
    FROM processing_tasks t LEFT JOIN processing_tasks p ON p.id=json_extract(t.recipe_json,'$.prepared_id')
    WHERE t.generation_id=? AND t.kind='release_publish' AND t.status='done'
    AND COALESCE(json_extract(t.telemetry_json,'$.phase'),'')<>'imported'"""


def release_day(value):
    if not isinstance(value, str):
        return None
    try:
        if len(value) == 10:
            return date.fromisoformat(value).isoformat()
        stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
        return stamp.astimezone(timezone.utc).date().isoformat() if stamp.tzinfo else stamp.date().isoformat()
    except ValueError:
        return None


def historical_release_dates():
    try:
        from ._release_dates import DATES
        return DATES
    except ImportError:
        path = Path(__file__).resolve().parents[2] / '_96_website/_data/release-dates.json'
        return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}


def retain_release_date(track, *previous, recorded_at=(), first_publish_at=None):
    """Keep the earliest recorded publication day through edits and room changes."""
    history = historical_release_dates()
    candidates = list(recorded_at)
    for item in (track, *previous):
        if item:
            candidates.extend((item.get('release_date'), history.get(item.get('id')), history.get(item.get('legacy_id'))))
    known = min((day for value in candidates if (day := release_day(value))), default=None)
    original = known or release_day(first_publish_at)
    if original:
        track['release_date'] = original
    else:
        track.pop('release_date', None)
    return original


def release_genre(meta):
    """The release and its Studio lyric preview use the same genre treatment."""
    from _gbr_genre_roots import canonical_root
    root=canonical_root(str(meta.get('cluster') or 'Unclassified'))
    return {'cluster':root,'parent_genre':root,
            'child_genre':str(meta.get('subgroup') or meta.get('style') or meta.get('style_primary') or 'Unspecified'),
            'parent_colour':'#a89069','child_colour':'#c4aa82','taxonomy_order':10000}


def display_title(value):
    title = ' '.join(unicodedata.normalize('NFC', str(value or '')).split())
    if title.islower():
        title = re.sub(r"(?<![\w'’])[^\W\d_]", lambda letter: letter[0].upper(), title)
    return title


def destination(visibility='public'):
    if not isinstance(visibility,str) or not re.fullmatch(r'[a-z][a-z0-9-]{0,63}',visibility):raise ValueError('Choose a valid room')
    if visibility not in {'public','hidden'}:return ('gbr/v2/rooms/'+visibility+'/catalogue.json','gbr-room-releases-v1')
    return (HIDDEN_POINTER, 'gbr-hidden-releases-v1') if visibility == 'hidden' else (POINTER, 'gbr-public-releases-v1')


def release_url(settings, track, visibility='public'):
    page='' if visibility=='public' else 'easter.html' if visibility=='easter' else 'hidden.html'
    return settings['website_url'].rstrip('/')+'/'+page+'?'+('room='+visibility+'&' if visibility not in {'public','hidden','easter'} else '')+'s='+track['shareToken']


def read_catalogue(store, visibility='public'):
    pointer, format_name=destination(visibility)
    raw,etag=store.read(pointer)
    data=json.loads(raw) if raw else {'format':format_name,'tracks':[]}
    if data.get('format')!=format_name or not isinstance(data.get('tracks'),list) or not isinstance(data.get('withdrawn',[]),list):
        raise ValueError('Unknown release catalogue format; retained it')
    ids=[t.get('id') for t in data['tracks'] if isinstance(t,dict)]
    if len(ids)!=len(data['tracks']) or any(not isinstance(i,str) for i in ids) or len(set(ids))!=len(ids):
        raise ValueError('Invalid release catalogue; retained it')
    return data,etag


def write_catalogue(store, data, etag, visibility='public'):
    from .publishing import encoded
    pointer,_=destination(visibility);raw=encoded(data)
    snapshot=pointer.rsplit('/',1)[0]+'/catalogues/'+hashlib.sha256(raw).hexdigest()+'.json'
    try:store.compare_put(snapshot,raw,immutable=True)
    except Exception:
        saved,_=store.read(snapshot)
        if saved!=raw:raise
    store.compare_put(pointer,raw,etag=etag)


def remove_other(store, track, visibility, replace_release_id=None,placements=None):
    """Remove the old placement before exposing a new one; retry fills any gap."""
    from .service import now
    for other in placements or ('public','hidden'):
        if other!=visibility:_remove_placement(store,track,other,replace_release_id)


def _remove_placement(store,track,other,replace_release_id):
    from .service import now
    data,etag=read_catalogue(store,other)
    present=next((t for t in data['tracks'] if t['id']==track['id']),None)
    # Hidden placement also suppresses an older entry in the saved main catalogue.
    if not present and (other not in {'public','easter'} or track['id'] in data.get('withdrawn',[])):return
    if present and present.get('release_id') not in {None,track['release_id'],replace_release_id}:
        raise ValueError('A newer release replaced this preview; use that release instead')
    data['tracks']=[t for t in data['tracks'] if t['id']!=track['id']]
    data['withdrawn']=list(dict.fromkeys([*data.get('withdrawn',[]),track['id']]))
    data['generated_at']=now()
    write_catalogue(store,data,etag,other)


def share_token(track_id, version):
    value=1469598103934665603
    for character in f'm:{track_id}:{version}':value=((value^ord(character))*1099511628211)&((1<<64)-1)
    alphabet='0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ';result=''
    while value:value,digit=divmod(value,62);result=alphabet[digit]+result
    return (result or '0').zfill(8)[-8:]


def update_preview_point(catalogue,track_ids,value):
    """Patch a single public catalogue row without changing media references."""
    import math

    matches=[track for track in catalogue.get('tracks',[]) if track.get('id') in track_ids or track.get('release_id') in track_ids]
    if len(matches)!=1:raise ValueError('Find exactly one published recording before saving its point of interest')
    track=matches[0];length=track.get('duration')
    if type(value) not in (int,float) or not math.isfinite(value) or value<0:
        raise ValueError('Enter a valid point of interest in seconds')
    if isinstance(length,(int,float)) and length>0 and value>=length:
        raise ValueError('The point of interest must precede the end of the published recording')
    track['poi']=round(value,3)
    return track
