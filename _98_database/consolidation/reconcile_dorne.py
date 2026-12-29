"""Read private exports offline; produce audio-scoped candidates, never a database patch."""
import argparse
import zipfile
import json
import collections as C
import csv
import os
from plan import gpu_name,typed,FIELDS,missing

def main():
    parser=argparse.ArgumentParser(description='Offline Dorne evidence reconciliation; outputs candidates only.')
    parser.add_argument('--evidence',required=True)
    parser.add_argument('--generations',required=True)
    parser.add_argument('--missing-parameters',required=True)
    parser.add_argument('--prior-gpu',required=True)
    parser.add_argument('--prior-parameters',required=True)
    parser.add_argument('--out',required=True)
    args=parser.parse_args()
    z=zipfile.ZipFile(args.evidence)
    def read(n):
     return [json.loads(x) for x in z.open(n)] if n in z.namelist() else []
    d=[json.loads(x) for x in open(args.generations)]; di={x['id']:x for x in d}
    def groups(rows,key):
     out=C.defaultdict(list)
     for x in rows:
      if x.get(key):out[x[key]].append(x)
     return out
    da=groups(d,'audio_id'); ds=groups(d,'source_sha256'); dy=groups(d,'yaml_sha256')
    ev=C.defaultdict(list); params=C.defaultdict(list)
    def gpu(a,value,source,ref):
     if isinstance(value,dict): name=value.get('gpu_name')
     else: name=value
     if gpu_name(name):ev[a].append((name,source,ref))
    def par(g,values,source,ref):
     for f in FIELDS:
      v=typed(f,values.get(f))
      if v is not None:params[g,f].append((v,source,ref))
    for r in d:
     gpu(r['audio_id'],r.get('gpu'),'d1_recorded',r['id'])
    for r in csv.DictReader(open(args.prior_gpu)):
     if di.get(r['generation_id'],{}).get('audio_id')==r['audio_id']:
      gpu(r['audio_id'],r['gpu_name'],'d1_legacy_telemetry',r['job_id'])
    base={a for a,e in ev.items() if e}
    for n in sorted(x for x in z.namelist() if x.endswith('/generations.jsonl')):
     prefix=n.rsplit('/',1)[0]; gen={x['id']:x for x in read(n)}
     metadata=read(prefix+'/generation_metadata.jsonl')
     for m in metadata:
      g=m['generation_id']; r=di.get(g)
      if not r or gen.get(g,{}).get('audio_id')!=r['audio_id'] or not r.get('yaml_sha256') or m.get('yaml_sha256')!=r['yaml_sha256']:continue
      gpu(r['audio_id'],m.get('hardware'),'dorne_db_metadata',prefix+'/'+g)
      par(g,m,'dorne_db_metadata',prefix+'/'+g)
     sessions={x['id']:x for x in read(prefix+'/worker_sessions.jsonl')}
     attempts=groups([x for x in read(prefix+'/generation_attempts.jsonl') if x.get('status')=='succeeded' and x.get('stage')=='full_generation'],'run_id')
     runs=groups(read(prefix+'/generation_output_links.jsonl'),'review_generation_id')
     for g,links in runs.items():
      r=di.get(g)
      if not r or gen.get(g,{}).get('audio_id')!=r['audio_id']:continue
      # Only one distinct run, unique successful full attempt and recorded worker.
      runids={x['run_id'] for x in links}
      if len(runids)!=1:continue
      run=next(iter(runids)); at=attempts[run]
      if len(at)!=1:continue
      session=sessions.get(at[0].get('worker_session_id'),{})
      gpu(r['audio_id'],session.get('gpu_name'),'dorne_successful_worker',prefix+'/'+run+'/'+at[0]['id'])
    file_audio=set(); unmatched=[]; ambiguous=[]
    for t in read('target_evidence.jsonl'):
     h=t['sha256']; ep=t.get('embedded_parameters',{}); records=ds.get(h,[])
     if ep:
      a={r['audio_id'] for r in records}
      if len(a)!=1:
       (unmatched if not a else ambiguous).append(h);continue
      a=next(iter(a));file_audio.add(a)
      for tag,o in ep.items():
       gpu(a,o.get('hardware'),'flac_embedded_'+tag,h)
       for r in records:par(r['id'],o,'flac_embedded_'+tag,h)
     if t.get('reason','').endswith('yaml'):
      for r in dy.get(h,[]):par(r['id'],t.get('parameters') or {},'verified_dorne_yaml',h)
    def unique(e): return list(dict.fromkeys(e))
    def normalized(f,v):
     if f=='model' and str(v).lower().replace('-','').replace(' ','') in ('minimaxh3','minimaxmusic3','minimaxai/minimaxmusic3'):return 'minimaxmusic3'
     if f in ('dit','text_encoder'):
      return str(v).lower().replace('minimax_music3_dit_','').replace('minimax_music3_text_encoder_','').replace('.safetensors','').replace('prunted_','pruned_')
     return v
    out=[]; counts=C.Counter(); initial_unknown={a for a,rs in da.items() if not any(gpu_name(r.get('gpu')) for r in rs)}
    rank={'d1_recorded':0,'d1_legacy_telemetry':1,'dorne_db_metadata':2,'dorne_successful_worker':3,'flac_embedded_gbr_metadata':4,'flac_embedded_gbr_yaml':5}
    for a in sorted(initial_unknown):
     e=unique(ev[a]); keys={gpu_name(x[0]) for x in e}; fresh=any(x[1].startswith(('dorne','flac')) for x in e)
     if not e:status='unresolved'
     elif len(keys)>1:status='conflict_hold'
     elif a in base:status='prior_recorded_candidate_confirmed' if fresh else 'prior_recorded_candidate'
     else:status='new_recorded_candidate'
     counts[status]+=1
     best=min(e,key=lambda x:rank.get(x[1],99)) if e and len(keys)==1 else ('','','')
     out.append(dict(audio_id=a,generation_ids=';'.join(r['id'] for r in da[a]),status=status,proposed_gpu=best[0],source=best[1],evidence_count=len(e),evidence_json=json.dumps(e,ensure_ascii=False)))
    print('gpu counts',counts,'file audio',len(file_audio),'unmatched',len(unmatched),'ambiguous',len(ambiguous))
    print('file status',C.Counter(x['status'] for x in out if x['audio_id'] in file_audio))
    print('new gpu counts',C.Counter(x['proposed_gpu'] for x in out if x['status']=='new_recorded_candidate'))
    print('new gen rows',sum(len(x['generation_ids'].split(';')) for x in out if x['status']=='new_recorded_candidate'))
    # Prior field proposals and any competing local evidence, only originally missing.
    prior={(x['generation_id'],x['field']):x for x in csv.DictReader(open(args.prior_parameters))}
    pout=[]
    for r in [json.loads(x) for x in open(args.missing_parameters)]:
     g=r['id']
     if di.get(g,{}).get('audio_id')!=r['audio_id']:continue
     for f in FIELDS:
      if not missing(r.get(f)):continue
      e=unique(params[g,f]); p=prior.get((g,f))
      if p and p['audio_id']!=r['audio_id']:p=None
      if p:
       v=typed(f,p['proposed_value'])
       if v is not None:e.insert(0,(v,p['provenance'],p['evidence']))
      if not e:continue
      # Prior D1 candidate stays first. For new evidence prefer recorded DB,
      # then exact-hash YAML, then embedded metadata; conflict holds regardless.
      if not p:
       priority={'dorne_db_metadata':0,'verified_dorne_yaml':1,'flac_embedded_gbr_yaml':2,'flac_embedded_gbr_metadata':3}
       e.sort(key=lambda x:priority.get(x[1],99))
      keys={normalized(f,x[0]) for x in e}
      status='conflict_hold' if len(keys)>1 else ('prior_candidate_confirmed' if p and len(e)>1 else 'prior_candidate' if p else 'new_recorded_candidate')
      pout.append(dict(generation_id=g,audio_id=r['audio_id'],field=f,status=status,proposed_value=e[0][0] if len(keys)==1 else '',source=e[0][1] if len(keys)==1 else '',evidence_json=json.dumps(e,ensure_ascii=False)))
    print('param counts',C.Counter(x['status'] for x in pout),'new fields',C.Counter(x['field'] for x in pout if x['status']=='new_recorded_candidate'))
    legacy=[]
    for g in read('databases/03/generations.jsonl'):
     if g['id'] not in di:legacy.append(dict(generation_id=g['id'],audio_id=g['audio_id'],original_filename=g.get('original_filename'),generation_timestamp=g.get('generation_timestamp'),status='legacy_id_only_audio_present' if g['audio_id'] in da else 'legacy_audio_absent_from_snapshot',action='hold_for_history_and_source_verification'))
    os.makedirs(args.out,exist_ok=False)
    outputs=[
      ('gpu_reconciliation.csv',out,'audio_id generation_ids status proposed_gpu source evidence_count evidence_json'),
      ('parameter_reconciliation.csv',pout,'generation_id audio_id field status proposed_value source evidence_json'),
      ('legacy_missing_identity.csv',legacy,'generation_id audio_id original_filename generation_timestamp status action'),
    ]
    for name,rows,fields in outputs:
     with open(os.path.join(args.out,name),'w',newline='',encoding='utf-8') as f:
      w=csv.DictWriter(f,fieldnames=fields.split());w.writeheader();w.writerows(rows)

if __name__ == "__main__":
    main()
