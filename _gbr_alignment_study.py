"""Compare a frozen automatic alignment with the saved source-clock lyric edit."""
from _gbr_alignment import lane, timed


def window_seconds(value):
    if type(value) is not int or not 6 <= value <= 48:
        raise ValueError('Use a lyric alignment window from 6 to 48 seconds')
    return value


def comparison(automatic, project, duration):
    baseline = {word['id']: word for word in automatic['words']}
    lanes = {name: {'compared': 0, 'adjusted': 0, 'start_error_ms': 0, 'end_error_ms': 0,
                    'estimated_initially': 0} for name in ('primary', 'secondary')}
    differences = []
    for word in project['words']:
        original = baseline.get(word['id'])
        if not original or word.get('omitted') or original.get('omitted') or original.get('confirmed'):
            continue
        if (word.get('source_text') or word['text']) != (original.get('source_text') or original['text']):
            continue
        name = 'secondary' if lane(original) else 'primary'
        stats = lanes[name]
        if original.get('estimated'):
            stats['estimated_initially'] += 1
            continue
        if word.get('estimated') or not timed(original, duration) or not timed(word, duration):
            continue
        start = round((word['start'] - original['start']) * 1000)
        end = round((word['end'] - original['end']) * 1000)
        stats['compared'] += 1
        stats['adjusted'] += max(abs(start), abs(end)) >= 20
        stats['start_error_ms'] += abs(start)
        stats['end_error_ms'] += abs(end)
        differences.append({'id': word['id'], 'text': word['text'], 'lane': name,
                            'start_delta_ms': start, 'end_delta_ms': end})
    refinement = automatic.get('refinement') or {}
    summary = {'version': 1, 'audio_seconds': round(duration, 3), 'lanes': lanes,
               'window_seconds': refinement.get('window_seconds'),
               'backing_window_seconds': refinement.get('backing_window_seconds'),
               'windows': refinement.get('windows'), 'alignment_version': automatic.get('alignment_version')}
    return summary, differences


def export_review(song, automatic, yaml):
    summary, differences = comparison(automatic, song['project'], song['source_duration'])
    return {'source_yaml': yaml, 'source_sha256': song['source_sha256'],
            'alignment_task_id': automatic.get('lyric_task_id'), 'automatic': automatic,
            'edited_revision_id': song['revision_id'], 'approved': song['project']['approved'],
            'edited_words': song['project']['words'], 'differences': differences, 'summary': summary}
