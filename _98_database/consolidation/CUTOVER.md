# Consolidation cutover — proposal only

No production writes, deployment, R2 modification, destructive operation or
additional expenditure is authorised by this document or by the staging file.
The private release is intentionally inactive. Do not commit the SQL payload
or private CSV files into Git.

## Preparation and verification

1. Refresh the D1 identity and dependency exports using a bounded, included
   read budget. The 28 Dec 2026 live signature check matched all 5,319
   release audio identities, 10,491 generation members, without exceptions.
   Repeat close to any approved staging. Check membership and original SHA-256/YAML signatures against
   the prepared candidate release. Rebuild if material changes occurred.
   New generations are not affected by the old package. Never force a mismatch.
   Use preflight.py to validate the private stage digest and generate bounded
   SELECT-only batches; compare their fresh JSONL output offline. Do not run
   queries until included operation headroom is verified.
2. Validate current plan/storage/operation headroom before any authorised
   production staging, deployment or cache refresh. Establish an existing
   rollback route and consistent database backup within the available allowance.
   A read-only Time Travel bookmark retrieval succeeded on 28 Dec; obtain a
   fresh bookmark immediately before staging. Restoration is not an ordinary
   rollback: it would rewind unrelated production reviews and generations, so
   use the scoped inactive/active flag rollback first.
   If headroom or backup cannot be verified, stop.
3. Apply proposed_ingestion.patch and proposed_research_overlay.patch only to
   an isolated full checkout; run the full Studio suite and confirm private
   Research review/ratings/visibility, public export and Playground parity.
   The 30 unit tests and three runtime contract tests pass locally against
   synthetic fixtures and the exported D1 table schema. The contract executes
   the actual patched Research and ingest method bodies; it is not a full
   FastAPI/application integration suite. The source patches are unapplied
   in the operational checkout. On 28 Dec, the uploaded isolated Windows
   archive (commit 64f1513) was exercised locally: 30 unit tests, 3 schema
   contracts, 8 JavaScript tests and 28 focused real Studio API contracts
   passed. The API contracts use the unchanged existing test fixture and
   selected regression bodies plus a new authenticated inactive/active/hash
   conflict/rollback test, with local SQLite and in-memory object storage.
   No pytest instrumentation is simulated. The full Studio pytest suite
   did not run because the Windows wrapper stopped at the dependency import
   and the local executor has no pytest. The wrapper now captures stdout and
   stderr independently. Full application tests remain a gate for runtime
   deployment/activation. Inactive D1 staging, if separately authorised,
   does not depend on deploying the application or changing existing rows.
   This gate ordering is a proposal, not write authorisation.
   A fresh trigger inventory identified missing source-registry invalidation
   for archives, Opus and generation_sources; the project update trigger only
   watches source_json. Worker-session hardware updates are also uncovered.
   cache_invalidation.py emits 13 additive proposed triggers. They use the
   existing research-change ledger only for affected active-overlay audio IDs,
   skip no-op relevant-field updates and avoid extra invalidation writes while
   inactive. The third runtime-contract test installs the actual existing
   Research triggers and proposed additions in SQLite and verifies warm-cache
   refresh on archive conflicts, project hash changes and recorded hardware.
   Review deployment-side row-read/write and storage overhead before installing
   the trigger proposal; do not rely on the seven-day cache TTL.
   Dorne-Validate.ps1 creates a temporary archive of the branch and runs the
   existing Studio regression suite, without switching the operational checkout
   or installing missing dependencies. Run only where the existing test
   environment is available; report the log and any skipped tests.
4. Under separate authorisation, stage the private SQL inactive, in bounded
   batches using the existing D1 tooling. Verify the exact release ID, count,
   complete ordered payload digest and zero active releases. A partial import
   must never be activated; retries require an explicit plan. No R2 writes.
5. Under separate D1 schema and deployment authorisation, install the proposed
   scoped cache invalidation triggers once staged release tables exist. Verify
   the trigger set. Then release the ingestion correction
   and Research adapter; verify behaviour with the package inactive.
6. Only under separate activation authorisation, execute
   activation_statements() as one atomic D1 batch. Verify active release and
   global research version. Cache invalidation is lazy; no forced bulk refresh.
   Inspect a small sample of recorded, inferred, unresolved, conflicting and
   multi-identity recordings, plus current reviews and publishing visibility.
   The runtime adapter refuses stale member signatures, so live coverage can
   be lower than the export rehearsal.
7. If validation fails, execute rollback_statements() in one authorised batch
   and verify inactive state and advanced sequence. No old ledger or review
   records were rewritten. Roll back runtime code if needed using the existing
   deployment rollback mechanism. Do not delete staged data without authority.

## Design constraints

The new tables are a temporary versioned recovery overlay, not a competing
full Research projection. Existing gbr_research_projection remains the private
cache. Only a cold cache page receives up to two additional bulk queries;
warm pages use the existing cached projection. No new R2 requests are added.
Actual D1 row-read cost and cold-cache latency still require measurement before
production activation. Existing selected generation and all IDs are preserved.
Audio-scope GPU inference remains explicit; per-take parameters are only filled
on the matching generation, and measured VRAM is only supplied when the
original source hash and GPU agree. No inferred duration or VRAM.
New conflicting recorded hardware in any live member's scalar metadata holds
the candidate rather than replacing a blank with a stale inference. Runtime
tests also verify a recorded GPU stored as JSON is rendered by its name.

Future physical table/row retirement requires separate dependency and full
snapshot parity review. The 17 absent historical audio identities, unregistered
FLAC, and unresolved GPUs do not block this phase.

## Production cutover record — 28 December 2026

The existing Studio Worker was deployed after the full Windows regression suite
passed (135 pytest tests, plus consolidation and browser-side checks). The 13
source invalidation triggers and staged row count were verified before enabling
the release. Live service health passed both before and after activation.

The dashboard console did not demonstrate that multiple statements commit atomically.
For that interface, use this additive release-state trigger instead of separately
updating the active flag and cache ledger. It is distinct from the 13 source
invalidation triggers and was tested for activation, rollback, rejected row count,
repeat invocation and transaction rollback using SQLite:

```sql
CREATE TRIGGER IF NOT EXISTS gbr_consolidation_release_activation_cache_version
AFTER UPDATE OF active ON gbr_cloud_consolidation_releases
WHEN OLD.active IS NOT NEW.active
BEGIN
  INSERT INTO gbr_research_changes(audio_id) VALUES('*')
  ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq;
END;
```

Once this exact trigger is verified installed, execute only the first guarded
UPDATE from activation_statements() (or rollback_statements() for deactivation).
Do not execute the second statement when using the trigger: the same transaction
already advances the global cache sequence. Confirm exactly one release is active,
the expected row count equals the actual count, and the global sequence advanced.
In production, the guarded activation succeeded and the global sequence was
verified. A small fresh D1 sample matched all eight original member signatures;
the local runtime adapter correctly handled recorded, recovered, inferred and
unresolved records, multi-identity recordings and synthetic conflicts.
The signed-in private Research UI still requires an authenticated smoke test;
the public health check is not a substitute for this, nor for cold-cache performance
measurement. No full-cache refresh was forced. No existing business records,
review/publication data or R2 objects were deleted, moved or rewritten by activation.
The deployment and D1 release remain reversible; do not use full Time Travel
restoration for routine rollback. Private release IDs and bookmarks are not stored here.

This record is not an authorisation for additional writes, deployment, main-branch
merges, destructive operations or expenditure.

## Branch integration handoff — 29 December 2026

The owner confirmed Research loads completely after the active release. The
two historical runtime patches are now represented by their actual source
files in this branch. Do not apply the patches again. The isolated validation
wrapper and workflow now test the integrated source directly. Main is unchanged;
merging runtime paths to main can start the existing RunPod image build and
must not be done before included GitHub Actions/registry usage is verified.
The production Worker already runs these changes, so no redeployment is needed.

The separately tested offline release-control helper emits the exact atomic
transition trigger and guarded single-statement activation/rollback commands.
It cannot connect to D1. Use only under specific approval and after verifying
that trigger and usage headroom.

## Live cache verification — 29 December 2026

The read-only D1 cache freshness check independently confirms all 5,319
active-release identities have current local/global sequence and unexpired
projection objects. 5,042 have a GPU name: 3,070 current recorded values,
16 recorded-D1 overlay values, 1,934 recovered, 22 inferred; 277 remain
unlabelled/unknown. The stage's exact provenance totals are thus represented
in the live cache, not merely staged. This is not full UI field-by-field parity.

An indexed 40-row representative warm-page SQL probe read 121 D1 rows and
returned 40/40 current projections, ~165k payload characters in aggregate,
with 0.91 ms reported SQL execution time. EXPLAIN shows indexed audio cursor
and indexed local/global sequence and cache lookups. It is not an end-to-end
HTTP/browser timing or a cold-cache benchmark. No forced cache refresh.

All read-only probes of the live database this morning consumed 300,662
D1 rows read, zero rows written. The dashboard before the checks showed
$0.00 reported billable usage, 228.36M included reads of 25B, and 79.52k
included writes of 50M. No R2 or RunPod operations, deployments or main
merge were performed. The integration commits explicitly suppress automatic
GitHub Actions runs pending separate budget verification.
