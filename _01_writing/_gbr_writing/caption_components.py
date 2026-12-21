"""Build a root-scoped library directly from the versioned caption catalogue."""
import argparse
from collections import Counter, defaultdict
import csv
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re

from .caption_fields import split_caption
from .caption_terms import FIELDS, MATCHERS, normal

SOURCES = {'minimax': ('official', '_minimax_templates'), 'custom': ('custom', '_custom_templates'),
           'llm': ('custom', '_llm_templates'), 'sample': ('custom', '_minimax_templates')}
NEGATIVE = re.compile(r"\b(?:no|not|never|without|avoid(?:ing)?|absent|lack(?:s|ing)?|free of|instead of|rather than|reminiscent of|likely|mimic(?:s|king)?|replac(?:es|ing)|resembling)\b")
BOUNDARY = re.compile(r'[;:)]|\b(?:but|however|instead uses|while|yet)\b')
BPM = re.compile(r'\bbpm\s+(?:is\s+)?(\d{2,3}(?:\s*[-–]\s*\d{2,3})?)\b|\b(\d{2,3}(?:\s*[-–]\s*\d{2,3})?)\s*bpm\b', re.I)
KEY = re.compile(r'\b(?:key is |in )([A-G][#b]?)(?:, and scale is)? (major|minor)\b', re.I)
METER = re.compile(r'\b(?:[2-9]|1[012])/(?:2|4|8|16)\b')
SENTENCE = re.compile(r'(?<=[.!?])\s+|\n+')
ROLE = re.compile(r'^(Tertiary|Bass|Atmospheric Textures|Percussive Accents|Ensemble Sections|Synthesizers):', re.I)


def catalogue(folder):
    rows = defaultdict(list)
    seen = set()
    with (folder / 'styles.csv').open(encoding='utf-8-sig', newline='') as stream:
        for row in csv.DictReader(stream):
            root, uid = row['cluster'].strip(), row['ID'].strip()
            if not root or not uid or uid in seen:
                raise ValueError('Missing root or missing/duplicate caption ID: ' + uid)
            seen.add(uid)
            relative = Path(row['template'].replace('\\', '/'))
            source = row.get('template_source') or ('minimax' if relative.parts[:1] == ('_minimax_templates',) else 'custom')
            if source not in SOURCES:
                raise ValueError('Invalid caption source: ' + uid)
            origin, prefix = SOURCES[source]
            if relative.parts[:1] != (prefix,) or '..' in relative.parts or relative.suffix != '.txt':
                raise ValueError('Invalid caption path: ' + uid)
            styles = tuple(row.get(k, '').strip() for k in ('style_primary', 'style_secondary', 'style_tertiary'))
            rows[root].append((uid, origin, relative, styles))
    return dict(sorted(rows.items()))


def roots(folder):
    return [{'root': name, 'official': sum(row[1] == 'official' for row in rows),
             'custom': sum(row[1] == 'custom' for row in rows)}
            for name, rows in catalogue(folder).items()]


def component_id(root, kind, label):
    key = json.dumps([root, kind, normal(label)], ensure_ascii=False)
    return sha256(key.encode()).hexdigest()[:24]


def terms(field, sentence):
    if field == 'basic':
        for match in BPM.finditer(sentence):
            yield 'tempo', re.sub(r'\s*[-–]\s*', '–', match[1] or match[2]), False
        for match in KEY.finditer(sentence):
            yield 'key', match[1].capitalize() + ' ' + match[2].lower(), False
        for meter in METER.findall(sentence):
            yield 'meter', meter, False
    for clause in BOUNDARY.split(normal(sentence)):
        negative = NEGATIVE.search(clause)
        for kind in FIELDS[field]:
            pattern, aliases = MATCHERS[kind]
            for match in pattern.finditer(clause):
                # An exclusion or a comparison is evidence for review only.
                uncertain = bool(negative and negative.start() < match.start())
                if kind == 'instrument' and re.match(r' (?:like|style|inspired|mimic)', clause[match.end():]):
                    uncertain = True
                if kind == 'section' and match[0] == 'solo' and re.match(r' (?:male|female|voice|vocal|lead)', clause[match.end():]):
                    continue
                if kind == 'instrument' and match[0] == 'bass' and clause[match.end():].startswith(' baritone'):
                    continue
                yield kind, aliases[match[0]], uncertain


def library(folder, root, source='both'):
    rows = catalogue(folder).get(root)
    if not rows:
        raise ValueError('Choose an existing caption root')
    if source not in ('official', 'custom', 'both'):
        raise ValueError('Choose official, custom or both')
    folder = folder.resolve()
    files = []
    for uid, origin, relative, styles in rows:
        if source != 'both' and source != origin:
            continue
        path = (folder / relative).resolve()
        if not path.is_relative_to(folder):
            raise ValueError('Caption outside reference directory: ' + uid)
        try:
            stat = path.stat()
            stamp = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
        except OSError:
            stamp = None
        files.append((uid, origin, relative, styles, stamp))
    data = _build(folder, root, tuple(files))
    if source=='official':return data
    path=folder/'custom-components.json'
    if not path.is_file():return data
    manual=json.loads(path.read_text(encoding='utf-8'))
    items=dict(data['components'])
    for row in manual:
        if row['root']!=root:continue
        uid=component_id(root,row['kind'],row['label'])
        kind,label=row['kind'],row['label']
        item=items.get(uid,{'id':uid,'kind':kind,'label':label,'sources':[],'evidence':[]})
        refs=list(item['evidence'])
        pattern=re.compile(r'(?<!\w)'+re.escape(normal(label))+r'(?!\w)')
        for template_id,template in data['templates'].items():
            if template['source']!='custom':continue
            for field,sentences in template['sentences'].items():
                if kind.startswith('phrase.') and kind!='phrase.'+field:continue
                if kind not in FIELDS.get(field,()) and not kind.startswith('phrase.') and not (kind=='style' and field=='basic') and not (kind=='layer' and field=='secondary'):continue
                for i,sentence in enumerate(sentences):
                    if kind.startswith('phrase.'):
                        matched=normal(sentence)==normal(label)
                    else:
                        match=pattern.search(normal(sentence))
                        matched=bool(match and not NEGATIVE.search(normal(sentence)[:match.start()]))
                    ref=(template_id,field,i)
                    if matched and ref not in refs:refs.append(ref)
        items[uid]={**item,'sources':sorted(set(item['sources'])|{'custom'}),'evidence':refs}
    return {**data,'components':items}


def add_custom_component(folder,root,kind,label):
    from .caption_fields import LABELS
    from .caption_terms import VOCABULARY
    from uuid import uuid4
    if root not in catalogue(folder):raise ValueError('Choose an existing root')
    if kind not in {*VOCABULARY,'style','layer',*('phrase.'+k for k in LABELS if k!='basic')}:
        raise ValueError('Choose a valid reusable component category')
    label=label.strip()
    if not label or len(label)>500 or '\n' in label or '\r' in label:raise ValueError('Enter a single-line component name, up to 500 characters')
    uid=component_id(root,kind,label)
    if uid in library(folder,root)['components']:
        return {'id':uid,'kind':kind,'label':label,'existing':True}
    path=folder/'custom-components.json'
    rows=json.loads(path.read_text(encoding='utf-8')) if path.exists() else []
    rows.append({'root':root,'kind':kind,'label':label})
    temporary=path.with_name(path.name+'.'+uuid4().hex+'.tmp')
    temporary.write_text(json.dumps(rows,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');temporary.replace(path)
    return {'id':uid,'kind':kind,'label':label,'existing':False}


@lru_cache(maxsize=12)
def _build(folder, root, files):
    entries, templates, issues = {}, {}, []
    for uid, origin, relative, styles, stamp in files:
        path = folder / relative
        try:
            if stamp is None or stamp[1] > 200000:
                raise ValueError('Unavailable or over 200 KB')
            raw = path.read_bytes()
            fields = split_caption(raw.decode('utf-8-sig'))
        except (OSError, UnicodeError, ValueError) as exc:
            issues.append({'template': uid, 'reason': type(exc).__name__ + ': unreadable template'})
            continue
        sentences = {}
        templates[uid] = {'source': origin, 'path': relative.as_posix(),
                          'revision': sha256(raw).hexdigest(), 'sentences': sentences}

        def add(kind, label, field, index):
            key = kind, normal(label)
            if key not in entries:
                entries[key] = {'id': component_id(root, kind, label), 'kind': kind,
                                'label': label, 'evidence': []}
            evidence = entries[key]['evidence']
            ref = (uid, field, index)
            if not evidence or evidence[-1] != ref:
                evidence.append(ref)

        for field, value in fields.items():
            if not value:
                issues.append({'template': uid, 'field': field, 'reason': 'Empty field'})
                continue
            sentences[field] = SENTENCE.split(value.strip())
            classified = set()
            for index, sentence in enumerate(sentences[field]):
                if ROLE.match(sentence):
                    issues.append({'template': uid, 'field': field, 'index': index, 'reason': 'Additional layer'})
                uncertain = set()
                for kind, label, suspect in terms(field, sentence):
                    if suspect:
                        uncertain.add(label)
                    else:
                        add(kind, label, field, index)
                        classified.add(kind)
                if uncertain:
                    issues.append({'template': uid, 'field': field, 'index': index,
                                   'reason': 'Check exclusion or comparison', 'terms': sorted(uncertain)})
                # Keep complete wording, including behaviour not captured by the vocabulary.
                if field != 'basic':
                    add('phrase.' + field, sentence, field, index)
            if field == 'secondary' and re.match(r'No (?:secondary|traditional instrumental)', value, re.I):
                add('layer', 'No secondary instruments', field, 0)
                continue
            if field == 'secondary' and value.startswith('Non instrumentation sound'):
                add('layer', 'Non-musical sound', field, 0)
                continue
            required = {'primary': 'instrument', 'secondary': 'instrument', 'vocal_style': 'delivery'}
            if field in required and required[field] not in classified:
                issues.append({'template': uid, 'field': field, 'reason': 'Check unclassified ' + required[field]})
        # Custom style names can be song titles or revision names, so do not infer a genre from them.
        if origin == 'official':
            for i, style in enumerate(styles):
                if style:
                    add('style', style, 'catalogue', i)
        templates[uid]['styles'] = styles

    items = {}
    for item in entries.values():
        item['sources'] = sorted({templates[t]['source'] for t, _, _ in item['evidence']})
        items[item['id']] = item
    return {'root': root, 'templates': templates, 'components': items, 'review': issues}


def evidence(data, ref):
    uid, field, index = ref
    template = data['templates'][uid]
    text = template['styles'][index] if field == 'catalogue' else template['sentences'][field][index]
    return dict(template=uid, field=field, index=index, text=text, source=template['source'],
                revision=template['revision'], path=template['path'])


def page(data, kind='', q='', offset=0, limit=60, review=False, component=''):
    if review:
        rows = []
        for issue in data['review']:
            template = data['templates'].get(issue['template'], {})
            parts = template.get('sentences', {}).get(issue.get('field'), [])
            context = parts[issue['index']] if 'index' in issue else ' '.join(parts)
            rows.append(dict(issue, text=context))
    elif component:
        if component not in data['components']:
            raise ValueError('Unknown component for this root and source')
        rows = [evidence(data, ref) for ref in data['components'][component]['evidence']]
    else:
        rows = [dict(id=c['id'], kind=c['kind'], label=c['label'], sources=c['sources'],
                     occurrences=len(c['evidence'])) for c in data['components'].values()
                if (c['kind'] == kind if kind else not c['kind'].startswith('phrase.'))]
        rows.sort(key=lambda c: (-c['occurrences'], c['label'].casefold(), c['kind']))
    if q.strip():
        words = normal(q).split()
        rows = [r for r in rows if all(w in normal(' '.join(map(str, r.values()))) for w in words)]
    return {'root': data['root'], 'total': len(rows), 'items': rows[offset:offset + limit],
            'kinds': dict(Counter(c['kind'] for c in data['components'].values())),
            'review_count': len(data['review'])}


def export(folder, output):
    output.mkdir(parents=True, exist_ok=True)
    summary = []
    for row in roots(folder):
        data = library(folder, row['root'])
        filename = re.sub('[^a-z0-9]+', '-', row['root'].lower()).strip('-') + '.json'
        (output / filename).write_text(json.dumps(data, ensure_ascii=False), encoding='utf8')
        summary.append(dict(row, file=filename, indexed=len(data['templates']),
                            kinds=dict(sorted(Counter(c['kind'] for c in data['components'].values()).items())),
                            review=dict(sorted(Counter(i['reason'] for i in data['review']).items()))))
    (output / 'index.json').write_text(json.dumps(summary, indent=2), encoding='utf8')
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--references', type=Path, default=Path(__file__).resolve().parents[1] / '_references')
    args = parser.parse_args()
    for result in export(args.references, args.output):
        print(result['root'], result['indexed'], result['review'])


def sample_affinity(folder, root, caption):
    """Descriptive vocabulary/co-occurrence score, not a quality prediction.

    Each recognized positive component receives official support; each pair
    receives the overlap coefficient (co-occurrences / rarer component count).
    Unseen recognized terms and unseen pairs score zero. Arbitrary prose is
    outside the fixed vocabulary, not treated as a negative match.
    """
    try:
        data=library(folder,root,'official')
    except ValueError:
        return None
    templates=data['templates']
    if not templates:return None
    evidence={(v['kind'],normal(v['label'])):{t for t,_,_ in v['evidence']} for v in data['components'].values()}
    selected=set()
    for field,value in split_caption(caption).items():
        for sentence in SENTENCE.split(value):
            selected.update((kind,normal(label)) for kind,label,suspect in terms(field,sentence) if not suspect)
    if not selected:return None
    sets=[evidence.get(k,set()) for k in sorted(selected)]
    support=sum(bool(v) for v in sets)/len(sets)
    pairs=[len(left&right)/min(len(left),len(right)) if left and right else 0 for i,left in enumerate(sets) for right in sets[i+1:]]
    coherence=sum(pairs)/len(pairs) if pairs else None
    score=100*(support if coherence is None else (support+coherence)/2)
    corpus=sha256(json.dumps(sorted((k,v['revision']) for k,v in templates.items())).encode()).hexdigest()
    return {'score':round(score,2),'coverage':round(100*support,2),'cooccurrence':round(100*coherence,2) if coherence is not None else None,
            'components':len(sets),'matched':sum(bool(v) for v in sets),'samples':len(templates),'algorithm':'official-affinity-v1','corpus':corpus}
