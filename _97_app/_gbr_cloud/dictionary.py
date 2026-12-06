"""Reuse Studio's dictionary operations against one revision-checked D1 pointer."""
from contextlib import contextmanager
import json
import threading

from .codec import canonical,put_json,get_json
from .core import Conflict
from _gbr_preparation.censorship import Dictionary,KEY


class Snapshot:
    def __init__(self,state):self.state=state
    def one(self,sql,args=()):return {'value_json':canonical(self.state)}
    def execute(self,sql,args):self.state=json.loads(args[1])
    @contextmanager
    def transaction(self):yield self


async def load(studio):
    row=await studio.one('SELECT * FROM gbr_cloud_settings WHERE key=?',(KEY,))
    if row:state=await get_json(studio.bucket,json.loads(row['value_key']))
    else:
        old=await studio.hydrate('platform_settings',await studio.one('SELECT rowid __rid,* FROM platform_settings WHERE key=?',(KEY,)))
        state=json.loads(old['value_json']) if old else {'overrides':{},'custom':{}}
    try:from ._bundled_data import BASELINE
    except ImportError:
        from _gbr_censorship import baseline
        BASELINE=baseline()
    instance=Dictionary.__new__(Dictionary)
    instance.db=Snapshot(state);instance.root=None;instance.publisher=None;instance.lock=threading.RLock()
    instance.path=None;instance._base=BASELINE;instance._stamp=None;instance._key=None;instance._cache=None;instance._matcher=None
    return instance,row['revision'] if row else 0


async def mutate(studio,body):
    instance,version=await load(studio)
    result=instance.mutate(body);ref=await put_json(studio.bucket,instance.db.state)
    try:
        await studio.db.batch([('INSERT INTO gbr_cloud_guards SELECT CASE WHEN COALESCE((SELECT revision FROM gbr_cloud_settings WHERE key=?),0)=? THEN 1 ELSE 0 END',(KEY,version)),
                               ('INSERT INTO gbr_cloud_settings VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET revision=excluded.revision,value_key=excluded.value_key',(KEY,version+1,canonical(ref))),
                               ('DELETE FROM gbr_cloud_guards',())])
    except Exception as error:
        if 'CHECK constraint' in str(error):raise Conflict('Dictionary changed elsewhere. Reload before saving') from error
        raise
    return result
