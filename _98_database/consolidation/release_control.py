"""Offline SQL for an atomic release transition; never opens a database connection."""
import argparse
import re

TRIGGER_NAME = "gbr_consolidation_release_activation_cache_version"
TRIGGER_SQL = (
    f"CREATE TRIGGER IF NOT EXISTS {TRIGGER_NAME} "
    "AFTER UPDATE OF active ON gbr_cloud_consolidation_releases "
    "WHEN OLD.active IS NOT NEW.active BEGIN "
    "INSERT INTO gbr_research_changes(audio_id) VALUES('*') "
    "ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;"
)

def transition(release, expected_rows=None, *, activate=True):
    """Return one parameterised statement; the verified trigger must exist."""
    if not re.fullmatch(r"[0-9a-f]{64}", release):
        raise ValueError("Expected exact release SHA-256 digest")
    if not activate:
        return ("UPDATE gbr_cloud_consolidation_releases SET active=0 "
                "WHERE release_id=? AND active=1 RETURNING active,row_count", (release,))
    if type(expected_rows) is not int or expected_rows <= 0:
        raise ValueError("Expected positive row count")
    return ("UPDATE gbr_cloud_consolidation_releases SET active=1 "
            "WHERE release_id=? AND active=0 AND row_count=? "
            "AND row_count=(SELECT count(*) FROM gbr_cloud_consolidation_rows WHERE release_id=?) "
            "AND NOT EXISTS(SELECT 1 FROM gbr_cloud_consolidation_releases WHERE active=1) "
            "RETURNING active,row_count", (release, expected_rows, release))

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("trigger", "activate", "rollback"))
    p.add_argument("--release")
    p.add_argument("--rows", type=int)
    args = p.parse_args()
    if args.action == "trigger":
        print(TRIGGER_SQL)
        return
    if not args.release:
        p.error("--release required")
    sql, params = transition(args.release, args.rows, activate=args.action == "activate")
    # Emit a single statement with strictly validated digest and integer values.
    for param in params:
        sql = sql.replace("?", str(param) if type(param) is int else "'" + param + "'", 1)
    print(sql + ";")

if __name__ == "__main__":
    main()
