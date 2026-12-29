import asyncio
import json
import sqlite3
import unittest

from build_release import build, stage_sql, activation_statements, rollback_statements
from consolidation_overlay import apply_overlay, load_active_overlays

H="a"*64
Y="b"*64
A="c"*64

def fixture():
    generations=[dict(id=g,audio_id=A,source_sha256=H,yaml_sha256=Y) for g in ("g1","g2")]
    aliases=[dict(generation_id=g,canonical_generation_id="g1",status="exact_candidate") for g in ("g1","g2")]
    research=[dict(audio_id=A,generation_alias_count=2,canonical_identity_count=1,
                   gpu_name="a40",gpu_provenance="inferred_candidate")]
    parameters=[dict(generation_id="g2",audio_id=A,field="encoder_seed",
                     proposed_value="18446744073709551615",source="verified_yaml",status="new_recorded_candidate")]
    return build(generations,aliases,research,parameters)

def row():
    return dict(id=A,generation_id="g2",generation_ids=["g1","g2"],gpu_name=None,
                encoder_seed=None,dit="fp32",review_count=4,hidden=True,
                attempts=[{"gpu_name":None}],usable_vram_bytes=None)

def members():
    return [dict(id=g,yaml_sha256=Y,source_hashes=[H,None]) for g in ("g1","g2")]

class ReleaseTests(unittest.TestCase):
    def test_staging_activation_and_rollback(self):
        release,rows=fixture()
        db=sqlite3.connect(":memory:")
        db.executescript("CREATE TABLE audio(id TEXT PRIMARY KEY);CREATE TABLE gbr_research_changes(seq INTEGER PRIMARY KEY AUTOINCREMENT,audio_id TEXT UNIQUE);")
        db.execute("INSERT INTO audio VALUES(?)",(A,))
        db.executescript("".join(stage_sql(release,rows)))
        self.assertEqual(db.execute("SELECT active FROM gbr_cloud_consolidation_releases").fetchone()[0],0)
        with db:
            for sql,args in activation_statements(release,2):db.execute(sql,args)
        self.assertEqual(db.execute("SELECT active FROM gbr_cloud_consolidation_releases").fetchone()[0],0)
        with db:
            for sql,args in activation_statements(release,1):db.execute(sql,args)
        self.assertEqual(db.execute("SELECT active FROM gbr_cloud_consolidation_releases").fetchone()[0],1)
        before=db.execute("SELECT seq FROM gbr_research_changes WHERE audio_id='*'").fetchone()[0]
        with db:
            for sql,args in rollback_statements(release):db.execute(sql,args)
        self.assertEqual(db.execute("SELECT active FROM gbr_cloud_consolidation_releases").fetchone()[0],0)
        self.assertGreater(db.execute("SELECT seq FROM gbr_research_changes WHERE audio_id='*'").fetchone()[0],before)
        self.assertEqual(db.execute("SELECT count(*) FROM gbr_cloud_consolidation_rows").fetchone()[0],1)

    def test_overlay_preserves_review_and_attempt_fields(self):
        _,rows=fixture();payload=json.loads(rows[0][1])
        output=apply_overlay(row(),payload,members())
        self.assertEqual(output["gpu_name"],"a40")
        self.assertEqual(output["gpu_provenance"],"inferred_candidate")
        self.assertEqual(output["gpu_scope"],"audio_recording")
        self.assertEqual(output["encoder_seed"],"18446744073709551615")
        self.assertEqual(output["canonical_generation_id"],"g1")
        for field in ("generation_id","generation_ids","review_count","hidden","attempts","usable_vram_bytes","dit"):
            self.assertEqual(output[field],row()[field])

    def test_stale_member_and_conflicting_source_hold(self):
        _,rows=fixture();payload=json.loads(rows[0][1])
        for modified in ([*members(),dict(id="g3",yaml_sha256=Y,source_hashes=[H])],
                         [dict(id="g1",yaml_sha256="different",source_hashes=[H]),members()[1]],
                         [dict(id="g1",yaml_sha256=Y,source_hashes=[H,"d"*64]),members()[1]]):
            self.assertEqual(apply_overlay(row(),payload,modified),row())

    def test_no_overwrite_and_parameter_generation_scope(self):
        _,rows=fixture();payload=json.loads(rows[0][1])
        current={**row(),"gpu_name":"L4","encoder_seed":"123"}
        out=apply_overlay(current,payload,members())
        self.assertEqual(out["gpu_name"],"L4")
        self.assertEqual(out["encoder_seed"],"123")
        out=apply_overlay({**row(),"generation_id":"g1"},payload,members())
        self.assertIsNone(out["encoder_seed"])

    def test_new_recorded_hardware_holds_stale_candidate(self):
        _,rows=fixture();payload=json.loads(rows[0][1])
        current=members()
        current[0]["hardware"]=json.dumps({"gpu_name":"NVIDIA L4"})
        result=apply_overlay(row(),payload,current)
        self.assertIsNone(result["gpu_name"])
        self.assertEqual(result["gpu_provenance"],"conflict_hold")
        self.assertEqual(result["encoder_seed"],"18446744073709551615")
        current[0]["hardware"]="NVIDIA A40"
        self.assertEqual(apply_overlay(row(),payload,current)["gpu_name"],"a40")

    def test_hardware_details_use_exact_source_and_agreeing_gpu(self):
        _,rows=fixture();payload=json.loads(rows[0][1])
        payload["hardware"]={"source_sha256":H,"gpu_name":"NVIDIA A40","provider":"comfyui_url","usable_vram_bytes":47699722240}
        result=apply_overlay(row(),payload,members())
        self.assertEqual(result["usable_vram_bytes"],47699722240)
        self.assertEqual(result["vram_provenance"],"recorded_original_flac")
        self.assertIsNone(apply_overlay({**row(),"gpu_name":"L4"},payload,members())["usable_vram_bytes"])
        payload["hardware"]["source_sha256"]="d"*64
        self.assertIsNone(apply_overlay(row(),payload,members())["usable_vram_bytes"])

    def test_bulk_loader_uses_only_active_release(self):
        release,rows=fixture()
        conn=sqlite3.connect(":memory:")
        conn.row_factory=sqlite3.Row
        conn.executescript("""CREATE TABLE audio(id TEXT PRIMARY KEY);
        CREATE TABLE generations(id TEXT PRIMARY KEY,audio_id TEXT);
        CREATE TABLE generation_metadata(generation_id TEXT,yaml_sha256 TEXT,hardware TEXT);
        CREATE TABLE gbr_cloud_projects(generation_id TEXT,source_sha256 TEXT);
        CREATE TABLE gbr_recording_opus(generation_id TEXT,original_sha256 TEXT);
        CREATE TABLE gbr_recording_archives(generation_id TEXT,original_sha256 TEXT);
        CREATE TABLE generation_sources(generation_id TEXT,media_id INTEGER);
        CREATE TABLE media_files(id INTEGER,audio_id TEXT,sha256 TEXT);
        """)
        conn.execute("INSERT INTO audio VALUES(?)",(A,))
        for member in members():
            conn.execute("INSERT INTO generations VALUES(?,?)",(member["id"],A))
            conn.execute("INSERT INTO generation_metadata VALUES(?,?,?)",(member["id"],Y,None))
            conn.execute("INSERT INTO gbr_cloud_projects VALUES(?,?)",(member["id"],H))
        conn.executescript("".join(stage_sql(release,rows)))
        class DB:
            calls=0
            async def all(self,sql,args):
                self.calls+=1
                return [dict(r) for r in conn.execute(sql,args)]
        db=DB()
        self.assertEqual(asyncio.run(load_active_overlays(db,[A])),({},{}))
        self.assertEqual(db.calls,1)
        conn.execute("UPDATE gbr_cloud_consolidation_releases SET active=1")
        overlay,actual=asyncio.run(load_active_overlays(db,[A]))
        self.assertEqual(db.calls,3)
        self.assertEqual(apply_overlay(row(),overlay[A],actual[A])["gpu_name"],"a40")

if __name__=="__main__":unittest.main()
