"""Global worker counts report processing / online eligible capacity."""
import json
from pathlib import Path
import subprocess


def test_counts_ignore_disabled_offline_incompatible_and_ineligible_pods():
    module=Path(__file__).resolve().parents[2]/'_03_review/_generation_review/_review/_static/worker-status.js'
    workers=[{'status':{'online':True,'busy':True}}, {'status':{'online':True,'busy':False}},
             {'enabled':False,'status':{'online':True,'busy':True}}, {'status':{'online':False,'busy':True}},
             {'status':{'online':True,'busy':True,'compatible':False}},
             {'runpod':{'eligible':False},'status':{'online':True,'busy':True}},
             {'online':True,'busy':True,'capabilities':['audio_render']}, {'online':True,'capabilities':[]}]
    script="import fs from 'node:fs';const m=await import('data:text/javascript;base64,'+Buffer.from(fs.readFileSync(process.argv[1])).toString('base64'));console.log(JSON.stringify(m.workerCounts(JSON.parse(fs.readFileSync(0)))));"
    result=json.loads(subprocess.check_output(['node','--input-type=module','-e',script,str(module)],input=json.dumps(workers).encode()))
    assert result=={'active':2,'available':3}
