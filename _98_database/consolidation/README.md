# GBR database consolidation — preparation only

**Production recovery is active as of 28 December 2026.** The exact already
deployed runtime is integrated into this branch; the original patch files
are retained solely as historical evidence. Do not reapply them. Do not merge,
deploy, write D1, modify R2 or initiate paid operations without specific
authorisation. In particular, merging runtime changes to main can trigger
the RunPod image build. Never commit private audit output or snapshots.

## Programme gates

| Point | Work and acceptance gate | Status |
|---|---|---|
| 1 | Recover original execution telemetry, including split encoder/DiT stages. Unambiguous evidence only. | Initial query and offline planner ready |
| 2 | Recover verified original YAML and D1 parsed fields; preserve exact seeds. | Inline planner ready |
| 3 | Recover exact embedded workflow evidence; map checkpoints and reject conflicting nodes. | Evidence extractor and observed MiniMax checkpoint mapping ready; additional mapping pending |
| 4 | Resolve externalised payloads, checking stored and uncompressed hashes, within verified R2 allowance. | Pending |
| 5 | Validate time/config inference on unique audio identities; mark provenance, never invent duration/VRAM. | Offline validation complete; recorded evidence takes precedence |
| 6 | Candidate groups by PCM identity, original file SHA, YAML SHA. Preserve IDs and separate independently executed jobs. | Exact candidate grouping and conflict-hold rehearsal ready |
| 7 | Inventory every foreign key, logical link, reviews, captions, variants and published references; conflict report and approval. | Schema reference inventory and first conflict screen complete; full dependent-row checks pending |
| 8 | Rehearse additive canonical schema on an isolated snapshot; preserve histories and aliases; validate referential and semantic integrity. | Narrow-export SQLite rehearsal passed; full snapshot pending |
| 9 | One eligible-audio Research projection from canonical values; parity, freshness and performance checks. | Canonical core exercised; complete API parity pending |
| 10 | Compare actual R2 inventory and Dorne inventory; verify object equivalence and all references before any deletion proposal. | Local audit ready; R2 operation quota verification pending |
| 11 | Idempotent ingestion, mandatory execution provenance, stable identity and regression tests. | Deployed missing-only ingestion correction integrated; remaining local indexer and execution provenance work pending |
| 12 | Authorised cutover, before/after checks, rollback rehearsal and delayed retirement only after acceptance. | Active release verified; owner confirms Research loads; performance and retirement pending |

## Dorne audit (Windows)

Copy this directory, or fetch the branch without switching the existing
operational checkout. From that checkout:

```powershell
git fetch origin codex/gbr-database-consolidation
$AuditTools = Join-Path $env:TEMP ("gbr-audit-tools-" + (Get-Date -Format yyyyMMdd-HHmmss))
New-Item -ItemType Directory -Path $AuditTools | Out-Null
git archive --format=zip --output="$AuditTools\tools.zip" FETCH_HEAD _98_database/consolidation
Expand-Archive -LiteralPath "$AuditTools\tools.zip" -DestinationPath $AuditTools
```

Run from the operational repository root, replacing any additional roots with
real generated/archive locations on Dorne. The default shared database is
`_98_database/gbr.sqlite3`; if it is missing or no longer used, omit it or use
the correct database path. Include legacy review and generation SQLite
databases if still present. Do not supply whole drives, credential directories,
or unrelated files.

```powershell
$root = (Get-Location).Path
$Out = Join-Path $env:USERPROFILE ("Desktop\GBR-Dorne-Audit-" + (Get-Date -Format yyyyMMdd-HHmmss))
& "$AuditTools\_98_database\consolidation\Dorne-Audit.ps1" -Root @(
    "$root\_02_generation",
    "$root\_03_review",
    "$root\_98_database"
) -Database @("$root\_98_database\gbr.sqlite3") -Output $Out
```

Add output/archive folders outside the repository to the Root list. The tool
hashes audio, sidecars, database files and log inventories, without copying
audio, log contents, or configuration/credentials. It copies only explicitly
selected databases via SQLite's backup API (includes committed WAL changes).
Large audio collections may take time. Changing files or access errors are
reported rather than hidden; repeat affected scope if necessary. Have adequate
local disk space for database snapshots. No production process is stopped.

Provide `files.csv` and `audit.json` privately first. Do not upload snapshots
or logs to GitHub. Database snapshots can contain private records and should
only be shared privately if required. The audit cannot certify completeness for
roots that were not provided. The PowerShell wrapper requires the existing
Windows Python launcher; no package installation is performed.

## Offline recovery planner

Run against a consistent local SQLite snapshot of the D1 schema, not the
operational database and not a raw database file copied during active writes.
The optional PyYAML package is already part of the normal GBR review workflow;
if absent, raw YAML parsing is skipped. No package is installed automatically.

```powershell
py -3 _98_database/consolidation/plan.py path/to/snapshot.sqlite3 path/to/new-private-proposals.json
py -3 -m unittest discover -s _98_database/consolidation -p "test_*.py"
```

The planner opens inputs in SQLite read-only/query-only mode. It refuses to
overwrite its output. It emits proposals (not UPDATE statements), conflicts,
exact duplicate candidates and allowlisted workflow checkpoint evidence. Exact observed MiniMax checkpoint names and unique sampler-node settings can produce lower-ranked proposals; unknown checkpoints remain evidence only.
The legacy SQL additionally requires an eight-parameter match, no conflicting
or missing parameter evidence, successful download timing within two seconds
of the catalogued timestamp (including the observed one-hour offset), and a
unique associated job. Duplicate propagation requires exact source and YAML
hashes in addition to PCM identity. It preserves every compute stage as evidence.
A legacy match does not imply legacy audio-hash verification.

The planner is an initial implementation, not a final production backfill.
No inference, external payload fetch, modern-run resolution, reference rewrite,
or physical deletion is performed. Source conflicts remain unresolved. Existing
recorded fields are not overwritten. Exact duplicate evidence is a candidate,
not automatic permission to merge. A MiniMax-only VAE default and timing field
semantics belong in the proposed canonical metadata schema, not a fabricated
historical field.

## Production gate

Before requesting write approval, produce a private per-field decision manifest
with old values, proposed values, provenance, original evidence and conflicts,
plus reviewed canonical aliases and reference preservation checks. Recheck
production state immediately before any later approved operation. No deployment
or deletion can be approved by this document or by a test.

## Targeted Dorne evidence (after the hash reconciliation)

The separate evidence extractor reads an audit-generated target CSV and selected
historical SQLite databases. It exports only allowlisted metadata, identities,
ratings and execution fields into one private ZIP (no audio, lyrics, raw
workflows, credentials or complete databases). Exact target SHA-256 hashes are
checked against the inventory. The one unregistered reviewed FLAC receives a
decoded PCM hash using the same GBR algorithm.

Download the private target CSV from the consolidation report. From the
operational GBR repository root, use the existing review virtual environment
(Python with PyYAML, mutagen and soundfile). Do not install new packages or
switch the operational checkout:

```powershell
$root = (Get-Location).Path
$script = Join-Path $env:TEMP "gbr-dorne-evidence.py"
Invoke-WebRequest -Uri "https://raw.githubusercontent.com/stst368-code/good-boy-records/codex/gbr-database-consolidation/_98_database/consolidation/dorne_evidence.py" -OutFile $script
$targets = Join-Path $env:USERPROFILE "Downloads\GBR-Dorne-Evidence-Targets-2026-12-28.csv"
$out = Join-Path $env:USERPROFILE ("Desktop\GBR-Dorne-Evidence-" + (Get-Date -Format yyyyMMdd-HHmmss) + ".zip")
$python = Join-Path $root "_03_review\_generation_review\.venv\Scripts\python.exe"
if (Test-Path $python) {
    & $python $script --repo $root --targets $targets --output $out
} else {
    py -3 $script --repo $root --targets $targets --output $out
}
```

The script only reads source files/databases and creates the requested local
ZIP. Missing optional Python libraries, missing files and changed hashes are
reported in the ZIP. Review the private output before uploading it to the
conversation, never to GitHub. No production cloud access is used.

## Canonical rehearsal and proposed ingestion correction

See [ARCHITECTURE.md](ARCHITECTURE.md) for the staged plan. Run
`canonical_rehearsal.py --help` for the private manifest arguments. This tool
creates a new disposable SQLite database; it checks identities, source counts,
FK integrity and one-row-per-audio cardinality. It does not claim dependent-row
migration parity because its inputs are narrow read-only exports.

The historical runtime ingestion diff is in `proposed_ingestion.patch`.
It is already integrated in source; do not apply it again. The tests cover exact identity gating, conflict holds, preserving
alias IDs, separate inference provenance, typed seeds, missing-only field fills
and retry idempotence.

## Inactive release and private Research adapter

`build_release.py` builds a private, inactive SQL stage from the reviewed
identity, Research, parameter and optional hardware manifests. Never commit its
output. The generated SQL is rehearsed against isolated SQLite, not D1.
`proposed_research_overlay.patch` records the now-integrated adapter for the existing
private Research cache; it checks membership, YAML and original-file hash
before filling missing fields. See [CUTOVER.md](CUTOVER.md) for the separate
staging, deployment, activation and rollback gates. The full Studio regression and live source-registry preflight passed before the production cutover.

The private staging package is unchanged by the new runtime checks.
`preflight.py --stage PRIVATE.sql --sha256 EXPECTED_DIGEST` emits SELECT-only
JSONL query batches (50 audio identities per batch by default). After separately
verifying the included usage allowance and exporting the fresh result rows,
use the same arguments plus `--live-jsonl RESULTS.jsonl` for the offline
comparison. It verifies the complete stage digest, identity membership,
original source/YAML hashes and newly conflicting recorded hardware. Do not
commit either query output or private results.

For the isolated application contracts, use a disposable checkout with the integrated runtime source, and the private schema-only D1 table export:

```
python _98_database/consolidation/runtime_contract.py --checkout PATH_TO_ISOLATED_CHECKOUT/_97_app/_gbr_cloud --schema PATH_TO_SCHEMA_JSON
```

This executes the real patched methods against in-memory SQLite, no network,
no production deployment and no actual object storage. It is not a substitute
for the full Studio test suite; see cutover gates.

### Live preflight and cache invalidation

Read-only preflight on 28 Dec 2026: all 5,319 staged audio identities matched,
10,491 generation memberships, no exceptions. 38,983 rows read for the
complete scan; no production writes. Do not treat this as a permanent snapshot
guarantee. Repeat near staging.

`python cache_invalidation.py` prints proposed SQL, not executed by the tool.
Use the current exported Research trigger schema with the runtime contract
(`--triggers PATH_TO_TRIGGER_JSON`) to reproduce the third test. Never install
the proposal without specific D1 schema-write approval. The private stage SQL does not contain these trigger definitions. The 13 source triggers were installed before activation; the separate release transition trigger is documented in CUTOVER.md.

For full Studio Python and JavaScript tests on Dorne, see
[Dorne-Validate.ps1](Dorne-Validate.ps1). It fetches a branch into a temporary
archive containing the integrated runtime, runs existing dependencies, and
keeps the result log. A restricted Python network guard and temporary profile
are supplied; this is not a general OS network sandbox. Neither deploy nor
automatically install anything. Report missing dependencies and skipped tests.

### Focused API validation using an isolated integrated checkout

`python _98_database/consolidation/actual_api_contract.py --checkout PATH_TO_ISOLATED_CHECKOUT`

Uses the real Studio application, local fixture SQLite and in-memory object
storage and executes 27 explicitly selected existing tests unchanged plus an
authenticated stage/activate/source-hash change/rollback contract. This is
not the full pytest suite. On the supplied Windows archive at commit
64f1513d7c38ca4e8cca5db4e693daf1f934f992, all 28 passed; alongside 30 unit,
3 schema contracts and 8 JS tests, 69 completed checks passed. No production
service was contacted. On Windows PowerShell 5.1 the first wrapper stopped
on native stderr before pytest ran; actual dependency failure was not captured.
The corrected wrapper captures both streams and records an unavailable full
suite without installing packages. Windows execution of the corrected wrapper
still needs verification.

## Current status (29 December 2026)

The owner reports the live Research page loads completely. This is an owner
smoke check, not a measured complete field-by-field parity test. No physical
retirement or additional deployment is approved by this record. The branch
contains the runtime already deployed, but main remains unchanged.

## Next storage consolidation phase

See [STORAGE_CONSOLIDATION.md](STORAGE_CONSOLIDATION.md) for the prior-registry
Opus duplication findings, read-only representation audit, conservative local
container equivalence verifier, and proposed versioned representation catalogue.
No retirement, cloud write or R2 operation is performed by these tools.

## Catalogue consolidation phase

See [CATALOGUE_CONSOLIDATION.md](CATALOGUE_CONSOLIDATION.md) for explicit versus effective caption linkage, exact-source assignment rehearsal, and held cases.

## Paired-registry and dependency rehearsal

See [PAIRED_REGISTRY_REHEARSAL.md](PAIRED_REGISTRY_REHEARSAL.md) for exact catalogue export roundtrip, paired-role projection, schema dependency scanning and remaining writer-parity gates.
