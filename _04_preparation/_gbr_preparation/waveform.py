"""Bounded, cached waveform peaks; no full audio buffers in the browser."""
import json
import base64
import math

from .service import digest, canonical


def snap_points(envelope, step):
    """Local energy attacks/releases, including silence edges, at bounded resolution.

    These are mix boundaries, not a vocal detector. A steady tone supplies no
    invented grid points. Keep the largest change within each 50 ms neighbourhood.
    """
    import numpy as np
    values = np.asarray(envelope, dtype='float64')
    if values.size < 2 or not np.max(values):
        return []
    db = 20*np.log10(np.maximum(values, 1e-8))
    changes = np.abs(np.diff(db))
    audible = np.maximum(values[:-1], values[1:]) > np.max(values)*.003
    candidates = np.flatnonzero((changes >= 3) & audible)
    radius = max(1, round(.025/step))
    selected = []
    for index in candidates:
        left, right = max(0, index-radius), min(len(changes), index+radius+1)
        if index != left+int(np.argmax(changes[left:right])):
            continue
        selected.append(round((int(index)+1)*step, 6))
    return selected


def waveform(preparation, gid, artifact=None, *, ready=True):
    from _review.util import atomic_text

    preparation.require()
    _, source = preparation.source(gid, ready=ready, artifact_id=artifact)
    checksum = digest(source)
    bundle = preparation.bundle(gid) if ready else preparation.root/'_97_app/_runtime'
    directory = bundle / ('_derived' if ready else 'bookmark-waveforms')
    if directory.is_symlink() or not directory.resolve().is_relative_to(bundle.resolve()):
        raise ValueError('Waveform cache must stay inside the recording bundle')
    cache = directory/(checksum+'-waveform-v4.json')
    if cache.is_symlink():
        raise ValueError('Waveform cache cannot be a symbolic link')
    if cache.is_file():
        return json.loads(cache.read_text(encoding='utf-8'))
    result=source_waveform(source,checksum)
    directory.mkdir(parents=True, exist_ok=True)
    atomic_text(cache, canonical(result))
    return result


def source_waveform(source,checksum):
    import numpy as np
    import soundfile as sf

    info = sf.info(source)
    # Align display buckets with the finer energy windows so boundaries never
    # drift at block joins. Both representations come from the same decoding pass.
    hop = max(1, round(info.samplerate*.01), math.ceil(info.frames/120000))
    count = max(hop, math.ceil(info.frames/(1800*hop))*hop)
    peaks, envelope, maximum, squares, samples = [], [], 0., 0., 0
    # Bounded, real min/max samples (stereo envelope) for precise zoomed work.
    # At six minutes this is roughly 2.5 ms per bucket, under 0.85 MiB packed.
    fine_step = max(1, round(info.samplerate*.0025), math.ceil(info.frames/160000))
    fine_rows, fine_tail = [], np.empty((0, 2), dtype='float32')
    light_step = max(1, info.samplerate//10)
    light_rms, light_tail = [], np.empty(0, dtype='float64')
    for block in sf.blocks(source, blocksize=count, dtype='float32', always_2d=True):
        if not np.isfinite(block).all():
            raise ValueError('Working audio contains invalid samples')
        peaks.append([[round(float(block[:, ch].min()), 5), round(float(block[:, ch].max()), 5)]
                      for ch in range(info.channels)])
        maximum = max(maximum, float(np.max(np.abs(block))))
        bounds = np.column_stack((block.min(axis=1), block.max(axis=1)))
        detail = np.concatenate((fine_tail, bounds))
        fine_count = len(detail)//fine_step*fine_step
        if fine_count:
            bins = detail[:fine_count].reshape(-1, fine_step, 2)
            fine_rows.append(np.column_stack((bins[:,:,0].min(axis=1), bins[:,:,1].max(axis=1))))
        fine_tail = detail[fine_count:]
        energy = np.mean(block.astype('float64')**2, axis=1)
        # Same 100 ms channel RMS windows as the rendered visual analyser.
        # Carry a partial window between blocks, rather than shifting timings.
        light_energy = np.concatenate((light_tail, energy))
        light_count = len(light_energy)//light_step*light_step
        if light_count:
            light_rms.extend(np.sqrt(light_energy[:light_count].reshape(-1, light_step).mean(axis=1)).tolist())
        light_tail = light_energy[light_count:]
        offsets = np.arange(0, len(block), hop)
        lengths = np.minimum(hop, len(block)-offsets)
        envelope.extend(np.sqrt(np.add.reduceat(energy, offsets)/lengths).tolist())
        squares += float(np.sum(energy))*info.channels
        samples += block.size
    if light_tail.size:
        light_rms.append(float(np.sqrt(light_tail.mean())))
    max_light=max(light_rms,default=0)
    if fine_tail.size:
        fine_rows.append(np.array([[fine_tail[:,0].min(),fine_tail[:,1].max()]]))
    fine = np.concatenate(fine_rows) if fine_rows else np.empty((0,2))
    packed = np.rint(np.clip(fine,-1,1)*32767).astype('<i2').tobytes()
    return {'format': 'gbr-waveform-v2', 'source_sha256': checksum, 'duration': info.duration,
              'sample_rate': info.samplerate, 'channels': info.channels, 'peaks': peaks,
              'peak_step': count/info.samplerate, 'snap_resolution': hop/info.samplerate,
              'snap_points': snap_points(envelope, hop/info.samplerate),
              'detail_peaks':{'encoding':'s16le-minmax','step':fine_step/info.samplerate,'count':len(fine),'data':base64.b64encode(packed).decode('ascii')},
              'light_step':light_step/info.samplerate,
              'light_energy':[round(r/max_light,7) if max_light else 0 for r in light_rms],
              'sample_peak_dbfs': 20*math.log10(maximum) if maximum else None,
              'rms_dbfs': 10*math.log10(squares/samples) if squares and samples else None}
