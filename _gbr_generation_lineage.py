"""Rank distinct recorded takes using their original generation metadata."""

from collections import Counter, defaultdict
from datetime import date, datetime, timezone
import re
import unicodedata
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


LEVELS = ('overall', 'song', 'variant', 'cluster', 'style')
SCOPES = ('studio', 'synced', 'archive')
LEDGER_ROWS = """WITH linked AS (
    SELECT l.review_generation_id, MIN(l.run_id) run_id
    FROM generation_output_links l JOIN generation_runs r ON r.id=l.run_id
    WHERE r.status='succeeded'
    GROUP BY l.review_generation_id HAVING COUNT(*)=1
)
SELECT g.id generation_id,g.audio_id recording_id,g.song_id song_key,g.original_filename audio_file,
    COALESCE(r.title,json_extract(m.parsed_json,'$.title'),s.title) title,
    COALESCE(r.song_id,json_extract(m.parsed_json,'$.song_id'),json_extract(m.parsed_json,'$.canonical_song_id')) song_id,
    COALESCE(r.variant_id,json_extract(m.parsed_json,'$.variant_id')) variant_id,
    COALESCE(r.cluster,json_extract(m.parsed_json,'$.cluster')) cluster,
    COALESCE(r.style,json_extract(m.parsed_json,'$.style'),json_extract(m.parsed_json,'$.style_primary')) style,
    r.id run_id,r.completed_at completed_at,
    COALESCE(json_extract(m.parsed_json,'$.generation_timestamp'),json_extract(m.parsed_json,'$.timestamp')) explicit_timestamp,
    json_extract(m.parsed_json,'$.generation_datetime') generation_datetime,
    g.generation_timestamp,g.created_at indexed_at,m.encoder_seed,m.sampler_seed
FROM generations g JOIN songs s ON s.id=g.song_id
LEFT JOIN generation_metadata m ON m.generation_id=g.id
LEFT JOIN linked l ON l.review_generation_id=g.id LEFT JOIN generation_runs r ON r.id=l.run_id"""


def key(value):
    if not isinstance(value, (str, int)) or isinstance(value, bool):
        return ''
    return ' '.join(unicodedata.normalize('NFKC', str(value)).casefold().split())


def recording_id(row):
    return row.get('recording_id') or row.get('audio_hash') or row.get('id')


def archive_rows(report):
    """Adapt the existing public research export, which predates lineage."""
    for row in report['generations']:
        song_id = key(row.get('song_id'))
        legacy = re.fullmatch(r'[0-9a-f]{64}', song_id)
        yield {**row, 'recording_id': recording_id(row), 'song_id': '' if legacy else song_id,
               'song_key': song_id, 'style': row.get('version'),
               'explicit_timestamp': row.get('generation_timestamp') if row.get('run_id') else None}


def timestamp(value):
    if not isinstance(value, (str, int)) or isinstance(value, bool):
        return None
    text = str(value).strip()
    try:
        if len(text) == 10 and text.isascii() and text.isdecimal():
            stamp = datetime.strptime(text, '%y%m%d%H%M')
        else:
            stamp = datetime.fromisoformat(text.replace('Z', '+00:00'))
        if stamp.tzinfo is None:
            try:
                local = ZoneInfo('Europe/London')
            except ZoneInfoNotFoundError:
                local = timezone.utc
            stamp = stamp.replace(tzinfo=local)
        return stamp.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


def rank_history(rows, *, scope, through):
    """Count the successful, indexed audio once, even if its source or tags were copied."""
    unique = {}
    title_keys = defaultdict(set)
    for row in rows:
        identifier = recording_id(row)
        if not identifier:
            continue
        song, title = key(row.get('song_id')), key(row.get('title'))
        if song and title:
            title_keys[title].add(song)
        stamp = next((parsed for field in ('completed_at', 'explicit_timestamp', 'generation_datetime',
                                            'generation_timestamp', 'indexed_at')
                      if (parsed := timestamp(row.get(field))) is not None), None)
        if stamp is None:
            continue
        variant = key(row.get('variant_id'))
        cluster = key(row.get('cluster'))
        style = key(row.get('style'))
        priority = (not row.get('run_id'), not bool(song), not bool(variant), not bool(cluster), not bool(style),
                    stamp, row.get('generation_id') or '')
        if identifier not in unique or priority < unique[identifier][0]:
            unique[identifier] = (priority, stamp, song, title, key(row.get('song_key')), variant, cluster, style)

    counts = Counter()
    ranked = {}
    ordered = sorted(unique.items(), key=lambda pair: (pair[1][1], pair[0]))
    for overall, (identifier, (_, _, song, title, legacy_song, variant, cluster, style)) in enumerate(ordered, 1):
        candidates = title_keys[title]
        # Join an older title-only entry to a catalogue song only when the title is unambiguous.
        song = song or (next(iter(candidates)) if len(candidates) == 1 else legacy_song)
        ranks = {'scope': scope, 'through': through, 'overall': overall}
        group = ()
        for level, value in zip(LEVELS[1:], (song, variant, cluster, style)):
            if not value:
                break
            group += (value,)
            counts[group] += 1
            ranks[level] = counts[group]
        ranked[identifier] = ranks
    return ranked


def projection(value):
    """Only public ranks and their origin cross a publication boundary."""
    if not isinstance(value, dict) or value.get('scope') not in SCOPES:
        return None
    try:
        through = date.fromisoformat(value['through']).isoformat()
    except (KeyError, TypeError, ValueError):
        return None
    clean = {'scope': value['scope'], 'through': through}
    for level in LEVELS:
        number = value.get(level)
        if type(number) is not int or not 0 < number <= 2**53-1:
            break
        if len(clean) > 2 and number > next(reversed(clean.values())):
            break
        clean[level] = number
    return clean if 'overall' in clean else None


def public_lineage(tracks, rows, ranks, *, legacy_rows=(), receipts=()):
    """Resolve published IDs by receipt, recording hash or an exact legacy seed match."""
    prefixes = defaultdict(set)
    files = defaultdict(list)
    for row in rows:
        identifier = recording_id(row)
        if not identifier:
            continue
        prefixes[identifier[:16]].add(identifier)
        filename = key(row.get('audio_file'))
        if filename:
            files[filename].append(row)
    ledger_ids = defaultdict(set)
    for receipt in receipts:
        ledger_ids[receipt['release_id']].add(receipt['recording_id'])
    historical = defaultdict(set)
    for row in legacy_rows:
        release_id = row.get('catalogue_id')
        if not release_id:
            continue
        for candidate in files[key(row.get('audio_file'))]:
            if all(row.get(seed) not in (None, '') and str(row[seed]) == str(candidate.get(seed))
                   for seed in ('encoder_seed', 'sampler_seed')):
                historical[release_id].add(recording_id(candidate))

    results = {}
    for track in tracks:
        release_id = track.get('id', '')
        if not release_id or track.get('visibility', 'public') != 'public':
            continue
        matches = ledger_ids[release_id]
        if not matches and re.fullmatch(r'gbr-.+-[0-9a-f]{16}', release_id):
            matches = prefixes[release_id.rsplit('-', 1)[-1]]
        if not matches:
            matches = historical[release_id]
        if len(matches) == 1 and (rank := ranks.get(next(iter(matches)))):
            results[release_id] = rank
    return results
