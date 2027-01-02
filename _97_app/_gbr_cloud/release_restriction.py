"""Current variant privacy policy; never rely on the queued recipe's flag."""
from .core import Conflict

FLAG = "coalesce(json_extract(CASE WHEN json_valid(v.metadata_json) THEN v.metadata_json ELSE '{}' END,'$.do_not_release'),0)=1"

# An audio alias or immutable source run must not bypass the current variant lock.
MATCH = """(EXISTS(SELECT 1 FROM gbr_catalogue_recordings cr
             WHERE cr.generation_id=g.id AND cr.song_key=v.song_id
               AND (cr.variant_key=v.variant_id OR cr.variant_key IS NULL))
 OR EXISTS(SELECT 1 FROM generation_output_links l JOIN generation_runs r ON r.id=l.run_id
             WHERE l.review_generation_id=g.id AND r.song_id=v.song_id AND r.variant_id=v.variant_id)
 OR EXISTS(SELECT 1 FROM generation_metadata m WHERE m.generation_id=g.id AND
             CAST(json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.song_id') AS TEXT)=v.song_id AND
             CAST(json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.variant_id') AS TEXT)=v.variant_id))"""

async def restricted_audio(studio, ids):
    from .codec import canonical
    if not ids:return set()
    rows=await studio.db.all(f"""SELECT DISTINCT requested.id audio_id FROM audio requested
        JOIN audio alias ON alias.id=requested.id OR (requested.pcm_sha256<>'' AND alias.pcm_sha256=requested.pcm_sha256)
        JOIN generations g ON g.audio_id=alias.id JOIN catalogue_variants v ON {MATCH}
        WHERE requested.id IN (SELECT value FROM json_each(?)) AND {FLAG}""",(canonical(ids),))
    return {r['audio_id'] for r in rows}

async def require_release_allowed(studio,gid,metadata=None):
    # Check the exact current recording and all aliases of the same PCM.
    row=await studio.one(f"""SELECT 1 FROM generations target JOIN audio a ON a.id=target.audio_id
        JOIN audio alias ON alias.id=a.id OR (a.pcm_sha256<>'' AND alias.pcm_sha256=a.pcm_sha256)
        JOIN generations g ON g.audio_id=alias.id JOIN catalogue_variants v ON {MATCH}
        WHERE target.id=? AND {FLAG} LIMIT 1""",(gid,))
    if not row and metadata:
        row=await studio.one(f"SELECT 1 FROM catalogue_variants v WHERE v.song_id=? AND v.variant_id=? AND {FLAG}",
            (str(metadata.get('song_id') or ''),str(metadata.get('variant_id') or '')))
    if row:raise Conflict('Do Not Release is set for this variant. Preparation is allowed, but website publication is blocked.')

# A flag cannot be reported as protected while a release is already live or
# actively copying public assets. Withdraw the release or finish/cancel the job first.
ACTIVE = """EXISTS(SELECT 1 FROM generations g JOIN catalogue_variants v ON v.song_id=? AND v.variant_id=?
    WHERE """+MATCH+""" AND (EXISTS(SELECT 1 FROM publishing_selection p
        JOIN generations alias ON alias.id=p.generation_id JOIN audio aa ON aa.id=alias.audio_id JOIN audio source ON source.id=g.audio_id WHERE (alias.audio_id=g.audio_id OR (source.pcm_sha256<>'' AND aa.pcm_sha256=source.pcm_sha256)) AND p.status='published')
       OR EXISTS(SELECT 1 FROM processing_tasks p JOIN generations alias ON alias.id=p.generation_id
        JOIN audio aa ON aa.id=alias.audio_id JOIN audio source ON source.id=g.audio_id WHERE (alias.audio_id=g.audio_id OR (source.pcm_sha256<>'' AND aa.pcm_sha256=source.pcm_sha256)) AND p.kind IN ('release_prepare','release_publish')
          AND p.status IN ('waiting','queued','running'))))"""

def mask_research_row(row,ordinal):
    """Positive allowlist: no filename, title, variant, UID, hash, seed, caption,
    precise timestamps, run/attempt IDs or reviewer IDs can identify the project."""
    safe={key:row.get(key) for key in (
        'duration','review_model','review_metrics','quality_score','review_count',
        'missing_yaml','caption_source','cache_status','usable_vram_bytes',
        'wall_seconds','compute_seconds','peak_allocated_bytes','peak_observed_device_bytes',
        'encoder_cfg','top_k','sampler_cfg','sampler_steps','audio_analysis','defect_review')}
    safe.update(id=f'unreleased-{ordinal}',title='Unreleased Project',song_id='unreleased-project',
                variant_id=None,generation_ids=[],published=False,publishing_status='not_selected',
                current_reviews=[],attempts=[],do_not_release=True)
    return safe
