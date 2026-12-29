"""Staged Research enrichment: pure functions, no database writes or R2 calls."""
import json
import math
import re

PARAMETERS=("model","dit","text_encoder","encoder_cfg","encoder_seed","top_k",
            "sampler","scheduler","sampler_cfg","sampler_seed","sampler_steps")
GPU_PROVENANCE={"recorded_d1","recorded_recovery_candidate","inferred_candidate"}


def blank(value):
    return value is None or isinstance(value,str) and not value.strip()


def recorded_gpu(value):
    if not isinstance(value,str):return None
    try:
        obj=json.loads(value)
        if isinstance(obj,dict):value=obj.get("gpu_name")
    except ValueError:pass
    if not isinstance(value,str) or not value.strip():return None
    return value.strip()


def normalized_gpu(value):
    value=recorded_gpu(value)
    if value is None:return None
    name=re.sub(r"^cuda:\d+\s+","",value.strip(),flags=re.I)
    name=re.sub(r"\s*:\s*cudaMallocAsync$","",name,flags=re.I)
    return re.sub(r"^NVIDIA\s+","",name,flags=re.I).casefold()


def source_hash(row):
    """Only accept unanimous original-source references, never derivative hashes."""
    values=row.get("source_hashes",[])
    if isinstance(values,str):
        try: values=json.loads(values)
        except ValueError: return None
    if not isinstance(values,list):return None
    hashes={v for v in values if v}
    if len(hashes)!=1:return None
    h=next(iter(hashes))
    return h if isinstance(h,str) and re.fullmatch(r"[0-9a-f]{64}",h) else None


def member_signature(rows):
    return sorted([[r["id"],r.get("yaml_sha256"),source_hash(r)] for r in rows],key=lambda x:x[0])


def safe_value(field,value):
    if field not in PARAMETERS or isinstance(value,(dict,list,bool)) or blank(value):
        return None
    if field in ("encoder_seed","sampler_seed","top_k","sampler_steps"):
        if not isinstance(value,(str,int)) or not re.fullmatch(r"[0-9]+",str(value)):
            return None
        n=int(value)
        if field.endswith("seed"):return str(n)
        return n if n<=2**31-1 else None
    if field in ("encoder_cfg","sampler_cfg"):
        try:n=float(value)
        except (ValueError,TypeError,OverflowError):return None
        return n if math.isfinite(n) and n>=0 else None
    return value.strip() if isinstance(value,str) else None


def apply_overlay(row, candidate, current_members):
    """Copy a private Research row; leave everything unchanged on stale evidence.

    GPU candidates describe the PCM recording, not an individual attempt.
    Parameters are recovered for the exact selected generation only.
    """
    result=dict(row)
    if not isinstance(candidate,dict) or candidate.get("audio_id")!=row.get("id"):
        return result
    members=candidate.get("members")
    if not isinstance(members,list) or not members:
        return result
    try: current=member_signature(current_members)
    except (KeyError,TypeError,ValueError):return result
    if current!=members or any(not m[2] for m in current):
        return result
    ids={m[0] for m in current}
    if ids!=set(row.get("generation_ids") or []) or row.get("generation_id") not in ids:
        return result
    canonical=candidate.get("canonical",{})
    if not isinstance(canonical,dict) or set(canonical)!=ids or any(not isinstance(v,str) or v not in ids or canonical.get(v)!=v for v in canonical.values()):
        return result
    # Canonical identity is advisory only; preserve existing selected take and IDs.
    result["canonical_generation_id"]=canonical[row["generation_id"]]
    result["canonical_identity_count"]=len(set(canonical.values()))
    provenance={}
    # Newly recorded evidence on any alias may invalidate an older recovery.
    live_gpus={g for member in current_members
               if (g:=normalized_gpu(member.get("hardware")))}
    if blank(result.get("gpu_name")):
        gpu=candidate.get("gpu_name")
        source=candidate.get("gpu_provenance")
        if isinstance(gpu,str) and gpu.strip() and source in GPU_PROVENANCE:
            if live_gpus-{normalized_gpu(gpu)}:
                result["gpu_provenance"]="conflict_hold"
            else:
                result["gpu_name"]=gpu
                result["gpu_provenance"]=source
                result["gpu_scope"]="audio_recording"
    elif "gpu_provenance" not in result:
        result["gpu_provenance"]="current_recorded_value"
    # A missing YAML cannot support exact historical parameter recovery.
    selected=row["generation_id"]
    selected_yaml,selected_source=next((m[1],m[2]) for m in current if m[0]==selected)
    hardware=candidate.get("hardware")
    if isinstance(hardware,dict) and hardware.get("source_sha256")==selected_source:
        gpu=normalized_gpu(hardware.get("gpu_name"))
        if gpu and gpu==normalized_gpu(result.get("gpu_name")) and not live_gpus-{gpu}:
            vram=hardware.get("usable_vram_bytes")
            if blank(result.get("usable_vram_bytes")) and type(vram) is int and 0<vram<2**63:
                result["usable_vram_bytes"]=vram
                result["vram_provenance"]="recorded_original_flac"
            if isinstance(hardware.get("provider"),str) and hardware["provider"]:
                result["recorded_hardware_provider"]=hardware["provider"]
    if selected_yaml:
        parameters=candidate.get("parameters",{})
        selected_parameters=parameters.get(selected,{}) if isinstance(parameters,dict) else {}
        for field,p in (selected_parameters.items() if isinstance(selected_parameters,dict) else []):
            if not isinstance(p,dict) or not blank(result.get(field)):continue
            value=safe_value(field,p.get("value"))
            if value is not None:
                result[field]=value
                provenance[field]=p.get("source","recorded_recovery_candidate")
    if provenance:result["parameter_recovery_provenance"]=provenance
    return result

# Only called on the private cold-cache path, and only when the release tables
# exist. No archive manifests, external payloads or R2 reads are introduced.
MEMBERS_SQL="""SELECT g.id,g.audio_id,m.yaml_sha256,m.hardware,
 json_array(p.source_sha256,o.original_sha256,a.original_sha256,
   CASE WHEN p.source_sha256 IS NULL AND o.original_sha256 IS NULL AND a.original_sha256 IS NULL
   THEN (SELECT CASE WHEN count(DISTINCT f.sha256)=1 THEN min(f.sha256) END
        FROM generation_sources gs JOIN media_files f ON f.id=gs.media_id
        WHERE gs.generation_id=g.id AND f.audio_id=g.audio_id) END) source_hashes
 FROM generations g LEFT JOIN generation_metadata m ON m.generation_id=g.id
 LEFT JOIN gbr_cloud_projects p ON p.generation_id=g.id
 LEFT JOIN gbr_recording_opus o ON o.generation_id=g.id
 LEFT JOIN gbr_recording_archives a ON a.generation_id=g.id
 WHERE g.audio_id IN (SELECT value FROM json_each(?))"""


async def load_active_overlays(db, audio_ids):
    """Two bulk D1 reads per active cold page; no row-by-row network calls."""
    raw=await db.all("""SELECT r.audio_id,r.payload_json
        FROM gbr_cloud_consolidation_rows r
        JOIN gbr_cloud_consolidation_releases v ON v.release_id=r.release_id
        WHERE v.active=1 AND r.audio_id IN (SELECT value FROM json_each(?))""",
        (json.dumps(audio_ids),))
    if not raw:return {},{}
    candidates={}
    for r in raw:
        try:payload=json.loads(r["payload_json"])
        except (TypeError,ValueError):continue
        if isinstance(payload,dict):candidates[r["audio_id"]]=payload
    if not candidates:return {},{}
    members={}
    for r in await db.all(MEMBERS_SQL,(json.dumps(list(candidates)),)):
        members.setdefault(r["audio_id"],[]).append(r)
    return candidates,members
