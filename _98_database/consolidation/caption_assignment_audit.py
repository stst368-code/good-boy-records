"""Read-only missing assignment planner using exact run/output evidence.

Existing effective readers can already resolve many captions through fallback
joins. This planner materialises nothing: it emits private candidates for a
future guarded migration. Each candidate is generation-specific, not inferred
from PCM aliases, and must be revalidated immediately before an approved write.
"""
import argparse
import json
from pathlib import Path
import sqlite3

QUERY = """
WITH missing AS (
 SELECT g.id,g.audio_id,a.generation_id assignment_id,a.caption_id old_caption_id,
        a.variant_key,p.source_sha256,gm.yaml_sha256,
        CASE WHEN json_valid(p.source_json) THEN p.source_json ELSE '{}' END source_json,
        CASE WHEN json_valid(gm.parsed_json) THEN gm.parsed_json ELSE '{}' END parsed_json
 FROM generations g LEFT JOIN gbr_catalogue_recording_assignments a ON a.generation_id=g.id
 LEFT JOIN gbr_cloud_projects p ON p.generation_id=g.id
 LEFT JOIN generation_metadata gm ON gm.generation_id=g.id
 WHERE g.id>? AND nullif(trim(a.caption_id),'') IS NULL
 ORDER BY g.id LIMIT ?
), linked AS (
 SELECT m.id,rc.caption_id run_caption,r.template_id,
        CASE WHEN ar.sha256=m.source_sha256 AND length(m.source_sha256)=64
             AND ar.run_id=l.run_id AND ar.kind='audio' THEN 1 ELSE 0 END exact_hash
 FROM missing m JOIN generation_output_links l ON l.review_generation_id=m.id
 JOIN generation_runs r ON r.id=l.run_id
 LEFT JOIN gbr_catalogue_run_captions rc ON rc.run_id=r.id
 LEFT JOIN generation_artifacts ar ON ar.id=l.artifact_id
), raw AS (
 SELECT id,run_caption candidate,exact_hash FROM linked
 UNION ALL
 SELECT id,template_id,exact_hash FROM linked WHERE template_id<>'gbr-music-full'
 UNION ALL
 SELECT id,CAST(json_extract(source_json,'$.recording.caption_id') AS TEXT),0 FROM missing
 UNION ALL
 SELECT id,CAST(json_extract(parsed_json,'$.caption_template_id') AS TEXT),0 FROM missing
 UNION ALL
 SELECT id,CAST(json_extract(parsed_json,'$.template_id') AS TEXT),0 FROM missing
 WHERE coalesce(json_extract(parsed_json,'$.template_id'),'')<>'gbr-music-full'
), evidence AS (
 SELECT r.*,i.caption_id known FROM raw r
 LEFT JOIN gbr_catalogue_caption_identity i ON i.caption_id=r.candidate
 WHERE nullif(trim(r.candidate),'') IS NOT NULL
), summary AS (
 SELECT id,count(DISTINCT candidate) candidates,count(DISTINCT known) known_candidates,
        min(known) candidate_caption_id,max(CASE WHEN known IS NOT NULL THEN exact_hash ELSE 0 END) exact_hash
 FROM evidence GROUP BY id
)
SELECT m.id generation_id,m.audio_id,m.assignment_id,m.old_caption_id,m.variant_key,
       m.source_sha256,m.yaml_sha256,s.candidate_caption_id,
       coalesce(s.candidates,0) candidates,coalesce(s.known_candidates,0) known_candidates,
       coalesce(s.exact_hash,0) exact_hash,
       CASE WHEN s.candidates>1 THEN 'hold_conflict'
            WHEN s.known_candidates=1 AND s.candidates=1 AND s.exact_hash=1
              AND length(m.source_sha256)=64 AND m.source_sha256 NOT GLOB '*[^0-9a-f]*'
              THEN 'exact_candidate'
            WHEN s.known_candidates=1 THEN 'hold_source_unverified'
            WHEN s.candidates=1 THEN 'hold_unknown_caption'
            ELSE 'hold_no_evidence' END status
FROM missing m LEFT JOIN summary s ON s.id=m.id ORDER BY m.id
"""

def pages(db, limit=100):
    if not 1<=limit<=100:raise ValueError("Batch limit must be 1..100")
    db.row_factory=sqlite3.Row
    db.execute("PRAGMA query_only=ON")
    after=""
    while True:
        rows=[dict(r) for r in db.execute(QUERY,(after,limit))]
        if not rows:break
        yield from rows
        if rows[-1]["generation_id"]<=after:raise ValueError("Pagination did not advance")
        after=rows[-1]["generation_id"]
        if len(rows)<limit:break


def proposal_statement(row):
    """Return a single guarded future write, never execute it on D1 here.

    Re-evaluate the same evidence for the exact generation inside the statement,
    guard the observed assignment/variant, source hash and YAML, and preserve all
    existing nonempty caption assignments. A zero-row result is an explicit hold.
    """
    if row.get("status")!="exact_candidate" or not row.get("candidate_caption_id"):
        raise ValueError("Only exact reviewed candidates can form a proposal")
    single=QUERY.replace("WHERE g.id>?","WHERE g.id=?").replace("ORDER BY g.id LIMIT ?","")
    sql=("WITH audit AS ("+single+") "
         "INSERT INTO gbr_catalogue_recording_assignments(generation_id,caption_id) "
         "SELECT generation_id,candidate_caption_id FROM audit "
         "WHERE status='exact_candidate' AND candidate_caption_id=? "
         "AND audio_id=? AND source_sha256=? AND yaml_sha256 IS ? "
         "AND assignment_id IS ? AND old_caption_id IS ? AND variant_key IS ? "
         "ON CONFLICT(generation_id) DO UPDATE SET caption_id=excluded.caption_id "
         "WHERE nullif(trim(gbr_catalogue_recording_assignments.caption_id),'') IS NULL "
         "RETURNING generation_id,caption_id")
    return sql,tuple(row[k] for k in ("generation_id","candidate_caption_id","audio_id",
        "source_sha256","yaml_sha256","assignment_id","old_caption_id","variant_key"))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--snapshot",type=Path)
    p.add_argument("--output",type=Path)
    p.add_argument("--query",action="store_true",help="Print the bounded SELECT; never connects to D1")
    a=p.parse_args()
    if a.query:
        print(QUERY.strip()+";");return
    if not a.snapshot or not a.output:p.error("--snapshot and --output required")
    counts={}
    with sqlite3.connect(a.snapshot.resolve(strict=True).as_uri()+"?mode=ro",uri=True) as db, a.output.open("x",encoding="utf-8") as f:
        db.execute("BEGIN")
        for row in pages(db):
            counts[row["status"]]=counts.get(row["status"],0)+1
            f.write(json.dumps(row,sort_keys=True)+"\n")
    print(json.dumps(counts,sort_keys=True))

if __name__=="__main__":main()
