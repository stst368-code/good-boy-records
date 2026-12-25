"""Bounded, resumable D1-only historical projection sweep.

No audio fetch or worker jobs. Private projections are disposable; the public
snapshot is still built from the authoritative ledger after coverage validation.
"""
import json
import logging
import time

from .codec import canonical
from .research import PROJECTION_BATCH, cached_private_projection


async def status(studio):
    row=await studio.one('SELECT * FROM gbr_research_backfill WHERE id=1')
    if row:
        row['validation']=json.loads(row.pop('validation_json') or 'null')
    return row


async def initialize(studio):
    existing=await status(studio)
    if existing:return existing
    await studio.db.batch([("""INSERT OR IGNORE INTO gbr_research_backfill
        (id,state,cursor,target,target_count,updated_at)
        SELECT 1,'running','',coalesce(max(id),''),count(*),? FROM audio""",(int(time.time()),))])
    return await status(studio)


async def control(studio,action):
    if action not in ('pause','resume'):raise ValueError('Choose pause or resume')
    await initialize(studio)
    await studio.db.batch([("""UPDATE gbr_research_backfill SET state=?,retry_at=0,updated_at=?
        WHERE id=1 AND state<>'complete'""",('paused' if action=='pause' else 'running',int(time.time())))])
    return await status(studio)


async def coverage(studio):
    # Null cached payload is valid only for an audio identity without generations.
    # Metadata-only recordings remain eligible; missing YAML is diagnostic, not a blocker.
    return await studio.one("""WITH ledger AS (
        SELECT a.id,EXISTS(SELECT 1 FROM generations g WHERE g.audio_id=a.id) eligible,
        p.payload_json payload,p.audio_id projected
        FROM audio a LEFT JOIN gbr_research_projection p ON p.audio_id=a.id
    )
    SELECT count(*) audio_identities,coalesce(sum(eligible),0) eligible,
        coalesce(sum(projected IS NOT NULL),0) cached,
        coalesce(sum(eligible AND (projected IS NULL OR payload='null')),0) missing,
        coalesce(sum(eligible AND payload<>'null' AND
           coalesce(json_extract(payload,'$.caption_source'),'') NOT IN ('sample','custom')),0) invalid_source,
        coalesce(sum(eligible AND json_extract(payload,'$.missing_yaml')=1),0) missing_yaml
    FROM ledger""")


async def tick(studio,limit=PROJECTION_BATCH):
    """Advance one stable-ID page per scheduled invocation; retry safely in place."""
    state=await initialize(studio)
    timestamp=int(time.time())
    if state['state']!='running' or state['retry_at']>timestamp:return state
    limit=max(1,min(PROJECTION_BATCH,int(limit)))
    cursor,target=state['cursor'],state['target']
    try:
        rows=await studio.db.all('SELECT id FROM audio WHERE id>? AND id<=? ORDER BY id LIMIT ?',(cursor,target,limit))
        if rows:
            ids=[r['id'] for r in rows]
            await cached_private_projection(studio,audio_ids=ids,force=True,strict=True)
            # Never advance a cursor after a failed/missing cache write.
            check=await studio.one("""SELECT count(*) n FROM gbr_research_projection
                WHERE audio_id IN (SELECT value FROM json_each(?))""",(canonical(ids),))
            if check['n']!=len(ids):raise RuntimeError('Historical projection page is incomplete')
            await studio.db.batch([("""UPDATE gbr_research_backfill SET cursor=?,processed=processed+?,
                attempts=0,retry_at=0,updated_at=? WHERE id=1 AND state='running' AND cursor=? AND target=?""",
                (ids[-1],len(ids),timestamp,cursor,target))])
        else:
            summary=await coverage(studio)
            if summary['cached']!=summary['audio_identities'] or summary['missing'] or summary['invalid_source']:
                # Repair only holes, including insertions behind the cursor and
                # additions beyond the original target, not the completed sweep.
                gaps=await studio.db.all("""SELECT a.id FROM audio a
                    LEFT JOIN gbr_research_projection p ON p.audio_id=a.id
                    WHERE p.audio_id IS NULL OR (EXISTS(SELECT 1 FROM generations g WHERE g.audio_id=a.id)
                    AND (p.payload_json='null' OR coalesce(json_extract(p.payload_json,'$.caption_source'),'')
                    NOT IN ('sample','custom'))) ORDER BY a.id LIMIT ?""",(limit,))
                if gaps:await cached_private_projection(studio,audio_ids=[r['id'] for r in gaps],force=True,strict=True)
                await studio.db.batch([("""UPDATE gbr_research_backfill SET validation_json=?,attempts=0,retry_at=0,updated_at=?
                    WHERE id=1 AND state='running' AND cursor=? AND target=?""",
                    (canonical(summary),timestamp,cursor,target))])
            else:
                await studio.db.batch([("""UPDATE gbr_research_backfill SET state='complete',validation_json=?,attempts=0,
                    retry_at=0,updated_at=? WHERE id=1 AND state='running' AND cursor=? AND target=?""",
                    (canonical(summary),timestamp,cursor,target))])
    except Exception:
        logging.getLogger(__name__).exception('Historical research backfill page failed')
        attempts=state['attempts']+1
        await studio.db.batch([("""UPDATE gbr_research_backfill SET attempts=?,retry_at=?,updated_at=?
            WHERE id=1 AND state='running' AND cursor=? AND target=?""",
            (attempts,timestamp+min(3600,60*2**min(attempts,6)),timestamp,cursor,target))])
    return await status(studio)
