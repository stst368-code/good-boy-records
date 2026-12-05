# Correct lyrics on the song timeline

**Follow** keeps the playhead in the zoomed view during playback. Switch it off
to inspect another part of the song. The readable word strip below the lanes
shows full words even when their timing blocks are only a few pixels wide.

The studio uses the full window width with navigation along the top. Writing
contains Lyrics, Captions and YAML editor; Generation contains Setup, Running,
Completed, Failed and Quick lab; Library contains Review, Reviewed and Published.

The lyrics sit in a narrow left rail beside the taller timeline. Find a line
there or follow the current word during playback; timing-only edits preserve
the rail's nodes and scroll position. On narrow screens the rail sits above the
timeline. The full-width fine-tuning panel below the timeline shows timing,
selection, emphasis and censorship together, without disclosures or a small
internal scrolling inspector.

The centered preview above the timeline uses the **same renderer, stylesheet,
typography, responsive dimensions, fading, punctuation and word-part highlighting**
as the public website. It previews the current arrangement, including unsaved
lyric edits. The Lead and Backing checkboxes at the left edge of the timeline
hide only the corresponding preview row. They do not alter vocals, timings,
approval, exported lyrics or rendered audio. The preview's Text censor selector
shows None, Profanity or Corporate using the current shared dictionary.

Lead and Backing have independent lyric lanes. Parenthesised words default to
Backing, and the inspector can override the lane for selected words. Timing
collisions push neighbours in the same lane. The one-time startup backfill
reuses existing saved positions, including approved files. See the
[vocal lanes guide](../_97_app/STUDIO_VOCALS.md) for its report, recording names,
live censoring and Finish & publish.

## Navigate and listen

- Drag the ruler, waveform or empty timeline space left/right to pan. Panning
  switches Follow off so playback does not immediately move the view back.
- Roll the mouse wheel to zoom in/out around the time under the cursor.
- Zoom buttons centre on the selected word while paused.
- Shift-drag selects a time range; in the lyric lane it also selects its words.
- Speed includes **0.25×** for precise correction, as well as 0.5×, 0.75× and 1×.

## Direct editing

- Double-click a word: its end moves to the next timed word's start, and an
  inline text box opens. Type the replacement, then Enter or click elsewhere to
  commit and close it. Escape discards text changes. The timing change can be
  undone separately.
- Double-click empty space in the lyric lane to insert words there. You can
  paste a phrase; its words share the available interval. **Words at playhead**
  and Enter on the focused timeline also open the text editor.
- All changes stay in the song version and local draft. The source audio and
  original writing YAML are preserved. Imported words follow cuts and repeats
  in the same way as original words.

## Select, nudge and repair a section

Ctrl-click (Command-click on macOS) adds or removes a word. Shift-click a second
word to select the timed words between it and the first. Selection works in the
timeline, readable word strip and full lyric text.

With the timeline focused:

- Left/Right moves the selected words by 0.05 seconds; Shift uses 0.25 seconds.
- Alt + Left/Right changes the selected words' length.
- Space pauses playback and selects the previous word during the first 20% of
  the current word; otherwise it selects the current word. Space again plays.
  Spaces typed inside text fields remain ordinary text.

The selection inspector has **Lay selected end to end** and a shared length
control. Resizing one selected word's edge gives every selected word the same
length. Group moves stop at the source audio boundaries.

Word blocks use taller lanes, larger lettering and visible left/right grips.
Drag the body to move a word, or a grip to resize it. Short-duration words
retain their real width; zoom in or use the readable word strip to select them.

Hold **Ctrl** (Command on macOS) while moving or resizing to snap a word edge
to a nearby waveform attack or quiet boundary. A teal guide shows the boundary
actually reached; release the modifier to return to free dragging. Body moves
can snap either end and preserve word length and selected-group spacing.
Ordinary collision pushing and audio limits still apply. **Alt-drag** a word
body to trim its neighbour instead of pushing it; Ctrl-click still selects.

Snapping uses a cached 10 ms energy envelope for typical song lengths, computed
with the waveform in one decode pass. Very long recordings use a bounded,
coarser envelope. No model, stem separation or playback-time request is needed.
The boundaries describe the current source mix, including drums and other
instruments; they suggest positions rather than identify vocal syllables.
Without a nearby boundary, or while the waveform is loading, dragging stays
free. Edits in normal music sections use source time correctly after cuts,
inserted silence and repeats.

The supplied lyric order stays fixed. Moving or extending a word into its next
neighbour pushes that neighbour right by exactly the overlap, cascading only
when another word is contacted. Moving a word left similarly pushes earlier
words left. Following words stay where they are unless selected or contacted.
Pushed neighbours keep their lengths; moves and group lengths stop at the audio
boundaries. Undo restores the whole edit, including pushed neighbours.

Moving or resizing words checks their timings. **Checked by me** makes those
timings fixed anchors during alignment/refinement. Uncheck them if a new pass
should change them. Mark unsung words **Not sung** rather than deleting source
tokens, so earlier versions remain recoverable.

## Add lyrics to the global censor book

Select a word or consecutive words in one vocal lane, then use **Add as
Profanity** or **Add as Corporate** in the selection inspector. The complete
selection is saved as one lowercase phrase. Profanity applies in both censored
modes; Corporate applies only in Corporate mode. The existing shared dictionary
updates immediately across Studio songs, without changing timing, emphasis or
lyric approval. Reclassifying an existing term updates its mode and preserves
its notes and source metadata. Disjoint selections cannot create accidental
phrases.

Automatic / Always / Never remains a per-track override. Use the dictionary
manager's **Publish dictionary to site** to update existing published songs;
no alignment or audio regeneration is required.

## Highlight part of a word

Select the word, open **Highlight parts / emphasis**, and enter its exact
spelling separated by pipes, e.g. `b|uil|t`. Set the parts, then adjust their
relative shares. Shares `1, 8, 1` spend 80% of the word's time on `uil`.

Parts keep their proportions when the word is resized. Saving annotations can
reuse an existing master; republish the updated lyric data to send the part
timings to the public player. The website animates each part without changing
the spelling of the word.

Every split word has a segmented highlight bar inside its timeline block. Drag
a teal divider left/right to change the boundary between its two adjacent
parts. It cannot cross the next divider or move the word's start/end. Hold Ctrl
to snap the divider to the waveform, just as for a word edge. Undo restores the
complete gesture; saving preserves the normalized part proportions and the
exact spelling. Numeric shares remain available in the always-open panel.

## Multiple languages

Writing's Song base and assistant drafts accept comma-separated language codes,
e.g. `en, ro, de`. The first is the default. Add inline markers to switch the
language for all subsequent words, including across lines:

```text
[verse]
{en} a house full of stories
{ro} o casă plină de povești
{en} another chapter begins
```

Markers stay in writing/provenance but are removed before MiniMax/ComfyUI sees
the lyrics. Existing unmarked generation text is passed through unchanged.
Preparation also lets you set the language of selected words and enter markers
when inserting a phrase.

The controller accepts up to 64 languages, with no two-language or ten-language
limit. Alignment uses the language-specific models available in the installed
WhisperX version, loading one at a time. An unsupported language produces a
visible warning while other languages can complete. Japanese/Chinese character
results are mapped back to the supplied tokens.

## Refinement after corrections

Correct a few anchor words around the troublesome section, leave them checked,
then choose **Refine around corrections**. The current lyric version is saved
and used as the exact transcript. The pass aligns unchecked words in bounded
windows between checked anchors and language changes.

Existing verified vocal stems are reused, locally or on a paired preparation
PC; this skips separation and Whisper transcription when those stems are
available. The original alignment also gets a known-text pass for missing or
uncertain words.

Automatic results never replace edits made after the pass was submitted.
Refinement is an alignment aid, not a guarantee: unsung text, overlapping
vocals, long musical gaps and extreme delivery can still need manual correction.
No model weights are trained from your edits.
