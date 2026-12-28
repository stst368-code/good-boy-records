import tempfile
import unittest
import sqlite3
import zipfile
import json
from pathlib import Path
import dorne_evidence as e

class EvidenceTests(unittest.TestCase):
    def test_database_readonly_and_allowlist(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);db=p/'test.sqlite'
            with sqlite3.connect(db) as c:
                c.execute("CREATE TABLE generation_metadata(generation_id TEXT,hardware TEXT,raw_yaml TEXT,sampler_seed TEXT)")
                c.execute("INSERT INTO generation_metadata VALUES(?,?,?,?)",("g",json.dumps({"gpu_name":"A40","address":"private","secret":"private"}),"lyrics private","18446744073709551615"))
            before=db.read_bytes()
            with zipfile.ZipFile(p/'out.zip','x') as z:
                report=e.export_database(db,'test',z)
            self.assertEqual(db.read_bytes(),before)
            self.assertEqual(report['tables']['generation_metadata'],1)
            with zipfile.ZipFile(p/'out.zip') as z:
                row=json.loads(z.read('databases/test/generation_metadata.jsonl'))
            self.assertEqual(row['hardware'],{'gpu_name':'A40'})
            self.assertEqual(row['sampler_seed'],'18446744073709551615')
            self.assertNotIn('raw_yaml',row)

    def test_yaml_evidence_and_hash_guard(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);p=root/'file.yaml';p.write_text('dit: fp32\nlyrics: private\nsampler_seed: 18446744073709551615\n')
            row={'root':str(root),'relative_path':'file.yaml','sha256':e.sha256(p),'reason':'test'}
            values=e.export_target(row,root)
            self.assertEqual(values['parameters']['sampler_seed'],18446744073709551615)
            self.assertNotIn('lyrics',values['parameters'])
            p.write_text('dit: fp16')
            with self.assertRaises(ValueError):
                e.export_target(row,root)

    def test_workflow_allowlist(self):
        nodes={"1":{"class_type":"KSampler","inputs":{"seed":18446744073709551615,"steps":35,"lyrics":"private"}}}
        self.assertEqual(e.workflow(nodes)[0]['values'],{'seed':18446744073709551615,'steps':35})

if __name__=='__main__':
    unittest.main()
