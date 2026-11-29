# Preparation → Video

Video is a local studio for animating small, non-overlapping areas of an album
cover, then compositing them onto the original artwork at 1920 × 1080. A square
cover fits the frame with black sidebars, matching the reference video.

The recording must be approved for distribution, have checked and approved
lyric timings for the exact selected audio, and have attached artwork selected
under **Artwork & release**. If a saved song arrangement exists, render and
select its latest master first. Video never publishes a release.

## Generate and review

1. Start desktop ComfyUI and select its existing worker in Video. Worker URLs
   are configured in GBR Settings. This feature uses desktop/LAN ComfyUI workers,
   without starting or billing a RunPod instance.
2. Draw crop rectangles, or click for an approximately 350 × 350 square. Select
   and drag a rectangle to move it; drag its lower right corner to resize. The
   numeric X/Y/width/height controls use original artwork pixels. Touching edges
   are allowed; overlapping areas are rejected.
3. Give every zone a positive prompt and choose 5–20 seconds. Save, then generate
   one zone or all pending zones. Seeds are saved and can be reused.
4. Review each result. **Reject → review prompt** keeps that zone pending and
   removes its timeline placements. Edit the prompt or explicitly choose
   **Queue reviewed prompt** for another attempt. Bulk generation skips rejected
   prompts. Approve each remaining zone or delete it before exporting.

**Import existing clip** accepts WebM/MP4 clips from previous experiments. They
follow the same review and editing steps. Imported files are converted to WebM.

The bundled `_workflows/albumcoveranimator2.json` is Simon's supplied API graph.
The compiler retains the Wan 2.2 high/low-noise FP8 models, corresponding four-step
Lightx2v LoRAs, UMT5 encoder, VAE, sampler and negative prompt. It replaces the
folder dataset and UI previews with one uploaded PNG and a literal positive
prompt. Each zone is generated separately with batch size one. Required node
classes and model choices are checked against the selected worker.

Wan dimensions are rounded to multiples of 16, and frame counts to 4n+1 at
16 fps. Thus a generated file may exceed its requested duration by less than
one quarter second. The source crop rectangle stays exact; the compositor maps
the resulting frames back to that rectangle.

## Edit and arrange

- Trim the clip's start/end, or set its native player playhead as either boundary.
  With **Forward → reverse → start**, the trim end is the turning point. Start
  and end freeze durations are part of each reusable cycle.
- **Hold first / last frame between placements** replaces the zone with the
  generated boundary frame before, between and after its animations. Turn this
  off to show the original artwork outside placements; **Blend in/out** then
  fades the overlay into that artwork.
- Remove edge artifacts with left/right/top/bottom insets. These are original
  crop pixels: trimming 10 px from the left also moves the overlay's left edge
  by 10 px, preserving the position of everything that remains. Feather and
  opacity soften the joins; brightness, contrast and saturation match the cover.
- Add an approved clip at the playhead, double-click its timeline lane, or
  **Repeat across song**. Drag placements, Shift-drag to duplicate, and edit
  exact starts, repeat counts and gaps. Different zones can animate together;
  two placements for the same zone cannot overlap. Delete removes a placement;
  deleting a zone also removes its placements. Undo/redo covers video edits.
- Switch to **Composition preview** and play/scrub with the song. The browser
  preview is an interactive approximation; **Render 10s from playhead** checks
  the actual FFmpeg output, including installed-font rendering and colour.

Captions show phrases in warm GBR colours with either the active word/word part
highlighted or a progressive fill. Saved fractional highlight parts are retained.
Choose font, colours, size, phrase length and optional background. Click the
composition preview to position text, or set X/Y as percentages of the full
1080p frame. Original lyric text and timings are not rewritten.

## Save and export

**Save video project** creates an immutable revision in the existing shared
processing ledger. Unsaved browser drafts are recovered for that recording when
their saved parent revision still matches. Generation and rendering freeze their
inputs, and stale saves are rejected. Changing a crop, prompt, duration, seed or
artwork invalidates its clip approval; editing its trim/colour preserves approval.

After every remaining zone is approved, download original WebMs, export an edited
cycle as WebM, or render the full song to MP4 (H.264 video, AAC audio). Use
**Download project / crop map** for the original pixel coordinates, clip edits,
timeline placements, caption settings and frozen source identities.

Completed media lives in the recording bundle's `_video` directory and is
registered in `generation_artifacts`. Files travel with the normal bundle/archive
operations. FFmpeg intermediates are removed after the job; originals remain
untouched. FFmpeg/FFprobe must be on PATH, with libx264, libvpx-vp9, FFV1 and
libass support. System fonts are used, with FFmpeg's normal fallback if a chosen
font is unavailable on the rendering PC.

Queue status includes start/finish times and render progress. **Reconnect queue**
recovers interrupted jobs; saved ComfyUI prompt IDs are reused. An uncertain
submission is searched by its GBR task ID rather than submitted twice. Cancelling
stops this local task without sending ComfyUI's global interrupt; an already
submitted prompt can finish on that worker. A deleted zone's result is never
automatically assigned to another zone.

Generation shares GBR's existing ComfyUI controller lock. On a loopback desktop
worker it waits for active local GPU processing, and automatic lyric alignment
waits while a video clip holds that controller. ComfyUI still manages execution
of prompts submitted by its own UI or other clients.

## Checks

```bash
python -m pytest -q _04_preparation/_tests/test_video.py
python _04_preparation/_tests/ui_video.py --browser /path/to/chrome
```

The backend checks cover prerequisite gates, crop collisions, exact source
coordinates, invalid inputs, clip reviews and approval invalidation, repeat
collisions, word-part captions, actual FFmpeg MP4/WebM output and ComfyUI recovery
without duplicate submission. The browser check covers crop drawing, imported
clip review, edits, timeline repetition, caption placement, rendering and reload.
