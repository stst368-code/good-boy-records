# Master retention and regenerated takes (29 December 2026)

Proposed runtime changes only, not deployed. No production database or object
writes were performed. Normal scheduler execution may use a paid worker
according to the owner's configured routing; this proposal does not execute jobs.

## Retention

Retain original FLAC if any valid latest complete review by any reviewer on the
same audio or original SHA alias averages >=4.0 across the four 0–5 integer
criteria (sum >=16). Never evaluate a rounded bucket as a rating. Still require
a complete review, no bookmarks or flags for publication/label, no released
audio, no selected/published/withdrawn status, no active processing/preparation
lock, and the existing 24-hour verified review grace. Existing protection on
aliases is retained; high scores also protect aliases.
The central eligibility SQL is applied at schedule, claim, source access and
completion inside the guarded transaction. A rating/bookmark change during
conversion makes the completion fail closed.

This prevents future destructive compression after the changed runtime is
approved and deployed. It does not restore historically discarded originals or
cancel past object-retirement records. Audit current Opus-only high-score and
protected tracks against Dorne/local exact copies and cloud references before
considering restoration; do not regenerate them automatically.

## Regen Master and Remix

The Library button is exposed only for a registered Opus-only cloud take with
no direct or same-original-hash cloud lossless source/legacy archive reference.
It does not assert that no offline Dorne original exists. The server repeats
the eligibility check and requires authenticated staff generation permission.
A stable request ID provides the existing scheduler's idempotency protection.
The original recording settings and exact lyric/caption are resolved through
the existing immutable provenance path; no arbitrary defaults or new random
seeds are used. Unsupported/missing controls or multiple linked runs fail
closed and refer the user to Remix. The single MiniMax Music 3 VAE is supplied
if absent, with the configured DAV checkpoint name. Known historical MiniMax
Music 3 aliases are accepted. Existing disabled lyric/caption policies remain.

A new scheduler batch and new generation ID are used. The original selection,
review, archive and generation are not overwritten. Batch selection JSON and
frozen payload carry lineage kind and source generation ID, and completed
metadata and the project recording summary retain them. Library and Review
display Regen/Remix. New lineage-marked takes do not silently inherit legacy
audio-level reviewed status, including identical-PCM output; per-generation
cloud reviews still govern queue status. The old audio-level review ledger
remains shared for analysis; no destructive schema change or old review
history rewrite is attempted. Older historical remixes without a recorded
origin are not reclassified. Match the original configured recipe, not a
guarantee of bit-identical output across hardware, checkpoint revisions,
or software/workflow changes.

## Tests

The 28 focused Studio integration/API contracts and 45 existing consolidation
unit tests pass. Three additional fixture-only tests exercise 3.75/4.0/4.25
rating boundaries, bookmark protection, strict missing seed handling,
Opus-only gating, exact controls/lyrics/caption, idempotent request, original
archive preservation, and identical-PCM new generation visibility. They run
in the real Studio API with disposable SQLite and in-memory storage, not
the cloud. The existing archive tests were updated to use below-4 fixtures
and assert 4 and 5 are protected. Full pytest, real FFmpeg archival lifecycle
and browser UI tests remain release gates. No CI workflow requested.

## Remaining gate

Run full existing tests on Dorne or the existing test environment, including
real worker model compatibility, archive completion recheck, multiple users,
aliases, pending distribution, incomplete/unrated and exactly four. Confirm
production deployment and cost authority separately. Existing scheduled
retirement actions are not triggered by this branch.
