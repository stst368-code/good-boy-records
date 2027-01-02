"""Operational Review worklist, populated from authoritative ledger changes.

The historical catalogue is never reconstructed on a clean queue read. Dirty
keys are processed in bounded atomic ticks by ingestion maintenance or cron.
"""
import json

TICK = "UPDATE gbr_pending_review_state SET tick=tick+1 WHERE id=1"
STATUS = """SELECT complete,EXISTS(SELECT 1 FROM gbr_pending_review_dirty) dirty
 FROM gbr_pending_review_state WHERE id=1"""

# Ranking is over *pending rows for this reviewer*, never historical generations.
# Scope is rechecked against the current shared-take identity (not cached metadata)
# for scoped accounts. Dirty rows are withheld until refreshed.
READ = """WITH eligible AS (
 SELECT w.payload,w.cursor,w.pcm_key,w.song_key,
 CASE WHEN w.source_rank=3 AND NOT EXISTS(
    SELECT 1 FROM gbr_recording_sources r
    JOIN gbr_source_workers sw USING(device_id)
    JOIN gbr_cloud_devices dev ON dev.id=r.device_id
    WHERE r.generation_id=w.generation_id AND sw.last_seen>unixepoch()-30 AND dev.revoked=0
 ) THEN 4 ELSE w.source_rank END live_rank
 FROM gbr_pending_review w
 WHERE w.username=?
 AND NOT EXISTS(SELECT 1 FROM gbr_pending_review_dirty d WHERE d.generation_id=w.generation_id)
 AND (?=1 OR EXISTS(SELECT 1 FROM gbr_cloud_review_takes t
    JOIN gbr_cloud_member_tracks m ON m.song_key=t.song_key AND m.username=?
    WHERE t.generation_id=w.generation_id AND t.shared=1 AND t.song_key=w.song_key))
), ranked AS (
 SELECT payload,live_rank,row_number() OVER (
  PARTITION BY pcm_key,song_key ORDER BY live_rank,cursor DESC
 ) position FROM eligible
)
SELECT CASE WHEN live_rank=4 THEN json_set(payload,'$.source_availability','offline') ELSE payload END payload,
 NULL complete,NULL dirty FROM ranked WHERE position=1
UNION ALL SELECT NULL,complete,EXISTS(SELECT 1 FROM gbr_pending_review_dirty)
 FROM gbr_pending_review_state WHERE id=1"""

async def tick(studio, batches=1):
    for _ in range(batches):
        state=await studio.one(STATUS)
        if state['complete'] and not state['dirty']:return state
        await studio.db.batch([(TICK,())])
    return await studio.one(STATUS)


async def snapshot(studio, profile, staff):
    args=(profile['username'],int(staff),profile['username'])
    rows=await studio.db.all(READ,args)
    state=next(r for r in rows if r['payload'] is None)
    if not state['complete'] or state['dirty']:
        # At most one bounded tick on opening Review. No unbounded pagination
        # or retry loop if D1 is overloaded. Initial deployment builds the index
        # before serving the new UI; cron handles longer maintenance backlogs.
        await studio.db.batch([(TICK,())])
        rows=await studio.db.all(READ,args)
        state=next(r for r in rows if r['payload'] is None)
    return {'takes':[json.loads(r['payload']) for r in rows if r['payload'] is not None],
            'indexing':not state['complete'] or bool(state['dirty'])}
