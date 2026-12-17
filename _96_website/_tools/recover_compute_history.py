"""Join historical worker timings to research recordings without exposing raw worker logs."""
import argparse
from collections import defaultdict
import csv
import gzip
import json
import math
from pathlib import Path, PureWindowsPath


GPU_NAMES={
    'a40':'NVIDIA A40','rtx a5000':'NVIDIA RTX A5000','rtx a6000':'NVIDIA RTX A6000',
    'rtx 3090':'NVIDIA GeForce RTX 3090','rtx 5090 32gb':'NVIDIA GeForce RTX 5090',
    'rtx 4000 ada':'NVIDIA RTX 4000 Ada Generation','rtx a4500':'NVIDIA RTX A4500',
    'l4':'NVIDIA L4','local 12gb gpu':'NVIDIA GeForce RTX 4070 Ti','b300':'NVIDIA B300',
}
FULL='full_generation_total'
SPLIT={'conditioning_total','sampling_total'}


def number(value):
    try:value=float(value)
    except (ValueError,TypeError):return None
    return value if math.isfinite(value) and value>=0 else None


def matches(row,recording):
    length=number(row['actual_audio_seconds']);duration=number(recording.get('duration'))
    if not length or not duration or abs(length-duration)>.075:return False
    supplied=0
    for key in ('sampler','scheduler','sampler_steps','sampler_cfg','encoder_cfg','top_k'):
        expected=recording.get(key);logged=row[key]
        if expected is None or not logged:continue
        supplied+=1
        if key in ('sampler','scheduler'):
            if str(expected).casefold()!=logged.casefold():return False
        elif number(expected) is None or number(logged) is None or abs(float(expected)-float(logged))>1e-4:return False
    return supplied>=2


def recover(recordings,timings):
    files=defaultdict(list);jobs=defaultdict(list);stem_jobs=defaultdict(set)
    for recording in recordings:
        files[PureWindowsPath(recording['audio_file']).stem.casefold()].append(recording)
    for row in timings:
        if not row['output_stem'] or not row['job_id']:continue
        stem=row['output_stem'].casefold();stem_jobs[stem].add(row['job_id'])
        if row['billable']=='1' and row['success']=='1':jobs[row['job_id']].append(row)
    recovered={}
    for stem,recordings_for_file in files.items():
        if len(recordings_for_file)!=1 or len(stem_jobs.get(stem,()))!=1:continue
        recording=recordings_for_file[0];stages=jobs[next(iter(stem_jobs[stem]))]
        labels={row['stage'] for row in stages}
        if len(stages)!=len(labels) or labels not in ({FULL},SPLIT):continue
        if not all(row['output_stem'].casefold()==stem and row['gpu_name'] and number(row['duration_seconds']) for row in stages):continue
        order={name:index for index,name in enumerate(('conditioning_total','sampling_total',FULL))}
        stages.sort(key=lambda row:order[row['stage']])
        if not matches(stages[-1],recording):continue
        sampling=stages[-1]['gpu_name']
        gpu=GPU_NAMES.get(sampling.casefold(),sampling)
        estimates=[number(row['estimated_cost']) for row in stages
                   if row['cost_currency']=='USD' and 'local' not in row['gpu_name'].casefold()]
        cost=sum(estimates) if len(estimates)==len(stages) and all(value is not None for value in estimates) else None
        recovered[recording['id']]={
            'gpu_name':gpu,'wall_seconds':round(sum(float(row['duration_seconds']) for row in stages),3),
            'estimated_cost_usd':round(cost,7) if cost is not None else None,
        }
    return {'format':'gbr-compute-history-v1','recordings':recovered}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--research',type=Path,required=True)
    parser.add_argument('--timings',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    platform=json.loads(args.research.read_text(encoding='utf-8-sig'))
    if platform.get('format')!='gbr-platform-analytics-v1':raise ValueError('Choose the public research recording export')
    with args.timings.open(encoding='utf-8-sig',newline='') as stream:
        data=recover(platform['generations'],csv.DictReader(stream))
    args.output.write_bytes(gzip.compress(json.dumps(data,ensure_ascii=False,separators=(',',':')).encode(),mtime=0))
    print(f"Recovered {len(data['recordings'])} recording timings")


if __name__=='__main__':main()
