# Canonical ledger and research cutover proposal (not authorised to apply)

The current D1 is not a single flat catalogue. It contains operational state,
historical records, publishing and device records, R2 registries and derived
projections. Do not replace them with a single wide table.

## Phase A: non-destructive identity consolidation

* Keep the current `audio` PCM identity as the recording identity.
* Propose a small generation-ID alias relation keyed by the existing generation
  ID, pointing to a canonical generation ID. Both refer to existing ledger rows.
  Never rewrite public or external IDs at this stage. Every alias remains
  resolvable and all dependent rows remain untouched.
* An identity can be collapsed only when PCM, original file SHA-256 and YAML
  SHA-256 agree and provenance/reference checks pass. Different jobs, variants,
  captions, timestamps, or contradictory known parameters block collapsing.
  Holds remain distinct. An audio identity can have multiple canonical generation
  identities; do not confuse those two counts.
* The proof-of-concept creates an entirely new offline SQLite database from
  narrow exports. It is not a full copy of the operational DB. No production
  INSERT, UPDATE, DELETE, DDL or backfill is generated.
* Before actual migration, refresh the evidence and exercise a complete private
  SQLite snapshot, including FK/unique constraints, logical references embedded in
  JSON, per-review revisions, assets, publication receipts, queue/session state and
  all triggers. Existing ID lookup and read parity must be preserved.
* An approved future cutover can publish the alias mapping first, then switch
  reads behind a feature gate. Rollback switches reads back; the original tables
  remain. Physical deletion/retirement is a separate future decision.

## Phase B: one Research data source

Reuse `gbr_research_projection`, its audio-keyed cache and
`gbr_research_changes` sequence invalidation; do not add a second permanent
materialised Research dataset.

The core resolver returns one PCM/audio row, with canonical generation
identities, selected-generation scope, config and GPU provenance. The offline
rehearsal demonstrates one row per audio, conflict holds, and no fabricated
VRAM or timing. For audio with multiple identities, the production adapter must
preserve the currently preferred reviewed generation and all generation IDs.
The offline core deliberately leaves the preferred canonical ID unset in this
case. This is not yet the full Research API response.

The final adapter must build the existing API shape once from D1 and use it in
Research, Test Bench/Playground where semantics agree, and public export. Keep
permission and visibility filtering exactly as today; a public export is a
delivery artifact, not an additional source of truth. Preserve specific-take
controls and media availability in Playground. Retrieve archived manifests only
for explicit authorised recovery/asset requests, not routine metadata polling.
Compare current and proposed projections on a complete snapshot, including
ratings, captions, timing basis, review tags and media eligibility. Use query
plans and row-read budgets; benchmark without invoking production R2.

Recorded D1 scalar metadata has first priority, followed by verified recorded
recovery and explicitly marked inference. A missing value is still a valid
state. Do not insert inferred GPU, VRAM or attempt duration as factual telemetry.
Use MiniMax's model-specific VAE default only as a declared default.

## Phase C: prevention

The existing desktop generation upload constructs generation_metadata with raw
YAML/parsed JSON but no dedicated model, encoder, sampler or hardware fields.
The server's ingest discards existing non-catalogued metadata rows rather than
filling their missing scalar fields; the local indexer likewise uses INSERT OR
IGNORE. These are demonstrated failure paths, not proof that every historical
missing value originated there. The hosted cloud ingestion path writes scalar
fields, but uses a different generation-ID derivation. Identity derivation must
be versioned and consistent across upload/re-index paths.

`proposed_ingestion.patch` records the already deployed runtime modification now integrated into this branch. It populates
typed fields on initial desktop upload, enriches omitted scalar fields on target
record ingestion from the supplied parsed metadata, and permits a guarded
missing-only update for an existing generation with identical original source
and YAML hashes. Existing nonempty values are not overwritten; the update does
not run when nothing is missing. Text seeds are preserved even above the JS safe
integer limit. The integrated source matches the tested deployment. The full Studio regression passed before deployment; the branch is not merged into main to avoid automatic image builds. The local indexer change and a
durable per-field conflict/telemetry ledger remain implementation gates.

For new runs, record run ID, successful attempt ID, stage, actual model choices,
worker session and exact final audio digest before treating a telemetry record
as verified. Save audio even if telemetry is absent; flag the incomplete record
and retry metadata sync idempotently, without creating another recording.
Preserve distinct execution stages and do not infer elapsed compute or VRAM.

## Phase D: storage/table rationalisation

Do not equate Opus archival presence with lossless original presence.

* `gbr_cloud_objects` remains content-addressed object registry. Unify the
  recording-media representation relationships currently scattered across
  `gbr_cloud_assets`, `gbr_recording_archives`, `gbr_recording_opus`,
  `gbr_recording_sources`, `gbr_recording_files` and `media_files` into
  a representation catalogue with roles (original, playable derivative,
  artwork, etc.), original and representation digests, encoding and size.
  Preserve generation/run artifact provenance and separate per-device presence
  from cloud object identity. Preserve storage/retirement history; no deletion.
* Catalogue/variant links, review revisions, publishing and queue state remain
  distinct transactional domains. Consolidate competing identity and
  disposition sources only after examining their semantics; never concatenate
  overlapping histories.
* `generation_metadata` remains the canonical settings store and historical
  payload linkage, not a second copy of the entire audio object.
* After parity and rollback checks, retire redundant read paths and eventually
  redundant tables, not simply every table with a similar name.

## Gates

The 17 historical missing audio identities and one unregistered FLAC are held
as documented exceptions. Remaining uncertain GPU values need not block the
consolidation. No missing or conflicting data is silently reclassified.
Physical lossless preservation and R2 operation allowances remain separate
gates; no object or local file may be deleted on the strength of this plan.
