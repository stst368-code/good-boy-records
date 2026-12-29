# Paired registry migration rehearsal — 29 December 2026

No production changes, deployment, remote object operations or additional
spending. The rehearsal creates proposed tables only in a separate in-memory
SQLite database. It never writes to the input snapshot.

## Recorded findings

| Pair | Left rows | Right rows | Both | Left only | Right only | Unified rows |
|---|---:|---:|---:|---:|---:|---:|
| Catalogue assignments / parents (28 Dec narrow exports; exact roundtrip tested) | 10,415 | 10,237 | 10,237 | 178 | 0 | 10,415 |
| Device sources / files (29 Dec live count and key check; not full payload roundtrip) | 8,677 | 8,677 | 8,677 | 0 | 0 | 8,677 |

The first pair was actually projected from the existing private exports into
the proposed table and independently reconstructed. Every value, including
null and empty strings, matched. No D1 operations were required. For the
second pair only counts/key parity were previously verified, so full value
roundtrip is deferred until a consistent private D1 snapshot is available.
Across these two pairs the current counts suggest 18,914 fewer physical rows,
not necessarily an equivalent storage or billing reduction. The proposed
target reduces four role tables to two eventual tables; no rows were removed.

A current source-writer lifecycle issue means a files-only row is possible:
the local-media /unavailable endpoint deletes gbr_recording_sources but does
not delete gbr_recording_files. The normal registration transaction restores
both. Consequently an inner join, always-present files_json or a cascade that
removes metadata would change behaviour. The candidate keeps separate
source_present/files_present flags and reconstructs the old role partitions.
Similarly an existing assignment with both keys NULL must remain distinct
from the absence of an assignment. All source timestamps, MIME values, bytes,
hashes and verbatim JSON are preserved. Independent flags also cover parent-
only rows and multi-device registrations.

## Dependency inventory

The pre-activation complete table DDL export has 124 app tables (the later
live count is 126). The inventory processed 528 source/test files, 110
declared foreign-key columns, zero missing declared target tables and one
table without an exact non-test source literal (legacy_generation_counters).
That table is a review candidate, not safe to remove. The scan counts
schema definitions and comments as matches, so it may overstate consumers;
dynamic SQL, implicit references, external clients and live schema objects
can be missed. A literal scan is not an authorization to remove any table.

| Candidate table | Literal non-test source files | Declared inbound FK columns |
|---|---:|---:|
| gbr_recording_sources | 9 | 0 |
| gbr_recording_files | 3 | 0 |
| gbr_recording_archives | 11 | 0 |
| gbr_catalogue_recording_assignments | 8 | 0 |
| gbr_catalogue_recording_parents | 7 | 0 |

The parent/assignment tables have Research invalidation triggers and are used
by identity resolution, hosted generation, lyric migration, repair and
catalogue management. Source files and registration feed local playback,
downloads, archive eligibility, worker leases and Research visibility.

## Reproduction

With the earlier table-only DDL inventory and the integrated checkout:

    python schema_dependency_audit.py --table-schema PRIVATE_TABLES.json --checkout CHECKOUT --output PRIVATE_DEPENDENCIES.json

With a complete consistent private D1-format SQLite snapshot:

    python paired_registry_rehearsal.py --snapshot PRIVATE.sqlite3 --output PRIVATE_PAIR_REPORT.json

The latter checks missing generation/device/song FK targets in the input,
projects rows with explicit presence flags into a separate memory database,
and requires exact reconstruction of all four source tables. A duplicate or
null legacy key or inconsistent payload fails closed. It does not copy the
whole database to memory; only these four tables and sets of referenced IDs.
The candidate tables are explicitly not final production DDL: production FK
constraints, indexes, writers, cache invalidation, schema-version and service
rollback must be rehearsed in a disposable full-schema database. The earlier
124-table DDL was also used for an empty-schema compatibility test. Separate
synthetic cases exercise absent/present roles, empty/null assignments, exact
JSON whitespace, multiple devices, invalid input and orphan references.

A Dorne local SQLite snapshot serves a distinct purpose (local/cloud
reconciliation); it cannot substitute for a complete production D1-format
snapshot if the local schema lacks these tables. Use the existing
Dorne-Audit.ps1 backup option when the device is available. Do not upload raw
credential-bearing snapshots to GitHub or publish any private evidence.
No cloud export has been initiated by this work.

## Next gate

1. Obtain the full consistent D1-format snapshot, with indexes, triggers and
   views, by an independently verified included-allowance read/export method.
2. Run snapshot role roundtrip and complete FK/JSON dependency audit. Rehearse
   actual writers, preserving role presence semantics, existing atomic source
   registration and generation/parent/variant validation. Exercise source
   unavailable/re-register, new generations, multi-device, parent moves,
   caption edits, archive, publication, review, cache invalidation and rollback.
3. Introduce an additive target and shadow comparisons, without retiring the
   old roles. Prove read and write equivalence before changing production.
   Explicitly compare D1 row reads and cache invalidation writes; row counts
   alone cannot establish savings. Production write/deployment gates remain.
