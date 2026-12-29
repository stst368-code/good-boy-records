"""Read-only SQLite snapshot audit for recording representation consolidation.

The projection preserves source/table identities instead of rewriting them.
It never connects to D1, R2 or mutates the snapshot. It is a dependency and
semantic rehearsal, not a migration or assertion that an object exists in R2.
"""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import sqlite3
from storage_rehearsal import exact_hash

# Preserve every registration. A project reference and its asset are different
# roles in the source system; identical bytes do not make either link disposable.
REPRESENTATIONS = """
SELECT 'project' origin,p.generation_id ref_id,p.generation_id,
       'project_original' role,p.source_sha256 original_sha256,a.sha256 object_sha256,
       'original' encoding,o.size_bytes,p.manifest_key,
       CASE WHEN a.id IS NULL THEN 'asset_missing'
            WHEN a.sha256 IS NOT p.source_sha256 THEN 'source_hash_mismatch'
            WHEN o.sha256 IS NULL THEN 'registry_missing' ELSE 'registered' END state
FROM gbr_cloud_projects p
LEFT JOIN gbr_cloud_assets a ON a.id=p.source_asset
LEFT JOIN gbr_cloud_objects o ON o.sha256=a.sha256
WHERE p.source_asset<>''
UNION ALL
SELECT 'asset',a.id,a.generation_id,
       CASE WHEN a.kind='source_audio' THEN 'asset_original' ELSE 'asset:'||a.kind END,
       CASE WHEN a.kind='source_audio' THEN a.sha256 ELSE NULL END,
       a.sha256,'object',o.size_bytes,NULL,
       CASE WHEN o.sha256 IS NULL THEN 'registry_missing' ELSE 'registered' END
FROM gbr_cloud_assets a LEFT JOIN gbr_cloud_objects o ON o.sha256=a.sha256
UNION ALL
SELECT 'archive',a.generation_id,a.generation_id,'lossless_archive',
       a.original_sha256,a.object_sha256,a.encoding,o.size_bytes,a.manifest_key,
       CASE WHEN o.sha256 IS NULL THEN 'registry_missing'
            WHEN a.encoding='original' AND (a.original_sha256 IS NOT a.object_sha256 OR a.original_size IS NOT o.size_bytes)
            THEN 'source_hash_or_size_mismatch' ELSE 'registered' END
FROM gbr_recording_archives a LEFT JOIN gbr_cloud_objects o ON o.sha256=a.object_sha256
UNION ALL
SELECT 'opus',a.generation_id,a.generation_id,'playback_derivative',
       a.original_sha256,a.object_sha256,'opus',o.size_bytes,a.manifest_key,
       CASE WHEN o.sha256 IS NULL THEN 'registry_missing' ELSE 'registered' END
FROM gbr_recording_opus a LEFT JOIN gbr_cloud_objects o ON o.sha256=a.object_sha256
"""
LOCAL_PRESENCE = """
SELECT 'device' origin,generation_id,device_id presence_id,sha256,size_bytes,
       NULL media_state FROM gbr_recording_sources
UNION ALL
SELECT 'legacy_media',s.generation_id,CAST(s.id AS TEXT),m.sha256,m.size,m.storage_state
FROM generation_sources s JOIN media_files m ON m.id=s.media_id
"""
# Exact legacy direct-cloud predicate reproduced independently as parity oracle.
DIRECT_LEGACY = """
SELECT g.id FROM generations g WHERE
EXISTS(SELECT 1 FROM gbr_cloud_projects p JOIN gbr_cloud_assets a ON a.id=p.source_asset
 JOIN gbr_cloud_objects o ON o.sha256=a.sha256 WHERE p.generation_id=g.id)
OR EXISTS(SELECT 1 FROM gbr_recording_archives a JOIN gbr_cloud_objects o ON o.sha256=a.object_sha256 WHERE a.generation_id=g.id)
OR EXISTS(SELECT 1 FROM gbr_recording_opus a JOIN gbr_cloud_objects o ON o.sha256=a.object_sha256 WHERE a.generation_id=g.id)
"""
# The safer projection excludes bad source SHA, malformed digests and archive
# size contradictions. Deltas are explicit holds, not silent behaviour changes.
def analyse(db):
    db.row_factory=sqlite3.Row
    db.execute("PRAGMA query_only=ON")
    before={r[0] for r in db.execute(DIRECT_LEGACY)}
    rows=[dict(r) for r in db.execute(REPRESENTATIONS)]
    local=[dict(r) for r in db.execute(LOCAL_PRESENCE)]
    references=Counter((r["origin"],r["ref_id"]) for r in rows)
    if any(n!=1 for n in references.values()):raise ValueError("Registration identity duplicated in projection")
    expected={
        "project":db.execute("SELECT count(*) FROM gbr_cloud_projects WHERE source_asset<>''").fetchone()[0],
        "asset":db.execute("SELECT count(*) FROM gbr_cloud_assets").fetchone()[0],
        "archive":db.execute("SELECT count(*) FROM gbr_recording_archives").fetchone()[0],
        "opus":db.execute("SELECT count(*) FROM gbr_recording_opus").fetchone()[0],
    }
    actual=dict(Counter(r["origin"] for r in rows))
    if any(actual.get(k,0)!=v for k,v in expected.items()):raise ValueError("Registration count parity failed")
    good=set(); originals=defaultdict(set);exceptions=[]; object_refs=defaultdict(set)
    for r in rows:
        state=r["state"]
        role=r["role"]
        if state=="registered" and (not exact_hash(r["object_sha256"]) or
                (role in ("project_original","asset_original","lossless_archive","playback_derivative") and not exact_hash(r["original_sha256"]))):
            state="invalid_digest"
        if state!="registered":
            exceptions.append({"origin":r["origin"],"ref_id":r["ref_id"],"state":state})
            continue
        if r["generation_id"] and r["origin"] in ("project","archive","opus"):
            good.add(r["generation_id"]);originals[r["generation_id"]].add(r["original_sha256"])
        object_refs[r["object_sha256"]].add((r["origin"],r["ref_id"]))
    conflict=[generation for generation,hashes in originals.items() if len(hashes)>1]
    return {"registrations":expected,"local_presence":dict(Counter(r["origin"] for r in local)),
            "registered_object_sha":len(object_refs),
            "objects_with_multiple_registration_refs":sum(len(v)>1 for v in object_refs.values()),
            "legacy_direct_cloud_generations":len(before),"strict_direct_cloud_generations":len(good),
            "legacy_only_hold_generation_ids":sorted(before-good),"strict_only_generation_ids":sorted(good-before),
            "conflicting_original_generation_ids":sorted(conflict),"exceptions":exceptions,
            "physical_object_observed":False,"retirement_authorised":False,
            "scope":"Direct registrations only; cross-project hash fallback, worker liveness, publication, download authorization and external JSON references require separate parity."}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--snapshot",type=Path,required=True,help="Complete local SQLite snapshot, not a live DB")
    p.add_argument("--output",type=Path,required=True,help="New private report")
    a=p.parse_args()
    with sqlite3.connect(a.snapshot.resolve(strict=True).as_uri()+"?mode=ro",uri=True) as db:
        db.execute("BEGIN")
        report=analyse(db)
    with a.output.open("x",encoding="utf-8") as f:json.dump(report,f,indent=2);f.write("\n")
    print(json.dumps({k:v for k,v in report.items() if not isinstance(v,list)}))

if __name__=="__main__":main()
