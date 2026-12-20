"""Reconstruct catalogue identities from immutable, recording-specific authoring sources."""
import json
import unicodedata
from datetime import datetime, timezone
from .codec import get_json, sha
from .hosted_inputs import save_input
from .hosted_writing import stored, folder, import_desktop
from .catalogue_management import caption_index, refresh_public
from .recording_settings import recording_settings
from _gbr_genre_roots import canonical_root
from _gbr_writing.caption_components import catalogue as root_catalogue


def title_key(title):
    return ''.join(c for c in unicodedata.normalize('NFKC',str(title or '')).casefold() if c.isalnum())


def lyric_key(text):
    return '\n'.join(line.rstrip() for line in text.replace('\r\n','\n').replace('\r','\n').split('\n')).strip('\n')


def historical_date(value):
    try:
        date=datetime.fromisoformat(str(value).replace('Z','+00:00'))
        return date if date.tzinfo else date.replace(tzinfo=timezone.utc)
    except (ValueError,TypeError):
        return None


async def recover(s,gid,editor):
    if not isinstance(gid,str) or not gid:raise ValueError('Choose a recording')
    identity=await s.one('SELECT * FROM gbr_catalogue_recordings WHERE generation_id=?',(gid,))
    if not identity:raise ValueError('Recording unavailable')
    source=await recording_settings(s,gid)
    date=historical_date(source['generated_at'])
    changes=[];issues=[];variant=None;cid=None;parent=identity['song_key']
    if not identity['parent_exists']:
        parents=await s.db.all('SELECT song_id,title FROM catalogue_songs')
        matches=[p for p in parents if title_key(p['title']) and title_key(p['title'])==title_key(source['title'])]
        if len(matches)==1:
            parent=matches[0]['song_id'];changes.append('parent')
        else:
            parent=None;issues.append('Parent title missing or ambiguous')
    if parent and (not identity['variant_exists'] or 'parent' in changes):
        lyrics=source.get('lyrics')
        if not isinstance(lyrics,str) or not lyrics.strip():
            issues.append('Recorded lyrics unavailable')
        else:
            refs=await s.db.all("""SELECT i.variant_key,r.payload_key FROM gbr_cloud_writing_inputs i
                JOIN gbr_cloud_writing_revisions r ON r.input_id=i.id WHERE i.song_key=?""",(parent,))
            matches=set();complete=True
            for ref in refs:
                try:
                    existing=(await get_json(s.bucket,json.loads(ref['payload_key'])))['metadata'].get('lyrics')
                    if isinstance(existing,str) and lyric_key(existing)==lyric_key(lyrics):matches.add(ref['variant_key'])
                except (KeyError,ValueError,OSError):
                    complete=False
            if len(matches)==1:
                variant=next(iter(matches))
            elif len(matches)>1 or not complete:
                issues.append('Existing lyric variants ambiguous or unreadable')
            elif not date:
                issues.append('Original generation date unavailable')
            else:
                existing=await s.one('SELECT title FROM catalogue_songs WHERE song_id=?',(parent,))
                number=await s.one("""SELECT coalesce(max(CAST(variant_id AS INTEGER)),0)+1 n
                   FROM catalogue_variants WHERE song_id=?""",(parent,))
                # Never overwrite an existing variant. Numbering follows the chronological recovery pass.
                variant=str(number['n'])
                saved=await save_input(s,{'song_id':parent,'variant_id':variant,'title':existing['title'],
                    'lyrics':lyrics,'language':source.get('language') or 'en','caption':'',
                    'version_note':'Recovered from original generation '+gid,
                    'desktop_saved_at':date.isoformat()},editor,seed=True)
                if saved.get('seed_state')=='historical':
                    variant=None;issues.append('Variant changed concurrently; retry')
                else:changes.append('created lyric variant')
            if variant:changes.append('variant')
    state,_=await stored(s)
    captions,index=caption_index(state)
    valid_roots=set(root_catalogue(folder(state)[0]))
    current=captions.get(identity['caption_id'])
    if not current or canonical_root(current['cluster']) not in valid_roots:
        caption=source.get('caption') or ''
        root=canonical_root(source.get('cluster') or '')
        if not caption.strip():issues.append('Recorded caption unavailable')
        else:
            key=sha(' '.join(caption.split()).encode())
            matches=index.get(key,set())
            if len(matches)==1 and canonical_root(captions[next(iter(matches))]['cluster']) in valid_roots:
                cid=next(iter(matches))
            elif len(matches)>1:
                issues.append('Identical caption has multiple catalogue matches')
            elif current:
                issues.append('Existing caption root requires review')
            elif root not in valid_roots or not date:
                issues.append('Recorded caption root or date unavailable')
            else:
                cid='recovered-'+sha((root+'\0'+caption).encode())[:32]
                style=source.get('style') or root
                await import_desktop(s,{'id':cid,'root':root,'style':style,'version':style,
                    'revision':sha(caption.encode()),'caption':caption,'saved_at':date.timestamp(),
                    'note':'Recovered from original generation '+gid,'head':True})
                changes.append('created caption')
            if cid:changes.append('caption')
    statements=[]
    if 'parent' in changes:
        statements.append(('UPDATE gbr_cloud_review_takes SET song_key=?,shared=0 WHERE generation_id=?',(parent,gid)))
        if not variant:variant='__unassigned__'
    if variant or cid:
        statements.append(("""INSERT INTO gbr_catalogue_recording_assignments(generation_id,variant_key,caption_id) VALUES(?,?,?)
            ON CONFLICT(generation_id) DO UPDATE SET variant_key=coalesce(excluded.variant_key,variant_key),caption_id=coalesce(excluded.caption_id,caption_id)""",(gid,variant,cid)))
    if cid:
        state,_=await stored(s)
        from .hosted_writing import document
        meta=document(state,cid)['metadata']
        statements.append(('INSERT OR IGNORE INTO gbr_catalogue_caption_identity VALUES(?,?,?,?)',(cid,meta['cluster'],meta['style'],meta['version'])))
    if statements:
        await s.db.batch(statements)
        if await s.one("SELECT 1 FROM publishing_selection WHERE generation_id=? AND status='published'",(gid,)):
            result=await refresh_public(s,ids={gid})
            if result.get('publication_warning'):issues.append(result['publication_warning'])
    return {'generation_id':gid,'changes':changes,'issues':issues}
