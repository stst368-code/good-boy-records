import csv
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path


class ReconcileTest(unittest.TestCase):
    def test_exact_file_match_conflict_and_unmatched_hold(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            rows = [
                dict(id=g, audio_id=a, source_sha256=h, yaml_sha256='y', gpu=None)
                for g, a, h in [('g1','a1','h1'), ('g2','a2','h2'), ('g3','a3','h3')]
            ]
            (root/'d.jsonl').write_text('\n'.join(map(json.dumps, rows)))
            (root/'m.jsonl').write_text('\n'.join(map(json.dumps, rows)))
            (root/'gpu.csv').write_text('generation_id,audio_id,gpu_name,job_id\n')
            (root/'param.csv').write_text('generation_id,audio_id,field,proposed_value,provenance,evidence\n')
            targets = [
                dict(sha256=h, embedded_parameters={tag:dict(hardware=dict(gpu_name=gpu), sampler_seed='9007199254740993')})
                for h, tag, gpu in [('h1','gbr_metadata','NVIDIA A40'), ('h2','gbr_metadata','NVIDIA A40'), ('h2','gbr_yaml','NVIDIA L4'), ('unmatched','gbr_metadata','NVIDIA A40')]
            ]
            with zipfile.ZipFile(root/'e.zip','w') as z:
                z.writestr('target_evidence.jsonl','\n'.join(map(json.dumps, targets)))
            cmd=[sys.executable,str(Path(__file__).with_name('reconcile_dorne.py')), '--evidence',str(root/'e.zip'),'--generations',str(root/'d.jsonl'),'--missing-parameters',str(root/'m.jsonl'),'--prior-gpu',str(root/'gpu.csv'),'--prior-parameters',str(root/'param.csv'),'--out',str(root/'out')]
            subprocess.run(cmd, check=True, capture_output=True)
            with (root/'out/gpu_reconciliation.csv').open() as f:
                by_audio={x['audio_id']:x for x in csv.DictReader(f)}
            self.assertEqual(by_audio['a1']['proposed_gpu'],'NVIDIA A40')
            self.assertEqual(by_audio['a2']['status'],'conflict_hold')
            self.assertEqual(by_audio['a2']['proposed_gpu'],'')
            self.assertEqual(by_audio['a3']['status'],'unresolved')
            with (root/'out/parameter_reconciliation.csv').open() as f:
                self.assertIn('9007199254740993',[x['proposed_value'] for x in csv.DictReader(f)])
            self.assertNotEqual(subprocess.run(cmd,capture_output=True).returncode,0)


if __name__=='__main__':
    unittest.main()
