"""Lossless paired-registry rehearsal; never writes to the source database.

Use a complete, private SQLite snapshot. The proposed tables are created only
in an independent in-memory database; original rows and role absence are
reconstructed and compared exactly. No runtime cutover or cloud operations.
"""
import argparse
import json
from pathlib import Path
import sqlite3

SCHEMA = """
CREATE TABLE source_presence (
 generation_id TEXT NOT NULL, device_id TEXT NOT NULL,
 source_present INTEGER NOT NULL CHECK(source_present IN (0,1)),
 files_present INTEGER NOT NULL CHECK(files_present IN (0,1)),
 sha256 TEXT, size_bytes INTEGER, mime TEXT, mtime_ns TEXT, files_json TEXT,
 PRIMARY KEY(generation_id,device_id),
 CHECK(source_present OR files_present),
 CHECK((source_present=1 AND sha256 IS NOT NULL AND size_bytes IS NOT NULL
        AND mime IS NOT NULL AND mtime_ns IS NOT NULL) OR
       (source_present=0 AND sha256 IS NULL AND size_bytes IS NULL
        AND mime IS NULL AND mtime_ns IS NULL)),
 CHECK((files_present=1 AND files_json IS NOT NULL) OR
       (files_present=0 AND files_json IS NULL))
);
CREATE INDEX source_presence_by_device ON source_presence(device_id,generation_id);
CREATE TABLE catalogue_link (
 generation_id TEXT NOT NULL PRIMARY KEY,
 assignment_present INTEGER NOT NULL CHECK(assignment_present IN (0,1)),
 parent_present INTEGER NOT NULL CHECK(parent_present IN (0,1)),
 variant_key TEXT, caption_id TEXT, song_key TEXT,
 CHECK(assignment_present OR parent_present),
 CHECK(assignment_present=1 OR (variant_key IS NULL AND caption_id IS NULL)),
 CHECK((parent_present=1 AND song_key IS NOT NULL) OR
       (parent_present=0 AND song_key IS NULL))
);
"""
SOURCES = """SELECT generation_id,device_id,sha256,size_bytes,mime,mtime_ns
             FROM gbr_recording_sources"""
FILES = "SELECT generation_id,device_id,files_json FROM gbr_recording_files"
ASSIGNMENTS = """SELECT generation_id,variant_key,caption_id
                 FROM gbr_catalogue_recording_assignments"""
PARENTS = "SELECT generation_id,song_key FROM gbr_catalogue_recording_parents"


def keyed(rows, count):
    result = {}
    for row in rows:
        key = tuple(row[:count])
        if None in key or key in result:
            raise ValueError("Null/duplicate legacy identity; migration held")
        result[key] = tuple(row[count:])
    return result


def require_equal(expected, actual, name):
    if expected != actual:
        raise ValueError(name + " lost or modified legacy data")


def pair_counts(left, right):
    a, b = set(left), set(right)
    return {"left": len(a), "right": len(b), "both": len(a & b),
            "left_only": len(a - b), "right_only": len(b - a),
            "unified": len(a | b)}


def project(sources, files, assignments, parents, target):
    target.executescript(SCHEMA)
    target.executemany("INSERT INTO source_presence VALUES(?,?,?,?,?,?,?,?,?)", (
        (*key, int(key in sources), int(key in files),
         *sources.get(key, (None,)*4), *files.get(key, (None,)))
        for key in sorted(sources.keys() | files.keys())))
    target.executemany("INSERT INTO catalogue_link VALUES(?,?,?,?,?,?)", (
        (*key, int(key in assignments), int(key in parents),
         *assignments.get(key, (None,)*2), *parents.get(key, (None,)))
        for key in sorted(assignments.keys() | parents.keys())))
    require_equal(sources, keyed(target.execute("""
        SELECT generation_id,device_id,sha256,size_bytes,mime,mtime_ns
        FROM source_presence WHERE source_present=1"""), 2), "source")
    require_equal(files, keyed(target.execute("""
        SELECT generation_id,device_id,files_json
        FROM source_presence WHERE files_present=1"""), 2), "files")
    require_equal(assignments, keyed(target.execute("""
        SELECT generation_id,variant_key,caption_id
        FROM catalogue_link WHERE assignment_present=1"""), 1), "assignment")
    require_equal(parents, keyed(target.execute("""
        SELECT generation_id,song_key
        FROM catalogue_link WHERE parent_present=1"""), 1), "parent")
    return {"source_and_files": pair_counts(sources, files),
            "assignments_and_parents": pair_counts(assignments, parents),
            "exact_roundtrip": True}


def rehearse(db):
    db.execute("PRAGMA query_only=ON")
    sources, files, assignments, parents = (
        keyed(db.execute(sql), n) for sql, n in
        ((SOURCES, 2), (FILES, 2), (ASSIGNMENTS, 1), (PARENTS, 1)))
    gids = {r[0] for r in db.execute("SELECT id FROM generations")}
    devices = {r[0] for r in db.execute("SELECT id FROM gbr_cloud_devices")}
    songs = {r[0] for r in db.execute("SELECT song_id FROM catalogue_songs")}
    holds = {
        "source_generation_missing": sum(k[0] not in gids for k in sources),
        "files_generation_missing": sum(k[0] not in gids for k in files),
        "source_device_missing": sum(k[1] not in devices for k in sources),
        "files_device_missing": sum(k[1] not in devices for k in files),
        "assignment_generation_missing": sum(k[0] not in gids for k in assignments),
        "parent_generation_missing": sum(k[0] not in gids for k in parents),
        "parent_song_missing": sum(v[0] not in songs for v in parents.values()),
    }
    with sqlite3.connect(":memory:") as target:
        report = project(sources, files, assignments, parents, target)
    report["reference_holds"] = holds
    report["snapshot_schema_rehearsed"] = True
    report["production_ready"] = False
    report["runtime_writer_parity_tested"] = False
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--snapshot", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    with sqlite3.connect(a.snapshot.resolve(strict=True).as_uri()+"?mode=ro", uri=True) as db:
        db.execute("BEGIN")
        report = rehearse(db)
    with a.output.open("x", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
        f.write("\n")


if __name__ == "__main__":
    main()
