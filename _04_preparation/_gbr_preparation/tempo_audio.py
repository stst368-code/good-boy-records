"""Pitch-preserving tempo render with a sample-accurate output clock."""
from .project_tempo import TempoMap


def stretch_audio(source, output, tempo, frames=None, progress=None):
    import numpy as np
    import soundfile as sf

    clock = TempoMap(tempo)
    with sf.SoundFile(source) as incoming:
        rate = incoming.samplerate
        end = round(clock.output(incoming.frames / rate) * rate) if frames is None else frames
        hop = max(1, round(rate * .021))
        search = max(1, round(rate * .010))
        stride = max(1, rate // 12000)
        fade = (.5 - .5 * np.cos(np.pi * np.arange(hop, dtype='float32') / hop))[:, None]

        def read(start, size):
            left = max(0, start)
            right = min(incoming.frames, start + size)
            if right <= left:
                return np.zeros((size, incoming.channels), dtype='float32')
            incoming.seek(left)
            block = incoming.read(right - left, dtype='float32', always_2d=True)
            if start != left or start + size != right:
                block = np.pad(block, ((left - start, start + size - right), (0, 0)))
            return block

        def best_overlap(reference, block):
            # Use all channels and the same displacement for each channel.
            # The search stays local to the tempo clock, so offsets never drift.
            ref = reference[::stride]
            size = len(ref)
            energy = float((ref * ref).sum())
            if energy < 1e-10:
                return search
            coarse = block[:hop + search * 2:stride]
            correlation = sum(np.correlate(channel, template, mode='valid')
                              for channel, template in zip(coarse.T, ref.T))
            cumulative = np.concatenate(([0.], np.cumsum(np.sum(coarse * coarse, axis=1), dtype='float64')))
            power = cumulative[size:] - cumulative[:-size]
            distances = (np.arange(len(correlation)) * stride - search) / search
            score = correlation / np.sqrt(np.maximum(1e-15, power * energy)) - .035 * distances ** 2
            center = int(np.argmax(score)) * stride
            left, right = max(0, center - stride), min(2 * search, center + stride)
            candidates = range(left, right + 1)
            # Refine the coarse alignment at the actual sample rate.
            weights = float(np.sum(reference * reference))
            def similarity(index):
                candidate = block[index:index + hop]
                norm = max(1e-15, weights * float(np.sum(candidate * candidate)))
                return float(np.sum(candidate * reference)) / norm ** .5 - .035 * ((index - search) / search) ** 2
            return max(candidates, key=similarity)

        with sf.SoundFile(output, 'w', rate, incoming.channels, format='WAV', subtype='FLOAT') as outgoing:
            first = read(0, 2 * hop)
            outgoing.write(first[:min(end, hop)])
            overlap = first[hop:]
            for position in range(hop, end, hop):
                nominal = round(clock.input(position / rate) * rate)
                block = read(nominal - search, 2 * (hop + search))
                offset = best_overlap(overlap, block)
                aligned = block[offset:offset + 2 * hop]
                outgoing.write((overlap + (aligned[:hop] - overlap) * fade)[:min(hop, end - position)])
                overlap = aligned[hop:]
                if progress and position % (64 * hop) == 0:
                    progress(position / end)
    return end
