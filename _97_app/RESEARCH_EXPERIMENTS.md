# Durable generation campaigns and Research Lab

## Use and scope

- **Generation → Studio → Durable exhaustive task:** ordinary full-song generation,
  normal library/review and release eligibility. Selected lyric and caption
  revisions, parameter combinations, repetitions and allowed paired generation
  workers are saved at creation. A worker can be offline at creation.
- **Research Lab:** the same full-song production workflow, but a distinct
  experiment, result list and review queue (separate Design experiment and
  Review results panels). Each result opens directly in the existing private
  Audio Playground for waveform and archive comparisons. Recordings and their analyses are
  in the usual generation/audio/review ledger and private media store.
  Research results cannot be selected for distribution; ordinary Studio review,
  library and preparation do not show them.
- **Test Bench:** unchanged. Short caption/lyric previews remain ephemeral.
- **Job scheduler:** lists campaign progress and errors, permits updating the
  allowed registered worker list, and stops future/queued work. Running work
  already claimed by a removed worker may finish; stopping a whole campaign
  invalidates that lease. No worker is launched or rented by creating a campaign.

## Experiment design

The current range syntax is `start-end,step`, a single value, or a comma-separated
list. For example, Top K `50,100,250,500,1000,2000`, steps `20-60,10`, fixed
encoder CFG `1.7`, and five repeats. Patterns:

* Every combination: full Cartesian design (6 × 5 × 5 = 150 takes for the
  example above, for each selected lyric/caption pair).
* Parallel/matched ranges: same-length axes paired by position; single values
  are broadcast.
* One factor at a time: first value in each axis is the baseline; substitute
  each alternative independently, deduplicating identical combinations.
* Sampler/scheduler pairs are a grouped factor rather than crossed separately.
* Use explicit DiT and encoder choices to control those factors. Automatic
  model selection and mixed assigned GPUs can introduce confounders; actual
  hardware and resolved model variants remain recorded in the ledger.
* In research, automatically generated encoder and sampler seeds are matched
  across recipe arms for a lyric/caption pair and repeat number. Explicit
  seed lists override this. Ordinary exhaustive tasks generate a separate
  deterministic seed for each ordinal. Seed matching does not guarantee
  identical cross-device numerical execution.

The safeguards are 10,000 unique parameter recipes, 100,000 total planned
takes and 100 repeats per arm. The existing range-entry parser caps an
individual range at 1,000 values. A larger experiment can be split into
named campaigns. Confirm the count and assigned workers before starting.

## Storage and scheduler

The new relations are additive, not a duplicate catalogue:

* `gbr_cloud_campaigns`: immutable request ID, name and purpose, frozen
  payload reference, workflow hash, cursor, priority and state.
* `gbr_cloud_campaign_workers`: explicit device allowlist. Workers must have
  registered the compatible workflow at least once.
* `gbr_cloud_campaign_items`: ordinal → normal generation batch, temporary
  reservation lease and terminal error. The scheduler makes one take
  available to an eligible worker when ordinary work cannot be claimed,
  instead of pre-creating the matrix. Expired reservations retain their
  original ordinal and stable batch id. Terminal generation failures remain
  visible rather than silently recycling seeds.
* `gbr_cloud_research_results`: generation id → experiment/ordinal. It does
  not duplicate generation metadata, audio blobs or individual reviews.

Frozen lyric/caption content, revisions, workflow and model catalogue are stored
using the existing content-addressed JSON payload format. Existing generation
attempts, queue leases, checksums, R2 source assets, automatic analysis and
review ledger retain their existing responsibilities. Research results keep
full FLAC masters in this initial draft; no new archival/deletion policy is
activated. An agreed research-specific retention policy can later keep an
Opus playback reference plus original metadata and analysis without affecting
the published player.

## Future public research and playground (not activated)

The current Studio research presentation and public player remain unchanged
by this draft's intended UI release, except research-only recordings are
prevented from entering the current public research snapshot by its
projection. No experiment has been made public.

The planned public surface should be a **read-only projection** of the same
D1 catalogue plus experiment lineage, not a second research database or
client-side access to the whole R2 bucket:

1. Experiment index: stable identifier, title, objective, design, factor
   definitions, baseline, repeats, counts, completeness, approved visibility.
2. Experiment arm/take index: ordinal, generation ID, audio ID, source
   lyric/caption revision, requested controls, actual controls/checkpoints,
   hardware, exact seeds, review aggregates, audio-analysis version and
   metrics. Preserve take identity even if two takes share PCM.
3. General archive browse: bounded paginated filters across approved existing
   recordings and Opus archives. Reuse the authoritative media mappings;
   don't rely on guessed object keys or list the R2 bucket from a browser.
4. Playback by recording ID over a range-aware endpoint, resolving Opus first
   for public examples, with access/visibility checks at the server. Never
   expose raw bucket credentials, unpublished private release manifests,
   worker secrets, or recordings explicitly hidden from the public.
5. Client-only comparison: fixed experiment selectors, matched-seed A/B,
   aligned timelines, blind rating display, multi-track comparison, and
   inspectable metadata. Changing controls selects pre-rendered audio; there
   is no generation endpoint or worker assignment in the public UI.
6. Page structure and aggregation follow Simon's Power BI design once
   available. Keep Studio management and review tools; retire Studio's
   presentation-only Research tab only after the player replacement is
   verified and separately authorised.

The staff-only `GET /api/cloud-generation/campaigns/{id}/results` provides
cursor-paged result rows including research ordinal, catalogue song/variant, recorded hardware,
effective requested parameters, scores, analysis and media URL. It serves as
the initial private contract. A dedicated public projection will need explicit
approval rules, cache/versioning and a cost/traffic check; it must not simply
expose the authenticated endpoint.

## Validation and release gates

Run `python _97_app/_tests/test_generation_campaigns.py -v` for the
deterministic matrix and real SQLite campaign SQL with a stubbed generation
adapter. It covers worker exclusion, expiry recovery, exhaustion and
publication guards, and exercises the real worker claim and lease fencing SQL. Also run the existing complete cloud, generation and
deployment suites in a normal GBR checkout. Before any production
activation, check the additive schema against a copy of current D1, verify
worker claim/heartbeat/completion through a full two-worker test, simulate
disconnection and reassignment, verify a research review persists in the
analysis ledger, verify standard review and release behaviour, and test
archived playback. No D1 migration, R2 changes or deployment form part of
this development branch.
