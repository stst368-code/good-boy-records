"""Read prior narrow D1 metadata exports; report candidates, never delete or connect."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

def exact_hash(s):
    return isinstance(s,str) and len(s)==64 and all(c in "0123456789abcdef" for c in s)

def read(directory, name):
    with (directory/f"d1_{name}.jsonl").open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]

def analyse(objects, opus, media, assets, artifacts):
    registry={}
    for obj in objects:
        sha=obj["sha"]
        if not exact_hash(sha) or sha in registry or type(obj["size_bytes"]) is not int or obj["size_bytes"]<0:
            raise ValueError("Invalid/duplicate registry SHA or size")
        registry[sha]=obj
    original_objects=defaultdict(set)
    inverse=defaultdict(set)
    invalid_opus=0
    for row in opus:
        orig,obj=row["sha"],row["object_sha256"]
        if not exact_hash(orig) or not exact_hash(obj):
            invalid_opus+=1;continue
        original_objects[orig].add(obj);inverse[obj].add(orig)
    shared={obj for obj,orig in inverse.items() if len(orig)>1}
    missing=set(inverse)-set(registry)
    groups=[]; min_excess=max_excess=0
    for orig,objects_for_original in sorted(original_objects.items()):
        if len(objects_for_original)<=1:continue
        complete=not (objects_for_original & (shared|missing))
        sizes=[registry[obj]["size_bytes"] for obj in objects_for_original if obj in registry]
        lo=sum(sizes)-max(sizes) if complete else None
        hi=sum(sizes)-min(sizes) if complete else None
        if complete:min_excess+=lo;max_excess+=hi
        groups.append({"original_sha256":orig,"object_sha256s":sorted(objects_for_original),
                       "distinct_objects":len(objects_for_original),"registry_complete_exclusive":complete,
                       "same_registered_size":complete and len(set(sizes))==1,
                       "hypothetical_extra_bytes_min":lo,"hypothetical_extra_bytes_max":hi,
                       "status":"requires_container_equivalence_and_reference_parity"})
    media_kinds=defaultdict(set)
    for row in media:media_kinds[row["sha"]].add(row["kind"])
    asset_hashes={a["sha"] for a in assets}
    artifact_hashes={a["sha"] for a in artifacts}
    return {"inventory_scope":"prior narrow D1 registry exports, not live R2 inventory",
            "registry":{"rows":len(registry),"distinct_keys":len({o["key"] for o in objects}),
                        "registered_bytes":sum(o["size_bytes"] for o in objects)},
            "opus":{"export_rows":len(opus),"originals":len(original_objects),"distinct_objects":len(inverse),
                    "multiple_object_originals":len(groups),"extra_objects_if_one_per_original":sum(g["distinct_objects"]-1 for g in groups),
                    "same_size_complete_groups":sum(g["same_registered_size"] for g in groups),
                    "invalid_rows":invalid_opus,"unregistered_objects":len(missing),"objects_shared_across_originals":len(shared),
                    "registered_opus_bytes":sum(registry[o]["size_bytes"] for o in inverse if o in registry),
                    "hypothetical_gross_extra_bytes_min":min_excess,"hypothetical_gross_extra_bytes_max":max_excess,
                    "recoverable_bytes_verified":0},
            "media":{"export_rows":len(media),"distinct_sha":len(media_kinds),
                     "sha_with_archived_and_consolidated_state":sum({"archived","consolidated"}<=v for v in media_kinds.values()),
                     "state_counts":dict(Counter(r["kind"] for r in media))},
            "references":{"asset_distinct_sha":len(asset_hashes),"artifact_distinct_sha":len(artifact_hashes),
                          "asset_artifact_sha_overlap":len(asset_hashes&artifact_hashes),
                          "asset_sha_not_in_registry":len(asset_hashes-registry.keys()),
                          "artifact_sha_not_in_registry":len(artifact_hashes-registry.keys())},
            "limitations":["Size and original SHA are not proof of identical encoded audio.",
                           "D1 object registry bytes are not measured R2 storage or billable savings.",
                           "Artifact SHA absence from the cloud registry does not prove loss; artifacts can be local or external.",
                           "Media export rows may be aggregated by SHA/state, not a physical row count.",
                           "No candidate is authorised for deletion."]},groups

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--inventory-dir",type=Path,required=True)
    p.add_argument("--report",type=Path,help="New aggregate JSON file; defaults to stdout")
    p.add_argument("--groups",type=Path,help="New PRIVATE JSONL group inventory; never commit")
    a=p.parse_args()
    report,groups=analyse(*(read(a.inventory_dir,n) for n in ("objects","opus","media","assets","artifacts")))
    if a.report:
        with a.report.open("x",encoding="utf-8") as f:json.dump(report,f,indent=2);f.write("\n")
    else:print(json.dumps(report,indent=2))
    if a.groups:
        with a.groups.open("x",encoding="utf-8") as f:
            for g in groups:f.write(json.dumps(g,sort_keys=True)+"\n")

if __name__=="__main__":main()
