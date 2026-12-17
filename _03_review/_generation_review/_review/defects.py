"""An optional, per-take listening pass with source-time markers."""
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt
from .reviewers import Conflict
from .util import now


class Marker(BaseModel):
    model_config=ConfigDict(extra='forbid')
    id:str=Field(pattern=r'^[0-9a-f]{32}$')
    seconds:float=Field(ge=0,allow_inf_nan=False)
    category:Literal['glitch','inconsistency','invented_lyrics','breakdown']


class Assessment(BaseModel):
    model_config=ConfigDict(extra='forbid')
    revision:StrictInt=Field(ge=0)
    completed:StrictBool
    markers:list[Marker]=Field(max_length=500)


def install(db):
    db.execute('''CREATE TABLE IF NOT EXISTS review_defects (
        generation_id TEXT NOT NULL REFERENCES generations(id), reviewer_id TEXT NOT NULL REFERENCES reviewers(id),
        revision INTEGER NOT NULL, completed INTEGER NOT NULL CHECK(completed IN (0,1)),
        markers_json TEXT NOT NULL, updated_at TEXT NOT NULL, PRIMARY KEY(generation_id,reviewer_id))''')


def get(db,gid,reviewer):
    row=db.one('SELECT revision,completed,markers_json FROM review_defects WHERE generation_id=? AND reviewer_id=?',(gid,reviewer))
    return {'revision':row['revision'],'completed':bool(row['completed']),'markers':json.loads(row['markers_json'])} if row else {
        'revision':0,'completed':False,'markers':[]}


def save(db,gid,reviewer,assessment):
    duration=db.one('SELECT a.duration FROM generations g JOIN audio a ON a.id=g.audio_id WHERE g.id=?',(gid,))
    if not duration:raise KeyError('Recording not found')
    markers=[marker.model_dump() for marker in sorted(assessment.markers,key=lambda marker:marker.seconds)]
    if len({m['id'] for m in markers})!=len(markers) or any(m['seconds']>duration['duration']+.001 for m in markers):
        raise ValueError('Markers must be unique and fall inside the recording')
    with db.transaction() as connection:
        row=connection.execute('SELECT revision FROM review_defects WHERE generation_id=? AND reviewer_id=?',(gid,reviewer)).fetchone()
        if (row['revision'] if row else 0)!=assessment.revision:
            raise Conflict('This enhanced review changed in another window. Reopen it to load the newest markers.')
        connection.execute('''INSERT INTO review_defects VALUES(?,?,?,?,?,?) ON CONFLICT(generation_id,reviewer_id) DO UPDATE SET
            revision=excluded.revision,completed=excluded.completed,markers_json=excluded.markers_json,updated_at=excluded.updated_at''',
            (gid,reviewer,assessment.revision+1,int(assessment.completed),json.dumps(markers),now()))
    return {'revision':assessment.revision+1,'completed':assessment.completed,'markers':markers}
