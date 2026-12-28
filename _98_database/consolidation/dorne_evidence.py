"""Export narrowly scoped GBR recovery evidence. No writes to DBs or source files."""
import argparse
import csv
import hashlib
import json
import sqlite3
import zipfile
from contextlib import closing
from pathlib import Path

PARAMS = {"model", "dit", "text_encoder", "encoder_cfg", "encoder_seed", "top_k",
          "sampler", "scheduler", "sampler_cfg", "sampler_seed", "sampler_steps",
          "steps", "seed", "cfg", "vae", "generation_timestamp",
          "generation_duration", "generation_seconds", "elapsed_seconds"}
GPU_FIELDS = {"gpu_name", "gpu", "usable_vram_bytes", "compute_capability",
              "gpu_peak_vram_bytes", "provider"}
JSON_FIELDS = {"params_json", "actual_models_json", "effective_json", "requested_json"}
TABLES = {
    "generations": "id audio_id song_id metadata_key generation_timestamp original_filename source created_at",
    "generation_metadata": "generation_id yaml_sha256 model dit text_encoder encoder_cfg encoder_seed top_k sampler scheduler sampler_cfg sampler_seed sampler_steps generation_duration hardware metadata_status",
    "audio": "id pcm_sha256 duration sample_rate bit_depth channels",
    "media_files": "id audio_id sha256 size storage_state",
    "generation_sources": "generation_id media_id",
    "gbr_cloud_projects": "generation_id source_sha256 source_asset",
    "gbr_recording_opus": "generation_id original_sha256 object_sha256 duration",
    "source_documents": "sha256",
    "legacy_generation_jobs": "source_id job_id output_stem params_json status started_at completed_at actual_audio_seconds",
    "legacy_generation_timings": "source_id timing_id job_id worker_id worker_name gpu_name role stage started_at finished_at duration_seconds success requested_audio_seconds actual_audio_seconds",
    "legacy_output_links": "source_id job_id review_generation_id evidence_level evidence_json",
    "generation_runs": "id status source_sha256 requested_json effective_json started_at completed_at",
    "generation_attempts": "id run_id worker_session_id stage status execution_mode actual_models_json started_at completed_at",
    "generation_output_links": "run_id review_generation_id artifact_id",
    "worker_sessions": "id gpu_name usable_vram_bytes hardware_json",
    "reviews": "id generation_id audio_id reviewer_id revision audio_quality composition consistency realism average bucket created_at",
    "gbr_cloud_take_reviews": "generation_id revision updated_at",
    "gbr_catalogue_recording_assignments": "generation_id variant_key caption_id",
    "gbr_catalogue_recording_parents": "generation_id song_key",
}


def object_value(v):
    if isinstance(v, dict):
        return v
    try:
        x = json.loads(v)
        return x if isinstance(x, dict) else {}
    except (ValueError, TypeError):
        return {}


def scalar(v):
    return v if isinstance(v, (str, int, float, bool)) or v is None else None


def selected(v, fields):
    return {k: scalar(value) for k, value in object_value(v).items()
            if k in fields and scalar(value) is not None}


def hardware(v):
    if not v:
        return None
    obj = object_value(v)
    # Old values are plain device names. Don't emit raw JSON/address fields.
    if obj:
        return selected(obj, GPU_FIELDS)
    return v if isinstance(v, str) and len(v) < 200 and not v.lstrip().startswith(("{", "[")) else None


def sanitize(k, v):
    if k in JSON_FIELDS:
        return selected(v, PARAMS | GPU_FIELDS)
    if k in ("hardware", "hardware_json"):
        return hardware(v)
    if k == "evidence_json":
        e = object_value(v)
        return {k: e[k] for k in ("matched_parameters", "conflicting_parameters", "missing_parameters", "audio_hash_verified")
                if k in e and (isinstance(e[k], bool) or isinstance(e[k], list)
                               and all(isinstance(x, str) and x in PARAMS for x in e[k]))}
    return scalar(v)


def export_database(dbpath, label, archive):
    out = {"database": label, "tables": {}, "errors": []}
    with closing(sqlite3.connect(dbpath.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table, wanted in TABLES.items():
            if table not in names:
                continue
            fields = {r[1] for r in db.execute(f'PRAGMA table_info("{table}")')}
            cols = [c for c in wanted.split() if c in fields]
            if not cols:
                continue
            query = 'SELECT ' + ','.join(f'"{c}"' for c in cols) + f' FROM "{table}"'
            count = 0
            with archive.open(f"databases/{label}/{table}.jsonl", "w") as outstream:
                for row in db.execute(query):
                    record = {c: sanitize(c, v) for c, v in zip(cols, row)}
                    outstream.write((json.dumps(record, ensure_ascii=False, default=str) + "\n").encode("utf-8"))
                    count += 1
            out["tables"][table] = count
    return out


def sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for part in iter(lambda: f.read(1024*1024), b""):
            h.update(part)
    return h.hexdigest()


def pcm_identity(path):
    import soundfile as sf
    h = hashlib.sha256()
    with sf.SoundFile(path) as f:
        h.update(f"PCM-int32-v1:{f.samplerate}:{f.channels}:".encode())
        for block in f.blocks(blocksize=65536, dtype="int32", always_2d=True):
            h.update(block.astype("<i4", copy=False).tobytes())
    return h.hexdigest()


def workflow(prompt):
    values = []
    for node_id, n in object_value(prompt).items():
        if not isinstance(n, dict):
            continue
        cls = n.get("class_type")
        fields = {"UNETLoader": {"unet_name"}, "CLIPLoader": {"clip_name"},
                  "KSampler": {"seed","steps","cfg","sampler_name","scheduler"},
                  "VAELoader": {"vae_name"}}.get(cls)
        if fields:
            vals = selected(n.get("inputs"), fields)
            if vals:
                values.append({"node": node_id, "class_type": cls, "values": vals})
    return values


def export_target(row, repo):
    root = Path(row["root"]).resolve()
    path = (root / row["relative_path"]).resolve()
    if not root.is_relative_to(repo) or not path.is_relative_to(root) or not path.is_file():
        raise ValueError("target is outside approved repo root or missing")
    result = {"relative_path": str(path.relative_to(repo)), "sha256": row["sha256"],
              "reason": row["reason"]}
    before = path.stat()
    if sha256(path) != row["sha256"]:
        raise ValueError("file no longer matches inventory hash")
    if path.suffix.lower() in (".yaml", ".yml"):
        import yaml
        if before.st_size > 8*1024*1024:
            raise ValueError("YAML exceeds safe size")
        data = yaml.safe_load(path.read_bytes())
        result["parameters"] = selected(data, PARAMS | GPU_FIELDS)
        if isinstance(data, dict):
            result["hardware"] = hardware(data.get("hardware") or data.get("gpu") or data.get("compute_hardware"))
    elif path.suffix.lower() == ".flac":
        from mutagen.flac import FLAC
        tags = FLAC(path).tags or {}
        result["parameters"] = {k: tags[k][0] for k in PARAMS if k in tags and len(tags[k]) == 1}
        for k in ("hardware", "gpu", "compute_hardware"):
            if k in tags and len(tags[k]) == 1:
                result[k] = hardware(tags[k][0])
        if "prompt" in tags and len(tags["prompt"]) == 1:
            result["workflow"] = workflow(tags["prompt"][0])
        # Some GBR FLACs embed original YAML in a text tag; only selected fields.
        for k in ("yaml","generation_yaml","gbr_yaml","prompt_yaml","metadata","comment","description","gbr_metadata","generation_metadata"):
            if k in tags and len(tags[k]) == 1 and len(tags[k][0]) <= 8*1024*1024:
                import yaml
                try:
                    data = yaml.safe_load(tags[k][0])
                    fields = selected(data, PARAMS | GPU_FIELDS)
                    if isinstance(data, dict):
                        hw = hardware(data.get("hardware") or data.get("gpu") or data.get("compute_hardware"))
                        if hw:
                            fields["hardware"] = hw
                    if fields:
                        result.setdefault("embedded_parameters", {})[k] = fields
                except yaml.YAMLError:
                    pass
        if "unregistered_reviewed_pcm" in row["reason"]:
            result["pcm_sha256"] = pcm_identity(path)
    else:
        result["note"] = "Audio format not supported for tag extraction"
    after = path.stat()
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise ValueError("file changed while being read")
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo", type=Path, required=True)
    p.add_argument("--targets", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    repo = args.repo.resolve(strict=True)
    if args.output.exists():
        p.error("output already exists")
    paths = [
        repo/"_98_database/gbr.sqlite3",
        repo/"_98_database/_exports/d1-ready/database.sqlite3",
        repo/"_98_database/_exports/d1-ready/source.sqlite3",
        repo/"_03_review/_generation_review/_data/review.sqlite",
        *sorted(repo.glob("_98_database/backups/history-repair-*/gbr.sqlite3")),
        *sorted(repo.glob("_03_review/_generation_review/_data/backups/gbr-review-*.sqlite")),
    ]
    report = {"databases": [], "target_errors": [], "targets_exported": 0}
    with zipfile.ZipFile(args.output, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for i,path in enumerate(paths):
            if not path.is_file():
                continue
            label = f"{i:02d}"
            try:
                summary = export_database(path, label, archive)
                summary["relative_path"] = str(path.relative_to(repo))
                report["databases"].append(summary)
            except (sqlite3.Error, OSError, ValueError) as exc:
                report["databases"].append({"relative_path": str(path.relative_to(repo)), "error": str(exc)})
        with args.targets.open(newline="", encoding="utf-8-sig") as f, archive.open("target_evidence.jsonl","w") as stream:
            for row in csv.DictReader(f):
                try:
                    evidence = export_target(row, repo)
                    stream.write((json.dumps(evidence, ensure_ascii=False, default=str)+"\n").encode("utf-8"))
                    report["targets_exported"] += 1
                except Exception as exc:
                    report["target_errors"].append({"relative_path":row.get("relative_path"),"error":str(exc)})
        archive.writestr("report.json", json.dumps(report, indent=2))
    print(f"Saved {args.output}; targets exported {report['targets_exported']}; target errors {len(report['target_errors'])}; databases {len(report['databases'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
