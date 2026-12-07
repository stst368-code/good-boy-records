# Remote generation and review: implementation boundary and next stage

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

Provide Local only, Cloud only and Both per generation queue. Local only requires
an online destination/controller; the UI must not claim a phone-only workflow
works in that mode. Cloud only uses R2 as the output destination. Both also
enables desktop inbox download when that machine reconnects. Desktop generation
can keep its current local-first default; phone queues should default to R2.

Use the private `gbr-studio-data` bucket for generated recordings pending review,
under a distinct generation prefix. Keep public showcase publication explicit.
R2 holds audio/large files and D1 holds metadata, queue state, review state and
object references. Do not put another SQLite database file in R2 for live use.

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

Validate the full route with one explicit paid generation before opening bulk
queues: phone enqueue → GPU result → R2 → phone review → desktop delivery →
Preparation. Costs, pod identity, storage destination and completion state must
be visible throughout.
