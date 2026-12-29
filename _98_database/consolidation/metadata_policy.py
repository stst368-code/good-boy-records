"""Proposed non-destructive metadata resolution policy, offline only.

Integration must verify the successful execution and original tagged-file hash,
or the historical exact identity, before invoking this merge.
"""
import json

from canonical_rehearsal import normal
from plan import FIELDS, typed, gpu_name

HARDWARE_FIELDS = ("gpu_name", "usable_vram_bytes", "provider")


def hardware_object(value):
    if isinstance(value, dict):
        return dict(value)
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
        except ValueError:
            return {"gpu_name": value}
        if isinstance(parsed, dict):
            return parsed
        if isinstance(parsed, str) and parsed.strip():
            return {"gpu_name": parsed}
    return {}


def valid_hardware(field, value):
    if field == "usable_vram_bytes":
        return type(value) is int and value > 0
    return isinstance(value, str) and bool(value.strip())


def resolve(existing, incoming, *, identity_verified, evidence_kind):
    """Return merged copy and conflict/field provenance; never mutates input.

    Only recorded evidence may enter factual metadata. Inference belongs in
    the separate Research provenance layer. Reject non-verified inputs.
    """
    if not identity_verified or evidence_kind not in {
        "successful_execution", "recorded_exact_identity", "verified_original_yaml"
    }:
        raise ValueError("Unverified identity or non-recorded evidence")
    merged = dict(existing)
    fills = []
    conflicts = []
    for field in FIELDS:
        old, new = typed(field, existing.get(field)), typed(field, incoming.get(field))
        if new is None:
            continue
        if old is None:
            merged[field] = new
            fills.append(field)
        elif field in ("model", "dit", "text_encoder"):
            if normal(field, old) != normal(field, new):
                conflicts.append(field)
        elif old != new:
            conflicts.append(field)
    # YAML settings are not physical hardware telemetry.
    if evidence_kind == "verified_original_yaml":
        return merged, fills, conflicts
    old_hw = hardware_object(existing.get("hardware"))
    new_hw = hardware_object(incoming.get("hardware"))
    original_gpu = gpu_name(old_hw.get("gpu_name"))
    incoming_gpu = gpu_name(new_hw.get("gpu_name"))
    # Do not attach new VRAM/provider to a different or unspecified GPU.
    if original_gpu and incoming_gpu and original_gpu != incoming_gpu:
        conflicts.append("hardware.gpu_name")
        return merged, fills, conflicts
    if not incoming_gpu:
        return merged, fills, conflicts
    for field in HARDWARE_FIELDS:
        new = new_hw.get(field)
        old = old_hw.get(field)
        if not valid_hardware(field, new):
            continue
        if not valid_hardware(field, old):
            old_hw[field] = new
            fills.append("hardware."+field)
        elif field != "gpu_name" and old != new:
            conflicts.append("hardware."+field)
    if any(f.startswith("hardware.") for f in fills):
        merged["hardware"] = old_hw
    return merged, fills, conflicts


def telemetry_status(record):
    """A missing GPU is visible as incomplete; it does not block audio saving."""
    hw = hardware_object(record.get("hardware"))
    if not gpu_name(hw.get("gpu_name")):
        return "hardware_missing"
    if any(typed(field, record.get(field)) is None for field in ("model","dit","text_encoder")):
        return "configuration_missing"
    return "recorded"
