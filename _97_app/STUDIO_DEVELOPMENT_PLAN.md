# Studio development plan

Updated 27 December 2026 after the shared-browser and Releases workspace follow-up. Implementation status is distinct from live deployment and real-worker verification. Do not start standalone alignment, vocal separation or mastering experiments yet.

## 1. Reliability and performance

- [x] Avoid reloading the complete Review queue after rating; update counts and advance locally.
- [x] Incremental Research updates and persistent private projections.
- [x] Historical projection backfill with bounded pages, durable progress, pause/resume, retries and coverage validation before public publication. Includes metadata-only generations; playable candidates still require a usable media registration.
- [x] Continuous generation scheduling fixes, separate Studio/Test Bench priority and eligibility, dedicated Test Bench workers, per-submission priority overrides, explicit sampler/scheduler pairings.
- [ ] Profile actual production D1 usage (calls, statements, rows read/written, time). Request counters and authenticated staff Settings → Performance view implemented; measurements from real production traffic pending.
- [x] Target catalogue song/caption identity changes to affected recording projections. Bookmark-only edits should not require rebuilding statistical research.
- [x] Library: server-side filtering, stable keyset pagination (up to 60 recordings), continuous scroll, retained selections across filters and compact rows with contextual inspection. Legacy API remains compatible.
- [x] Research and Library exports: CSV or typed Parquet, active filters, full matching dataset; chart summaries, caption-component membership, release events and selected Playground comparison data. See POWER_BI.md for direct read-only D1 SQL via Power Query.
- [x] Releases: bounded catalogue search, relative dates, chronological/title ordering, keyset pages and selected-recording-only background refresh; retain legacy local desktop API.
- [ ] Extend bounded search and pagination to other large catalogue browsers; measure actual performance on the production catalogue.
- [x] Recover expired or missing preparation leases without reassigning superseded revisions; recover hosted generation attempts with expired or missing leases. Local simulated-worker and stale-receipt tests.
- [ ] Verify continuous scheduling, persistent jobs, worker failure/recovery and dispatch under live load.

Caption source classification: only affirmative official provenance is Official; unknown, missing and legacy custom sources are always Custom. Preserve other fields' unknowns as unknown.

## 2. Intelligent production automation

- [x] Preserve confirmed word times, highlight second-pass timing changes in blue, retain unmatched recognition and use vocal-activity windows.
- [ ] Automatic musical structure segmentation, global matching of repeated/reordered/omitted/invented words; keep written and performed lyrics separate.
- [ ] Independent lead/backing vocal alignment and better phoneme-based vowel splits.
- [x] Confidence-driven manual navigation to the next unresolved, estimated or low-confidence word; preserve confirmed timings and report alignment coverage.
- [ ] Optional line-start keypress/autocue with adjustable reaction-time margin and further confidence calibration.
- [ ] Measure original generation lyric arrivals on demand, with worker priority and cached results tied to exact source lyric revision.
- [ ] Benchmark against manual checks without overwriting them.

## 3. Unified Releases workspace

- [x] Cloud Studio: one Releases workspace for Preparation and Published, with Edit, Master, Details and Publish views integrated with the existing editor, playback/timeline and permissions. Preserve deep links and existing local desktop navigation.
- [x] Publish view: reactive readiness checklist for source, release flag, saved timeline, matching master, preview point, website destination, song/variant linkage, artwork layer completeness and lyric approval. Existing server-side release validation remains authoritative.
- [x] Display resolved release title, grouping, album and credits before publishing using the same resolver as the actual release. Whole-chain bypass/enable controls keep effect settings and order. Edit the recording display title directly in the Publish view without renaming the composition.
- [x] Actionable Publish readiness checks navigate to the existing editor controls without saving, rendering or publishing. Directly open the exact linked Writing variant for shared credits/album edits; refresh the resolved listing on returning to Releases. Recording titles remain separate.
- [ ] Further advanced mastering and editable release-specific credits/grouping where required; retain existing server-side checks.
- [ ] Direct timeline trim/fade/crossfade, region-specific speed, automatic lyric and lighting retiming, overlapping lead/backing lanes, contextual shortcuts.
- [ ] Adjustable/bypassable automatic mastering, loudness-matched original/master comparison.
- No scheduled release functionality.

## 4. Studio-wide UI

- [x] Compact one-row Library with contextual inspector; shared existing track/caption hierarchy in Writing and Generation.
- [x] Hosted Generation now uses the same sticky grouped matrix as Writing, Review, Library, Releases and Playground, retaining filtered-group selection, hover previews and selection counts.
- [ ] Extend server-side pagination to any remaining large browsers that still require whole-catalogue reads.
- [x] Shared account-scoped browser preferences; Library/Writing/Generation filters and scroll, Releases mode and browser preferences; Library selections survive filtering/navigation during the session. Bulk selections are not restored across sessions to avoid accidental stale operations.
- [x] Research remembers external filters and selected tab per account.
- [x] Releases: separate account-scoped preferences and last selected recording for Preparation and Published, including search, sort, relative dates and bookmark filters.
- [x] Account-scoped navigation and subordinate views: Generation/Writing mode, song/caption library visibility, filters and browser scroll; Review pending track, queue display, autoplay/autosave and currently visible take; Library Exceptions mode/search/issue; Releases separate per-mode editor pane, picker visibility, search and bounded scroll restoration; Playground song/variant and comparison filters; Settings, roster, History selected card, worker and scheduler filters. Bulk selections, playback and unsaved editor contents are not restored by this preference layer.
- [ ] Verify these settings live on desktop/mobile, very deep catalogue scroll, all keyboard shortcuts and cross-device persistence (currently browser-local).
- [ ] Mobile fit and consistent typography, spacing, and selection controls. Research control strip compacted; player and Studio Research/Library calendar filters replaced with relative date ranges and chronological sorting, including Playground candidates. Player release-date range slider preserved.
- [x] Read-only official caption name/provenance and genre-root audit in Writing; no blind root reassignment. Static reference audit: 1,000 official captions, 33 custom, 18 roots, no flagged official issues.
- [ ] Run the audit against the live catalogue and review any flagged corrections.

Explicitly deferred earlier: remove nested Playground scroll regions; reconcile persistent caption linkage; reconcile duplicate/ungrouped song variants with reviewable merge decisions before destructive changes.

## 5. Research expansion

- [x] Library Compare and same-variant nearest-neighbour baseline comparisons.
- [x] Shared interactive research visualizations for Studio/public player, song lineage with variant branches, hardware/cost and model/parameter/sampler comparisons.
- [x] Zoomable song-lineage and activity timelines, chronological/depth views, clustered events, release artwork and verified release dates. Shared public/Studio explorer; Studio reads the live public catalogue and does not infer publication from generation dates.
- [x] Matched lyric-variant official/custom rating comparison and under-tested sampler/scheduler coverage (observed pairs with fewer than five rated recordings; no compatibility inference).
- [ ] Caption similarity vs rating; deeper parameter sensitivity, quality-cost analysis and evidence-based recommendations.
- [ ] Automated audio-quality measures, alignment accuracy, manual intervention statistics.

## Live verification

Cloudflare deployment and D1 migration, GitHub Actions, browser checks and updated worker images must be verified before marking the related work operational. Historical backfill completion, continuous scheduling/recovery under real worker load, live caption provenance and D1 performance remain production verification tasks. No live GPU workload or standalone alignment/mastering experiment is part of this increment.

Reliability follow-up: downloaded recordings use focused offline snapshots independently of catalogue filters and page cursors; offline searches are limited to explicitly downloaded recordings. offline shell cache version is updated by the deployment builder; threaded SQLite test fixtures are serialized; finishing the last review keeps the recording available for flagging; staff label recommendations remain accessible in Library with the review note and Mark handled action.
