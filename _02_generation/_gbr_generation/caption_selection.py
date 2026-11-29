"""Caption sampling and review evidence, without changing catalogue or review rows."""
from bisect import bisect_left, bisect_right
from collections import defaultdict
import json

BANDS = {'any', 'unused', 'low', 'average', 'high'}


def band(percentile):
    if percentile is None:return 'unrated'
    return 'low' if percentile < 30 else 'high' if percentile > 70 else 'average'


def caption_statistics(db, styles, reference_root):
    """Use latest recording assessments, exact template IDs or exact caption text.

    Percentiles are relative to reviewed recordings, with tied ratings sharing
    their midpoint rank. Root scores pool recordings rather than averaging the
    averages of differently sized caption sets.
    """
    scores = sorted(row['average'] for row in db.all('SELECT average FROM latest_reviews'))
    def percentile(score):
        if score is None or not scores:return None
        if len(scores)==1:return 50.
        return max(0.,min(100.,100 * (bisect_left(scores,score)+(bisect_right(scores,score)-1))/2/(len(scores)-1)))
    templates = styles.by_id
    root_names={row['cluster'].casefold():row['cluster'] for row in templates.values()}
    records={};linked=set()
    tables={row['name'] for row in db.all("SELECT name FROM sqlite_master WHERE type='table'")}
    native={'generation_runs','generation_output_links','generation_artifacts'}.issubset(tables)
    for row in (db.all('''SELECT r.id,r.template_id,r.cluster,r.requested_json,g.audio_id,v.average
        FROM generation_runs r LEFT JOIN generation_output_links l ON l.run_id=r.id
        LEFT JOIN generations g ON g.id=l.review_generation_id
        LEFT JOIN latest_reviews v ON v.audio_id=g.audio_id
        WHERE r.status='succeeded' OR l.run_id IS NOT NULL
          OR EXISTS(SELECT 1 FROM generation_artifacts a WHERE a.run_id=r.id AND a.kind='audio')''') if native else []):
        key='audio:'+row['audio_id'] if row['audio_id'] else 'run:'+row['id']
        record=records.setdefault(key,{'ids':set(),'roots':set(),'score':row['average']})
        root=root_names.get(str(row['cluster'] or '').casefold())
        if root:record['roots'].add(root)
        request=json.loads(row['requested_json'] or '{}')
        record['ids'].update(t for t in (row['template_id'],request.get('caption_mix_partner')) if isinstance(t,str) and t in templates)
        if row['audio_id']:linked.add(row['audio_id'])
    normalize=lambda text:' '.join(str(text or '').split())
    texts=defaultdict(set)
    for identifier,row in templates.items():
        path=(reference_root/row.get('template','').replace('\\','/')).resolve()
        if not path.is_relative_to(reference_root.resolve()):continue
        try:text=normalize(path.read_text(encoding='utf-8-sig'))
        except (OSError,UnicodeError):continue
        if text:texts[text].add(identifier)
    for row in db.all('''SELECT g.audio_id,m.parsed_json,v.average FROM generations g
        JOIN generation_metadata m ON m.generation_id=g.id LEFT JOIN latest_reviews v ON v.audio_id=g.audio_id'''):
        if row['audio_id'] in linked:continue
        metadata=json.loads(row['parsed_json'])
        ids=set(texts.get(normalize(metadata.get('caption')),set()))
        for field in ('template_id','caption_template_id','original_style','style'):
            value=metadata.get(field)
            if isinstance(value,str) and value in templates:ids.add(value)
        root=root_names.get(str(metadata.get('cluster') or '').casefold())
        if ids or root:
            record=records.setdefault('audio:'+row['audio_id'],{'ids':set(),'roots':set(),'score':row['average']});record['ids'].update(ids)
            if root:record['roots'].add(root)
    sets=defaultdict(dict);roots=defaultdict(dict)
    for key,record in records.items():
        for identifier in record['ids']:
            sets[identifier][key]=record['score'];record['roots'].add(templates[identifier]['cluster'])
        for root in record['roots']:roots[root][key]=record['score']
    def summary(items):
        rated=[score for score in items.values() if score is not None]
        rank=sum(percentile(score) for score in rated)/len(rated) if rated else None
        return {'generations':len(items),'reviewed':len(rated),'average':sum(rated)/len(rated) if rated else None,
                'percentile':rank,'band':band(rank)}
    return {'sets':{key:summary(sets[key]) for key in templates},
            'groups':{row['cluster']:summary(roots[row['cluster']]) for row in templates.values()}}


def eligible(identifier, statistics, templates, set_band='any', group_band='any'):
    def matches(summary, wanted):
        if wanted=='any':return True
        if wanted=='unused':return summary['generations']==0
        return summary['band']==wanted
    return matches(statistics['sets'][identifier],set_band) and matches(statistics['groups'][templates[identifier]['cluster']],group_band)


def sample_captions(pool, templates, count, group_count, rng):
    if group_count is None:return rng.sample(pool,min(count,len(pool)))
    groups=defaultdict(list)
    for identifier in pool:groups[templates[identifier]['cluster']].append(identifier)
    chosen=rng.sample(list(groups),min(group_count,len(groups)))
    return [identifier for group in chosen for identifier in rng.sample(groups[group],min(count,len(groups[group])))]
