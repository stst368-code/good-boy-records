"""The shared MiniMax caption format for Studio and the catalogue builder."""
import re


SECTIONS = [
    ('Global Metadata', [('basic','Basic Attributes'),('emotion','Global Emotional Progression'),
        ('imagery','Application Scenarios & Imagery'),('sonics','Sonics & Production Profile')]),
    ('Vocal Details', [('timbre','Vocal Gender & Timbre'),('vocal_style','Vocal Style'),
        ('harmony','Harmony/Backing Vocals'),('vocal_fx','Vocal FX')]),
    ('Arrangement', [('primary','Primary'),('secondary','Secondary'),
        ('groove','Groove & Foundation Progression'),('textures','Embellishments, Textures & Spatial FX')]),
]
LABELS={key:label for _,fields in SECTIONS for key,label in fields}


def split_caption(text):
    """Read labelled, multiline reference sections without changing the reference."""
    result={key:'' for key in LABELS};active=None
    for line in text.splitlines():
        clean=line.strip().lstrip('#').strip()
        if clean.startswith('Instrument Lifecycle Description'):
            clean = clean.partition(':')[2].lstrip(' *-')
            active = None
        matched=False
        for key,label in LABELS.items():
            match=re.match(r'^(?:\d+[.)]?\s+|[AB][.)]?\s+)?'+re.escape(label)+r'\s*:\s*(.*)$',clean,re.I)
            if match:
                active = key
                result[key] += ('\n' if result[key] else '') + match[1]
                matched = True
                break
        if matched:continue
        if clean.rstrip(':') in [s for s,_ in SECTIONS] or clean.startswith('Instrument Lifecycle Description'):
            active=None
        elif active and clean:result[active]+=('\n' if result[active] else '')+clean
    return result


def compose(fields):
    unknown=set(fields)-set(LABELS)
    if unknown:raise ValueError('Unknown caption fields: '+', '.join(sorted(unknown)))
    if not any(value.strip() for value in fields.values()):raise ValueError('Enter at least one caption section')
    lines=[]
    for heading,items in SECTIONS:
        lines.append(heading)
        if heading=='Arrangement':lines.append('Instrument Lifecycle Description (Primary/Secondary Layering):')
        for key,label in items:lines.append(label+': '+fields.get(key,'').strip())
    return '\n'.join(lines)+'\n'
