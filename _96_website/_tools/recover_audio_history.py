"""Recover audio measurements from a legacy catalogue without importing unlinked recordings."""
import argparse
from collections import defaultdict
import csv
import json
import math
from pathlib import Path, PureWindowsPath
import re
import unicodedata

METRICS = {
    'tempo_bpm': 'estimated_tempo',
    'spectral_bandwidth_hz': 'spectral_bandwidth',
    'spectral_rolloff_85_hz': 'spectral_rolloff_85',
    'onset_density_per_second': 'historical_onsets_per_second',
}
RECIPE = {
    'sampler':'sampler_name','scheduler':'scheduler','sampler_steps':'sampler_steps',
    'sampler_cfg':'sampler_cfg','encoder_cfg':'text_encoder_cfg','top_k':'top_k',
}


def title_key(value):
    return re.sub(r'[^\w]+','-',unicodedata.normalize('NFKC',str(value or '')).casefold()).strip('-')


def stem(value):
    return title_key(PureWindowsPath(value or '').stem)


def seeds(encoder,sampler):
    values=tuple(str(value) for value in (encoder,sampler))
    return values if all(value.isascii() and value.isdecimal() for value in values) else None


def number(value):
    try:
        result=float(value)
        return result if math.isfinite(result) else None
    except (TypeError,ValueError):
        return None


def same_duration(left,right):
    left,right=number(left),number(right)
    return left is not None and right is not None and left>0 and abs(left-right)<=.004


def recipe_agreement(recording,legacy):
    for recipe,field in RECIPE.items():
        value,reference=recording.get(recipe),legacy.get(field)
        if value is None or reference in (None,''):
            return False
        if recipe in {'sampler','scheduler'}:
            if str(value).casefold()!=reference.casefold():return False
        elif number(value) is None or number(reference) is None or abs(number(value)-number(reference))>1e-6:
            return False
    return True


def recover(recordings,archive,scan):
    files=defaultdict(dict);recipes=defaultdict(dict);hashes={}
    for row in scan:
        digest=row['file_sha256']
        if not re.fullmatch('[0-9a-f]{64}',digest) or row['analysis_error']:
            continue
        hashes[digest]=row
        files[stem(row['filename'])][digest]=row
        if key:=seeds(row['text_encoder_seed'],row['sampler_seed']):
            recipes[key][digest]=row
    archive_identity=defaultdict(list)
    for row in archive:
        if key:=seeds(row['encoder_seed'],row['sampler_seed']):
            archive_identity[(stem(row['audio_file']),key)].append(row)
    candidates=defaultdict(list)
    for recording in recordings:
        filename=stem(recording['audio_file'])
        title=title_key(recording['title'])
        key=seeds(recording['encoder_seed'],recording['sampler_seed'])
        verified={}
        # Files that retain the original basename and exact decoded duration.
        for digest,row in files[filename].items():
            if same_duration(recording['duration'],row['duration_seconds']):
                other=seeds(row['text_encoder_seed'],row['sampler_seed'])
                if not key or not other or key==other:
                    verified[digest]=row,'filename-duration'
        # A renamed recording still needs the same song, both seeds and recipe.
        for digest,row in recipes.get(key,{}).items():
            candidate=stem(row['filename'])
            if (title and (candidate==title or candidate.startswith(title+'-'))
                and same_duration(recording['duration'],row['duration_seconds'])
                and recipe_agreement(recording,row)):
                verified[digest]=row,'song-seeds-recipe-duration'
        # The Porto archive stored compressed-file hashes. Studio uses decoded
        # PCM hashes. Bridge only through a unique Porto recording with the same
        # filename, both seeds and duration.
        legacy=archive_identity.get((filename,key),[])
        if len(legacy)==1 and same_duration(recording['duration'],legacy[0]['duration']):
            digest=legacy[0]['audio_hash']
            row=hashes.get(digest)
            if row and same_duration(recording['duration'],row['duration_seconds']):
                verified[digest]=row,'porto-file-sha256'
        if len(verified)==1:
            digest,(row,method)=next(iter(verified.items()))
            metrics={dest:round(value,5) for source,dest in METRICS.items()
                     if (value:=number(row[source])) is not None and value>0}
            if metrics:
                candidates[digest].append((recording['id'],{'method':method,'measurements':metrics}))
    return {'format':'gbr-audio-history-v1','recordings':dict(matches[0] for matches in candidates.values() if len(matches)==1)}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--research',required=True,type=Path)
    parser.add_argument('--archive',required=True,type=Path)
    parser.add_argument('--scan',required=True,type=Path)
    parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args()
    research=json.loads(args.research.read_text(encoding='utf-8-sig'))
    archive=json.loads(args.archive.read_text(encoding='utf-8-sig'))
    if research.get('format')!='gbr-platform-analytics-v1' or archive.get('format')!='gbr-generation-analytics-v1':
        raise ValueError('Choose the Studio research and Porto analytics exports')
    csv.field_size_limit(100_000_000)
    with args.scan.open(encoding='utf-8-sig',newline='') as stream:
        data=recover(research['generations'],archive['generations'],csv.DictReader(stream))
    args.output.write_text(json.dumps(data,sort_keys=True,indent=2)+'\n',encoding='utf-8')
    from collections import Counter
    print('Recovered audio measurements',dict(Counter(row['method'] for row in data['recordings'].values())))


if __name__=='__main__':
    main()
