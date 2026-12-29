import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
import plan
import dorne_audit


class RecoveryTests(unittest.TestCase):
    def test_exact_seed_and_conflict(self):
        raw = b"sampler_seed: 18446744073709551615\ndit: fp32\n"
        r = dict(id="g", audio_id="a", raw_yaml_bytes=raw,
                 yaml_sha256=hashlib.sha256(raw).hexdigest(), parsed_json='{"dit":"fp16"}')
        proposals, conflicts = plan.parameters(r)
        self.assertEqual(proposals[0]["proposed_value"], "18446744073709551615")
        self.assertEqual(conflicts[0]["field"], "dit")
        self.assertIsNone(plan.typed("sampler_seed", 1.8e19))

    def test_only_exact_duplicate(self):
        rows = [{"id": i, "audio_id": "a"*64, "source_sha256": "b"*64,
                 "yaml_sha256": "c"*64 if i!="3" else "d"*64} for i in ("1","2","3")]
        self.assertEqual(plan.duplicate_groups(rows)[0]["generation_ids"], ["1","2"])

    def test_ambiguous_stages_not_recovered(self):
        t = dict(generation_id="g", stage="sampling_compute", gpu_name="GPU A",
                 source_id="s", job_id="j", evidence_generation_id="g", timing_id=1)
        a,b = plan.gpu_plan([dict(id="g",audio_id="a",hardware=None)], [t,dict(t,timing_id=2)])
        self.assertFalse(a)
        self.assertTrue(b)

    def test_split_stage_and_existing_value(self):
        t = dict(generation_id="g", stage="sampling_compute", gpu_name="GPU A",
                 source_id="s", job_id="j", evidence_generation_id="g", timing_id=1)
        a,b = plan.gpu_plan([dict(id="g",audio_id="a",hardware=None)],
                            [t,dict(t,stage="conditioning_compute",gpu_name="GPU B",timing_id=2)])
        self.assertEqual(a[0]["proposed_value"], "GPU A")
        self.assertEqual(len(a[0]["evidence"]["stages"]), 2)
        self.assertFalse(plan.gpu_plan([dict(id="g",audio_id="a",hardware="GPU C")], [t])[0])

    def test_workflow_seed_preserves_precision(self):
        r = dict(id="g", embedded_json=json.dumps({"prompt": {"1": {
            "class_type": "KSampler", "inputs": {"seed": 18446744073709551615, "steps": 40}}}}))
        self.assertEqual(plan.workflow_evidence(r)[0]["values"]["seed"], "18446744073709551615")

    def test_verified_checkpoint_mapping(self):
        r=dict(id="g",audio_id="a",embedded_json=json.dumps({"prompt":{
            "1":{"class_type":"UNETLoader","inputs":{"unet_name":"minimax_music3_dit_fp32.safetensors"}},
            "2":{"class_type":"CLIPLoader","inputs":{"clip_name":"minimax_music3_text_encoder_bf16.safetensors"}},
            "3":{"class_type":"KSampler","inputs":{"seed":18446744073709551615,"steps":35}}
        }}))
        out,conflicts=plan.workflow_parameters(r,{"dit":"fp16"})
        self.assertEqual(conflicts[0]["field"],"dit")
        self.assertEqual({x["field"]:x["proposed_value"] for x in out}["sampler_seed"],"18446744073709551615")
        self.assertNotIn("dit",{x["field"] for x in out})

    def test_sql_match_requires_time_and_unique_job(self):
        with sqlite3.connect(":memory:") as db:
            db.executescript("""
            CREATE TABLE generations(id,audio_id,generation_timestamp);
            CREATE TABLE generation_metadata(generation_id,yaml_sha256,hardware);
            CREATE TABLE gbr_cloud_projects(generation_id,source_sha256);
            CREATE TABLE legacy_output_links(review_generation_id,source_id,job_id,evidence_level,evidence_json);
            CREATE TABLE legacy_generation_timings(source_id,job_id,timing_id,stage,gpu_name,worker_name,
              started_at,finished_at,duration_seconds,requested_audio_seconds,actual_audio_seconds,success);
            """)
            for gid, stamp, source in (("a","2026-10-09T01:00:00+00:00","c"),
                                       ("b","2026-10-09T01:00:00+00:00","c"),
                                       ("c","2026-10-09T05:00:00+00:00","d")):
                db.execute("INSERT INTO generations VALUES(?,?,?)",(gid,"a"*64,stamp))
                db.execute("INSERT INTO generation_metadata VALUES(?,?,NULL)",(gid,"b"*64))
                db.execute("INSERT INTO gbr_cloud_projects VALUES(?,?)",(gid,source*64))
            evidence=json.dumps({"matched_parameters":["encoder_cfg","encoder_seed","top_k","sampler","scheduler","sampler_cfg","sampler_seed","sampler_steps"],"conflicting_parameters":[],"missing_parameters":[]})
            for gid,job in (("a","j"),("c","j")):
                db.execute("INSERT INTO legacy_output_links VALUES(?,?,?,?,?)",(gid,"s",job,"parameters_match",evidence))
            for i,stage in enumerate(("audio_download","full_generation_compute")):
                db.execute("INSERT INTO legacy_generation_timings VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                           ("s","j",i,stage,"GPU","worker","2026-10-09T01:50:00",
                            "2026-10-09T02:00:00",600,60,60,1))
            sql=Path(plan.__file__).with_name("gpu_candidates.sql").read_text()
            self.assertEqual({row[0] for row in db.execute(sql)},{"a","b"})
            db.execute("INSERT INTO legacy_output_links VALUES(?,?,?,?,?)",("a","s","j","ambiguous",evidence))
            self.assertEqual(list(db.execute(sql)),[])

    def test_inventory_snapshot_and_no_source_change(self):
        with tempfile.TemporaryDirectory() as root:
            base=Path(root); source=base/"source"; source.mkdir(); dest=base/"result"; dest.mkdir()
            (source/"test.yaml").write_text("dit: fp16")
            (source/"config.json").write_text("private")
            db=source/"sample.sqlite"
            with sqlite3.connect(db) as c:
                c.execute("create table t(x)"); c.execute("insert into t values (1)")
            original=db.read_bytes()
            count,errors=dorne_audit.inventory([source],dest)
            snap=dorne_audit.snapshot(db,dest)
            self.assertEqual(count,2); self.assertFalse(errors)
            self.assertEqual(snap["quick_check"],["ok"])
            self.assertEqual(db.read_bytes(),original)
            self.assertNotIn("config.json",(dest/"files.csv").read_text())

if __name__ == "__main__":
    unittest.main()
