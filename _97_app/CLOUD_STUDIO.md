# Cloud Studio

D1 holds metadata, saved timeline versions and task leases. Private R2 holds the
existing exported payloads plus verified audio, stems, artwork and clips. The
hosted app reuses Studio's timeline and validators. Phones use the installed web
app; they do not need a repository clone or an R2 key.

Paired workers run audio renders, CPU alignment and video exports. ComfyUI music
workers claim hosted generation jobs and deliver their completed takes directly to
private R2. A worker can run inside an existing RunPod with its own pairing.

## First deployment after the completed D1 import

Keep GBR closed during the initial connection/sync. Keep `gbr.sqlite3`, its
backup and `_98_database/_payloads`. Do not import the SQL again.

From PowerShell:

```powershell
git -C E:\good-boy-records pull --ff-only origin main
Set-Location E:\good-boy-records
py -3 _97_app/run_gbr.py cloud-deploy
```

This builds the app, installs the pinned Workers toolchain, adds coordination
tables to the existing `gbr-studio` D1 database, and deploys `gbr-studio` using
the existing Wrangler login. It binds the existing private `gbr-studio-data`
and public `good-boy-records` buckets. It never reimports or deletes recordings.
The deployment package is checked locally first. Choose a Studio password at
the hidden prompt after that check; no credentials belong in Git.
The API rejects requests until both sign-in secrets are configured.

On Windows, temporary deployment files and their Python tool cache are placed
under `%LOCALAPPDATA%\GoodBoyRecords\cloud-deploy`. This avoids Pyodide's
cross-drive path failures when the repository is on `E:` and the normal tool
cache is on `C:`. The recording database and media stay in their existing
locations. Windows packaging reuses Cloudflare's pinned dependency resolver and
installs its locked WebAssembly wheels directly into the vendor folder, avoiding
the SDK's broken temporary Python virtualenv. A failed packaging attempt can be
retried with the same command.
`cloud-deploy --dry-run` runs the real package check without changing D1, R2,
the deployed app or its sign-in secrets.

Open the HTTPS `workers.dev` URL printed by deployment. Sign in, open Workers,
and create a ten-minute pairing code. Pair the desktop:

```powershell
py -3 _97_app/run_gbr.py cloud-connect "https://YOUR-STUDIO.workers.dev" --code 123456 --render
py -3 _97_app/run_gbr.py cloud-sync
```

Use the actual URL and new code. Pairing keys stay in the ignored local runtime
folder. The first sync uploads ready, distribution-flagged, reviewed recordings
and their required media. It verifies checksums and does not move/delete files.
It normally waits for pending automatic alignment to finish. `cloud-sync
--include-waiting` explicitly makes unfinished recordings available as well.

The previously uploaded 15,920 database payloads are separate from working audio:
their verification does **not** mean the Preparation audio/stems were uploaded.
Initial media sync must finish before travelling.

Start GBR normally after connection. Preparation uses the hosted APIs. Its
background bridge uploads new ready recordings and caches remote project edits.
Desktop Studio keeps serving its SQLite-backed workflows during the migration.
Hosted Review saves ratings to D1, and hosted Writing inputs have independent
revisions. The paired recording worker advertises originals that are still on disk.

## Updating an existing deployment

Git pushes update the repository and run checks. They do not currently deploy
the hosted Worker. From the desktop with the existing Wrangler login, run:

```powershell
git -C E:\good-boy-records pull --ff-only origin main
Set-Location E:\good-boy-records
py -3 _97_app/run_gbr.py cloud-deploy --update
```

This checks the package, applies additive coordination schema updates and
deploys the UI/API together. It preserves the existing Studio password,
sessions, device pairing keys, D1 records and R2 media. Do not run the D1 import
or pair machines again. `--update --dry-run` checks the package only.

Refresh the hosted app after deployment. Installed apps receive a versioned
offline shell; close and reopen all Studio tabs/windows to activate a waiting
service worker. Downloaded recordings and queued timeline edits are retained.
Keep the local desktop app up to date with the same pull; restart its process
to load Python changes. No GitHub-to-Cloudflare deployment token is configured.

## Production verification after an update

Once the update succeeds, use the existing paired workstation and verify the
following before importing or rewriting any historical data:

1. Settings → Performance: inspect D1 request counts, statements, rows
   read/written and latency while opening Library, Releases and Research.
2. Research: check the historical cache state and recording coverage. Resume
   only if paused; do not publish a partial public research snapshot.
3. Writing: run the official caption provenance audit against the live
   catalogue. Unknown or missing sources must be Custom, not Official.
4. Workers and Scheduler: confirm Dorne and intended RunPods report online,
   compatible capabilities and current jobs. Watch an intended generation
   finish and verify its recording appears in Review. Do not start a new GPU
   pod or deliberately interrupt a real render just to test recovery.
5. For a downloaded recording, open Releases offline, search for the generation
   ID, reopen it, then reconnect. Check that edits and current master survive.

If historical identity/review/publishing records are still missing, generate
a read-only comparison on the workstation before deciding to import:

```powershell
py -3 _97_app/run_gbr.py cloud-reconcile --decisions-only --report reconcile-preview.json
```

The default reconciliation command reads local SQLite and the existing D1
ledger; it does not apply changes to D1 or upload media. Review the report
before using any apply or archive operation. The report can contain private
recording identifiers and should not be committed.

## Laptop and mobile editing

Sign in as **Simon** using the existing Studio password. To set up **Alex**, use
**Settings → Create Alex setup code**, then enter the code and a new password in
**Set up Alex** on the sign-in screen. The code expires after 15 minutes and Alex
has the same Studio access with a separate review identity.

Open **Desktop** while GBR is running on the paired PC. The phone can queue
catalogue tracks, stream a review take and submit ratings and flags to the PC.
A publishing flag uses the desktop's existing Preparation and sync workflows.
Local ComfyUI start and restart controls use the worker's saved launcher.

**Capture** imports bookmarked takes by song, including `good-boy-records`.
Queue vocal separation, audition and trim the proposed lines, then approve the
clips to send to DJ Kristoff. Each clip retains the original generation and
genre. The public player takes approved clips from the soundbite catalogue.

Open the same HTTPS Studio URL and sign in. On Android/desktop Chrome choose
Install app; on iOS use Share → Add to Home Screen. Preparation and Published
open the existing editor, including artwork, sound imports, effects, lyric
lanes, emphasis, censorship overrides, versions and video tools.

On phones, Lyrics opens a single display line and its waveform with large word
buttons. Use Previous/Next or All lines to navigate, tap a word to edit timing,
and use Play line to rehear that line. Lead/backing preview switches remain on
the shared timeline. Full timeline exposes the whole arrangement and all lanes.
Play/pause, back two seconds, playback speed and Save version stay fixed at the
bottom in both views, including while scrolling through word controls.
Desktop retains the full workspace.

Follow sits beside Play/pause and moves the zoomed view with playback. Drag the
music waveform to audition forward/backward at the speed of the drag; release
to stop at that exact playhead position. Empty lanes still pan the view, and
Shift-drag still selects a range. Alt-click music opens its section controls.
Double-tap a lyric to fit its end to the stopped playhead, capped at the next
word in the same vocal lane, and edit its spelling. If the playhead is before
that word, the next word's start is used. The emphasis separator button inserts
`|` at the text cursor; Set parts applies the split.

“Download for offline” saves the chosen recording's media and data on that
device. Open the recording online once before leaving. Timeline edits are
retained locally and queued for sync after reconnection. A conflicting remote
save is never silently overwritten; keep the offline draft and review the newer
version. Render requests require connectivity. Global dictionary/video edits
currently require connectivity; offline outbox support covers song timelines.
Signing out removes downloaded private cache data, but preserves pending edits.

For a flight: download each recording on the device you will take and wait for
the completion message. Playback, manual lyric timing/emphasis, per-track censor
overrides and timeline edits work in airplane mode. Press Save version to queue
an offline save; reconnecting syncs it automatically, subject to the conflict
check above. Automatic alignment, new renders, publishing, global dictionary
changes and new uploads require connectivity.

The public showcase is not a directory listing. A private sync never adds a
recording to any public catalogue. Only Finish & publish (or an explicit update
of a published recording) copies approved web assets into the public bucket and
changes the relevant room's catalogue.

## Processing choices

The Workers button beside Activity shows processing / online eligible machines.
Desktop Studio opens All workers, Worker setup and RunPod tabs. Hosted Studio's
worker list includes paired recording, generation and processing capabilities.
[Hosted generation and shared recordings](CLOUD_GENERATION.md) covers pairing a
running ComfyUI pod and using the hosted queue.

The render dialog reports paired machines, measured free memory/disk, battery
state and a rough CPU encode estimate. Streaming audio does not require a GPU.
The estimate comes from a short local FFmpeg benchmark; complicated effects or
video can take longer. Insufficient hard resources prevent pickup. Low available
memory, slower-than-playback encoding and battery operation require an explicit
low-power override before automatic pickup.

- **Automatic pickup:** waits for a suitable online paired machine.
- **Manual start:** stays deferred even when a suitable machine comes online.
- **Cancel:** removes the request without changing the saved project.

Automatic pickup reserves detected GPUs for diffusion and ranks eligible idle
workers according to the job. CPU audio renders use the FFmpeg benchmark, while
alignment also considers CPU cores and memory. The Windows work PC can opt in to
last-resort pickup with `--fallback-only`. It remains eligible when normal
workers are offline, occupied or unable to take a request. Worker timing history
records queue wait and run time per worker and hardware configuration. Open
**Workers → Download processing times** to export the private summary.

Activity shows start/finish times, real processing stages and FFmpeg progress.
No machine online means “waiting”, never “running”. A stopped machine's lease
expires after two minutes and eligible automatic work becomes available again.
Only one native processor may own a request; old leases cannot commit results.
Renders are tied to immutable saved versions. New edits cannot acquire an older
render as their current master. Lyric/light-only changes reuse unchanged audio.

The desktop checkbox in Settings controls pickup while GBR is open. A machine
can instead run only the processor, without a database copy:

```powershell
py -3 _97_app/run_gbr.py cloud-worker
```

**Workers** shows generation and processing capabilities, active work and jobs
assigned to each machine. In **Jobs**, drag a queued job onto a compatible worker
or use the assignment menu. Choose **Automatic pickup** to release an assignment.
Priority affects cloud pickup and the order of pending generations within each
batch. Running jobs keep their worker. A queued generation can be targeted to a
worker checked for its frozen workflow, and hard resource limits still apply to
explicit processing assignments. Hosted batches keep their queue in D1.

CPU alignment additionally needs the existing processing model environment:

```powershell
py -3 _97_app/run_gbr.py cloud-worker --alignment
```

Cloud-queued alignment uses the CPU so it can coexist with desktop diffusion.
No model environment or weights are installed automatically by this command.
On a CPU-only spare machine, first run `setup-processing --cpu`, then run
`cloud-worker --alignment --fallback-only`. A connected desktop's Library
includes Cloud Studio publications. Open one to edit its saved timeline and
keep its existing website destination.
For crop animation on an already running local ComfyUI instance:

```powershell
py -3 _97_app/run_gbr.py cloud-worker --alignment --comfy-url http://127.0.0.1:8189
```

The same existing Wan workflow and compositor are reused. The supplied ComfyUI
address must be loopback; no pod or cloud compute is created. With that processor
offline, new animation requests stay queued. Imported video and final exports
use available paired CPU processors.

## Verification and rollback

`cloud-build` builds files only; it does not contact Cloudflare or open SQLite.
Backend tests include real native FFmpeg renders, annotation-only audio reuse,
video preview, manual deferral, stale leases, private media ranges, source
identity, revision conflicts and explicit public publication. Browser CI runs
the actual hosted shell at desktop and mobile widths and tests offline recovery.

The deployment must still pass a live sign-in/media/save check on the actual
Cloudflare account before treating it as the only working copy. The original
SQLite database, payload store, source media and repair backup are retained.
Cloud project edits and registered media are immutable. No cleanup or history
rewrite is part of connection, sync or deployment.

## Standalone paired worker (Windows)

Close the desktop Studio UI before starting the standalone agent on a machine
already paired to Cloud Studio. It reuses that pairing and does not need a local
catalogue database, browser, or RunPod API key. It detects ComfyUI on loopback
ports 8188/8000 unless a different local endpoint is configured. Keep ComfyUI
running separately; the agent does not launch or install models for it.

From the repository:

```powershell
py -3 _97_app/run_gbr.py cloud-agent install
py -3 _97_app/run_gbr.py cloud-agent start
py -3 _97_app/run_gbr.py cloud-agent status
```

The installation registers a current-user Windows Scheduled Task at logon,
with automatic restart on failure; it is not an elevated Windows system
service and does not require storing a password. It logs to
`_97_app/_runtime/cloud-agent.log`. Use `cloud-agent stop` to stop it,
`cloud-agent uninstall` to remove the task and restore desktop-worker mode,
or `cloud-agent run` to run in a foreground terminal (Ctrl+C to stop).
On Linux, run the foreground command under the existing service manager.
Dedicated RunPod credentials continue to use the existing music-only startup
template, not this general-purpose agent.

Under Workers → Configure agent, set music, processing, alignment, fallback
only, and the local ComfyUI URL. The agent polls these settings before accepting
new jobs. Existing jobs are not cancelled when a switch changes. Existing
per-worker dispatch policies continue to apply. Only use one agent per paired
installation; close the old desktop worker first.

## Research

The Research workspace reads the D1 ledger directly. It includes recording-level
deduplication, latest reviewer metrics, date/root/status filtering, sampler and
scheduler comparisons, hardware, timed/priced coverage, caption vocabulary
associations and song lineage. Prices are based on complete recorded USD timing
spans; unpriced jobs are unknown rather than free. Comfy execution timings are
distinguished from measured end-to-end execution times.

An owner can explicitly publish the full public research snapshot. The
projection does not include raw lyrics/captions, private paths, worker addresses
or hidden releases; publishing uses an immutable content hash and conditional
pointer update. It will refuse to replace a larger previous snapshot without
explicit confirmation. Legacy history must be reconciled to D1 for complete
coverage; the new research workspace does not migrate missing records or audio.

### One-time recording identity repair

After deploying the current Studio, run from the paired desktop repository:

```powershell
py -3 _97_app/run_gbr.py cloud-repair-identities --report identity-repair-preview.json
py -3 _97_app/run_gbr.py cloud-repair-identities --report identity-repair-preview.json --apply
py -3 _97_app/run_gbr.py cloud-repair-identities --report identity-repair-verification.json
```

The first command is read-only, scans all ledger exceptions, and resumes an
interrupted preview. It checks frozen generation inputs, original YAML and
metadata, then embedded original FLAC workflow tags (private R2 or verified
local originals). An optional `--limit 25` produces a pilot preview. Apply
rechecks the original evidence and existing identity, matches exact contents,
creates missing authoring inputs only when justified, and records a per-take
audit in D1 and an applied JSON report locally. Conflicts and absent original
evidence remain visible for review. Ratings, audio bytes, releases and public
publication state are not altered. No full audio uploads or separate D1/R2
credentials are required; the paired Studio device is used.

### Pending Review index

The Review workspace reads the private `gbr_pending_review` worklist rather
than reconstructing outstanding reviews from the historical catalogue for
every page of results. A row is maintained per eligible reviewer and take;
the complete queue metadata is sent in one request and filtered locally.
Audio, caption and waveform retrieval remain on selection.

Deploying an update seeds the derived index in bounded, resumable 128-record
transactions before the UI is switched. The existing D1 database and all
ratings/recordings remain intact. If deployment is interrupted during the
index build, rerun the same update command: its saved cursor resumes the
backfill. The scheduled Worker reconciles dirty keys that result from
catalogue edits, reviews, publication status, and imports; Review can also
process one bounded batch and reports if the index is still catching up.
A clean request does not run the historical projection.
