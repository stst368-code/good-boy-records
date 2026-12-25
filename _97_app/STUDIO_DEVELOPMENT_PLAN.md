# Studio development plan

Updated 25 December 2026 from Simon's prior plan. Implementation status is distinct from live deployment and real-worker verification. Do not start standalone alignment, vocal separation or mastering experiments yet.

## 1. Reliability and performance

- [x] Avoid reloading the complete Review queue after rating; update counts and advance locally.
- [x] Incremental Research updates and persistent private projections.
- [x] Historical projection backfill with bounded pages, durable progress, pause/resume, retries and coverage validation before public publication. Includes metadata-only generations; playable candidates still require a usable media registration.
- [x] Continuous generation scheduling fixes, separate Studio/Test Bench priority and eligibility, dedicated Test Bench workers, per-submission priority overrides, explicit sampler/scheduler pairings.
- [ ] Profile actual production D1 usage (calls, statements, rows read/written, time); request counters implemented, production measurements pending.
- [x] Target catalogue song/caption identity changes to affected recording projections. Bookmark-only edits should not require rebuilding statistical research.
- [ ] Move large catalogue filtering to the server with continuous scroll and retained selection.
- [ ] Verify continuous scheduling, persistent jobs, worker failure/recovery and dispatch under live load.

Caption source classification: only affirmative official provenance is Official; unknown, missing and legacy custom sources are always Custom. Preserve other fields' unknowns as unknown.

## 2. Intelligent production automation

- [x] Preserve confirmed word times, highlight second-pass timing changes in blue, retain unmatched recognition and use vocal-activity windows.
- [ ] Automatic musical structure segmentation, global matching of repeated/reordered/omitted/invented words; keep written and performed lyrics separate.
- [ ] Independent lead/backing vocal alignment and better phoneme-based vowel splits.
- [ ] Confidence-driven manual correction only where unresolved; optional line-start keypress/autocue with adjustable reaction-time margin.
- [ ] Measure original generation lyric arrivals on demand, with worker priority and cached results tied to exact source lyric revision.
- [ ] Benchmark against manual checks without overwriting them.

## 3. Unified Releases workspace

- [ ] Merge Preparation and Published into four views: Edit (timeline, audio, lyrics, lighting, effects), Master (signal chain, EQ, dynamics, stereo, limiting), Details (artwork, titles, artists, grouping, credits), Publish (readiness, status, publish, unpublish, retire).
- [ ] Direct timeline trim/fade/crossfade, region-specific speed, automatic lyric and lighting retiming, overlapping lead/backing lanes, contextual shortcuts.
- [ ] Adjustable/bypassable automatic mastering, loudness-matched original/master comparison.
- No scheduled release functionality.

## 4. Studio-wide UI

- [ ] Shared hierarchical track/caption browsers; compact one-row Library with contextual inspector.
- [ ] Persist selection, filters, and scroll position; simplify navigation without large landing screens; preserve timeline space and all existing functionality/shortcuts.
- [ ] Mobile fit and consistent typography, spacing, and selection controls. Research control strip compacted; player and Studio Research/Library calendar filters replaced with relative date ranges and chronological sorting, including Playground candidates. Player release-date range slider preserved.
- [ ] Official caption names and validated genre-root classification audit; no blind root reassignment.

Explicitly deferred earlier: remove nested Playground scroll regions; reconcile persistent caption linkage; reconcile duplicate/ungrouped song variants with reviewable merge decisions before destructive changes.

## 5. Research expansion

- [x] Library Compare and same-variant nearest-neighbour baseline comparisons.
- [x] Shared interactive research visualizations for Studio/public player, song lineage with variant branches, hardware/cost and model/parameter/sampler comparisons.
- [x] Zoomable song-lineage and activity timelines, chronological/depth views, clustered events, release artwork and verified release dates. Shared public/Studio explorer; Studio reads the live public catalogue and does not infer publication from generation dates.
- [x] Matched lyric-variant official/custom rating comparison and under-tested sampler/scheduler coverage (observed pairs with fewer than five rated recordings; no compatibility inference).
- [ ] Caption similarity vs rating; deeper parameter sensitivity, quality-cost analysis and evidence-based recommendations.
- [ ] Automated audio-quality measures, alignment accuracy, manual intervention statistics.

## Live verification

Cloudflare deployment and D1 migration, GitHub Actions, browser checks and updated worker images must be verified before marking the related work operational.
