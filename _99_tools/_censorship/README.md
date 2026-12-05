# GBR censorship dictionary

Open **Settings → Censorship dictionary** in GBR Studio. The Dictionary tab provides filters, sorting, a paginated table, inline severity/enabled edits, an entry editor, Ctrl/Shift/drag multi-selection, bulk classification and CSV/JSON import/export. Import validates the entire file and shows counts before applying it. Baseline entries can be disabled; only custom entries can be deleted. Restore defaults removes baseline overrides and leaves unrelated custom terms intact.

The Playground tab shows None, Profanity and Corporate together, plus separate removed-word writing previews. Click a highlighted match to edit its entry and inspect the original source metadata. In Preparation, select lyric words to see the effective modes, automatic match reasons, phrase membership and track override. **Add as Profanity** and **Add as Corporate** save the consecutive selection as one lowercase global word or phrase, using the same revision-checked dictionary updates. Reclassification preserves existing metadata; Profanity includes Corporate, while Corporate is Corporate-only. “Add selection to dictionary” still opens a detailed global word/phrase draft. The existing Automatic / Always / Never control applies to every selected word in this track; it is authoritative whenever censorship is enabled. None always bypasses censorship. Studio classifications apply immediately; publish the dictionary to update the public website without rebuilding tracks.

Corporate is deliberately excessive comedy. It is not a contextual classifier or an HR compliance tool. Ambiguous clean words can be enabled there intentionally. Profanity includes Profanity + Corporate; ordinary drinking terms such as bladdered, wasted and hammered are Corporate only. Explicit compounds such as shitfaced and rat-arsed also belong to Profanity.

## Imported data and rights

`sources.json` pins the exact upstream commits and input SHA-256 hashes. Full MIT notices are preserved in `_licenses/`, in dictionary source metadata, and in generated public dictionary assets.

| Source | Incorporated | Licence / treatment |
| --- | --- | --- |
| [Cuss](https://github.com/words/cuss) | English literals and original sureness metadata | MIT. Sureness is confidence, not severity. Clean candidates remain disabled unless explicitly classified by GBR. |
| [Surge AI / mod-tc](https://github.com/mod-tc/profanity) | English CSV literals, tags and original average ratings | MIT. Original 0–3 rating is retained; the UI severity scale is 1–4. |
| [dsojevic/profanity-list](https://github.com/dsojevic/profanity-list) | English explicit variants, tags and ratings | MIT. Pipe alternatives become literals; repetition markers become literal bases. Upstream substring rules are not used. Source severities may be provisional. |
| [Peter Wells UK research data](https://peterkwells.github.io/uk-attitudes-to-offensive-language-and-gestures-data/) | Word spellings, historical ratings and context; gestures excluded | OGL-UK-3.0. Contains public sector information licensed under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/). Based on Ofcom/Ipsos MORI 2016 research; not presented as current broadcast guidance. |
| [LDNOOBW V2](https://github.com/LDNOOBWV2/List-of-Dirty-Naughty-Obscene-and-Otherwise-Bad-Words_V2) | Not imported wholesale | Repository claims CC0, but its aggregate names upstream sources with other licences. A per-source rights/provenance audit is required before including those additions. |
| [546 drunkonyms paper](https://doi.org/10.1515/gcla-2023-0007) | Reference only; appendix not copied | Publisher states CC BY-NC-ND 4.0. Its non-commercial/no-derivatives terms are unsuitable for this redistributed, editable dictionary. GBR uses user-provided examples and independently curated vocabulary instead. |

Deduplication uses the matching identity, so `rat-arsed` and `rat arsed` share an entry. All corroborating sources and their original term spellings remain attached. Neutral identity labels, common function words and known innocent examples are disabled. The importer does not execute upstream code, install upstream matchers, infer arbitrary suffixes, or ingest every available language.

Baseline statistics (2026-12-02):

| Measure | Count |
| --- | ---: |
| Unique entries | 3,870 |
| Single matching tokens | 3,106 |
| Multi-token phrases | 764 |
| Enabled | 3,643 |
| Disabled, available for review | 227 |
| Applicable to Profanity, enabled | 3,113 |
| Applicable to Corporate, enabled | 3,643 |
| Marked context dependent | 892 |
| Intoxication-tagged entries | 125 |

Categories may overlap. The manager displays live category counts and effective statistics, including custom entries and overrides. Unknown severity stays unknown; source disagreement and historical context are preserved rather than treated as objective ratings.

## Storage and matching

`_gbr_censor_words.json` is the versioned baseline manifest. It references checksum-verified JSON parts in `_data/` (UTF-8 with line endings normalized to LF, so Windows CRLF checkouts verify identically); together they contain the complete imported baseline. The loader expands the same structured entries, and manager JSON exports remain self-contained. Operator changes live separately in the shared database's existing `platform_settings` table, under `censorship-dictionary-v3`. This prevents a git pull or dataset rebuild overwriting custom decisions. Stable IDs derive from normalized matching values. If a future baseline gains a custom term, the custom classification continues to win until restored or deleted. Mutations require the current revision; imports and bulk operations commit atomically.

Python `_gbr_censorship.py` and the existing public `vocal-censor.js` share tested semantics: NFKC, lowercase, Unicode letter/mark/number tokens, smart apostrophe normalization, contractions with interior apostrophes removed, punctuation/hyphens as boundaries, and explicit literal variants. Mode-specific tries make single-token lookup constant time and phrase lookup bounded by a 12-token maximum. Phrases do not cross vocal lanes, omitted words, sentence-ending punctuation, or timed gaps over one second. A Never override exempts that word even within a phrase; Always adds only that word. Source word order, IDs, timings, emphasis and approval are not changed by a dictionary update.

Stored `censor` booleans are compatibility observations, **not authoritative policy**. Preparation and playback recalculate them from the effective dictionary. Only `censor_override=always/never` is authoritative. Disabled terms therefore cannot keep censoring published tracks merely because an old JSON file says `censor: true`. Editor annotations are derived separately from the song draft, so changing global policy does not mark a timeline dirty or require another master render.

## Public updates

The website build generates a minimal `censor-words.js` bundle with the current baseline, revision and source licence notices. Matching rules and dictionaries use content-hashed script URLs. The build uses the existing public allow-list and does not publish Studio databases, local paths, operator notes or track content.

**Publish dictionary to site** uses existing Library/R2 settings and credentials. It uploads and verifies `gbr/v2/censorship/<sha256>.json`, then conditionally updates `gbr/v2/censorship.json`. No audio, lyric alignment or per-track assets are regenerated. The manifest is published only after the immutable asset is verified; a conflicting manifest update fails without replacing the previous pointer. The UI reports configuration/upload errors rather than pretending the update succeeded.

Public pages check the sibling manifest once at startup, fetch at most one matching asset, require a constrained same-origin object key and SHA-256 verification, and keep using the bundle if anything is unavailable or invalid. There are no external service APIs, inference, repeated dictionary downloads, or per-song dictionary requests. Existing open pages use their loaded snapshot until refreshed; a startup update completing during playback refreshes both lyric and audio caches without seeking or restarting the recording. The existing live gain mask/beep, timing margins and dial persistence are unchanged.

Studio changes apply immediately in Studio. To change the public website, publish the dictionary using configured R2 access. Merely saving a Studio entry does not expose it publicly. A later site deployment bundles repository defaults, while an already published global manifest continues to take precedence.

## Rebuild and verification

Clone the four imported sources into folders named `cuss`, `surge`, `profanity-list`, and `uk`. Check out the commits recorded in `sources.json`, then run:

```sh
python _99_tools/_censorship/build_dictionary.py --sources /path/to/clones
python _96_website/build.py
python -m pytest _04_preparation/_tests/test_censorship_dictionary.py _02_generation/_tests/test_app_censorship.py _96_website/_tests/test_censor_assets.py -q
```

Review classifications, counts, licences and source changes before committing a refreshed baseline. The importer preserves the original manually curated vocabulary in `curated.json`; operator overrides remain in the database. Full preparation/generation/review and website checks are covered by their existing workflows, with new desktop/mobile manager and uninterrupted dictionary-update browser checks.

Limits: the baseline is English-focused; regional vocabulary is not exhaustive. Matching is deterministic and literal, not contextual understanding, phonetic analysis or automatic detection of every obfuscation. Ambiguous words require configurable classifications or track overrides. Audio censorship depends on the supplied word timing accuracy and masks the whole mix for the interval; no vocal separation or new audio rendering is triggered. Source ratings reflect their original datasets, not a universal severity standard.
