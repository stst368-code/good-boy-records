"""Offline check of a prepared inactive release against fresh D1 member exports.

No database connection. The query plan is SELECT-only; execute separately only
after confirming included read headroom. Never commit exported IDs or payloads.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re

from build_release import canonical
from consolidation_overlay import MEMBERS_SQL, member_signature, normalized_gpu

ROW = re.compile(r"INSERT INTO gbr_cloud_consolidation_rows VALUES\(CAST\(X'([0-9a-f]+)' AS TEXT\),CAST\(X'([0-9a-f]+)' AS TEXT\),CAST\(X'([0-9a-f]+)' AS TEXT\)\);")

def read_stage(path, digest):
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=digest:raise ValueError("Stage SHA256 differs")
    payloads=[]; releases=set()
    for line in raw.decode("utf-8").splitlines():
        if not line.startswith("INSERT INTO gbr_cloud_consolidation_rows"):continue
        m=ROW.fullmatch(line)
        if not m:raise ValueError("Unexpected stage row")
        release,aid,payload=(bytes.fromhex(x).decode("utf-8") for x in m.groups())
        releases.add(release);payloads.append((aid,payload))
    if not payloads or len(releases)!=1 or sorted(payloads)!=payloads or len(dict(payloads))!=len(payloads):
        raise ValueError("Invalid release membership")
    release=releases.pop()
    if hashlib.sha256(canonical(payloads).encode()).hexdigest()!=release:raise ValueError("Payload digest differs")
    candidates={aid:json.loads(p) for aid,p in payloads}
    if any(aid!=p.get("audio_id") for aid,p in candidates.items()):raise ValueError("Payload identity differs")
    return release,candidates

def query_plan(candidates, batch_size=50):
    if not 1<=batch_size<=100:raise ValueError("Batch size must be 1..100")
    ids=sorted(candidates)
    for i in range(0,len(ids),batch_size):
        yield {"sql":MEMBERS_SQL,"params":[json.dumps(ids[i:i+batch_size])]}

def compare(candidates, live):
    by_audio=defaultdict(list)
    for row in live:
        aid=row["audio_id"]
        if aid not in candidates:raise ValueError("Unexpected audio in export")
        by_audio[aid].append(row)
    counts=Counter();exceptions=[]
    for aid,candidate in sorted(candidates.items()):
        members=by_audio[aid]
        signature=member_signature(members)
        if not members: status="not_returned"
        elif signature!=candidate["members"]:status="member_drift"
        elif any(not m[2] for m in signature):status="source_unverified"
        elif candidate.get("gpu_name") and {g for m in members if (g:=normalized_gpu(m.get("hardware")))}-{normalized_gpu(candidate["gpu_name"])}:
            status="gpu_conflict"
        else:status="eligible_signature"
        counts[status]+=1
        if status!="eligible_signature":exceptions.append({"audio_id":aid,"status":status})
    return {"counts":dict(counts),"exceptions":exceptions,
            "note":"Signature eligibility only; not authorization or full migration parity."}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--stage",type=Path,required=True)
    p.add_argument("--sha256",required=True)
    p.add_argument("--live-jsonl",type=Path,help="Fresh member-query results, one object per line; without this emit the SELECT plan")
    p.add_argument("--batch-size",type=int,default=50)
    a=p.parse_args();release,candidates=read_stage(a.stage,a.sha256)
    if a.live_jsonl:
        with a.live_jsonl.open(encoding="utf-8") as f:result=compare(candidates,(json.loads(x) for x in f))
        print(json.dumps({"release_id":release,"expected":len(candidates),**result},indent=2))
    else:
        for query in query_plan(candidates,a.batch_size):print(json.dumps(query))

if __name__=="__main__":main()
