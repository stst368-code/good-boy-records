"""Map arrangement seconds to master seconds for time-varying tempo."""
from bisect import bisect_right
import math


def validate_tempo(value, duration):
    from .project_model import number
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) - {'percent', 'sections'}:
        raise ValueError('Invalid release speed')
    percent = number(value.get('percent', 100), 50, 200, 'release speed')
    sections = value.get('sections', [])
    if not isinstance(sections, list) or len(sections) > 48:
        raise ValueError('Use up to 48 release speed sections')
    clean = []
    for section in sections:
        if not isinstance(section, dict) or set(section) != {'start', 'end', 'from', 'to'}:
            raise ValueError('Invalid release speed section')
        start = number(section['start'], 0, duration, 'speed section start')
        end = number(section['end'], start, duration, 'speed section end')
        if end - start < .02 - 1e-8:
            raise ValueError('Speed sections must last at least 0.02 seconds')
        initial = number(section['from'], 50, 200, 'start speed')
        final = number(section['to'], 50, 200, 'end speed')
        if initial != percent or final != percent:
            clean.append({'start': start, 'end': end, 'from': initial, 'to': final})
    clean.sort(key=lambda section: section['start'])
    if any(left['end'] > right['start'] for left, right in zip(clean, clean[1:])):
        raise ValueError('Speed sections cannot overlap')
    return {'percent': percent, 'sections': clean} if clean or percent != 100 else None


def elapsed(length, rate, slope):
    if abs(slope) < 1e-12:
        return length / rate
    return math.log1p(length * slope / rate) / slope


class TempoMap:
    def __init__(self, tempo=None):
        tempo = tempo or {}
        base = tempo.get('percent', 100) / 100
        self.starts = []
        self.masters = []
        self.rates = []
        self.slopes = []
        start = master = 0.
        for section in tempo.get('sections', []):
            left, right = section['start'], section['end']
            if left > start:
                self.add(start, master, base, 0.)
                master += (left - start) / base
            rate = section['from'] / 100
            slope = (section['to'] / 100 - rate) / (right - left)
            self.add(left, master, rate, slope)
            master += elapsed(right - left, rate, slope)
            start = right
        self.add(start, master, base, 0.)

    def add(self, start, master, rate, slope):
        self.starts.append(start)
        self.masters.append(master)
        self.rates.append(rate)
        self.slopes.append(slope)

    def output(self, time):
        i = max(0, bisect_right(self.starts, time) - 1)
        return self.masters[i] + elapsed(time - self.starts[i], self.rates[i], self.slopes[i])

    def input(self, time):
        i = max(0, bisect_right(self.masters, time) - 1)
        length = time - self.masters[i]
        rate, slope = self.rates[i], self.slopes[i]
        return self.starts[i] + (length * rate if abs(slope) < 1e-12 else rate * math.expm1(length * slope) / slope)
