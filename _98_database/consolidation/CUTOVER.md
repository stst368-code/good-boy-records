# Consolidation cutover — proposal only

No production writes, deployment, R2 modification, destructive operation or
additional expenditure is authorised by this document or by the staging file.
The private release is intentionally inactive. Do not commit the SQL payload
or private CSV files into Git.

## Preparation and verification

1. Refresh the D1 identity and dependency exports using a bounded, included
   read budget. Check membership and original SHA-256/YAML signatures against
   the prepared candidate release. Rebuild if material changes occurred.
   New generations are not affected by the old package. Never force a mismatch.
   Use preflight.py to validate the private stage digest and generate bounded
   SELECT-only batches; compare their fresh JSONL output offline. Do not run
   queries until included operation headroom is verified.
2. Validate current plan/storage/operation headroom before any authorised
   production staging, deployment or cache refresh. Establish an existing
   rollback route and consistent database backup within the available allowance.
   If headroom or backup cannot be verified, stop.
3. Apply proposed_ingestion.patch and proposed_research_overlay.patch only to
   an isolated full checkout; run the full Studio suite and confirm private
   Research review/ratings/visibility, public export and Playground parity.
   The 30 unit tests and two runtime contract tests pass locally against
   synthetic fixtures and the exported D1 table schema. The contract executes
   the actual patched Research and ingest method bodies; it is not a full
   FastAPI/application integration suite. The source patches are unapplied
   in the operational checkout. Full application tests remain a gate.
   Check existing Research invalidation triggers for original-source registry
   mutations (projects, archives, Opus, generation_sources, media_files) and
   worker metadata updates. The trigger inventory export was truncated.
   Prove affected warm cached rows refresh when identity/evidence changes;
   add a scoped invalidation mechanism if needed, estimate its write cost,
   and rehearse it before activation. Do not rely on the seven-day cache TTL.
4. Under separate authorisation, stage the private SQL inactive, in bounded
   batches using the existing D1 tooling. Verify the exact release ID, count,
   complete ordered payload digest and zero active releases. A partial import
   must never be activated; retries require an explicit plan. No R2 writes.
5. Under separate deployment authorisation, release the ingestion correction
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
