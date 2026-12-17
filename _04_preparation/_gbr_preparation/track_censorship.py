"""Private phrase rules shared by every generation of the same song."""
from datetime import datetime, timezone
from hashlib import sha256
import json

from _gbr_censorship import Matcher, MODES, normalise


SONG_ID = 'SELECT song_id FROM generations WHERE id=?'
READ_RULES = 'SELECT value_json FROM platform_settings WHERE key>=? AND key<? ORDER BY key'
MAX_RULES = 256


def rule_prefix(recording):
    if not recording or recording['song_id'] is None:
        raise KeyError('Recording has no linked track')
    key = sha256(str(recording['song_id']).encode()).hexdigest()
    return f'censor-track-v1:{key}:'


def rule_bounds(prefix):
    # Rule keys append lowercase hex, which sorts below this upper bound in SQLite.
    return prefix, prefix + 'g'


def phrases(rows):
    return sorted(json.loads(row['value_json']) for row in rows)


def edit_rule(prefix, body):
    action, phrase = body.get('action'), body.get('phrase')
    if action not in ('add', 'remove'):
        raise ValueError('Choose whether to add or remove the track rule')
    if not isinstance(phrase, str) or len(phrase) > 200:
        raise ValueError('Use a word or phrase of up to 200 characters')
    term = normalise(phrase)
    if not term or len(term) > 200 or len(term.split()) > 12:
        raise ValueError('Use a phrase of up to 12 tokens')
    key = prefix + sha256(term.encode()).hexdigest()
    if action == 'remove':
        return term, ('DELETE FROM platform_settings WHERE key=?', (key,))
    # One key per phrase makes independent edits commute on SQLite and D1.
    statement = ('INSERT OR IGNORE INTO platform_settings(key,value_json,updated_at) '
                 'SELECT ?,?,? WHERE (SELECT COUNT(*) FROM platform_settings WHERE key>=? AND key<?)< ?')
    params = (key, json.dumps(term, ensure_ascii=False), datetime.now(timezone.utc).isoformat(),
              *rule_bounds(prefix), MAX_RULES)
    return term, (statement, params)


def confirm_edit(body, term, rules):
    if body.get('action') == 'add' and term not in rules:
        raise ValueError(f'Use up to {MAX_RULES} censorship phrases per track')
    return rules


def get_rules(db, gid):
    prefix = rule_prefix(db.one(SONG_ID, (gid,)))
    return phrases(db.all(READ_RULES, rule_bounds(prefix)))


def change_rules(db, gid, body):
    prefix = rule_prefix(db.one(SONG_ID, (gid,)))
    term, (sql, params) = edit_rule(prefix, body)
    with db.transaction() as connection:
        connection.execute(sql, params)
        rules = phrases(connection.execute(READ_RULES, rule_bounds(prefix)).fetchall())
    return confirm_edit(body, term, rules)


def apply_rules(words, rules):
    """Materialize the track rule for playback, preserving per-take overrides."""
    if not rules:
        return words
    entries = [{'id': term, 'term': term, 'normalised': term, 'enabled': True, 'modes': MODES}
               for term in rules]
    marked = set(Matcher({'entries': entries}).analyse(words, 'profanity')['matched'])
    return [{**word, 'censor_override': 'always'}
            if i in marked and (word.get('censor_override') or 'auto') == 'auto' else word
            for i, word in enumerate(words)]
