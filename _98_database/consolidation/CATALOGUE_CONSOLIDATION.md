# Catalogue assignment consolidation — 29 December 2026

Read-only production findings; no assignments were written. The 10,491
generation rows and 5,319 active Research audio IDs are different grains.
Do not merge generations based on their audio identity.

| Measure | Count |
|---|---:|
| Generation rows | 10,491 |
| Explicit assignment rows | 10,415 |
| Explicit parent assignments | 10,237 |
| Explicit variant assignments | 10,403 |
| Explicit caption assignments | 5,267 |
| Generations lacking explicit caption ID | 5,224 |
| Audio IDs lacking any explicit caption ID across aliases | 2,114 |
| Active audio IDs lacking any effective known caption ID after runtime fallback | 79 |
| Active audio IDs with partially resolved effective caption IDs | 32 |
| Active audio IDs with all aliases effectively caption-linked | 5,208 |
| Exact-source candidate generation assignments | 5,012 |
| Distinct audio IDs covered by exact candidates | 2,054 |
| Candidates updating an existing assignment | 4,970 |
| Candidates requiring a new assignment row | 42 |
| Held: no evidence | 210 |
| Held: source unverified | 2 |

The effective reader already resolves many caption IDs using the existing
run/template/parsed metadata fallback. The difference between 2,114 and 79
does not represent newly repaired recordings. Existing custom captions may
legitimately have no template ID. Preserve free-text and historical revisions.
No explicit caption ID was absent from the caption identity registry.

The exact-source planner uses the generation's linked audio artifact with the
same SHA-256 as its project source, the linked run's explicit caption or known
template identity, and available project/parsed identifiers as conflict guards.
It does not propagate a caption from a different generation sharing a recording
hash. Of the exact cohort, 772 have run caption evidence and 4,240 have known
run template evidence. No conflict candidates were found in the audited cohort.
This is evidence of the recorded catalogue assignment, not proof that a user
never edited the caption later. Preserve all existing explicit assignments.

## Offline planner

Run against a complete disposable snapshot:

    python caption_assignment_audit.py --snapshot PRIVATE.sqlite3 --output PRIVATE_CAPTIONS.jsonl

The tool uses query_only and bounded keyset pages with at most 100 generations
per page. It exports private evidence and holds; it performs no migration.
The proposal_statement helper constructs a parameterized future statement
which re-evaluates evidence and rejects changed source SHA, YAML or assignment
state; it preserves existing nonblank captions and returns the changed row.
The generated statement is rehearsed on synthetic SQLite fixtures including
insert, update, idempotence and source/variant drift. Before production use,
rehearse the precise schema, triggers, changes and read parity on a full
snapshot. The 42 possible inserts require particular review of default and
parent/variant behaviour. No automatic execution or approval is implied.

Do not commit candidate outputs, generation IDs or caption content.

## Broader catalogue and schema options

- 126 application tables (excluding SQLite and Cloudflare internal metadata).
  Table count alone is not evidence of redundant data.
- The explicit assignment and parent relationships have 10,237 shared keys,
  with 76 generation IDs having neither. Before proposing one authoritative
  assignment surface, test effective parent, variant and caption resolution,
  hierarchy changes, review/publishing and historical lookup. Multiple
  candidates on a shared audio identity may represent valid separate takes.
- Legacy and native generation job/run records, and legacy and cloud review
  records, represent different workflow scopes and must not be deleted on
  counts alone. Maintain writing input/revision history independently.
- See STORAGE_CONSOLIDATION.md for one-to-one device/source registration,
  representation-level deduplication candidates and object retirement gates.
- First establish authoritative readers with equivalent results; only then
  migrate references, test every existing ID, and propose retirement of old
  tables or columns. Keep rollback and provenance. No destructive operations
  or new runtime deployment are included here.

Over one million D1 rows were read during the post-activation registry and
catalogue investigations, after verifying included usage headroom. No D1
writes and no R2 requests were made by this investigation.
