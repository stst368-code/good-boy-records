"""Exercise actual patched Research/ingest method bodies against SQLite fixtures.

This is a contract test, not the full FastAPI suite. Uses copied source and a
schema-only export; never connects to D1 or R2. External services use fixtures.
"""
import argparse
import ast
import asyncio
import base64
from collections import defaultdict
import hashlib
import json
import math
from pathlib import Path, PureWindowsPath
import re
import sqlite3
import sys
import time
import types
import unittest

from build_release import stage_sql, activation_statements, rollback_statements
from consolidation_overlay import apply_overlay, load_active_overlays, recorded_gpu
from ingest_fields import enrich_record, missing_field_fill
from cache_invalidation import statements as cache_statements

A="a"*64
B="b"*64
Y="c"*64
H="d"*64
T="2026-12-28T00:00:00+00:00"
CHECKOUT=None
SCHEMA=None
TRIGGERS=None

def canonical(v):return json.dumps(v,sort_keys=True,separators=(",",":"))
def sha(v):return hashlib.sha256(v).hexdigest()
def now():return T
def run(coro):return asyncio.run(coro)

class Conflict(Exception):pass

class DB:
    def __init__(self):
        self.conn=sqlite3.connect(":memory:")
        self.conn.row_factory=sqlite3.Row
        for tab in SCHEMA:
            if tab["name"]!="sqlite_sequence":self.conn.execute(tab["sql"])
        self.conn.execute("CREATE VIEW latest_reviewer_reviews AS SELECT * FROM reviews")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.queries=[]
    async def all(self,sql,args=()):
        self.queries.append(sql)
        return [dict(v) for v in self.conn.execute(sql,args)]
    async def batch(self,statements):
        with self.conn:
            for sql,args in statements:self.conn.execute(sql,args)
    def insert(self,table,**fields):
        self.conn.execute("INSERT INTO "+table+"("+",".join(fields)+") VALUES("+",".join("?" for _ in fields)+")",tuple(fields.values()))

class Bucket:
    def __init__(self):self.files={};self.reads=0;self.writes=0
    async def read(self,*args):self.reads+=1;raise AssertionError("Unexpected object fetch")

def fixture():
    db=DB()
    db.insert("songs",id="song",title="Fixture",genre="Test")
    db.insert("gbr_cloud_objects",sha256=H,key="test",size_bytes=100,mime="audio/flac",verified_at=T)
    for aid,gids in [(A,("g1","g2")),(B,("g3",))]:
        db.insert("audio",id=aid,pcm_sha256=aid,duration=45,sample_rate=44100,channels=2,created_at=T)
        for gid in gids:
            db.insert("generations",id=gid,audio_id=aid,song_id="song",metadata_key=gid,generation_timestamp=T,original_filename=gid+".flac",original_directory="fixture",created_at=T)
            db.insert("generation_metadata",generation_id=gid,yaml_sha256=Y,parsed_json="{}",embedded_json="{}",metadata_status="valid",dit="fp32")
            db.insert("gbr_cloud_projects",generation_id=gid,source_sha256=H,source_asset="fixture",source_json="{}",manifest_key=canonical({"key":"fixture"}),updated_at=T)
            db.insert("publishing_selection",generation_id=gid,status="not_selected",updated_at=T)
    db.insert("reviewers",id="r",display_name="Fixture",name_key="fixture",created_at=T)
    db.insert("reviews",id="review",generation_id="g1",audio_id=A,audio_quality=4,composition=5,consistency=3,realism=4,average=4,bucket=4,created_at=T,mode="test",revision=1,session_id="fixture",listening_json="{}",reviewer_id="r")
    db.insert("processing_tasks",id="hidden",generation_id="g2",kind="release_prepare",status="done",fingerprint="x",recipe_json=canonical({"release_options":{"visibility":"hidden"}}),input_sha256=H,created_at=T)
    db.conn.commit()
    return db

def extract(path,names,namespace):
    tree=ast.parse(path.read_text(encoding="utf-8"))
    nodes=[]
    for node in tree.body:
        if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)) and node.name in names:nodes.append(node)
        elif isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id in names for t in node.targets):nodes.append(node)
    # Class methods are executed unbound against a fixture Studio object.
    nodes.extend(node for cls in tree.body if isinstance(cls,ast.ClassDef) for node in cls.body if isinstance(node,ast.AsyncFunctionDef) and node.name in names)
    exec(compile(ast.Module(body=nodes,type_ignores=[]),str(path),"exec"),namespace)
    return namespace

def research_ns(path):
    names=set("METRICS PARAMETERS ANALYSIS_FIELDS RESOURCE_FIELDS PAGE RUNPOD_RATES PROJECTION_TTL PROJECTION_MAX_BYTES PROJECTION_BATCH PROJECTION_ROWS obj caption_source number mean maximum pod_hourly pod_cost bucket hydrate_fields safe_checkpoint components project cached_private_projection".split())
    ns=dict(json=json,math=math,re=re,time=time,defaultdict=defaultdict,PureWindowsPath=PureWindowsPath,canonical=canonical,sha=sha,now=now,STYLE_SOURCES={},MAX_JSON=1000,rank_history=lambda *a,**k:{},apply_overlay=apply_overlay,load_active_overlays=load_active_overlays,recorded_gpu=recorded_gpu)
    return extract(path,names,ns)

def candidate(aid,ids):
    return dict(audio_id=aid,members=[[gid,Y,H] for gid in sorted(ids)],
                canonical={gid:ids[0] for gid in ids},gpu_name="a40",gpu_provenance="inferred_candidate",
                parameters={ids[0]:{"encoder_seed":{"value":"18446744073709551615","source":"verified_yaml"}}})

class RuntimeContract(unittest.TestCase):
    def test_private_research_cache_and_public_visibility(self):
        db=fixture();studio=types.SimpleNamespace(db=db,bucket=Bucket(),public=None)
        ns=research_ns(CHECKOUT/"research.py")
        project=ns["project"];cached=ns["cached_private_projection"]
        before=run(cached(studio,audio_ids=[A,B]))["generations"]
        self.assertEqual(before[0]["generation_id"],"g1") # latest review, not newest alias
        self.assertTrue(before[0]["hidden"])
        public_before=run(project(studio,audio_ids=[A,B]))[0]["generations"]
        self.assertEqual([x["id"] for x in public_before],[B])
        staged=[(A,canonical(candidate(A,["g1","g2"]))),(B,canonical(candidate(B,["g3"])))]
        db.conn.executescript("".join(stage_sql("fixture",staged)))
        inactive=run(cached(studio,audio_ids=[A,B],force=True))["generations"]
        self.assertEqual(before,inactive)
        run(db.batch(activation_statements("fixture",2)))
        active=run(cached(studio,audio_ids=[A,B]))["generations"]
        self.assertEqual(active[0]["gpu_name"],"a40")
        self.assertEqual(active[0]["gpu_provenance"],"inferred_candidate")
        self.assertEqual(active[0]["encoder_seed"],"18446744073709551615")
        for field in ("generation_id","generation_ids","review_count","current_reviews","quality_score","hidden","attempts","published"):
            self.assertEqual(active[0][field],before[0][field])
        count=len(db.queries)
        self.assertEqual(run(cached(studio,audio_ids=[A,B]))["generations"],active)
        warm=db.queries[count:]
        self.assertFalse(any("consolidation_rows" in q or "source_hashes" in q for q in warm))
        self.assertEqual(run(project(studio,audio_ids=[A,B]))[0]["generations"],public_before)
        db.conn.execute("UPDATE generation_metadata SET hardware=? WHERE generation_id='g2'",('{"gpu_name":"NVIDIA L4"}',))
        db.conn.commit()
        conflict=run(cached(studio,audio_ids=[A,B],force=True))["generations"]
        self.assertIsNone(conflict[0]["gpu_name"])
        self.assertEqual(conflict[0]["gpu_provenance"],"conflict_hold")
        db.conn.execute("UPDATE generation_metadata SET hardware=? WHERE generation_id='g1'",('{"gpu_name":"NVIDIA RTX A6000"}',))
        db.conn.commit()
        recorded=run(cached(studio,audio_ids=[A,B],force=True))["generations"]
        self.assertEqual(recorded[0]["gpu_name"],"NVIDIA RTX A6000")
        db.conn.execute("UPDATE generation_metadata SET hardware=NULL WHERE generation_id IN ('g1','g2')")
        db.conn.execute("UPDATE generation_metadata SET yaml_sha256='changed' WHERE generation_id='g1'")
        db.conn.commit()
        stale=run(cached(studio,audio_ids=[A,B],force=True))["generations"]
        self.assertIsNone(stale[0]["gpu_name"])
        self.assertEqual(stale[1]["gpu_name"],"a40")
        run(db.batch(rollback_statements("fixture")))
        rolled=run(cached(studio,audio_ids=[A,B]))["generations"]
        self.assertIsNone(rolled[1]["gpu_name"])
        self.assertEqual(rolled[0]["current_reviews"],before[0]["current_reviews"])
        self.assertEqual(studio.bucket.reads,0)
        self.assertEqual(db.conn.execute("SELECT count(*) FROM generations").fetchone()[0],3)

    def test_warm_cache_invalidates_on_original_source_changes(self):
        db=fixture();studio=types.SimpleNamespace(db=db,bucket=Bucket(),public=None)
        cached=research_ns(CHECKOUT/"research.py")["cached_private_projection"]
        if TRIGGERS is None:
            self.skipTest("Supply the read-only live Research trigger export")
        for tr in TRIGGERS:
            if tr["name"].startswith("gbr_research_"):
                db.conn.execute(tr["sql"])
        staged=[(A,canonical(candidate(A,["g1","g2"]))),
                (B,canonical(candidate(B,["g3"])))]
        db.conn.executescript("".join(stage_sql("fixture",staged)))
        for sql in cache_statements():db.conn.execute(sql)
        db.conn.commit()
        def rows():return run(cached(studio,audio_ids=[A,B]))["generations"]
        def seq():return db.conn.execute("SELECT coalesce(max(seq),0) FROM gbr_research_changes").fetchone()[0]
        def archive(gid,digest):
            db.insert("gbr_recording_archives",generation_id=gid,original_sha256=digest,
                      original_size=100,mime="audio/flac",object_sha256=H,
                      encoding="original",manifest_key="fixture",archived_at=T)
            db.conn.commit()
        # Inactive package does not introduce an additional invalidation.
        initial=seq()
        archive("g1",H);self.assertEqual(seq(),initial)
        run(db.batch(activation_statements("fixture",2)))
        self.assertEqual(rows()[0]["gpu_name"],"a40")
        seq_before=seq()
        db.conn.execute("UPDATE gbr_recording_archives SET original_sha256=? WHERE generation_id='g1'",("e"*64,))
        db.conn.commit()
        self.assertGreater(seq(),seq_before)
        self.assertIsNone(rows()[0]["gpu_name"])
        self.assertEqual(rows()[1]["gpu_name"],"a40")
        # No-op update must not invalidate a warm cache.
        seq_before=seq()
        db.conn.execute("UPDATE gbr_recording_archives SET original_sha256=original_sha256 WHERE generation_id='g1'")
        db.conn.commit()
        self.assertEqual(seq(),seq_before)
        db.conn.execute("DELETE FROM gbr_recording_archives WHERE generation_id='g1'")
        db.conn.commit()
        self.assertEqual(rows()[0]["gpu_name"],"a40")
        # Hash-only project update did not invalidate under the old trigger.
        db.conn.execute("UPDATE gbr_cloud_projects SET source_sha256=? WHERE generation_id='g2'",("f"*64,))
        db.conn.commit()
        self.assertIsNone(rows()[0]["gpu_name"])
        self.assertEqual(rows()[1]["gpu_name"],"a40")
        db.conn.execute("UPDATE gbr_cloud_projects SET source_sha256=? WHERE generation_id='g2'",(H,))
        db.conn.commit()
        self.assertEqual(rows()[0]["gpu_name"],"a40")
        # Actual existing generation-metadata trigger invalidates on recorded evidence.
        db.conn.execute("UPDATE generation_metadata SET hardware='L4' WHERE generation_id='g2'")
        db.conn.commit()
        self.assertIsNone(rows()[0]["gpu_name"])
        self.assertEqual(rows()[0]["gpu_provenance"],"conflict_hold")
        run(db.batch(rollback_statements("fixture")))
        self.assertIsNone(rows()[1]["gpu_name"])
        seq_before=seq();archive("g1",H);self.assertEqual(seq(),seq_before)
        self.assertEqual(studio.bucket.reads,0)

    def test_existing_ingest_preserves_metadata_and_rejects_source_change(self):
        db=fixture();bucket=Bucket()
        async def get_json(*args):return {"recording":{}}
        async def put_json(b,value):b.writes+=1;return {"key":"new-fixture"}
        ns=dict(json=json,base64=base64,time=time,now=now,canonical=canonical,Conflict=Conflict,
                get_json=get_json,put_json=put_json,validate=lambda project,*a:project,normalize_genres=lambda x:None)
        # Supply the real candidate helper under the runtime relative import.
        pkg=types.ModuleType("fixture_cloud");pkg.__path__=[]
        mod=types.ModuleType("fixture_cloud.ingest_fields")
        mod.enrich_record=enrich_record;mod.missing_field_fill=missing_field_fill
        sys.modules["fixture_cloud"]=pkg;sys.modules["fixture_cloud.ingest_fields"]=mod
        ns["__package__"]="fixture_cloud"
        ingest=extract(CHECKOUT/"core.py",{"ingest"},ns)["ingest"]
        class Studio:
            async def one(self,sql,args=()):
                rows=await db.all(sql,args);return rows[0] if rows else None
        studio=Studio();studio.db=db;studio.bucket=bucket
        body={"recording":{"generation_id":"g1"},"source":{"sha256":H,"size":100,"duration":45},
              "song":{"project":{"words":[]}},"records":[{"table":"generation_metadata","values":{
                "generation_id":"g1","yaml_sha256":Y,"parsed_json":canonical({"dit":"fp16","hardware":{"gpu_name":"A40"},"encoder_seed":18446744073709551615}),"metadata_status":"valid"}}]}
        wrong={**body,"source":{**body["source"],"sha256":"f"*64}}
        with self.assertRaises(Conflict):run(ingest(studio,wrong,select=False,finish=[("SELECT 1",())]))
        self.assertEqual(bucket.writes,0)
        self.assertIsNone(db.conn.execute("SELECT hardware FROM generation_metadata WHERE generation_id='g1'").fetchone()[0])
        run(ingest(studio,body,select=False,finish=[("SELECT 1",())]))
        record=dict(db.conn.execute("SELECT * FROM generation_metadata WHERE generation_id='g1'").fetchone())
        self.assertEqual(record["dit"],"fp32")
        self.assertEqual(record["encoder_seed"],"18446744073709551615")
        self.assertEqual(json.loads(record["hardware"])["gpu_name"],"A40")
        run(ingest(studio,body,select=False,finish=[("SELECT 1",())]))
        self.assertEqual(dict(db.conn.execute("SELECT * FROM generation_metadata WHERE generation_id='g1'").fetchone()),record)
        self.assertEqual(db.conn.execute("SELECT count(*) FROM generations").fetchone()[0],3)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--checkout",type=Path,required=True)
    p.add_argument("--schema",type=Path,required=True)
    p.add_argument("--triggers",type=Path,help="Optional read-only trigger schema export")
    a=p.parse_args();CHECKOUT=a.checkout;SCHEMA=json.loads(a.schema.read_text())
    TRIGGERS=json.loads(a.triggers.read_text()) if a.triggers else None
    unittest.main(argv=[sys.argv[0]],verbosity=2)
