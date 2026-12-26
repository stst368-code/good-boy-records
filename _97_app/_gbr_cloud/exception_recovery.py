"""Reconstruct catalogue identities from immutable, recording-specific authoring sources."""
import unicodedata
from datetime import datetime, timezone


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
    from .identity_repair import plan, apply
    preview,_=await plan(s,gid)
    result=await apply(s,gid,preview)
    return {'generation_id':gid,'changes':result['actions'],'issues':result['issues']}
