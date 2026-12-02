# Vocal lanes and Studio catalogue tools

Pull the current main branch and restart GBR. Reload the app and public player
after the updated website build has finished.

## Lead and backing vocals

Preparation has separate **Lead** and **Backing** lyric lanes on the same clock.
Parenthesised phrases, including phrases across several words, default to Backing.
Section tags such as [verse] and [chorus] remain section markers.
Select a word or group and use **Backing vocals** in the inspector to override
its lane. The two lanes can overlap; collision pushing stays within each lane.

The public player displays both lanes independently. Each lane keeps its own
word and part highlighting. Gaps shorter than one second do not fade.

## Existing saved timings

On the first startup after this update, an annotation-only backfill runs in the
background. **Activity** reports its result. It updates existing project recipes
and alignment/edit timing JSON, including approved versions. Word IDs, text,
start/end positions and approval decisions stay unchanged. No separation,
transcription, audio render or model download runs.

Changed timing JSON is written to a new file. Original JSON is retained and
previous database values are recorded under
_97_app/_runtime/migrations/vocal-lanes-v1/. Missing or checksum-mismatched
files are left intact and reported, rather than being replaced with estimates.
The public player also recognises backing markers in older timing sidecars.

To inspect the batch manually, with GBR closed:

    py -3.12 _97_app/run_gbr.py backfill-vocals --dry-run --repeat

After restoring a missing timing file, retry the batch:

    py -3.12 _97_app/run_gbr.py backfill-vocals --repeat

Use --database PATH for a non-default shared database. The automatic batch uses
the database selected by the running app.

## Live censor switch

The public player's left control panel has a **CENSOR** switch; phones have a
matching button. It remembers the choice on that browser. Flagged lyric letters
become # characters. During the corresponding timed word, the player mutes the
mix and overlays a soft beep. Switching it changes live gains: playback continues
without a reload, seek or restart. Original audio files are untouched.

The initial exact-word list is _gbr_censor_words.json at the repository root.
Add inflections explicitly; innocent substring matches are avoided. The website
build copies this list into its public script. In Preparation, select a word or
group and choose **Automatic**, **Always censor**, or **Allow – not offensive in
context**. Save/approve the lyric annotation and publish it to update that
recording's public timing data. Context decisions belong to that recording.

The initial list is English and is editable. This is timed masking, not an
offensive-content classifier: missing words and inaccurate timings still need
correction. Old tracks without timed sidecars use the player's estimated lyric
positions, so precise audio censoring requires publishing verified timings.

## Recording names and publishing

The **Recording display name** field in Preparation and Published Library names
one recording. Its song ID, variant ID, source YAML and family grouping remain
linked. A published rename updates catalogue metadata without re-uploading
audio. Clear a Preparation name to use its original title.

Choose the destination in **Artwork & release**, then **Finish & publish**.
GBR prepares and publishes in the background. The top-level Publish tab is
replaced by **Activity**, next to Settings. Activity shows generation group
counts, alignment/render/publication work, start/finish times and errors.
Failed supported tasks have Retry; failed unpublished releases can return
to Preparation. Existing Publish deep links remain available.

## Writing and grouped catalogues

**Browse songs & variants** opens a searchable table in Writing. Generation uses
the same parent/variant layout. Expand one song or a page of songs; parent
checkboxes select its shown variants, with partial selections indicated.
Tables support column sorting and paging. Shift-click or drag across visible
Generation variant rows for a range selection.

Published Library groups recordings by the original song even after a recording
is renamed. Expand a song to play or manage its individual recordings.

The Writing editor provides find/replace, upper/lower/title case for selected
text, repeat selection, backing-vocal wrapping, whitespace cleanup, section
shortcuts, word/line counts and browser spelling. Ctrl+F and Ctrl+H open its
find panel. Browser spelling dictionaries depend on the installed browser.
Saving keeps the chosen capitalisation and creates a new variant.

## Generation values and captions

Enter values directly instead of choosing a separate list/range mode:

| Input | Values |
| --- | --- |
| 1.7 | 1.7 |
| 1.6,1.7 | 1.6 and 1.7 |
| 1.5-1.8 | 1.5, 1.6, 1.7, 1.8 |
| 30-50,5 | 30, 35, 40, 45, 50 |
| 1.50-1.80,0.05 | 1.50, 1.55, …, 1.80 |

Blank keeps the saved song/worker setting. Decimal ranges default to the
precision typed in their endpoints; integer ranges default to steps of one.
Use an explicit step when precision would be ambiguous. Seeds retain exact
unsigned 64-bit values. Check the batch to see the expanded combinations.

Caption choices are **Saved in song**, **Selected caption sets**, and
**Mix selected sections**. The root/set table highlights what is included,
supports whole-root or individual-set selection, and previews a set on click.
History filters help choose used, unused or reviewed material.
Arrangement tools live in the Sounds tray; light cues live in the Lyrics tray.
