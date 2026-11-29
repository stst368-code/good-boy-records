# Mobile Studio and lyric presentation

## Open Studio on a phone or tablet

Start GBR with `Start-Mobile-Windows.bat` and open the host's LAN link from
Settings → Phone access. Sign in with the existing password or access code.
Listening and review use the existing login.

For Writing, Generation, Preparation, Video and Publish, open Settings → Studio
device access **on the host**, create a pairing code, then enter it in Settings
on the signed-in phone. The code works once and expires after ten minutes.
Device access lasts thirty days; the normal login still expires after seven.
Changing the password, signing out, disconnecting this device, or revoking all
Studio devices removes access. Pairing survives a server restart. Folder, cache
and host maintenance settings remain on the host.

All screen sizes use the same stage and section navigation. Swipe the tab rows
when they do not fit. Forms, dialogs and workbench panels reflow without removing
editing controls. Landscape phones can scroll the header away. Controls have
larger touch targets, text inputs avoid mobile focus zoom, and safe areas are
reserved around the player and dialogs.

In Preparation, **Touch tool** chooses move/edit, pan, range selection or additive
word selection. Pinch the timeline to zoom. Use ±50 ms to nudge selected words,
Edit word to type, and Selection ↓ for the inspector. Editing tools expands the
music gestures. Sound clips can be added at the playhead without dragging.
Video zones support touch drawing/movement and exact numeric crop coordinates.
Canvas rendering stops while paused or hidden; background polling pauses on
hidden pages and Preparation polls less often on touch devices. Video elements
load metadata before composition requires their frames.

## Display lines and backing vocals

The alignment timeline has a marker bar above each display line. Click a bar to
select that block. In the Selection inspector:

- **New line before selection** inserts a display refresh before its first word.
- **Join with previous line** removes that boundary.
- **Selection as one line** creates boundaries around consecutive selected words.
- **Backing vocals · italic** applies or removes that marker from every selected
  word. Extend a vocal region by selecting additional words and applying it.

Parenthesised source vocals start as backing vocals. The marker can override
that interpretation without editing the words themselves. Source line IDs and
supplied word order stay intact; display boundaries are separate annotations.
Markers follow words through repeats, cuts and record gestures, save in song
versions, and export to public timed lyrics and burned-in video captions.

Drag normally to push colliding neighbours. Hold **Ctrl** while dragging a word
to shorten the neighbour it touches instead. The neighbour's opposite edge stays
fixed. Movement stops before a neighbour becomes shorter than 20 ms (or its
original duration if already shorter). Ctrl-click still adds/removes selection;
Shift-click selects a range. Undo covers both timing and presentation markers.

The public player and burned-in video captions fade the displayed words during timed gaps, retaining the
previous line until the next word starts. Gaps up to one second reach full
transparency with 2% remaining; gaps of two seconds or more do so with 10%
remaining. Intermediate gaps interpolate that allowance. Seeking recomputes the
same state immediately. After the final word, the remaining line fades away promptly. There is no current-word highlight during a blank.
Redeploy the website build to apply its new player script.

## Caption sampling and history

Generation → Setup has **Caption groups per track** and **Caption sets per
group**. Five groups and two sets produce up to ten different prompts per track,
before parameter combinations and repetitions. Groups are the selected caption
root clusters. Each selected group and each caption within it are sampled without
replacement. Smaller pools use every available item rather than rejecting the
batch. Tracks with no eligible song-linked captions are listed as skipped and do
not prevent the other tracks from queuing. A mix with no compatible partner uses
the original caption instead of failing.

Separate history filters apply to root groups and caption sets: all, no recorded
generations, bottom 30%, middle 30–70%, and above 70%. Percentiles use each
recording's latest overall review among reviewed recordings; ties share their
midpoint rank. Set/root summaries average those recording ranks. Roots pool
recordings directly, so small caption sets do not outweigh larger ones.
Unreviewed generations count as used but have no rating band. Provenance links,
exact legacy template IDs and exact caption text identify sets; known legacy
root names contribute to root history even when the exact set is unavailable.
Metadata aliases of one recording count once. Queued or cancelled requests with
no recorded audio do not make a caption used.

## Writing and Library

Writing's lyric fields have an optional Insert tags panel: section tags, ten
language markers, and a backing-vocal wrapper. Buttons insert at the cursor or
replace the selection; language buttons also update the language list. The panel
is beside the text on desktop and collapses above it on a phone.

Room changes reuse completed showcase bundles. If a committed legacy move has
changed source files left behind, publication retains them as pending cleanup
and continues using its verified destination. It never deletes changed sources.
After updating, retry a failed room change from Library; an unfinished journal
resumes without creating another recording or re-encoding its release audio.
