"""Initial Preparation state for a take whose original audio has verified."""
from _gbr_lyrics import language_value
from _gbr_preparation.editorial import lyric_words, position_lyrics
from _gbr_preparation.mastering import DEFAULT_MIX

from .codec import canonical, sha

MAX_GZIP_SOURCE = 512 * 1024**2


def metadata_records(gid,value):
    value=value or {}
    yaml=value.get('yaml') or ''
    metadata=value.get('metadata') or {}
    if not isinstance(yaml,str) or not isinstance(metadata,dict):
        raise ValueError('Invalid recording metadata')
    if not yaml and not metadata:return []
    return [{'table':'generation_metadata','values':{
        'generation_id':gid,'yaml_sha256':sha(yaml.encode()) if yaml else None,
        'raw_yaml':yaml or None,'parsed_json':canonical(metadata),'embedded_json':'{}',
        'metadata_status':'valid' if yaml else 'embedded',
    }}]


def initial_bundle(recording, source, metadata, yaml, waveform=None):
    duration = source['duration']
    lyrics = metadata.get('lyrics') or ''
    language = language_value(metadata.get('language'), lyrics)
    words = position_lyrics(lyric_words(lyrics, language), duration)
    if metadata.get('censor_ignores'):
        from _gbr_censorship import Matcher,entry
        matcher=Matcher({'entries':[entry({'term':t,'modes':['profanity','corporate']},True) for t in metadata['censor_ignores']]})
        for i in matcher.analyse([{k:v for k,v in w.items() if k not in ('start','end')} for w in words],'corporate')['matched']:words[i]['censor_override']='never'
    lyric_hash = sha(canonical([metadata.get('language') or 'en', lyrics]).encode())
    project = {
        'version': 1,
        'segments': [{'id': sha(recording['generation_id'].encode())[:32], 'kind': 'audio',
                      'start': 0, 'end': duration, 'mode': 'normal', 'gain_db': 0, 'effects': [],
                      'effect_offset': 0, 'label': 'Original music'}],
        'sounds': [], 'words': words, 'approved': False, 'language': language,
        'artwork_id': None, 'stem_task_id': None, 'mix': {**DEFAULT_MIX, 'limiter_db': -1},
        'lighting': {'sensitivity': 1, 'cues': []},
    }
    return {
        'recording': recording, 'source': source,
        'song': {'project': project, 'input_artifact_id': None, 'lyrics_sha256': lyric_hash},
        'waveform': waveform or {'format': 'gbr-waveform-v2', 'source_sha256': source['sha256'],
                                 'duration': duration, 'sample_rate': source['sample_rate'],
                                 'channels': source['channels'], 'peak_step': 1, 'peaks': [],
                                 'snap_points': []},
        'editorial': {'words': words, 'approved': False, 'language': language, 'duration': duration,
                      'sensitivity': 1, 'sections': [], 'features': None, 'lyric_task_id': None},
        'yaml': {'metadata': metadata, 'yaml': yaml, 'original_yaml': yaml,
                 'sha256': sha(yaml.encode()), 'editable': False},
        'assets': [],
    }
