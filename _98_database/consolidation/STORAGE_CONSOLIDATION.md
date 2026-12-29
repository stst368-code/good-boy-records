# Recording storage and relationship consolidation — next phase (29 December 2026)

Preparation only. No cloud writes, uploads, new paid work, deletion, migration,
or deployment are triggered by these tools. The existing recovery overlay is
active and the owner reports that Research loads.

## Findings from the 28 December narrow D1 metadata exports

These are exported database registry facts, not a fresh R2 inventory:

| Measure | Count |
|---|---:|
| Object registry (unique SHA-256 and distinct keys) | 11,605 |
| Registered Opus references / distinct object SHA-256 | 7,495 / 7,495 |
| Original hashes represented by those Opus objects | 3,185 |
| Original hashes with multiple Opus object hashes | 2,335 |
| Extra Opus object hashes if one per original were sufficient | 4,310 |
| Registry byte total for Opus objects | 34,777,877,076 |
| Hypothetical gross extra bytes if every group were equivalent | 19,732,647,530 |
| Same registered byte size within the multi-object groups | 2,335 of 2,335 |
| Distinct media file SHA-256 in archived and consolidated states | 3,286 |
| Asset/artifact distinct SHA-256 overlap | 2,860 |

All Opus object hashes were present in the D1 object registry. The registry
already has a unique SHA key and all exported object keys were distinct. Thus
this is not exact-byte deduplication: different object hashes are registered
for identical original files, and the same byte size is not proof of playback
equivalence. The entire object registry recorded ~125.21 GB; this must not be
treated as billable or physically present R2 size. No bytes have been verified
safe to remove. Artifacts missing from the registry may be local references,
not lost objects.

The archive scheduler in archive_optimization.py is keyed by generation ID,
and eligibility only excludes an Opus registration for that same ID. Its
worker independently runs FFmpeg/libopus for each claimed generation.
This is a demonstrated mechanism consistent with repeated encoding of aliases,
not proof that all historical objects were produced this way. The existing
retirement functions can delete objects once references are removed. Do not
invoke either archiving or retirement as part of this audit.

## Target schema, logical design

Keep three distinct facts: original byte identity (SHA-256, original size,
mime), representation identity (verified object SHA-256, encoding and
versioned profile), and generation/asset linkage (existing IDs, roles, manifest,
original/source hash, created time, provenance). Continue to use
gbr_cloud_objects as the authoritative content-addressed R2 registry.

1. A representation catalogue relates each verified original to a verified
   storage object and representation role. Lossless original and gzip archive,
   lossy Opus, stems, artwork and other asset roles must remain distinguishable.
2. Generation linkage preserves all current IDs, manifests, per-take original
   hashes, review assignments and publishing semantics. Multiple generations
   may reference a single equivalent representation, but do not merge the
   generations themselves. Source-specific links remain auditable.
3. Device/file presence is a separate registry: device registration/heartbeat,
   file checksum, status, original/local paths and provenance. Never confuse
   registration with live availability. Reconcile gbr_recording_sources,
   gbr_recording_files, media_files and generation_sources without discarding
   distinct paths or archived/consolidated history.
4. Keep run/artifact and publishing/review history separate from physical media.
   The 2,860 shared asset/artifact digests are references to shared data, not
   evidence that either role is redundant.

## Rehearsal tools (offline, no cloud credentials)

- storage_rehearsal.py reads the five narrow exports, produces aggregate
  counts and optionally private candidate groups. Registry-only, no audio or
  physical R2 assumptions. Example:
  `python storage_rehearsal.py --inventory-dir PRIVATE_EXPORTS --report report.json --groups PRIVATE_GROUPS.jsonl`
- opus_equivalence.py reads an explicit local manifest and directory, validates
  actual SHA-256, size, Ogg page CRCs, single-stream sequence, BOS/EOS,
  Opus identification/comments packets and identical container bytes after
  normalising only stream serial and checksum. Same original digest AND
  normalised container digest are required to propose equivalence. Tags,
  headers, lacing, granule positions and packet bytes must otherwise match.
  It cannot establish codec semantics beyond this conservative container test.
  Example: `python opus_equivalence.py --root LOCAL_OPUS --manifest PRIVATE_FILES.jsonl --output PRIVATE_REPORT.json`.
  Manifest fields: original_sha256, object_sha256, relative_path, size_bytes.
  Objects not locally available are held; there is no automatic downloader.
- representation_audit.py opens a **complete disposable SQLite snapshot** with
  mode=ro/query_only, preserves each project/asset/archive/Opus registration
  and separate device/media presence, compares direct legacy and stricter
  availability predicates, and reports source-hash conflicts, missing registry
  records and mismatches. This is a direct-registration test, not full Library/
  Research/playback/download parity. Example:
  `python representation_audit.py --snapshot PRIVATE_SNAPSHOT.sqlite3 --output PRIVATE_REPORT.json`.

Do not commit private outputs, IDs, manifests, actual media or database copies.

## Prevention proposal (not implemented in runtime)

- Establish a versioned Opus profile including encoder binary/build, settings,
  channel layout and sample rate, original hash and duration validation.
- Claim conversion by (verified original SHA, encoding profile) using an
  expiring atomic lease. The current generation-level review/retention gate
  still applies individually. Only reuse an already verified compatible object;
  cross-alias reference reuse is not a licence to drop any original.
- Keep each per-generation manifest/yaml and each review/publication/protection
  gate. Commit the representation link before marking the job complete; repeated
  requests are idempotent. No R2 GET/PUT or compute on a confirmed compatible
  cache hit. If there is no verified profile, hold or encode normally rather
  than assuming equivalence.
- Exercise simultaneous requests, failed/expired leases, conflicting profile,
  source changes, stale object registry, review eligibility changes, protected
  alias, original retention, and rollback. This is a future source change, not
  a deployed change in the integration commit.

## Rollout gates / dependency sequence

1. Fresh D1 metadata-only roster: generation ID, original and object digests,
   duration, sizes, registry IDs, manifests and all dependency references.
   Verify included D1 allowance before any query; bound keyset pages. Compare
   archive/Opus/source/project roles and actual per-generation assignment.
2. Obtain a full consistent private SQLite snapshot without extra cost; run
   all declared FK and unique/index checks and logical JSON reference scans.
   Audit Dorne-only and other registered device media separately. No Dorne work
   while the owner is away.
3. On locally available Opus evidence run exact equivalence tests. If R2-only,
   verify Class B operation allowance and inventory before any separately
   authorised object reads; start with a small bounded sample. Do not confuse
   identical object sizes, object registry records or equal decoded duration
   with equivalent bytes. No uploads or cloud modifications.
4. Build an additive snapshot-only representation index; compare existing
   Research, Library, playback/download, publishing and archive behaviour,
   including cross-project source hash fallback, worker liveness, reviews,
   references in externalised manifests, uploads, retirement queues and all
   orphan holds. Use original IDs and exact lookup parity.
5. Rehearse reference consolidation with reversible aliases while retaining old
   objects and all old rows. Assert FK integrity, logical references and
   equivalent access for every old ID. New object-retirement protection must
   recognise every new representation reference; existing retirement paths do
   not yet understand the proposed catalogue.
6. Separately authorise staged D1 cutover and deployments after tests and
   verified included quotas. Switch readers/writers only with rollback; measure
   row reads, cache latency and reference parity. Do not merge main casually:
   its automatic image workflow may incur costs.
7. Only after acceptance and explicit destructive-operation authorisation,
   propose individual redundant reference/physical object retirement, including
   time travel/rollback limitations, storage cost and exact object-level proof.
   A D1 Time Travel bookmark cannot restore deleted R2 objects. Keep originals,
   manifests, reviews and public history unless specific verified migration
   plans and authority exist. No deletes are implied by a candidate report.

The active Research recovery overlay is separate from these storage changes.

## Fresh production registry checks — 29 December 2026

All queries were SELECT/EXPLAIN only, following billing dashboard confirmation
of 228.36M included D1 reads of 25B, 79.52k included writes of 50M and $0.00
reported usage cost; database size was 825.19 MB. No R2 operations.

- 10,491 generations: 2,996 direct original-object registrations, 7,495 direct
  Opus-object registrations, none with both and none without either. All 2,996
  project source assets match the project hash and have a registry object;
  all 7,495 Opus object references have registry entries. No conflicting
  original SHA found across project/archive/Opus for the same generation.
  This proves D1 registry consistency, **not R2 physical existence**, decoded
  media integrity, or full original lossless preservation for Opus-only rows.
- The Opus group counts and theoretical gross extra bytes in the preceding
  report are unchanged on the live registry.
- gbr_recording_archives is currently empty. It is still used by runtime
  archive/download logic; deprecate or replace relevant paths before proposing
  removal. An empty table alone is not deletion authority.
- gbr_recording_sources and gbr_recording_files each have 8,677 records across
  8,677 generation IDs and one registered device; bidirectional anti-join
  on (generation_id, device_id) returns zero for both. This makes their
  one-to-one key relationship a consolidation candidate, retaining the
  files_json contents and source SHA/mtime/size/mime fields. Device
  registrations do not prove current availability of actual local files.
- 3,286 distinct media SHA values appear in archived AND consolidated states.
  Preserve every path/history and reference until Dorne checks confirm actual
  file locations. 2,860 distinct digests overlap assets and run artifacts.
- There are 5,320 audio rows; the single row outside the active 5,319
  recording release has no generation, media record or object projection.
  Hold for dependency review, not deletion.
- The supplied earlier Dorne inventory reported no local files matching
  any of the 7,495 Opus object digests (including no .opus or .ogg files in
  the audited roots). Do not imply the source device has these bytes.
  Equivalence awaits local matching bytes or specifically approved,
  allowance-verified R2 object-content reads. No extra R2 request was made.
