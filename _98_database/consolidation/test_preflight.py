import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from build_release import stage_sql
from preflight import read_stage, query_plan, compare
from test_release import fixture, members, A

class PreflightTests(unittest.TestCase):
    def test_release_digest_query_and_drift(self):
        release,rows=fixture()
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"private.sql";path.write_text("".join(stage_sql(release,rows)),encoding="utf-8")
            digest=hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertEqual(read_stage(path,digest),(release,{A:json.loads(rows[0][1])}))
            with self.assertRaises(ValueError):read_stage(path,"bad")
            _,candidates=read_stage(path,digest)
        queries=list(query_plan(candidates))
        self.assertEqual(len(queries),1)
        self.assertTrue(queries[0]["sql"].startswith("SELECT"))
        live=[dict(m,audio_id=A) for m in members()]
        self.assertEqual(compare(candidates,live)["counts"],{"eligible_signature":1})
        self.assertEqual(compare(candidates,[])["counts"],{"not_returned":1})
        self.assertEqual(compare(candidates,live[:1])["counts"],{"member_drift":1})
        live[1]["hardware"]='{"gpu_name":"L4"}'
        self.assertEqual(compare(candidates,live)["counts"],{"gpu_conflict":1})
