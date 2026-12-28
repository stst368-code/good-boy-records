"""Build an INACTIVE, private SQL staging package from reviewed manifests.

No networking or production database connection. Stage, activation and rollback
are distinct actions requiring separate explicit authorisation.
"""
import argparse
import collections
import csv
import hashlib
import json
from pathlib import Path
import sqlite3

from consolidation_overlay import GPU_PROVENANCE, safe_value, normalized_gpu

DDL="""
CREATE TABLE IF NOT EXISTS gbr_cloud_consolidation_releases(
 release_id TEXT PRIMARY KEY, row_count INTEGER NOT NULL,
 active INTEGER NOT NULL DEFAULT 0 CHECK(active IN (0,1))
);
CREATE UNIQUE INDEX IF NOT EXISTS gbr_cloud_consolidation_one_active
 ON gbr_cloud_consolidation_releases(active) WHERE active=1;
CREATE TABLE IF NOT EXISTS gbr_cloud_consolidation_rows(
 release_id TEXT NOT NULL REFERENCES gbr_cloud_consolidation_releases(release_id),
 audio_id TEXT NOT NULL REFERENCES audio(id), payload_json TEXT NOT NULL
 CHECK(json_valid(payload_json)), PRIMARY KEY(release_id,audio_id)
);
"""

def read_csv(p):
    with open(p,newline="",encoding="utf-8-sig") as f:return list(csv.DictReader(f))

def index(rows,key):
    result={}
    for r in rows:
        if r[key] in result:raise ValueError("Duplicate "+key)
        result[r[key]]=r
    return result

def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False)

def build(generations,aliases,research,parameters,hardware=()):
    g=index(generations,"id");a=index(aliases,"generation_id");r=index(research,"audio_id")
    if set(a)!=set(g):raise ValueError("Alias coverage differs from generation snapshot")
    groups=collections.defaultdict(list)
    for row in generations:groups[row["audio_id"]].append(row)
    if set(groups)!=set(r):raise ValueError("Research audio coverage differs")
    params=collections.defaultdict(dict)
    for p in parameters:
        if p["status"] not in ("prior_candidate","prior_candidate_confirmed","new_recorded_candidate"):continue
        gid=p["generation_id"];field=p["field"]
        if gid not in g or g[gid]["audio_id"]!=p["audio_id"]:raise ValueError("Parameter identity mismatch")
        value=safe_value(field,p["proposed_value"])
        if value is None:raise ValueError("Invalid parameter value: "+field)
        if field in params[gid]:raise ValueError("Duplicate parameter candidate")
        params[gid][field]={"value":value,"source":p["source"]}
    hardware_by_audio={}
    for item in hardware:
        if item["status"]!="recorded_original_flac_pending_apply":continue
        aid=item["audio_id"]
        if aid not in groups or item["source_sha256"] not in {x["source_sha256"] for x in groups[aid]}:
            raise ValueError("Hardware source does not match snapshot")
        if aid in hardware_by_audio:raise ValueError("Ambiguous hardware evidence")
        if normalized_gpu(item["gpu_name"])!=normalized_gpu(r[aid]["gpu_name"]):
            raise ValueError("Hardware GPU disagrees with research candidate")
        h={"source_sha256":item["source_sha256"],"gpu_name":item["gpu_name"],
           "provider":item["provider"],"usable_vram_bytes":int(item["usable_vram_bytes"])}
        hardware_by_audio[aid]=h
    payloads=[]
    for aid,group in sorted(groups.items()):
        ids={row["id"] for row in group}
        mapping={gid:a[gid]["canonical_generation_id"] for gid in ids}
        for gid,representative in mapping.items():
            if representative not in ids or mapping[representative]!=representative:
                raise ValueError("Invalid canonical map")
            if gid!=representative:
                if a[gid]["status"]!="exact_candidate" or a[representative]["status"]!="exact_candidate":
                    raise ValueError("Held alias was collapsed")
                for field in ("source_sha256","yaml_sha256"):
                    if not g[gid].get(field) or g[gid][field]!=g[representative].get(field):
                        raise ValueError("Alias binding is not exact")
        core=r[aid]
        if len(ids)!=int(core["generation_alias_count"]) or len(set(mapping.values()))!=int(core["canonical_identity_count"]):
            raise ValueError("Research counts disagree with canonical mapping")
        payload={"audio_id":aid,"members":sorted([[x["id"],x.get("yaml_sha256"),x.get("source_sha256")] for x in group]),
                 "canonical":mapping,"parameters":{gid:params[gid] for gid in ids if gid in params},
                 "gpu_name":core["gpu_name"] or None,"gpu_provenance":core["gpu_provenance"]}
        if aid in hardware_by_audio:payload["hardware"]=hardware_by_audio[aid]
        if payload["gpu_name"] and payload["gpu_provenance"] not in GPU_PROVENANCE:raise ValueError("Unexpected GPU provenance")
        payloads.append((aid,canonical(payload)))
    release=hashlib.sha256(canonical(payloads).encode()).hexdigest()
    return release,payloads

def sql_text(value):
    return "CAST(X'"+value.encode("utf-8").hex()+"' AS TEXT)"

def stage_sql(release,payloads):
    yield DDL
    yield f"INSERT INTO gbr_cloud_consolidation_releases(release_id,row_count,active) VALUES({sql_text(release)},{len(payloads)},0);\n"
    for aid,payload in payloads:
        yield "INSERT INTO gbr_cloud_consolidation_rows VALUES("+",".join(map(sql_text,(release,aid,payload)))+");\n"

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("generations","aliases","research","parameters","output"):
        p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--hardware",type=Path)
    a=p.parse_args()
    with a.generations.open(encoding="utf-8") as f:g=[json.loads(x) for x in f]
    release,payloads=build(g,read_csv(a.aliases),read_csv(a.research),read_csv(a.parameters),read_csv(a.hardware) if a.hardware else ())
    with a.output.open("x",encoding="utf-8",newline="\n") as f:
        for statement in stage_sql(release,payloads):f.write(statement)
    # Rehearse the EXACT generated SQL in a new isolated SQLite instance.
    with sqlite3.connect(":memory:") as db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("CREATE TABLE audio(id TEXT PRIMARY KEY)")
        db.executemany("INSERT INTO audio VALUES(?)",[(aid,) for aid,_ in payloads])
        db.executescript(a.output.read_text(encoding="utf-8"))
        if db.execute("PRAGMA foreign_key_check").fetchall():raise ValueError("FK failure")
        if db.execute("PRAGMA integrity_check").fetchone()[0]!="ok":raise ValueError("Integrity failure")
        actual=db.execute("SELECT audio_id,payload_json FROM gbr_cloud_consolidation_rows ORDER BY audio_id").fetchall()
        if actual!=payloads or db.execute("SELECT count(*) FROM gbr_cloud_consolidation_releases WHERE active=1").fetchone()[0]:
            raise ValueError("Staged SQL does not match inactive package")
    print(json.dumps({"release_id":release,"stage_rows":len(payloads),"active":False,
                      "sql_sha256":hashlib.sha256(a.output.read_bytes()).hexdigest(),
                      "bytes":a.output.stat().st_size,"foreign_key_check":"ok","integrity_check":"ok"}))

if __name__=="__main__":main()

# These statements are intentionally not executed by this CLI or emitted into
# the stage file. A future approved operator must execute the two statements
# atomically in one D1 batch, then verify active_release and sequence.
def activation_statements(release,expected_rows):
    return [
        ("UPDATE gbr_cloud_consolidation_releases SET active=1 WHERE release_id=? AND active=0 "
         "AND row_count=? AND row_count=(SELECT count(*) FROM gbr_cloud_consolidation_rows WHERE release_id=?) "
         "AND NOT EXISTS(SELECT 1 FROM gbr_cloud_consolidation_releases WHERE active=1)",
         (release,expected_rows,release)),
        ("INSERT OR REPLACE INTO gbr_research_changes(audio_id) VALUES('*')",()),
    ]

def rollback_statements(release):
    return [
        ("UPDATE gbr_cloud_consolidation_releases SET active=0 WHERE release_id=? AND active=1",(release,)),
        ("INSERT OR REPLACE INTO gbr_research_changes(audio_id) VALUES('*')",()),
    ]
