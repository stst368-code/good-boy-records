import tempfile
import unittest
from pathlib import Path
import sqlite3

from canonical_rehearsal import rehearse, identity_map, research_rows
from metadata_policy import resolve, telemetry_status

H = "a"*64
Y = "b"*64
A = "c"*64


def generation(gid, gpu=None, stamp="2026-12-01T00:00:00+00:00"):
    return dict(id=gid, audio_id=A, source_sha256=H, yaml_sha256=Y,
                generation_timestamp=stamp, model="MiniMax-Music3", dit="fp32",
                text_encoder="bf16", gpu=gpu)


def candidate(gid, **kwargs):
    return dict(generation_id=gid, proposed_canonical_id="one", audio_id=A,
                source_sha256=H, yaml_sha256=Y, group_size="2", flags="",
                run_ids="", legacy_jobs="", song_key="s", variant_key="v",
                caption_id="c", **kwargs)


class CanonicalRehearsal(unittest.TestCase):
    def test_preserves_old_ids_and_one_audio(self):
        rows = [generation("one","NVIDIA A40"), generation("two")]
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"test.sqlite3"
            out=rehearse(rows,[candidate("one"),candidate("two")],[],[],[],p)
            self.assertEqual(out["source_generation_rows"],2)
            self.assertEqual(out["canonical_candidate_rows"],1)
            self.assertEqual(out["research_audio_rows"],1)
            with sqlite3.connect(p) as db:
                self.assertEqual(db.execute("SELECT canonical_generation_id FROM generation_identity_map WHERE generation_id='two'").fetchone()[0],"one")
                self.assertEqual(db.execute("SELECT gpu_name FROM research_recording_core").fetchone()[0],"a40")
            with self.assertRaises(FileExistsError):
                rehearse(rows,[candidate("one"),candidate("two")],[],[],[],p)

    def test_conflicts_hold_distinct_ids(self):
        rows=[generation("one","A40"),generation("two","L4")]
        m, counts=identity_map(rows,[candidate("one"),candidate("two")])
        self.assertEqual(m["two"][0],"two")
        self.assertEqual(counts["held_groups"],1)
        result=list(research_rows(rows,m,[],[],[]))[0]
        self.assertIsNone(result[4])
        self.assertEqual(result[5],"conflict_hold")

    def test_separate_runs_hold(self):
        rows=[generation("one"),generation("two")]
        a,b=candidate("one"),candidate("two")
        a["run_ids"],b["run_ids"]="r1","r2"
        m,_=identity_map(rows,[a,b])
        self.assertIn("multiple_run_ids",m["two"][2])

    def test_timestamp_and_incomplete_map_hold(self):
        rows=[generation("one"),generation("two",stamp="2026-12-01T00:01:00+00:00")]
        m,_=identity_map(rows,[candidate("one"),candidate("two")])
        self.assertIn("timestamp_disagreement",m["two"][2])
        with self.assertRaises(ValueError):
            identity_map(rows,[candidate("one")])

    def test_unresolved_and_inferred_separate(self):
        rows=[generation("one"),generation("two")]
        m,_=identity_map(rows,[candidate("one"),candidate("two")])
        self.assertEqual(list(research_rows(rows,m,[],[],[]))[0][5],"unresolved")
        r=list(research_rows(rows,m,[],[{"audio_id":A,"candidate_gpu":"A40"}],[]))[0]
        self.assertEqual(r[5],"inferred_candidate")


class MetadataPolicy(unittest.TestCase):
    def test_merge_idempotent_with_exact_text_seeds(self):
        old={"sampler_seed":"9007199254740993","hardware":{"gpu_name":"A40","cpu":"preserve"}}
        incoming={"sampler_seed":None,"encoder_seed":"18446744073709551615",
                  "hardware":{"gpu_name":"NVIDIA A40","usable_vram_bytes":47699722240}}
        merged, fills, conflicts=resolve(old,incoming,identity_verified=True,evidence_kind="successful_execution")
        self.assertEqual(merged["sampler_seed"],old["sampler_seed"])
        self.assertEqual(merged["encoder_seed"],"18446744073709551615")
        self.assertEqual(merged["hardware"]["cpu"],"preserve")
        self.assertEqual(conflicts,[])
        second, fills, conflicts=resolve(merged,incoming,identity_verified=True,evidence_kind="successful_execution")
        self.assertEqual(merged,second)
        self.assertEqual(fills,[])

    def test_conflicting_recorded_gpu_is_not_overwritten(self):
        old={"hardware":{"gpu_name":"A40"}}
        incoming={"hardware":{"gpu_name":"L4","usable_vram_bytes":24}}
        merged, fills, conflicts=resolve(old,incoming,identity_verified=True,evidence_kind="successful_execution")
        self.assertEqual(merged,old)
        self.assertEqual(fills,[])
        self.assertIn("hardware.gpu_name",conflicts)

    def test_yaml_does_not_claim_hardware(self):
        merged,_,_=resolve({},{"dit":"fp32","hardware":{"gpu_name":"A40"}},identity_verified=True,evidence_kind="verified_original_yaml")
        self.assertEqual(telemetry_status(merged),"hardware_missing")
        with self.assertRaises(ValueError):
            resolve({}, {}, identity_verified=True,evidence_kind="inference")


if __name__=="__main__":
    unittest.main()
