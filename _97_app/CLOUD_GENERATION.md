# Remote generation and review: implementation boundary and next stage

**Selected design:** desktop controller with streamed review audio. Full
generated recordings stay on the desktop. Do not upload review-preview copies
to R2. The desktop must be online for mobile review and remote generation
control. Promoted recordings retain the existing automated Preparation → D1/R2
bundle sync, after which downloaded/manual phone Preparation can work offline.

The current hosted app supports Preparation and Published, D1 project revisions,
R2 media, offline manual editing and user-owned processing machines. Generation,
Writing and Review still run on the desktop. Moving the Workers button does not
move those APIs or their job controllers to Cloudflare.

## Workers interface

Workers is a primary button beside Activity, with processing / available counts.
Available means online, enabled and compatible; a busy eligible worker remains
part of that total. Offline/terminated pods do not inflate available capacity.
Desktop opens All workers, Worker setup and RunPod tabs using the existing
registry, credentials and discovery. Hosted Studio lists its paired Preparation
machines. It does not yet have the desktop's RunPod account connection.

## Verified RunPod starting point

The existing account template is `mm3rp`, ID `ukwtdfvzus`. It starts ComfyUI with
MiniMax Music 3 weights and HTTP port 8188. The RunPod GPU catalogue exposes live
stock, VRAM, cloud tier and pricing, so GPU selection can be a table in Studio.
Read template settings from RunPod when launching; do not copy stale container
arguments into GBR. Stock and prices must be refreshed immediately before start.
No pod is created or stopped by this implementation.

## Phone workflow to implement

### Desktop controller mode

When the desktop is online, prefer using its existing Generation and Review
controllers. An authenticated outbound connection can let the phone submit
generation jobs, view progress and record reviews without exposing Windows
ports. The desktop can dispatch both its local GPU and its existing RunPod
workers, receive their outputs and keep the complete source recordings locally.

D1 holds durable commands/status/review changes; acknowledge commands only after
their local action and idempotency key are recorded. If the desktop is offline,
show Waiting for controller rather than pretend that generation has started.
Reconcile the same generation IDs across desktop and cloud review views.

Mobile playback streams through the authenticated connection while the desktop
is online, with HTTP Range requests and no R2 review copy. If it goes offline,
show Desktop unavailable and retain queued commands. Keeping source audio on the
desktop alone does not make that audio reachable from a phone without this
streaming connection. The stream needs bounded buffering, cancellation on seek
and authentication per request; do not spool entire recordings into D1.

On promotion, reuse the desktop's existing automated Preparation work, then
upload verified audio/stems/lyrics/artwork to R2 and project state to D1. Manual
phone lyric edits and paired-machine rendering continue through the current
Preparation workflow.

Expose named Start ComfyUI and Restart ComfyUI actions using only an installed,
configured launcher and an app-owned process. Do not forward arbitrary shell
commands or arbitrary local URLs. Recover a crashed process through that saved
launcher; an intentional restart during active generation must explicitly
resolve the affected attempt. This can reuse the current local ComfyUI launcher
and auto-start settings.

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

The controller path is planned, not implemented by the interface changes. It
needs authenticated request/result relaying and a phone Generation/Review view.
It avoids immediately porting the desktop's whole generation scheduler and
file-based catalogue to the hosted runtime.

### Deferred alternative: desktop-independent generation

This is not the selected streaming workflow. It would require its own R2
generation outputs and hosted dispatcher:

1. Authenticate in hosted Studio and open Workers → RunPod.
2. Choose the saved template and one GPU from the current availability table.
   Show hourly compute cost plus storage and require the user's explicit Start.
3. Submit generation manifests to a D1-backed queue using the existing parameter
   expansion, caption selection and immutable input rules. Preserve the shared
   queue order and leases; never depend on an open phone tab to dispatch jobs.
4. A GPU worker/controller claims work, reports actual ComfyUI stages and puts
   outputs in R2. Store audio, YAML, caption, seed/settings and generation lineage
   together. Mark complete only after size/hash verification and ledger commit.
5. The hosted Library can then play and review these outputs. D1 stores reviews
   once; browsers and desktop installations refer to the same generation IDs.
6. A connected desktop optionally downloads cloud outputs into its configured
   generation/review inbox and indexes them through the existing review importer.
   Resume partial downloads, verify hashes and acknowledge delivery per device.
   Preserve any review already made on the phone rather than creating a second
   unreviewed generation. Download acknowledgement must not delete R2 copies.

## Storage choices

The selected controller workflow keeps recordings pending review on the desktop
and streams them to authenticated phones. R2 receives promoted Preparation
bundles; public showcase publication remains explicit. D1 holds metadata, queue
state, review state and object references, not audio or a second SQLite file.

If desktop-independent generation is added later, its full generated outputs
would need a separate private R2 prefix with optional verified desktop delivery.
That alternative must be an explicit choice, not a review-preview upload silently
added to the selected desktop-streaming mode.

## Server and worker changes required

- Add authenticated hosted catalogue/caption/manifest, generation-queue and
  review APIs. Reuse pure validation and expansion code; existing desktop SQL and
  filesystem controllers cannot be exposed by copying their front-end files.
- RunPod credentials belong in server-side secrets, never Git or browser storage.
  Start/stop endpoints must validate template/GPU choices and costs server-side.
- Use an autonomous claimed-job worker or scheduled server-side dispatcher so
  closing the phone does not abandon generation. Expose only scoped uploads to
  pods, rather than account-wide R2 credentials. Preserve existing Comfy polling
  and cancellation rules and recover expired controller leases.
- Extend desktop sync with immutable generation output delivery and shared review
  import. Workflows should tolerate the desktop being offline for a week.
- Add an opt-in idle-stop policy with a visible timer. Never stop/terminate a pod
  with unverified output uploads. Keep audio mastering/rendering on paired user
  machines; this proposal does not provision a cloud CPU renderer.

Validate the selected route with one generation before opening bulk queues:
phone enqueue → desktop dispatch → GPU result saved on desktop → streamed phone
review → desktop Preparation → R2/D1 sync. A paid pod launch requires an explicit
Start with current cost and pod identity visible. Also test desktop disconnect,
seek cancellation, duplicate commands and restart recovery.
