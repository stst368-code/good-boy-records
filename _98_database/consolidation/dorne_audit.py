"""Read-only local inventory; private outputs only, no network, no automatic upload."""
import argparse
import csv
import hashlib
import json
import os
import sqlite3
import stat
from pathlib import Path
from datetime import datetime, timezone

EXTENSIONS = {".flac", ".wav", ".opus", ".ogg", ".mp3", ".yaml", ".yml",
              ".sqlite", ".sqlite3", ".db", ".log", ".jsonl"}
SKIP = {".git", ".venv", "venv", "node_modules", "__pycache__"}
# Configs and credential files are never collected; explicit DB paths are required
# for snapshots, which the operator must review before sharing privately.


def hash_file(path):
    h = hashlib.sha256()
    before = path.stat()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    after = path.stat()
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise ValueError("file changed while hashing")
    return h.hexdigest(), after


def reparse(path):
    s = path.lstat()
    return path.is_symlink() or bool(getattr(s, "st_file_attributes", 0) &
                                      getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))


def inventory(roots, output):
    failures = []
    count = 0
    with (output / "files.csv").open("x", newline="", encoding="utf-8") as stream:
        w = csv.writer(stream)
        w.writerow(["root", "relative_path", "extension", "bytes", "mtime_ns", "sha256", "status"])
        for root in roots:
            def walk_error(exc):
                failures.append({"root": str(root), "error": str(exc)})
            for current, dirs, files in os.walk(root, followlinks=False, onerror=walk_error):
                base = Path(current)
                keep = []
                for d in dirs:
                    try:
                        path = base / d
                        if d.lower() not in SKIP and path.resolve() != output and not reparse(path):
                            keep.append(d)
                    except OSError as exc:
                        failures.append({"path": str(base / d), "error": str(exc)})
                dirs[:] = keep
                for name in files:
                    p = base / name
                    if p.suffix.lower() not in EXTENSIONS:
                        continue
                    try:
                        if reparse(p):
                            raise ValueError("symlink or reparse point skipped")
                        if not p.is_file():
                            raise ValueError("not a regular file")
                        digest, st = hash_file(p)
                        w.writerow([str(root), str(p.relative_to(root)), p.suffix.lower(),
                                    st.st_size, st.st_mtime_ns, digest, "ok"])
                        count += 1
                    except (OSError, ValueError) as exc:
                        failures.append({"path": str(p), "error": str(exc)})
                        w.writerow([str(root), str(p.relative_to(root)), p.suffix.lower(),
                                    "", "", "", "error"])
    return count, failures


def snapshot(source, output):
    if reparse(source) or not source.is_file():
        raise ValueError("database must be a regular file")
    # SQLite backup includes committed WAL changes; no checkpoint or repair.
    target = output / ("db-" + hashlib.sha256(str(source).encode()).hexdigest()[:12] + ".sqlite3")
    if target.exists():
        raise FileExistsError(target)
    with sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=15) as src:
        src.execute("PRAGMA query_only=ON")
        with sqlite3.connect(target) as dst:
            src.backup(dst, pages=256, sleep=0.1)
            checks = [r[0] for r in dst.execute("PRAGMA quick_check")]
    digest, st = hash_file(target)
    return {"source": str(source), "snapshot": target.name, "sha256": digest,
            "bytes": st.st_size, "quick_check": checks}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", action="append", required=True, type=Path)
    parser.add_argument("--database", action="append", default=[], type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    roots = [p.resolve(strict=True) for p in args.root]
    output = args.output.resolve()
    if any(not r.is_dir() or output == r or output in r.parents for r in roots):
        parser.error("roots must be directories and output cannot contain a root")
    output.mkdir(parents=True, exist_ok=False)
    count, failures = inventory(roots, output)
    snapshots = []
    for source in args.database:
        try:
            snapshots.append(snapshot(source.resolve(strict=True), output))
        except (OSError, sqlite3.Error, ValueError) as exc:
            failures.append({"database": str(source), "error": str(exc)})
    report = {"created_at": datetime.now(timezone.utc).isoformat(), "roots": list(map(str, roots)),
              "files_hashed": count, "snapshots": snapshots, "errors": failures,
              "complete": not failures and all(s["quick_check"] == ["ok"] for s in snapshots),
              "notes": "Local files only. Database snapshots may contain private data. Review before sharing."}
    (output / "audit.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({"files_hashed": count, "snapshots": len(snapshots), "errors": len(failures),
                      "output": str(output), "complete": report["complete"]}))
    return 0 if report["complete"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
