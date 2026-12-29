"""Generate proposed additive cache triggers; prints SQL, never connects to D1.

Only active staged recordings are touched for the additional source registry
changes. Existing production Research triggers are retained. Review against
current sqlite_master and measure cost before any separately authorised install.
"""

PREFIX="gbr_research_consolidation_"

def scoped(select):
    return f"""INSERT INTO gbr_research_changes(audio_id)
      SELECT DISTINCT affected.audio_id FROM ({select}) affected
      JOIN gbr_cloud_consolidation_rows c ON c.audio_id=affected.audio_id
      JOIN gbr_cloud_consolidation_releases r ON r.release_id=c.release_id
      WHERE r.active=1
      ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq;"""

def trigger(name,event,table,select,when=None):
    condition=" WHEN EXISTS(SELECT 1 FROM gbr_cloud_consolidation_releases WHERE active=1)"
    if when:condition+=f" AND ({when})"
    return f"CREATE TRIGGER IF NOT EXISTS {PREFIX}{name} AFTER {event} ON {table}{condition}\nBEGIN\n{scoped(select)}\nEND;\n"

def generation_select(*refs):
    return "SELECT audio_id FROM generations WHERE id IN ("+",".join(refs)+")"

def statements():
    for table,fields in (("gbr_recording_opus",("generation_id","original_sha256")),
                         ("gbr_recording_archives",("generation_id","original_sha256")),
                         ("generation_sources",("generation_id","media_id"))):
        yield trigger(table+"_insert","INSERT",table,generation_select("NEW.generation_id"))
        yield trigger(table+"_delete","DELETE",table,generation_select("OLD.generation_id"))
        yield trigger(table+"_update","UPDATE OF "+",".join(fields),table,
                      generation_select("OLD.generation_id","NEW.generation_id"),
                      " OR ".join(f"OLD.{f} IS NOT NEW.{f}" for f in fields))
    # Existing project update trigger covers changed source_json, not hash-only
    # changes. Its delete/insert events are already covered.
    yield trigger("project_source_update","UPDATE OF source_sha256,generation_id","gbr_cloud_projects",
                  generation_select("OLD.generation_id","NEW.generation_id"),
                  "OLD.source_json IS NEW.source_json AND (OLD.source_sha256 IS NOT NEW.source_sha256 OR OLD.generation_id IS NOT NEW.generation_id)")
    # Existing generation/media update triggers invalidate NEW audio only.
    for table in ("generations","media_files"):
        yield trigger(table+"_old_audio","UPDATE OF audio_id",table,
                      "SELECT OLD.audio_id AS audio_id","OLD.audio_id IS NOT NEW.audio_id")
    # Current worker-session rows can be enriched after generation. A trigger
    # here invalidates only linked active-overlay recordings.
    fields=("gpu_name","usable_vram_bytes","hardware_json","environment_json")
    yield trigger("worker_hardware_update","UPDATE OF "+",".join(fields),"worker_sessions",
                  """SELECT g.audio_id FROM generation_attempts a
                  JOIN generation_output_links l ON l.run_id=a.run_id
                  JOIN generations g ON g.id=l.review_generation_id
                  WHERE a.worker_session_id=NEW.id""",
                  " OR ".join(f"OLD.{f} IS NOT NEW.{f}" for f in fields))

if __name__=="__main__":
    print("".join(statements()),end="")
