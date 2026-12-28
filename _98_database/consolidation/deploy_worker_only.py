"""Deploy the patched Studio Worker without executing the general D1 schema.

Run from a disposable, patched checkout. No deployment by default.
The ordinary cloud-deploy command executes schema.sql (including DROP
statements), so it is not appropriate for this restricted cutover.
"""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "_97_app"))
import cloud_commands as commands


# Bypass pywrangler's CLI forwarding for D1, while reusing the same
# Windows-compatible Wrangler invocation used by _windows_cloud_deploy.py.
_WRANGLER_QUERY = """from pathlib import Path
import sys
from pywrangler.utils import WRANGLER_COMMAND, run_command
result = run_command(WRANGLER_COMMAND + sys.argv[1:], cwd=Path.cwd(), check=False)
if result.stdout:
    print(result.stdout.decode('utf-8') if isinstance(result.stdout, bytes) else result.stdout)
raise SystemExit(result.returncode)
"""


def decode_d1_result(stdout):
    """Accept exactly one D1 JSON result, even with CLI notices before it."""
    clean = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", stdout).lstrip("\ufeff")
    decoder = json.JSONDecoder()
    candidates = []
    # A JSON response begins a line; don't parse brackets in printed SQL
    # or nested arrays of a previously decoded result.
    end = 0
    for m in re.finditer(r"(?m)^[ \t]*\[", clean):
        start = m.end() - 1
        if start < end:
            continue
        try:
            data, length = decoder.raw_decode(clean[start:])
        except ValueError:
            continue
        end = start + length
        if isinstance(data, list) and data and all(
            isinstance(entry, dict) and "success" in entry and "results" in entry
            for entry in data
        ):
            candidates.append(data)
    if len(candidates) != 1:
        raise RuntimeError(
            f"Wrangler did not emit one unambiguous D1 JSON result "
            f"(stdout length {len(stdout)}, candidate results {len(candidates)}); deployment refused"
        )
    return candidates[0]


def inactive_check(runner, folder, environment, release, expected):
    if not re.fullmatch(r"[0-9a-f]{64}", release) or expected <= 0:
        raise ValueError("Expected exact release digest and positive row count")
    sql = (
        "SELECT r.active,r.row_count,"
        "(SELECT count(*) FROM gbr_cloud_consolidation_rows WHERE release_id=r.release_id) actual_rows,"
        "(SELECT count(*) FROM gbr_cloud_consolidation_releases WHERE active=1) active_releases,"
        "(SELECT count(*) FROM sqlite_master WHERE type='trigger' AND name LIKE "
        "'gbr_research_consolidation_%') trigger_count "
        "FROM gbr_cloud_consolidation_releases r WHERE r.release_id='" + release + "'"
    )
    result = subprocess.run(runner + ["python", "-c", _WRANGLER_QUERY, "d1", "execute",
                                      "gbr-studio", "--remote", "--command", sql, "--json"],
                            cwd=folder, env=environment, check=True, encoding="utf-8",
                            errors="replace", capture_output=True)
    data = decode_d1_result(result.stdout)
    expected_row = dict(active=0, row_count=expected, actual_rows=expected, active_releases=0, trigger_count=13)
    if len(data) != 1 or data[0].get("success") is not True or data[0].get("results") != [expected_row]:
        raise RuntimeError("D1 inactive release/trigger preflight mismatch; deployment refused")
    return expected_row


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--apply", action="store_true", help="Update existing Worker only; requires separately approved production cutover")
    p.add_argument("--release", help="Exact private staged release digest")
    p.add_argument("--rows", type=int, default=0)
    p.add_argument("--included-usage-verified", action="store_true",
                   help="Operator has freshly verified included usage and rollback route; does not validate billing automatically")
    a = p.parse_args(argv)
    if a.apply and not (a.release and a.rows > 0 and a.included_usage_verified):
        p.error("--apply requires --release, --rows and --included-usage-verified")
    source = ROOT / "_97_app" / "_gbr_cloud"
    for name in ("ingest_fields.py", "consolidation_overlay.py"):
        if not (source / name).is_file():
            p.error("Runtime proposals must be applied in a disposable checkout")
    folder = commands.build()
    runner = commands.uv_command() + ["run", "--project", str(folder), "--directory", str(folder), "--python", "3.13"]
    command = runner + ["pywrangler"]
    worker = runner + ["python", str(folder / "_windows_cloud_deploy.py")] if commands.WINDOWS else command
    environment = commands.deployment_environment(folder)
    if a.apply:
        print("D1 preflight:", inactive_check(runner, folder, environment, a.release, a.rows), flush=True)
    subprocess.run(worker + ["deploy", "--dry-run", "--outdir", str(folder / "bundle")],
                   cwd=folder, env=environment, check=True)
    if not a.apply:
        print("Worker bundle dry-run completed; nothing deployed or written to D1/R2.")
        return 0
    # No schema.sql execution, no secret changes, no release activation.
    subprocess.run(worker + ["deploy"], cwd=folder, env=environment, check=True)
    print("Existing Studio Worker updated; recovery release intentionally remains inactive.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
