"""Current genre labels for Studio. Never rewrite source YAML or caption text."""
import json

BRASS = 'British Brass Band'
TRADITIONAL = 'Roots, Traditional & Global'


def canonical_root(name):
    if isinstance(name, str) and name.strip().casefold() == BRASS.casefold():
        return TRADITIONAL
    return name


def normalize_genres(document):
    """Apply the catalogue mapping to decoded metadata after verifying its source."""
    if isinstance(document, dict):
        for field in ('cluster', 'parent_genre'):
            if field in document:
                document[field] = canonical_root(document[field])
        for key in ('metadata', 'recording', 'preview_genre', 'track', 'genre', 'yaml'):
            if isinstance(document.get(key), dict):
                normalize_genres(document[key])
    return document


def hydrated_genres(column, text):
    """A verified external payload may predate the D1 projection of its fields."""
    if (column not in ('parsed_json', 'effective_json', 'recipe_json', 'source_json')
            or not isinstance(text, str) or BRASS not in text):
        return text
    try:
        value = json.loads(text)
    except ValueError:
        return text
    return json.dumps(normalize_genres(value), ensure_ascii=False, separators=(',', ':'))


def migrate_local(conn):
    """Backfill each available field once and guard later imports from old workers."""
    fields = (
        ('songs', 'cluster', None),
        ('generation_runs', 'cluster', None),
        ('generation_runs', 'effective_json', '$.cluster'),
        ('generation_metadata', 'parsed_json', '$.cluster'),
        ('processing_tasks', 'recipe_json', '$.track.genre.parent_genre'),
    )
    triggers = {row[0] for row in conn.execute(
        "SELECT name FROM sqlite_schema WHERE type='trigger' AND name LIKE 'gbr_brass_%'")}
    for table, column, path in fields:
        prefix = f'gbr_brass_{table}_{column}'
        if all(prefix + event in triggers for event in ('_insert', '_update')):
            continue
        if column not in {row[1] for row in conn.execute(f'PRAGMA table_info({table})')}:
            continue
        # Only these fixed identifiers, paths and literal labels enter the trigger SQL.
        match = f"{{col}} = '{BRASS}'"
        replacement = f"'{TRADITIONAL}'"
        if path:
            match = (f"CASE WHEN instr({{col}}, '{BRASS}') AND json_valid({{col}}) "
                     f"THEN json_extract({{col}}, '{path}') END = '{BRASS}'")
            replacement = f"json_set({column}, '{path}', {replacement})"
        update = f'UPDATE {table} SET {column} = {replacement}'
        conn.execute(f'{update} WHERE ' + match.format(col=column))
        for suffix, event in (('_insert', 'INSERT'), ('_update', 'UPDATE OF ' + column)):
            conn.execute(f'CREATE TRIGGER IF NOT EXISTS {prefix}{suffix} AFTER {event} ON {table} '
                         'WHEN ' + match.format(col='NEW.' + column) +
                         f' BEGIN {update} WHERE rowid = NEW.rowid; END')
