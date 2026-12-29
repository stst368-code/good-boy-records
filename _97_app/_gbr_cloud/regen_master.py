"""Queue a new hosted take only when the original recipe can be recovered."""
import re
from .core import Conflict
from .hosted_inputs import DEFAULTS, parameters

DAV = 'minimax_music3_dav.safetensors'


def exact_controls(recorded):
    if recorded.get('lyrics') is None or not recorded.get('caption','').strip():
        raise Conflict('Original lyrics or caption unavailable; use Remix to resolve missing inputs')
    if not recorded.get('caption_enabled'):
        raise Conflict('Original caption is disabled; use Remix to review the source')
    controls = parameters(recorded.get('parameters',{}))
    # MiniMax Music 3 has exactly one supported VAE in the current workflow.
    model=re.sub(r'[^a-z0-9]','',str(controls.get('model','')).lower())
    if model not in {'minimaxaiminimaxmusic3','minimaxmusic3','minimaxmusic3fp16','minimaxh3'}:
        raise Conflict('Original model is missing or is not MiniMax Music 3')
    if any('Multiple generation runs' in w for w in recorded.get('warnings',[])):
        raise Conflict('Multiple original runs are linked; use Remix to review the exact source')
    controls.setdefault('vae',DAV)
    missing = [k for k in DEFAULTS if controls.get(k) in (None,'','auto','auto-smallest')]
    if missing:
        raise Conflict('Exact regeneration needs recorded '+', '.join(missing)+'; use Remix to resolve these')
    return controls


async def queue_regeneration(studio,profile,gid,value):
    from .hosted_generation import submit_batch, KEY
    from .recording_settings import recording_settings
    if set(value)!={'id'} or not isinstance(value['id'],str) or not KEY.fullmatch(value['id']):
        raise ValueError('A stable regeneration request ID is required')
    # Never claim that a local copy is physically lost; this checks the
    # persisted cloud representation, including accessible exact-hash aliases.
    row=await studio.one("""SELECT c.generation_id FROM gbr_cloud_projects c
        JOIN gbr_recording_opus op USING(generation_id)
        WHERE c.generation_id=? AND c.source_asset=''
        AND NOT EXISTS(SELECT 1 FROM gbr_recording_archives ar WHERE ar.generation_id=c.generation_id)
        AND NOT EXISTS(SELECT 1 FROM gbr_cloud_projects copy
          JOIN gbr_cloud_assets a ON a.id=copy.source_asset AND a.sha256=copy.source_sha256
          JOIN gbr_cloud_objects o ON o.sha256=a.sha256
          WHERE copy.source_sha256=c.source_sha256 AND copy.source_sha256<>'' AND copy.manifest_key<>'')""",(gid,))
    if not row:raise Conflict('The take does not have an Opus-only cloud master')
    recorded=await recording_settings(studio,gid)
    controls=exact_controls(recorded)
    inputs=await studio.db.all("""SELECT id,revision FROM gbr_cloud_writing_inputs
        WHERE song_key=? AND variant_key=?""",(recorded['song_key'],recorded['variant_key']))
    if len(inputs)!=1:raise Conflict('Original lyric variant is not uniquely linked; use Remix')
    input_row=inputs[0]
    return await submit_batch(studio,profile,{
        'id':value['id'],'input':input_row['id'],'revision':input_row['revision'],
        'parameters':controls,'repetitions':1,'lyrics_recording':gid,
        'caption_selection':{'recording':gid}},
        lineage={'kind':'regen','source_generation_id':gid})
