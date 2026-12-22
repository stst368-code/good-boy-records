"""Observed template compatibility and nearest saved caption for a recipe."""
from .caption_components import library, component_id


def context(folder, recipe, selected, excluded=()):
    data = library(folder, recipe.root)
    components, templates = data['components'], data['templates']
    occurrences = {uid: {ref[0] for ref in c['evidence']} for uid, c in components.items()}
    tags = set(selected) & occurrences.keys()
    for kind, value in [('key', f'{recipe.key} {recipe.scale}' if recipe.key and recipe.scale else None),
                        ('meter', recipe.meter)]:
        if value:
            uid = component_id(recipe.root, kind, value)
            if uid in occurrences:
                tags.add(uid)
    all_templates = set(templates)
    tempos = {}
    for uid, c in components.items():
        if c['kind'] == 'tempo':
            bounds = [int(n.strip()) for n in c['label'].split('–')]
            for t in occurrences[uid]:
                tempos[t] = (min(bounds), max(bounds))
    # Exact conditional frequency. If the selected combination has no
    # precedent, show the closest available contexts and make that explicit.
    matches = {t: sum(t in occurrences[k] for k in tags) for t in all_templates}
    maximum = max(matches.values(), default=0)
    pool = {t for t in all_templates if matches[t] == maximum}
    scores = {}
    for uid, seen in occurrences.items():
        others = tags - {uid}
        if not others:
            continue
        joint = set.intersection(*(occurrences[k] for k in others))
        scores[uid] = round(100 * len(seen & joint) / len(joint), 1) if joint else 0
    def span(group):
        ranges = [tempos[t] for t in group if t in tempos]
        return {'min': min(r[0] for r in ranges), 'max': max(r[1] for r in ranges),
                'count': len(ranges)} if ranges else None

    style_tags = set(recipe.styles) & occurrences.keys()
    style_pool = set.intersection(*(occurrences[k] for k in style_tags)) if style_tags else set()
    nearest = None
    # The reference must be independent of the draft, including copies and
    # historical revisions. Keep the full evidence pool for compatibility.
    source = ' '.join((recipe.source_text or '').split())
    candidates = {t for t in templates if t not in excluded and
                  (not source or ' '.join((folder / templates[t]['path']).read_bytes().decode('utf-8-sig').split()) != source)}
    if candidates and (tags or recipe.tempo or recipe.source_text):
        weights = {k: 3 if components[k]['kind'] == 'style' else 1 for k in tags}
        def rank(t):
            match = sum(w for k, w in weights.items() if t in occurrences[k])
            distance = 0
            if recipe.tempo:
                if t not in tempos:
                    distance = 1000
                else:
                    lo, hi = tempos[t]
                    distance = max(0, lo - (recipe.tempo.upper or recipe.tempo.bpm), recipe.tempo.bpm - hi)
            return (-match, distance, t)
        winner = min(candidates, key=rank)
        template = templates[winner]
        nearest = {'id': winner, 'source': template['source'], 'revision': template['revision'],
                   'caption': (folder / template['path']).read_bytes().decode('utf-8-sig'),
                   'matched': matches[winner], 'selected': len(tags)}
    return {'scores': scores, 'tag_count': len(tags), 'joint_count': len(pool) if maximum == len(tags) else 0,
            'root_tempo': span(all_templates), 'style_tempo': span(style_pool) if style_tags else None,
            'context_tempo': span(pool) if tags and maximum == len(tags) else None, 'nearest': nearest}
