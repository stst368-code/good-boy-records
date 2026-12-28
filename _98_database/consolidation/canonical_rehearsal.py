"""Offline canonical identity rehearsal. No production SQL or API access.

The input is a deliberately narrow exported snapshot, not a complete DB copy.
The output is a new disposable SQLite database retaining every original ID.
"""
import argparse
import collections
import csv
import datetime as dt
import json
from pathlib import Path
import re
import sqlite3

from plan import exact_alias_key, gpu_name

CONFIG = ("model", "dit", "text_encoder")


def normal(field, value):
    if not isinstance(value, str) or not value.strip():
        return None
    s = value.strip().casefold()
    if field == "gpu":
        return gpu_name(value)
    if field == "model":
        return "minimax-music3" if s in {
            "minimaxai/minimax-music3", "minimax h3", "minimax music3",
            "minimax music 3 fp16", "minimax music 3", "minimax-music3",
        } else s
    return re.sub(r"^minimax_music3_(dit|text_encoder)_", "", s).removesuffix(
        ".safetensors").replace(" ", "_").replace("prunted_", "pruned_")


def consensus(field, raw):
    values = {normal(field, v) for v in raw}
    values.discard(None)
    if len(values) == 1:
        return next(iter(values)), False
    return None, len(values) > 1


def timestamp(value):
    try:
        t = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        return t.timestamp() if t.tzinfo else None
    except (AttributeError, ValueError, TypeError, OverflowError):
        return None


def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def index_unique(rows, key):
    result = {}
    for row in rows:
        if row[key] in result:
            raise ValueError("Duplicate input identity: " + row[key])
        result[row[key]] = row
    return result


def identifiers(value):
    return set(re.split(r"[,;|\s]+", value.strip())) - {""}


def identity_map(generations, candidates):
    """Map only exact, unanimous identities. Holds remain independent."""
    source = index_unique(generations, "id")
    by_candidate = index_unique(candidates, "generation_id")
    grouped = collections.defaultdict(list)
    exact_groups = collections.defaultdict(set)
    for generation in generations:
        if key := exact_alias_key(generation):
            exact_groups[key].add(generation["id"])
    for row in candidates:
        gid = row["generation_id"]
        g = source.get(gid)
        if not g or any(g.get(f) != row.get(f) for f in
                        ("audio_id", "source_sha256", "yaml_sha256")):
            raise ValueError("Candidate identity does not match source snapshot")
        grouped[row["proposed_canonical_id"]].append(row)

    mappings = {g: (g, "singleton", "") for g in source}
    count = collections.Counter()
    for canonical, rows in grouped.items():
        ids = {r["generation_id"] for r in rows}
        if canonical not in ids:
            raise ValueError("Canonical identity is not a member of group")
        key = exact_alias_key(source[canonical])
        if not key or ids != exact_groups[key] or len(ids) < 2:
            raise ValueError("Incomplete or invalid exact identity group")
        if any(int(r["group_size"]) != len(ids) for r in rows):
            raise ValueError("Candidate group size mismatch")
        reasons = {f for r in rows for f in r["flags"].split(";") if f}
        for f in ("run_ids", "legacy_jobs"):
            if len(set().union(*(identifiers(r.get(f, "")) for r in rows))) > 1:
                reasons.add("multiple_" + f)
        for f in ("song_key", "variant_key", "caption_id"):
            if len({r[f] for r in rows if r.get(f)}) > 1:
                reasons.add("multiple_" + f)
        times = [timestamp(source[g]["generation_timestamp"]) for g in ids]
        if any(t is None for t in times):
            reasons.add("missing_or_naive_timestamp")
        elif max(times) - min(times) > 2:
            reasons.add("timestamp_disagreement")
        for f in CONFIG + ("gpu",):
            if consensus(f, [source[g].get(f) for g in ids])[1]:
                reasons.add("conflicting_" + f)
        if reasons:
            for gid in ids:
                mappings[gid] = (gid, "hold", ";".join(sorted(reasons)))
            count["held_groups"] += 1
            count["held_excess"] += len(ids)-1
            for reason in reasons:
                count["hold_" + reason] += 1
        else:
            for gid in ids:
                mappings[gid] = (canonical, "exact_candidate", "")
            count["eligible_groups"] += 1
            count["candidate_excess"] += len(ids)-1
    # Exact groups omitted from the manifest are not silently considered unique.
    for ids in exact_groups.values():
        if len(ids) > 1 and any(g not in by_candidate for g in ids):
            raise ValueError("Exact group missing from candidate manifest")
    return mappings, count


def research_rows(generations, mapping, gpu_candidates, inference, parameters):
    """One row per PCM ID; conflicts stay null, and no fabricated telemetry."""
    by_audio = collections.defaultdict(list)
    for row in generations:
        by_audio[row["audio_id"]].append(row)
    recovered = index_unique(gpu_candidates, "audio_id")
    inferred = index_unique(inference, "audio_id")
    params = {}
    for p in parameters:
        if p["field"] in CONFIG and p["status"] != "conflict_hold":
            key = (p["generation_id"], p["field"])
            if key in params:
                raise ValueError("Duplicate field proposal")
            params[key] = p
    for audio_id, group in sorted(by_audio.items()):
        canonical = sorted({mapping[g["id"]][0] for g in group})
        gpu, conflict = consensus("gpu", [g.get("gpu") for g in group])
        provenance = "recorded_d1" if gpu else "unresolved"
        if conflict:
            provenance = "conflict_hold"
        elif not gpu:
            p = recovered.get(audio_id, {})
            if p.get("status") in {"new_recorded_candidate",
                                   "prior_recorded_candidate",
                                   "prior_recorded_candidate_confirmed"}:
                gpu = normal("gpu", p.get("proposed_gpu"))
                provenance = "recorded_recovery_candidate" if gpu else "unresolved"
            elif p.get("status") == "conflict_hold":
                provenance = "conflict_hold"
            elif audio_id in inferred:
                gpu = normal("gpu", inferred[audio_id].get("candidate_gpu"))
                provenance = "inferred_candidate" if gpu else "unresolved"
        configuration = {}
        config_conflicts = []
        for f in CONFIG:
            values = []
            for g in group:
                value = g.get(f)
                if not normal(f, value):
                    p = params.get((g["id"], f), {})
                    if p.get("audio_id") == audio_id:
                        value = p.get("proposed_value")
                values.append(value)
            value, conflict = consensus(f, values)
            configuration[f] = value
            if conflict:
                config_conflicts.append(f)
        # A multi-identity audio is not assigned an arbitrary generation in
        # this core. Existing review-preference selection remains a UI concern.
        yield (audio_id, canonical[0] if len(canonical)==1 else None,
               len(group), len(canonical), gpu, provenance,
               *(configuration[f] for f in CONFIG),
               ";".join(config_conflicts))


DDL = """
CREATE TABLE source_generations(
 id TEXT PRIMARY KEY, audio_id TEXT NOT NULL,
 source_sha256 TEXT, yaml_sha256 TEXT
);
CREATE TABLE generation_identity_map(
 generation_id TEXT PRIMARY KEY REFERENCES source_generations(id),
 canonical_generation_id TEXT NOT NULL REFERENCES source_generations(id),
 status TEXT NOT NULL, hold_reason TEXT NOT NULL
);
CREATE INDEX identity_canonical_idx ON generation_identity_map(canonical_generation_id);
CREATE TABLE research_recording_core(
 audio_id TEXT PRIMARY KEY, canonical_generation_id TEXT REFERENCES source_generations(id),
 generation_alias_count INTEGER NOT NULL, canonical_identity_count INTEGER NOT NULL,
 gpu_name TEXT, gpu_provenance TEXT NOT NULL,
 model TEXT, dit TEXT, text_encoder TEXT, config_conflicts TEXT NOT NULL
);
CREATE VIEW canonical_generation_rows AS
 SELECT g.* FROM source_generations g JOIN generation_identity_map m
 ON g.id=m.generation_id WHERE m.generation_id=m.canonical_generation_id;
"""


def rehearse(generations, candidates, recovered, inferred, params, output):
    mapping, counts = identity_map(generations, candidates)
    research = list(research_rows(generations, mapping, recovered, inferred, params))
    if output.exists():
        raise FileExistsError(output)
    # Exclusive creation guarantees no existing database can be overwritten.
    with output.open("xb"):
        pass
    with sqlite3.connect(output) as db:
        db.execute("PRAGMA foreign_keys=ON")
        db.executescript(DDL)
        db.executemany("INSERT INTO source_generations VALUES(?,?,?,?)",
                       [(g["id"],g["audio_id"],g.get("source_sha256"),g.get("yaml_sha256"))
                        for g in generations])
        db.executemany("INSERT INTO generation_identity_map VALUES(?,?,?,?)",
                       [(gid,*v) for gid,v in sorted(mapping.items())])
        db.executemany("INSERT INTO research_recording_core VALUES(?,?,?,?,?,?,?,?,?,?)", research)
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert db.execute("SELECT count(*) FROM source_generations").fetchone()[0] == len(mapping)
        assert db.execute("SELECT count(*) FROM canonical_generation_rows").fetchone()[0] == len(mapping)-counts["candidate_excess"]
        assert db.execute("SELECT sum(generation_alias_count) FROM research_recording_core").fetchone()[0] == len(mapping)
        assert db.execute("""SELECT count(*) FROM generation_identity_map m
          JOIN source_generations a ON a.id=m.generation_id
          JOIN source_generations b ON b.id=m.canonical_generation_id
          WHERE a.audio_id<>b.audio_id""").fetchone()[0]==0
        assert db.execute("""SELECT count(*) FROM generation_identity_map m
          JOIN generation_identity_map c ON c.generation_id=m.canonical_generation_id
          WHERE c.generation_id<>c.canonical_generation_id""").fetchone()[0]==0
    return {"source_generation_rows": len(mapping),
            "canonical_candidate_rows": len(mapping)-counts["candidate_excess"],
            "research_audio_rows": len(research),
            "research_multi_identity_audio": sum(r[3]>1 for r in research),
            "gpu_provenance_counts": dict(collections.Counter(r[5] for r in research)),
            "config_conflict_audio": sum(bool(r[-1]) for r in research),
            "identity_counts": dict(counts),
            "integrity_check": "ok", "foreign_key_check": "ok"}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ("generations","candidates","recovered","inferred","parameters","output"):
        p.add_argument("--"+arg, type=Path, required=True)
    a = p.parse_args()
    with a.generations.open(encoding="utf-8") as f:
        generations = [json.loads(line) for line in f]
    result = rehearse(generations, read_csv(a.candidates), read_csv(a.recovered),
                      read_csv(a.inferred), read_csv(a.parameters), a.output)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
