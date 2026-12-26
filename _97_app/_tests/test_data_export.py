"""Browser encoder smoke and independent Parquet round trip."""
import csv
import json
from pathlib import Path
import shutil
import subprocess
import pytest

ROOT=Path(__file__).resolve().parents[2]

def test_data_export_round_trip(tmp_path):
    node=shutil.which('node')
    if not node:pytest.skip('Node required for browser export encoding')
    module=tmp_path/'data-export.mjs'
    shutil.copyfile(ROOT/'_97_app/_gbr_cloud/_static/data-export.js',module)
    fixture=[{'id':'001','count':2,'score':4.25,'published':True,'review':{'audio_quality':5},'tags':['a','b']},
             {'id':'002','count':-4,'score':None,'published':False,'review':{'audio_quality':None},'tags':[]},
             {'id':'003','title':'=unsafe()','score':-2.5,'text':'é,"quote"\nline'}]
    (tmp_path/'rows.json').write_text(json.dumps(fixture),encoding='utf-8')
    subprocess.run([node,'--input-type=module','-e',"""
import fs from 'node:fs';
import {flattenRows,encodeCSV,encodeParquet} from './data-export.mjs';
const rows=flattenRows(JSON.parse(fs.readFileSync('rows.json')));
fs.writeFileSync('out.csv',encodeCSV(rows));fs.writeFileSync('out.parquet',encodeParquet(rows));
fs.writeFileSync('selected.csv',encodeCSV(rows,['id','text']));
fs.writeFileSync('selected.parquet',encodeParquet(rows,['id','text']));
"""],cwd=tmp_path,check=True)
    with (tmp_path/'out.csv').open(encoding='utf-8-sig',newline='') as f:rows=list(csv.DictReader(f))
    assert rows[0]['id']=='001' and rows[0]['review.audio_quality']=='5'
    assert rows[1]['count']=='-4' and rows[2]['title']=="'=unsafe()"
    assert rows[2]['text']=='é,"quote"\nline'
    with (tmp_path/'selected.csv').open(encoding='utf-8-sig',newline='') as f:
        selected=list(csv.DictReader(f))
    assert list(selected[0])==['id','text'] and selected[2]['text']=='é,"quote"\nline'
    data=(tmp_path/'out.parquet').read_bytes()
    assert data[:4]==data[-4:]==b'PAR1' and int.from_bytes(data[-8:-4],'little')<len(data)-12
    pq=pytest.importorskip('pyarrow.parquet')
    out=pq.read_table(tmp_path/'out.parquet').to_pylist()
    assert out[0]['id']=='001' and out[0]['count']==2 and out[0]['score']==4.25 and out[0]['published'] is True
    assert out[1]['score'] is None and out[1]['count']==-4 and out[1]['published'] is False
    assert out[2]['title']=='=unsafe()' and out[2]['text']=='é,"quote"\nline'

    selected=pq.read_table(tmp_path/'selected.parquet')
    assert selected.column_names==['id','text'] and selected.to_pylist()[2]['text']=='é,"quote"\nline'
