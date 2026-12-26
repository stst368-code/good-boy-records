# Hosted generation and shared recordings

## Review and Preparation from any device

After updating Cloud Studio, restart the paired desktop app. Its recording worker
registers its local takes in the cloud catalogue and reports its availability.
Hosted Review streams the take from an online paired copy using short-lived
private playback buffers. An archived take streams from private R2 even when
its original machine is offline. Curators share selected takes with the existing
track-scoped access controls. Ratings, flags and review revisions live in D1.

Choose **Stage for Preparation** on a local or archived take. Any paired worker
with the same source can upload it, and Studio can restore an archived original
directly. Once the source verifies, the existing Preparation and Publish workflow
can use it from any eligible render worker.

## Reconcile before migrating Dorne media

Run these on the machine with the SQLite database and original media. First
make a consistent local SQLite backup and keep the previous R2 objects intact.

```powershell
py -3 _97_app/run_gbr.py cloud-reconcile --decisions-only > reconcile-preview.json
py -3 _97_app/run_gbr.py cloud-reconcile --decisions-only --apply > reconcile-applied.json
```

The first command compares without writing. The second imports only missing
rows, never replaces an existing D1 decision, and reports conflicting identities
and edits. Resolve conflicts affecting reviews, bookmarks or publishing before
migrating. Analysis history can be reconciled separately with the full command.

Once the decisions are reconciled, verify a small migration batch before
continuing:

```powershell
py -3 _97_app/run_gbr.py cloud-archive --cloud-migrate --upload --limit 20
py -3 _97_app/run_gbr.py cloud-archive --cloud-migrate --upload
```

The migration asks D1 about each FLAC, uses verified historical rejection
timestamps, skips existing cloud audio (backfilling waveforms as needed), and
uploads the original if a reference is still within the grace period or lacks
verified generation YAML. Protected takes retain original audio. Local media is never deleted.
Run the read-only cloud audit before and after the migration:

```powershell
py -3 _97_app/run_gbr.py cloud-archive --audit-cloud > r2-audit.json
```

The audit checks actual R2 object size/existence for every D1 recording, including
metadata-only entries and exact-source aliases. Zero unavailable entries is the
cloud playback storage target; stale references must also be reconciled. It does
not download or rehash every existing object. Close the legacy desktop for the
final playback smoke test. Run only the paired hosted generation agent on Dorne
for new generations; its local files are temporary compute outputs and the cloud
queue acknowledges success only after the R2 object is verified.
Ordinary lyric alignment only uploads the timing output; Demucs-only separation
keeps both stems for editing. The scheduled cleanup retires old unused automatic
alignment stems only after confirming a timing result and no active edit,
revision, bookmark, release or processing dependency.

## Pair an existing ComfyUI GPU worker

Use a dedicated pairing code from **Workers → Pairing** for each machine or pod. Dorne discovers only its own loopback ComfyUI for hosted work; it no longer claims RunPod jobs under its name. RunPod API credentials alone do not install the GBR agent or its private R2 uploader. Run an independent paired agent on each pod; the cloud owns assignment and the agent sends heartbeat, progress, and output directly.
On a running Linux worker with the GBR checkout and ComfyUI on port 8188:

```bash
python3 _97_app/run_gbr.py cloud-connect "https://YOUR-STUDIO.workers.dev" --code YOUR-CODE
python3 _97_app/run_gbr.py cloud-generation-worker --comfy-url http://127.0.0.1:8188
```

On Windows, use `py -3` for the same commands. Start the generation worker on
the pod itself if it is to keep running when the desktop disconnects. Studio
uses the existing ComfyUI workflow, verified FLAC export and R2 upload. Jobs
remain queued while compatible workers are offline. Expired leases can be
reclaimed, and an old attempt cannot commit a second take.

In Cloud Studio, open **Generation** to save or edit a Writing input and queue
takes. Desktop Generation sends resolved production recipes to that same
queue automatically. Check or assign jobs
from **Workers → Jobs**. Studio records every completed take in private Cloud
Review and its generation ledger.

## Legacy Desktop controller

**Desktop controller:** open **Desktop** in hosted Studio to queue generation,
review recordings and control a configured local ComfyUI launcher. New
production recordings delivered by this controller go to private R2 after
rendering and verification. Worker-only playback uses authenticated byte
ranges buffered briefly in private R2 and removed after delivery. D1 holds the
commands, progress and controller presence. The desktop must be online for
worker-only playback and for this legacy queue to dispatch its jobs.
Promoted recordings retain the existing automated Preparation → D1/R2
bundle sync, after which downloaded/manual phone Preparation can work offline.

The Desktop tab retains the legacy controller for the original desktop-only
queue, review workflow and local ComfyUI launcher.

## Workers interface

Workers is a full-page tab with processing / available counts. The default shows the cloud queue and live paired workers; legacy desktop jobs can be shown separately. Offline pod identities are hidden from the working interface, not deleted from the ledger. Use Enabled and task dedication to control new cloud claims; existing attempts may finish or be cancelled. A generation cancellation fences the active lease immediately and the agent requests safe prompt cancellation on its next progress poll.
Available means online, enabled and compatible; a busy eligible worker remains
part of that total. Offline/terminated pods do not inflate available capacity.
Desktop opens All workers, Worker setup and RunPod tabs using the existing
registry, credentials and discovery. Hosted Studio lists paired recording,
generation and Preparation workers with their capabilities and current jobs.

## Verified RunPod starting point

The existing account template is `mm3rp`, ID `ukwtdfvzus`. It starts ComfyUI with
MiniMax Music 3 weights and HTTP port 8188. The RunPod GPU catalogue exposes live
stock, VRAM, cloud tier and pricing, so GPU selection can be a table in Studio.
Read template settings from RunPod when launching; do not copy stale container
arguments into GBR. Stock and prices must be refreshed immediately before start.
No pod is created or stopped by this implementation.

## Phone workflow

### Desktop controller mode

For legacy desktop-only jobs, use its existing Generation and Review
controllers. New hosted jobs should use the cloud-owned queue instead. An authenticated outbound connection can let the phone submit
generation jobs, view progress and record reviews without exposing Windows
ports. The desktop can dispatch both its local GPU and its existing RunPod
workers, receive their outputs and keep the complete source recordings locally.

D1 holds durable commands/status/review changes; acknowledge commands only after
their local action and idempotency key are recorded. If the desktop is offline,
show Waiting for controller rather than pretend that generation has started.
Reconcile the same generation IDs across desktop and cloud review views.

Mobile playback streams through the authenticated connection while the desktop
is online. Each browser request uses a bounded private R2 buffer. The controller
checks the source file identity before reading bytes. The phone can reconnect
and resume playback after the desktop returns. Queued commands remain in D1.

On promotion, reuse the desktop's existing automated Preparation work, then
upload verified audio/stems/lyrics/artwork to R2 and project state to D1. Manual
phone lyric edits and paired-machine rendering continue through the current
Preparation workflow.

**Start** uses the selected local worker's saved launcher. **Restart** checks the
worker queue and process identity before stopping the app-managed listener. Run
queued work to completion before restarting. Start ComfyUI through GBR to
register the process for future restarts.

### Remote power and unattended startup

Remote wake also needs an always-on sender on the desktop's home LAN: a router
with authenticated Wake-on-LAN support, or a separate NAS/small computer. The
Cloudflare Worker and an offline desktop agent cannot themselves send a local
Ethernet magic packet. Use a wired desktop connection and keep its mains power
connected. Check the actual router and network adapter before selecting a relay.

The user's current setup is a Plusnet Hub Two with the desktop on Wi-Fi. Do not
assume that the Hub has a remote wake sender or that this desktop can wake from
full shutdown over wireless. First inspect the actual adapter and supported
Windows power states. Wireless wake from sleep may be an option after testing;
prefer Ethernet plus an authenticated LAN relay for the shutdown/wake workflow.
The existing Klipper/Mainsail host is a possible relay only if its hardware and
continuous availability are confirmed. References:

- https://www.plus.net/help/broadband/router-user-guides/hub-two/
- https://community.intel.com/t/wake-on-wlan-from-soft-off/127932/15

For the MSI desktop, follow the manufacturer's BIOS/Windows wake setup: disable
ErP Ready, enable Resume By PCI-E/Networking Device (and onboard LAN wake where
present), enable the adapter's magic-packet wake option and disable Windows Fast
Startup. Verify waking from both sleep and full shutdown while still at home;
shutdown wake depends on firmware/adapter support, so do not promise it before
testing. References:

- https://www.msi.com/support/technical_details/MB_Wake_On_LAN
- https://learn.microsoft.com/en-us/windows/win32/power/system-power-states
- https://tailscale.com/blog/wake-on-lan-tailscale-upsnap

An installed boot-time controller task/service should reconnect without opening
a browser or requiring Windows auto-login. Reuse the paired device identity and
configured ComfyUI launcher under the correct Windows account. Its credentials,
model paths and CUDA access must be verified in that unattended session.

Expose Wake, Start/restart ComfyUI and Shut down when idle in Workers. Wake is a
bounded, authenticated command to an allowlisted relay/MAC address, not arbitrary
packet sending or public UDP port forwarding. Show Wake requested/Starting until
the desktop's own heartbeat confirms that it is online; report a timeout instead
of treating packet delivery as successful startup.

Shutdown first stops admitting new work, waits for active generation/processing
and output downloads, flushes queued review/project updates and verified uploads,
then requests a normal Windows shutdown. Surface blockers and allow cancelling
the pending shutdown. Do not force-close work or terminate paid pods as a side
effect. If local unsaved work or an OS prompt blocks shutdown, report that state.
These power controls are planned, not currently exposed by the Workers UI.

The Desktop controller still supports its existing local queue and launcher.
Hosted Generation uses the worker pairing and queue described above.

## Storage choices

D1 holds Writing revisions, generation jobs, reviews, recording locations and
object references. Private R2 holds hosted generation outputs, archives and
staged Preparation bundles. A take with only local copies streams from an
available paired file holder. Public release remains an explicit Publish action.

## Production cutover and sync repair

Generation in desktop Studio sends production batches to Cloud Studio. The
hosted queue retains the Writing snapshot and sends completed takes to private
R2 with a waveform, even if the submitting desktop disconnects. Older desktop
submission routes retain their local job tracking and deliver completed
production output to private R2. Local experiments stay out of Review.

The owner can open **Settings → Sync repair** in Cloud Studio. Each issue
explains the storage or identity evidence, offers playback and available
exact-audio assignments, and lets the owner retry private staging. On a
staged private take, the editor can repair the title, genre cluster and style
in the saved YAML without replacing the original. Other YAML fields, timed
lyrics and published records retain their normal editors.

For an already-reviewed or rejected private take with an uploaded original,
**Archive in R2** records the original losslessly by reference. It keeps the
verified audio and immutable Preparation snapshot, without copying or deleting
the audio. Bookmarked, selected, published and shared takes are protected.

Keep Dorne's local catalogue and source files until the remaining local-only
recordings, Writing inputs and unmatched history have been reconciled and
verified. D1 remains the operational catalogue and ledger. R2 holds media and
metadata objects. After deployment, restart the paired desktop so that it
reports local sync errors and can send larger Preparation transfers using the
bounded compressed format.

## Hosted generation rollout

Pair a running ComfyUI worker, close the desktop controller and submit a single
take from Cloud Studio. Check **Workers → Jobs** for the claim and **Review** for
the completed audio. Repeat with two compatible workers to verify that an expired
lease can be claimed by the other worker. Start RunPod instances through RunPod
or the desktop RunPod controls. Hosted Studio owns the submitted queue, and
paired workers claim work once they are available.

## Legacy showcase import audit

Use **Pause import** to stop after the current recording. The importer keeps its
receipts and your saved identity decisions. Published audio is excluded from
Unreviewed even when several generations point to the same recording.

Run this on a working SQLite copy to list receipts, exact PCM aliases, saved
decisions and review scores without changing the database.

```powershell
py -3 _97_app/run_gbr.py audit-legacy-import --database "current-copy.sqlite3"
```

Supply `--before` with a pre-import SQLite backup, `--cloud-snapshot` with a D1
export restored into a scratch SQLite database, and `--catalogue` with a
published catalogue JSON to compare the same recordings across snapshots.
Keep the current D1 export and original SQLite copy before applying a data
repair. Different hashes require further evidence, especially for old MP3
releases and their lossless source. Keep those recordings until the match is
confirmed.

The report also includes the import's final error, outstanding items, the saved
Preparation and release identities, and the distinct audio records eligible for
Review in SQLite. The queue list is taken before playback availability,
reviewer filters and reservations. For an incident confined to desktop Studio,
run the command against the desktop database without a D1 export.

## Preparation and website previews

Blank space in the Primary or Secondary lyric lane opens the bottom word editor
at that timestamp. Loading aligned words can add syllable parts. English uses
CMU pronunciations for stress when the spelling breaks agree. Other languages
use the available hyphenation dictionaries, with stress rules for Spanish and
Polish. Unknown pronunciations can be corrected with the existing `|` editor.

Set a release point with **Set POI here**. The website starts its gallery
preview at that point and uses the start for older releases. To add a point
to an existing release without uploading audio again, use **Save preview
point** in desktop Library or **Save website POI only** when editing the
published recording in Cloud Studio.

Job details show actual reported stage/step counts, elapsed time and a historical ETA where comparable completed jobs exist. Waiting jobs explain unavailable assignments or missing capabilities. A cloud generation agent must point to its own loopback ComfyUI; a remote proxy address would misreport device ownership.

## Cloud authoring, generation and published recordings

Writing supports version names and notes, label and artist assignments, album
position, inspiration credits, and the independent caption designer. The model
assistant is no longer an exposed desktop authoring workflow; its old records
are retained. After deploying the updated cloud package, start the updated paired
desktop once to import custom caption components, caption revisions and
published desktop lyric snapshots. Imports are additive and idempotent: a
different desktop snapshot becomes a historical revision and does not replace
the current cloud head. The desktop controller reports any rejected records.
Keep the desktop source until the history has been verified.

Generation uses always-visible lyric and caption grids with search, age, root
and source filters. Empty caption selection uses each lyric set's saved caption.
Choose song-first, caption-first, shuffle (individual takes), song age, selection,
album or filename order. These are queue submission orders; concurrent workers and
manual priorities can change completion order. All parameter combinations and
repetitions count toward the 500 pending take limit.

Updated generation workers report ComfyUI reachability, version, required nodes,
available checkpoint filenames and readiness. Processing workers report detected
audio, alignment and video runtime dependencies. These are detected capabilities,
not proof that a particular model is currently resident in GPU memory. Inventory
is timestamped and an older worker that has not reported it is marked unverified.
Rebuild/restart agents after deployment so these fields populate.

Published opens an artwork grid. Open a card to edit with the existing timeline,
using Timeline tools or Track & release below it. Retirement is a staff-only
action in Artwork & release: it removes the exact verified entry from its current
website catalogue and preserves assets, reviews and the private project. Releases
with missing publication identities or active publication work are refused.

### Original FLAC analysis and Playground comparison

After deploying the current Studio schema, Dorne can independently run a
read-only, resumable analysis of the originals already indexed by the local
catalogue (the same archive/media registry used by `cloud-archive --cloud-migrate`):

```powershell
py -3 -m pip install numpy scipy soundfile pyloudnorm Pillow
py -3 _97_app/run_gbr.py cloud-audio-analysis
```

Use `--limit 10` for a small trial. No FLAC is moved, rewritten, deleted or sent
to R2 by this command. D1 receives only versioned metrics, a compact per-second
spectral/pitch/loudness signature and bounded event data. The original file
checksum and PCM identity must match a D1 recording, even if its generation ID
was reconciled. Acknowledged analysis is skipped on subsequent runs; repeat
after migration if originals were not yet in D1. Conflicts are reported rather
than updating recording identity, review decisions, or publication flags.

New hosted generations analyse the verified FLAC on the generating worker.
Older workers and interrupted imports can be recovered by the bounded periodic
cloud queue when an original is in R2. Updated processing workers analyse
before retiring any unmeasured cloud FLAC during Opus conversion. Restart
existing workers after updating their dependencies and use the rebuilt worker
image on new pods. Archived local originals remain available for the backfill.
No measurements are invented for audio which no longer exists.

Playground compares selected tracks against the chosen baseline at shared
absolute playback times, not rescaled positions. Amber/red areas represent
estimated differences in one-second loudness, spectral energy and chroma;
hatching identifies different lengths. Purple markers identify independent
analysis events. The adjustable overlay uses waveform envelopes when a full
signature is missing. It is a sound-similarity aid, not sample-accurate
subtraction or an automatic quality rating.
