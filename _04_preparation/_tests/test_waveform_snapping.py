"""Measured mix boundaries, fine resolution, and deterministic edge snapping."""
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace
import numpy as np
import pytest
import soundfile as sf
from test_preparation import ROOT
from _gbr_preparation.waveform import waveform, snap_points
from _gbr_preparation.service import digest


@pytest.mark.parametrize('rate', [16000, 22050, 44100])
def test_boundaries_follow_audio_not_coarse_display_buckets(tmp_path, rate):
    source = tmp_path/'source.flac'
    time = np.arange(rate*3)/rate
    gate = ((time >= .65) & (time < 1.15)) | ((time >= 2) & (time < 2.3))
    tone = .2*np.sin(2*np.pi*400*time)*gate
    # Opposite-phase stereo must not cancel in the amplitude detector.
    sf.write(source, np.stack([tone, -tone], axis=1), rate, subtype='PCM_24')
    checksum = digest(source)
    prep = SimpleNamespace(require=lambda: None, source=lambda *a, **k: (None, source), bundle=lambda _: tmp_path)
    derived = tmp_path/'_derived';derived.mkdir()
    (derived/(checksum+'-waveform-v1.json')).write_text('{"format":"old cache"}')
    result = waveform(prep, 'recording')
    assert result['format'] == 'gbr-waveform-v2'
    assert result['source_sha256'] == checksum and digest(source) == checksum
    assert result['channels'] == 2 and len(result['peaks']) <= 1800
    assert result['snap_resolution'] <= .0101
    assert result['snap_points'] == sorted(set(result['snap_points']))
    for boundary in [.65, 1.15, 2, 2.3]:
        assert min(abs(t-boundary) for t in result['snap_points']) <= .011
    assert waveform(prep, 'recording') == result


def test_silence_sustained_energy_and_low_level_noise_do_not_invent_snaps():
    assert snap_points([], .01) == []
    assert snap_points([0]*200, .01) == []
    assert snap_points([.1]*200, .01) == []
    values = [.1]*50 + [0, 1e-8, 0, 1e-9]*40
    assert snap_points(values, .01) == [.5]


def javascript(script, value):
    source = ROOT/'_04_preparation/_static/waveform-tools.js'
    loader = "import fs from 'node:fs';const m=await import('data:text/javascript;base64,'+Buffer.from(fs.readFileSync(process.argv[1],'utf8')).toString('base64'));const input=JSON.parse(fs.readFileSync(0,'utf8'));"
    return json.loads(subprocess.check_output(['node', '--input-type=module', '-e', loader+script, str(source)], input=json.dumps(value).encode()))


@pytest.mark.parametrize('edge,delta,tolerance,expected', [
    ('move', .24, .04, {'edge':'start', 'time':.75, 'delta':.25}),
    ('move', .73, .04, {'edge':'end', 'time':1.75, 'delta':.75}),
    ('start', .24, .04, {'edge':'start', 'time':.75, 'delta':.25}),
    ('end', .73, .04, {'edge':'end', 'time':1.75, 'delta':.75}),
    ('end', .5, .04, None),
    ('start', .24, .001, None),
    ('move', -10, .04, None),
])
def test_snap_targets_nearest_actual_edge_and_leaves_distant_drag_free(edge, delta, tolerance, expected):
    result = javascript("console.log(JSON.stringify(m.snapWordTiming(...input)));", [
        {'snap_points':[.75,1.75]}, {'start':.5,'end':1}, edge, delta, tolerance])
    if expected is None:
        assert result is None
    else:
        for key, value in expected.items():
            assert result[key] == (pytest.approx(value) if isinstance(value, float) else value)


def test_old_or_missing_waveform_keeps_drag_free():
    result = javascript("console.log(JSON.stringify(input.map(w=>m.snapWordTiming(w,{start:.5,end:1},'move',.2,.08))));", [None, {}, {'peaks':[]}])
    assert result == [None, None, None]
