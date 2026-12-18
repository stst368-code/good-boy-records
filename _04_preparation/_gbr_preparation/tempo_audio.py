"""Render speed changes by resampling, so pitch follows the speed curve."""
from .project_tempo import TempoMap


def resample_audio(source, output, tempo, frames=None, progress=None):
    import numpy as np
    import soundfile as sf

    clock = TempoMap(tempo)
    starts = np.asarray(clock.starts)
    boundaries = np.asarray(clock.masters)
    rates = np.asarray(clock.rates)
    slopes = np.asarray(clock.slopes)
    half_width = 24
    offsets = np.arange(1 - half_width, half_width + 1)
    block_size = 4096

    with sf.SoundFile(source) as incoming:
        rate = incoming.samplerate
        length = round(clock.output(incoming.frames / rate) * rate) if frames is None else frames
        with sf.SoundFile(output, 'w', rate, incoming.channels, format='WAV', subtype='FLOAT') as outgoing:
            for start in range(0, length, block_size):
                output_times = np.arange(start, min(length, start + block_size)) / rate
                section = np.searchsorted(boundaries, output_times, side='right') - 1
                elapsed = output_times - boundaries[section]
                slope, speed = slopes[section], rates[section]
                source_offset = elapsed * speed
                ramp = np.abs(slope) >= 1e-12
                source_offset[ramp] = speed[ramp] * np.expm1(elapsed[ramp] * slope[ramp]) / slope[ramp]
                positions = (starts[section] + source_offset) * rate
                indices = np.floor(positions).astype(np.int64)[:, None] + offsets
                distance = positions[:, None] - indices

                # The input bandwidth narrows as playback advances more than
                # one source sample per output sample.
                cutoff = 1 / np.maximum(1, speed + source_offset * slope)
                angle = np.pi * distance / half_width
                taper = .42 + .5 * np.cos(angle) + .08 * np.cos(2 * angle)
                weights = taper * np.sinc(distance * cutoff[:, None])
                weights /= weights.sum(axis=1, keepdims=True)

                indices.clip(0, incoming.frames - 1, out=indices)
                first, last = int(indices[0, 0]), int(indices[-1, -1])
                incoming.seek(first)
                audio = incoming.read(last - first + 1, dtype='float32', always_2d=True)
                samples = np.einsum('ij,ijc->ic', weights, audio[indices - first])
                outgoing.write(samples.astype('float32'))
                if progress and start % (block_size * 32) == 0:
                    progress(start / length)
    return length
