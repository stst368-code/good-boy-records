import json
import sqlite3
import unittest

from ingest_fields import enrich_record, missing_field_fill, scalar_metadata


class IngestFields(unittest.TestCase):
    def test_bundle_populates_scalar_fields(self):
        meta={"model":"MiniMaxAI/MiniMax-Music3","dit":"fp32","text_encoder":"bf16",
              "encoder_seed":18446744073709551615,"sampler_seed":9007199254740993,
              "hardware":{"gpu_name":"NVIDIA A40","provider":"runpod","usable_vram_bytes":47699722240,"token":"not copied"}}
        fields=scalar_metadata(meta)
        self.assertEqual(fields["encoder_seed"],"18446744073709551615")
        self.assertEqual(fields["sampler_seed"],"9007199254740993")
        self.assertNotIn("token",json.loads(fields["hardware"]))
        self.assertNotIn("encoder_seed",scalar_metadata({"encoder_seed":1.2}))
        self.assertEqual(enrich_record({"parsed_json":json.dumps(meta),"dit":"fp16"})["dit"],"fp16")

    def test_fill_is_source_guarded_idempotent_and_preserves_recorded(self):
        db=sqlite3.connect(":memory:")
        db.executescript("""CREATE TABLE generation_metadata(generation_id TEXT PRIMARY KEY,
            yaml_sha256 TEXT,hardware TEXT,dit TEXT,encoder_seed TEXT);
            CREATE TABLE gbr_cloud_projects(generation_id TEXT PRIMARY KEY,source_sha256 TEXT);""")
        y,s="a"*64,"b"*64
        db.execute("INSERT INTO generation_metadata VALUES(?,?,?,?,?)",("g",y,None,"fp32",None))
        db.execute("INSERT INTO gbr_cloud_projects VALUES(?,?)",("g",s))
        record={"generation_id":"g","yaml_sha256":y,"hardware":"A40","dit":"fp16","encoder_seed":"9007199254740993"}
        self.assertEqual(db.execute(*missing_field_fill(record,"g","c"*64)).rowcount,0)
        self.assertEqual(db.execute(*missing_field_fill({**record,"yaml_sha256":"d"*64},"g",s)).rowcount,0)
        self.assertEqual(db.execute(*missing_field_fill(record,"g",s)).rowcount,1)
        self.assertEqual(db.execute("SELECT hardware,dit,encoder_seed FROM generation_metadata").fetchone(),("A40","fp32","9007199254740993"))
        self.assertEqual(db.execute(*missing_field_fill(record,"g",s)).rowcount,0)
        self.assertIsNone(missing_field_fill(record,"different",s))


if __name__=="__main__":
    unittest.main()
