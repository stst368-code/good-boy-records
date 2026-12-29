"""Proposed shared upload field encoder and guarded metadata fill.

Copy to the runtime only after the production change has been authorised.
"""
import json
import math
import re


TEXT = ("model","dit","text_encoder","sampler","scheduler")
SEEDS = ("encoder_seed","sampler_seed")
INTS = ("top_k","sampler_steps")
NUMBERS = ("encoder_cfg","sampler_cfg","generation_duration")
FIELDS = TEXT + SEEDS + INTS + NUMBERS + ("hardware",)


def scalar_metadata(meta):
    result={}
    for field in TEXT:
        value=meta.get(field)
        if isinstance(value,str) and value.strip():
            result[field]=value.strip()
    for field in SEEDS+INTS:
        value=meta.get(field,meta.get("steps") if field=="sampler_steps" else None)
        if type(value) is int or isinstance(value,str) and re.fullmatch(r"[0-9]+",value.strip()):
            n=int(value)
            if n>=0 and (field in SEEDS or n<=2**31-1):
                result[field]=str(n) if field in SEEDS else n
    for field in NUMBERS:
        value=meta.get(field)
        if field=="generation_duration" and value is None:
            value=meta.get("generation_seconds",meta.get("elapsed_seconds"))
        if isinstance(value,(int,float,str)) and not isinstance(value,bool):
            try:
                n=float(value)
                if math.isfinite(n) and n>=0:
                    result[field]=n
            except (TypeError,ValueError,OverflowError):
                pass
    h=meta.get("hardware") or meta.get("gpu") or meta.get("compute_hardware")
    if isinstance(h,str) and h.strip():
        try:
            decoded=json.loads(h)
        except ValueError:
            decoded=h
        h=decoded
    if isinstance(h,dict):
        allowed={}
        for k in ("gpu_name","provider"):
            if isinstance(h.get(k),str) and h[k].strip():
                allowed[k]=h[k].strip()
        for k in ("usable_vram_bytes","gpu_peak_vram_bytes"):
            if type(h.get(k)) is int and 0<h[k]<2**63:
                allowed[k]=h[k]
        if allowed.get("gpu_name"):
            result["hardware"]=json.dumps(allowed,sort_keys=True,separators=(",",":"))
    elif isinstance(h,str) and h.strip():
        result["hardware"]=h.strip()
    return result


def enrich_record(values):
    """Fill absent indexed values from the original parsed metadata."""
    raw=values.get("parsed_json")
    try:
        meta=json.loads(raw) if isinstance(raw,str) else {}
    except (ValueError,TypeError):
        meta={}
    if not isinstance(meta,dict):
        return dict(values)
    result=dict(values)
    for field,value in scalar_metadata(meta).items():
        if result.get(field) is None or isinstance(result[field],str) and not result[field].strip():
            result[field]=value
    return result


def missing_field_fill(values, generation_id, source_sha256):
    """Build a no-overwrite SQL statement; exact source and YAML are mandatory.

    The calling transaction must first verify the source object registration
    and run the existing cloud revision/lease guard. No DB connection here.
    """
    yaml=values.get("yaml_sha256")
    if values.get("generation_id")!=generation_id or not all(
        isinstance(x,str) and re.fullmatch(r"[0-9a-f]{64}",x)
        for x in (source_sha256,yaml)
    ):
        return None
    fields=scalar_metadata(values)
    if not fields:
        return None
    def missing(f):
        return f'("{f}" IS NULL OR trim(CAST("{f}" AS TEXT))=\'\')'
    assignments=", ".join(f'"{f}"=CASE WHEN {missing(f)} THEN ? ELSE "{f}" END' for f in fields)
    changed=" OR ".join(missing(f) for f in fields)
    sql=(f"UPDATE generation_metadata SET {assignments} WHERE generation_id=? AND yaml_sha256=? "
         f"AND ({changed}) AND EXISTS(SELECT 1 FROM gbr_cloud_projects p "
         "WHERE p.generation_id=generation_metadata.generation_id AND p.source_sha256=?)")
    return sql, (*fields.values(),generation_id,yaml,source_sha256)
