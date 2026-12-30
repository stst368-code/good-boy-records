"""Studio accounts and server-side access to the takes shared on each track."""
import json
import re

from fastapi import HTTPException


PERMISSIONS = ('review', 'flag', 'prepare', 'generate', 'publish', 'edit_published')
PROJECT_READ = frozenset({'song-project', 'track-censorship', 'waveform', 'yaml', 'editorial',
                          'render-advice', 'alignment-review', 'release-metadata'})
PROJECT_WRITE = frozenset({'song-project', 'track-censorship', 'jobs', 'artwork', 'artwork/import',
                           'alignment-preview', 'cleanup-previews'})
PREPARATION_READ = frozenset({'/api/preparation/projects', '/api/preparation/effects', '/api/preparation/references',
                              '/api/preparation/processing', '/api/preparation/sounds',
                              '/api/releases/library/settings', '/api/releases/activity', '/api/censorship/runtime'})


def username(value):
    return value.strip().casefold() if isinstance(value, str) and re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_-]{1,39}',value.strip()) else ''


def song_key(value):
    if type(value) not in (str,int) or not re.fullmatch(r'[1-9][0-9]{0,15}',str(value)):
        raise ValueError('Choose a track with a master song ID')
    return str(value)


async def account(studio, name, owner_password=None):
    if name == 'simon':
        return {'username': name, 'display_name': 'Simon', 'role': 'owner', 'enabled': 1,
                'permissions_json': '[]', 'revision': 0, 'password_hash': owner_password}
    if name:
        return await studio.one('''SELECT p.*,a.password_hash FROM gbr_cloud_member_profiles p
            LEFT JOIN gbr_cloud_accounts a USING(username) WHERE p.username=?''',(name,))
    return None


def allowed(profile, permission):
    return profile['role'] in ('owner','studio') or permission in json.loads(profile['permissions_json'])


def public_account(profile):
    return {'signed_in': True, 'username': profile['display_name'], 'login': profile['username'],
            'role': profile['role'], 'permissions': [name for name in PERMISSIONS if allowed(profile,name)]}

def may_listen(profile):
    return any(allowed(profile,permission) for permission in ('review','flag','prepare','publish','edit_published'))


async def shared_take(studio,profile,gid,*,allow_unindexed=False):
    if await studio.one('SELECT 1 FROM gbr_cloud_research_results WHERE generation_id=?',(gid,)):
        raise HTTPException(404,'Use Research Review for this recording')
    name=profile['username']
    scope='' if profile['role'] in ('owner','studio') else '''AND t.shared=1 AND EXISTS(
        SELECT 1 FROM gbr_cloud_member_tracks m WHERE m.username=? AND m.song_key=t.song_key)'''
    row=await studio.one('''SELECT t.*,coalesce(p.status,'not_selected') AS status FROM gbr_cloud_review_takes t
        LEFT JOIN publishing_selection p USING(generation_id) WHERE t.generation_id=? '''+scope,
        (gid,name) if scope else (gid,))
    if not row and allow_unindexed and not scope:
        row=await studio.one('SELECT id generation_id FROM generations WHERE id=?',(gid,))
    if not row:raise HTTPException(404,'Take is unavailable')
    return row


def may_prepare(profile,take):
    return allowed(profile,'edit_published') if take['status']=='published' else allowed(profile,'prepare')


async def scoped_access(studio,request):
    """A scoped session starts with no access to existing Studio routes."""
    path,method=request.url.path,request.method
    profile=request.state.profile
    read=method in ('GET','HEAD')
    if path.startswith(('/api/collaboration/','/api/cloud-generation/')) or path in {'/api/cloud/session','/api/cloud/logout'}:
        return
    can_use_preparation=any(allowed(profile,p) for p in ('prepare','publish','edit_published'))
    if can_use_preparation and (read and path in PREPARATION_READ or method=='POST' and path in {
        '/api/preparation/sync','/api/preparation/processing/resume'}):
        return
    parts=path.split('/')
    if len(parts)>=6 and parts[2:4]==['preparation','projects']:
        take=await shared_take(studio,profile,parts[4])
        suffix='/'.join(parts[5:])
        if read and can_use_preparation and suffix in PROJECT_READ:
            return
        if method=='POST' and may_prepare(profile,take) and suffix in PROJECT_WRITE:
            return
    if len(parts)==5 and parts[2:4]==['preparation','audio'] and read:
        if may_listen(profile):
            await shared_take(studio,profile,parts[4])
            if can_use_preparation or not request.query_params.get('artifact'):return
    if len(parts)==5 and parts[2:4]==['preparation','artifacts'] and read and can_use_preparation:
        asset=await studio.one('SELECT generation_id FROM gbr_cloud_assets WHERE id=?',(parts[4],))
        await shared_take(studio,profile,asset['generation_id'] if asset else None)
        return
    if len(parts)==6 and parts[2:4]==['preparation','sounds'] and parts[5]=='audio' and read and can_use_preparation:
        gid=request.query_params.get('recording')
        await shared_take(studio,profile,gid)
        project=await studio.project(gid)
        if parts[4] in {entry['clip_id'] for entry in project['project']['sounds']}:return
    if len(parts)==6 and parts[2:4]==['releases','projects']:
        take=await shared_take(studio,profile,parts[4])
        if parts[5]=='display-name' and (read and can_use_preparation or method=='POST' and may_prepare(profile,take)):
            return
        if parts[5]=='finish' and method=='POST' and take['status']=='selected' and allowed(profile,'publish'):
            return
    if len(parts)==7 and parts[2:5]==['releases','library','recordings'] and parts[6] in ('prepare','poi') and method=='POST':
        take=await shared_take(studio,profile,parts[5])
        if take['status']=='published' and allowed(profile,'edit_published'):
            return
    if len(parts)==6 and method=='POST' and (
        tuple(parts[2:4]) in {('preparation','tasks'),('releases','activity')} and parts[5]=='retry'
        or parts[2:4]==['cloud','tasks'] and parts[5] in ('start','defer','cancel')
    ):
        job=await studio.one('SELECT generation_id,kind FROM processing_tasks WHERE id=?',(parts[4],))
        take=await shared_take(studio,profile,job['generation_id'] if job else None)
        if job['kind']=='release_prepare':
            permission='edit_published' if take['status']=='published' else 'publish'
            if allowed(profile,permission) and take['status'] in ('selected','published'):return
        elif may_prepare(profile,take):return
    raise HTTPException(403,'This account does not have access to that Studio action')

