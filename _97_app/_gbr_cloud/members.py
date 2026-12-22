"""Owner-managed Studio accounts with single-use password setup links."""
import json
import secrets
import time

from fastapi import APIRouter, HTTPException, Request

from .access import PERMISSIONS, account, song_key, username
from .auth import account_password_hash
from .codec import canonical, sha
from .core import Conflict


async def issue_invite(studio,name,seconds=86400):
    member=await account(studio,name)
    if not member or not member['enabled'] or member['role']=='owner':
        raise ValueError('Enable this team account before inviting it')
    code=secrets.token_urlsafe(24)
    await studio.db.batch([('''INSERT INTO gbr_cloud_account_invites VALUES(?,?,?)
        ON CONFLICT(username) DO UPDATE SET code_sha256=excluded.code_sha256,expires=excluded.expires''',
        (name,sha(code.encode()),time.time()+seconds))])
    return {'login':name,'code':code,'expires_in':seconds}


async def setup(studio,value):
    name=username(value.get('username','alex'))
    code,password=value.get('code'),value.get('password')
    if not isinstance(password,str) or not 12<=len(password)<=512:raise ValueError('Use a password of 12–512 characters')
    if not isinstance(code,str) or len(code)!=32 or not name or name=='simon':
        raise HTTPException(403,'Invalid or expired setup code')
    code_hash=sha(code.encode())
    match='''SELECT 1 FROM gbr_cloud_account_invites i JOIN gbr_cloud_member_profiles p USING(username)
             WHERE i.username=? AND i.code_sha256=? AND i.expires>? AND p.enabled=1'''
    if not await studio.one(match,(name,code_hash,time.time())):raise HTTPException(403,'Invalid or expired setup code')
    hashed=await account_password_hash(password)
    try:
        await studio.db.batch([('INSERT INTO gbr_cloud_guards SELECT CASE WHEN EXISTS('+match+') THEN 1 ELSE 0 END',
            (name,code_hash,time.time())),
            ('''INSERT INTO gbr_cloud_accounts VALUES(?,?) ON CONFLICT(username) DO UPDATE SET password_hash=excluded.password_hash''',(name,hashed)),
            ('DELETE FROM gbr_cloud_account_invites WHERE username=?',(name,)),('DELETE FROM gbr_cloud_guards',())])
    except Exception as error:
        if 'CHECK constraint' in str(error):raise HTTPException(403,'Invalid or expired setup code') from error
        raise
    return {'username':(await account(studio,name))['display_name'],'login':name,'configured':True}


async def desktop_inputs(studio):
    host=await studio.one('''SELECT h.snapshot_json,h.last_seen,c.inputs_json FROM gbr_desktop_host h
        JOIN gbr_cloud_devices d ON d.id=h.device_id
        LEFT JOIN gbr_desktop_catalogue c ON c.device_id=h.device_id WHERE h.slot=1 AND d.revoked=0''')
    if not host:return [],False
    inputs=json.loads(host['inputs_json']) if host['inputs_json'] is not None else json.loads(host['snapshot_json']).get('inputs',[])
    return inputs,host['last_seen']>time.time()-20


def router(studio,body):
    routes=APIRouter(prefix='/api/cloud/admin')

    @routes.get('/users')
    async def users(request:Request):
        s=studio(request)
        rows=await s.db.all('''SELECT p.*,a.username IS NOT NULL AS has_password FROM gbr_cloud_member_profiles p
            LEFT JOIN gbr_cloud_accounts a USING(username) ORDER BY p.display_name COLLATE NOCASE,p.username''')
        tracks=await s.db.all('SELECT username,song_key FROM gbr_cloud_member_tracks ORDER BY song_key')
        for row in rows:
            row['permissions']=json.loads(row.pop('permissions_json'))
            row['tracks']=[track['song_key'] for track in tracks if track['username']==row['username']]
        titles={row['song_key']:row['title'] for row in await s.db.all('''SELECT DISTINCT t.song_key,s.title
            FROM gbr_cloud_review_takes t JOIN generations g ON g.id=t.generation_id JOIN songs s ON s.id=g.song_id
            WHERE t.song_key NOT GLOB 'local-*' UNION SELECT song_key,title FROM gbr_cloud_writing_inputs WHERE song_key<>'__gbr_bench__' ''')}
        inputs,_=await desktop_inputs(s)
        for entry in inputs:
            if entry.get('song_key'):
                titles.setdefault(entry['song_key'],entry['title'])
        return {'users':rows,'tracks':[{'id':key,'title':title} for key,title in sorted(titles.items(),key=lambda pair:pair[1].casefold())]}

    @routes.post('/users')
    async def save(request:Request):
        s=studio(request);value=await body(request,16*1024)
        name=username(value.get('username'))
        display=value.get('display_name','')
        role,enabled,revision=value.get('role','scoped'),value.get('enabled',True),value.get('revision')
        if not name or name=='simon':raise ValueError('Use an account name of 2–40 letters, numbers, dashes or underscores')
        if not isinstance(display,str) or not 1<=len(display.strip())<=80:raise ValueError('Enter a display name of 1–80 characters')
        if role not in ('scoped','studio') or type(enabled) is not bool or (revision is not None and type(revision) is not int):
            raise ValueError('Invalid account settings')
        permissions=value.get('permissions',[]);tracks=value.get('tracks',[])
        if not isinstance(permissions,list) or any(p not in PERMISSIONS for p in permissions):
            raise ValueError('Choose valid Studio permissions')
        if not isinstance(tracks,list) or len(tracks)>1000:raise ValueError('Choose up to 1,000 tracks')
        tracks=list(dict.fromkeys(song_key(key) for key in tracks))
        permissions=[p for p in PERMISSIONS if p in permissions] if role=='scoped' else []
        # Track permissions and the revision used to revoke cookies move together.
        try:
            await s.db.batch([('''INSERT INTO gbr_cloud_guards SELECT CASE WHEN
                (SELECT revision FROM gbr_cloud_member_profiles WHERE username=?) IS ? THEN 1 ELSE 0 END''',(name,revision)),
                ('''INSERT INTO gbr_cloud_member_profiles VALUES(?,?,?,?,?,1) ON CONFLICT(username) DO UPDATE SET
                    display_name=excluded.display_name,role=excluded.role,enabled=excluded.enabled,
                    permissions_json=excluded.permissions_json,revision=gbr_cloud_member_profiles.revision+1''',
                 (name,display.strip(),role,int(enabled),canonical(permissions))),
                ('DELETE FROM gbr_cloud_member_tracks WHERE username=?',(name,)),
                ('''INSERT INTO gbr_cloud_member_tracks(username,song_key) SELECT ?,value FROM json_each(?)''',(name,canonical(tracks))),
                ('DELETE FROM gbr_cloud_account_invites WHERE username=? AND ?=0',(name,int(enabled))),
                ('DELETE FROM gbr_cloud_guards',())])
        except Exception as error:
            if 'CHECK constraint' in str(error):raise Conflict('This account changed elsewhere. Reload Team before saving.') from error
            raise
        return {'login':name,'saved':True}

    @routes.post('/users/{name}/invite')
    async def invite(name:str,request:Request):
        return await issue_invite(studio(request),username(name))

    return routes
