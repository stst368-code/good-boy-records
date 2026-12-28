"""Offline-only GBR consolidation proposals. Never connects to Cloudflare or alters inputs."""
import argparse
import collections
import hashlib
import json
import math
import re
import sqlite3
from pathlib import Path
from datetime import datetime, timezone

FIELDS = ("model", "dit", "text_encoder", "encoder_cfg", "encoder_seed", "top_k",
          "sampler", "scheduler", "sampler_cfg", "sampler_seed", "sampler_steps")
SEEDS = {"encoder_seed", "sampler_seed"}
INTS = {"top_k", "sampler_steps"}
FLOATS = {"encoder_cfg", "sampler_cfg"}


def missing(v):
    return v is None or isinstance(v, str) and not v.strip()


def typed(field, value):
    if missing(value) or isinstance(value, (dict, list, bool)):
        return None
    if field in SEEDS | INTS:
        # Reject lossy floating-point seeds, including JSON exponent notation.
        if not isinstance(value, (int, str)) or not str(value).strip().lstrip("-").isdigit():
            return None
        n = int(value)
        return str(n) if field in SEEDS else n
    if field in FLOATS:
        try:
            n = float(value)
            return n if math.isfinite(n) else None
        except (TypeError, ValueError):
            return None
    return str(value).strip()


def object_json(value):
    try:
        obj = json.loads(value or "{}")
        return obj if isinstance(obj, dict) else {}
    except (ValueError, TypeError):
        return {}


def proposal(row, field, value, source, evidence):
    return {"generation_id": row["id"], "audio_id": row["audio_id"], "field": field,
            "old_value": row.get(field), "proposed_value": value,
            "provenance": source, "evidence": evidence}


def parameters(row):
    """Rank inline parsed D1 evidence, then verified raw YAML; do not guess a model."""
    out, conflicts = [], []
    parsed = object_json(row.get("parsed_json"))
    raw = row.get("raw_yaml_bytes")
    if raw is None and row.get("raw_yaml"):
        raw = row["raw_yaml"].encode("utf-8")
    yaml_obj = {}
    if raw and hashlib.sha256(raw).hexdigest() == row.get("yaml_sha256"):
        try:
            import yaml
            v = yaml.safe_load(raw)
            if isinstance(v, dict):
                yaml_obj = v
        except (ValueError, TypeError, ImportError, UnicodeError):
            pass
        except Exception as exc:
            # PyYAML parse errors are evidence failure, not a recovery value.
            if exc.__class__.__module__.startswith("yaml"):
                pass
            else:
                raise
    for field in FIELDS:
        if not missing(row.get(field)):
            continue
        def val(obj):
            return typed(field, obj.get(field, obj.get("steps") if field == "sampler_steps" else None))
        a, b = val(parsed), val(yaml_obj)
        if a is not None and b is not None and a != b:
            conflicts.append({"generation_id": row["id"], "field": field, "parsed": a, "yaml": b})
        elif a is not None:
            out.append(proposal(row, field, a, "recorded_d1_parsed", {"column": "parsed_json"}))
        elif b is not None:
            out.append(proposal(row, field, b, "verified_yaml", {"sha256": row["yaml_sha256"]}))
    return out, conflicts


def gpu_name(value):
    if missing(value):
        return None
    obj = object_json(value)
    if obj:
        value = obj.get("gpu_name")
    if not isinstance(value, str) or not value.strip():
        return None
    # Keep MIG/VRAM distinctions in the raw evidence. This key is only for
    # checking obvious agreement, not deriving capacity or device identity.
    name = re.sub(r"^cuda:\d+\s+", "", value.strip(), flags=re.I)
    name = re.sub(r"\s*:\s*cudaMallocAsync$", "", name, flags=re.I)
    return re.sub(r"^NVIDIA\s+", "", name, flags=re.I).casefold()


def exact_alias_key(row):
    key = tuple(row.get(x) for x in ("audio_id", "source_sha256", "yaml_sha256"))
    return key if all(isinstance(v, str) and len(v) == 64 and
                      all(c in "0123456789abcdef" for c in v) for v in key) else None


def workflow_evidence(row):
    """Return checkpoint/setting evidence, not guessed mapping to short model aliases."""
    embedded = object_json(row.get("embedded_json"))
    prompt = embedded.get("prompt")
    if isinstance(prompt, str):
        prompt = object_json(prompt)
    if not isinstance(prompt, dict):
        return []
    fields = {"UNETLoader": ("unet_name",), "CLIPLoader": ("clip_name",),
              "KSampler": ("seed", "steps", "cfg", "sampler_name", "scheduler"),
              "EmptyMiniMaxMusic3LatentAudio": ("seconds",),
              "VAELoader": ("vae_name",)}
    result = []
    for node_id, node in prompt.items():
        if not isinstance(node, dict) or node.get("class_type") not in fields:
            continue
        inputs = node.get("inputs")
        if not isinstance(inputs, dict):
            continue
        values = {k: inputs[k] for k in fields[node["class_type"]]
                  if k in inputs and isinstance(inputs[k], (str, int, float)) and not isinstance(inputs[k], bool)}
        if "seed" in values:
            values["seed"] = typed("sampler_seed", values["seed"])
        if values:
            result.append({"generation_id": row["id"], "node_id": node_id,
                           "class_type": node["class_type"], "values": values})
    return result


def workflow_parameters(row, existing):
    """Map only verified MiniMax checkpoint file names, never guess from substring."""
    evidence = workflow_evidence(row)
    nodes = collections.defaultdict(list)
    for node in evidence:
        nodes[node["class_type"]].append(node)
    if len(nodes["UNETLoader"]) != 1:
        return [], []
    dit_node = nodes["UNETLoader"][0]
    dit = re.fullmatch(r"minimax_music3_dit_(fp32|fp16|int8_convrot)\.safetensors",
                      dit_node["values"].get("unet_name", ""))
    if not dit:
        return [], []
    fields = {"model": ("MiniMax-Music3", dit_node), "dit": (dit.group(1), dit_node)}
    if len(nodes["CLIPLoader"]) == 1:
        clip_node = nodes["CLIPLoader"][0]
        encoder = re.fullmatch(r"minimax_music3_text_encoder_(pruned_int8_convrot|fp8_e4m3fn|bf16|pruned_bf16)\.safetensors",
                               clip_node["values"].get("clip_name", ""))
        if encoder:
            fields["text_encoder"] = (encoder.group(1), clip_node)
    if len(nodes["KSampler"]) == 1:
        sampler_node = nodes["KSampler"][0]
        for source, field in (("seed","sampler_seed"),("steps","sampler_steps"),
                              ("cfg","sampler_cfg"),("sampler_name","sampler"),("scheduler","scheduler")):
            v = typed(field, sampler_node["values"].get(source))
            if v is not None:
                fields[field] = (v, sampler_node)
    out, conflicts = [], []
    for field, (value, node) in fields.items():
        if not missing(row.get(field)):
            continue
        if field in existing:
            prior = existing[field]
            # Model aliases belong to canonical normalization, not conflict claims.
            if field != "model" and prior != value:
                conflicts.append({"generation_id": row["id"], "field": field,
                                  "higher_priority": prior, "workflow": value})
        else:
            out.append(proposal(row, field, value, "embedded_workflow", node))
    return out, conflicts


def gpu_plan(rows, timings):
    by_id = collections.defaultdict(list)
    for t in timings:
        by_id[t["generation_id"]].append(t)
    out, conflicts = [], []
    exact = collections.defaultdict(list)
    for row in rows:
        key = exact_alias_key(row)
        if key and gpu_name(row.get("hardware")):
            exact[key].append(row)
    for row in rows:
        if not missing(row.get("hardware")):
            continue
        ev = by_id[row["id"]]
        compute = [t for t in ev if t["stage"] in ("full_generation_compute", "sampling_compute")]
        siblings = exact.get(exact_alias_key(row), [])
        sibling_values = {gpu_name(s["hardware"]) for s in siblings}
        if len(sibling_values) > 1 or (len(sibling_values) == 1 and compute and
                any(gpu_name(t["gpu_name"]) not in sibling_values for t in compute)):
            conflicts.append({"generation_id": row["id"], "reason": "conflicting_gpu_evidence"})
            continue
        if len(sibling_values) == 1:
            # GPU name only; do not propagate worker-specific RAM/UUID/credentials.
            sibling = sorted(siblings, key=lambda s: s["id"])[0]
            value = object_json(sibling["hardware"]).get("gpu_name") or sibling["hardware"]
            out.append(proposal(row, "hardware", value, "recorded_exact_alias", {
                "generation_ids": sorted(s["id"] for s in siblings), "stages": ev}))
            continue
        if len(compute) != 1 or missing(compute[0].get("gpu_name")):
            if ev:
                conflicts.append({"generation_id": row["id"], "reason": "nonunique_compute_stage"})
            continue
        t = compute[0]
        # Stage evidence is retained separately, rather than treating conditioning as DiT.
        out.append(proposal(row, "hardware", t["gpu_name"], "legacy_recorded", {
            "source_id": t["source_id"], "job_id": t["job_id"],
            "linked_generation_id": t["evidence_generation_id"], "timing_id": t["timing_id"],
            "stages": ev, "audio_hash_verified_by_legacy_link": False}))
    return out, conflicts


def duplicate_groups(rows):
    groups = collections.defaultdict(list)
    for row in rows:
        key = exact_alias_key(row)
        if key:
            groups[key].append(row)
    return [{"identity": list(k), "generation_ids": sorted(vv["id"] for vv in v),
             "status": "candidate_only_requires_reference_reconciliation"}
            for k, v in sorted(groups.items()) if len(v) > 1]


def read_plan(path):
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    from contextlib import closing
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        rows = [dict(r) for r in db.execute("""SELECT g.id,g.audio_id,g.generation_timestamp,
          m.*,p.source_sha256 FROM generations g JOIN generation_metadata m ON m.generation_id=g.id
          LEFT JOIN gbr_cloud_projects p ON p.generation_id=g.id""")]
        timings = [dict(r) for r in db.execute(Path(__file__).with_name("gpu_candidates.sql").read_text())]
    proposals, conflicts = gpu_plan(rows, timings)
    for row in rows:
        a,b = parameters(row)
        proposals.extend(a)
        conflicts.extend(b)
        c,d = workflow_parameters(row, {v["field"]: v["proposed_value"] for v in a})
        proposals.extend(c)
        conflicts.extend(d)
    aliases = duplicate_groups(rows)
    return {"created_at": datetime.now(timezone.utc).isoformat(), "mode": "proposal_only",
            "generation_count": len(rows), "proposals": proposals, "conflicts": conflicts,
            "duplicate_candidates": aliases,
            "embedded_workflow_evidence": [ev for row in rows if any(missing(row.get(k)) for k in FIELDS)
                                         for ev in workflow_evidence(row)],
            "pending": ["externalised_payloads", "additional_checkpoint_alias_mapping", "modern_execution_telemetry",
                        "inference_validation", "reference_reconciliation", "R2_verification"]}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("snapshot", type=Path)
    p.add_argument("output", type=Path, help="new private JSON file; refuses overwrites")
    a = p.parse_args()
    if a.snapshot.resolve() == a.output.resolve():
        p.error("output cannot be the input")
    result = read_plan(a.snapshot)
    with a.output.open("x", encoding="utf-8") as f:
        json.dump(result, f, indent=2, allow_nan=False)
    print(json.dumps({"generations": result["generation_count"], "proposals": len(result["proposals"]),
                      "conflicts": len(result["conflicts"]), "duplicate_groups": len(result["duplicate_candidates"])}))


if __name__ == "__main__":
    main()
