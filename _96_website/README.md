# GBR website

The player, knowledge map and Signal Observatory originated in the public
`stst368-code/porto/good-boy-records` site at commit
`25bb37cacd292429972c8efa58fe8ab2407eea78`. This version connects them to the
shared GBR song/variant, review and worker schemas.

Run `py -3.12 _96_website/build.py --serve --open`, or `Preview-Windows.bat`.
Only the generated `_site` directory is served. Ordinary builds use committed
public metadata and need no database, worker or media credentials.

## Current research data

Refresh from the existing shared database and preview in one command:

```powershell
py -3.12 _96_website/build.py --export-platform --serve --open
```

The default source is `_98_database/gbr.sqlite3`; override with `--database PATH`.
The reusable exporter opens it read-only, takes a consistent snapshot and
atomically replaces `_data/_analytics/platform.json`. It performs no migration,
creates no database backups and never uploads media or changes review flags.

Analytics counts each PCM recording once and uses the latest review per reviewer.
It matches Porto's measurements and single grades to snapshot recordings using
the original filename and both seeds, checking settings and duration when present.
Porto grades can fill gaps in the overall rating. The four review scores come
from Studio. The timeline groups dated takes by London calendar day and rounds
the overall score to display the rating mix. Published counts follow the public
player catalogue, including active releases from before R2.

Compute reports ComfyUI timings and worker-reported VRAM capacity. The snapshot
finds runs through the reviewed generation, its PCM aliases, or a verified file
hash. Missing or ambiguous links remain unknown. Inclusive parent timings/prices are not summed with their
children; complete prices include failed retries. Partial costs remain labelled
as partial. New public projections omit raw YAML, workstation paths, endpoint
addresses, credentials, reviewer names and private Reasons. YAML originals and
review history are never rewritten.

The Porto archive uses `generations.json` and `summary.json`. The historical
cost ledger stays in the source archive. Publish an updated public snapshot in
desktop Studio under **Library → Library settings → Publish research snapshot**.

## Curated player catalogue

**GBR → Library → Rooms** manages multiple named rooms and their entrances. Choose
a different main-player cover for each room. Three clicks/taps on that recording's
playing cover, with no more than 1.4 seconds between taps, open the matching room.
Changing tracks, panning or pinching resets the gesture. The original Easter room
at `easter.html` stays separate from the secret room at `hidden.html`; additional
rooms use `hidden.html?room=<stable-room-id>`. Each loads only its own recordings,
supports playback and room-aware share links, and has a Main player return button.
These are unlisted, no-index pages; the gesture is discovery, not access control.

Library configuration, cover entrances, lighting sensitivity and display defaults
are published as `gbr/v2/library.json`, without a site rebuild. The previous
`gbr/v2/easter-egg.json` configuration remains a fallback until the new settings are
published. Disabled rooms are unavailable. Their data and historical IDs remain.
Catalogues are `gbr/v2/catalogue.json` (main), `gbr/v2/hidden/catalogue.json` (original
secret room), and `gbr/v2/rooms/<room-id>/catalogue.json` (Easter and added rooms).
Moving a release updates these pointers and suppresses its old placement, reusing
the same public ID and audio objects. Nonpublic rooms are excluded from public
research snapshots; local review and performance records are retained.

New recordings move through **Preparation → Publish → Library**. Approval queues
lyric alignment in the background. Preparation provides the read-only original
YAML, lyric/light editor, mastering trials and artwork. **Finish preparation →
Publish queue** creates the MP3, optional sanitised FLAC, cover and public sidecars
locally. **Publish recording** then moves the bundle into Showcase and aligns R2.
Library manages subsequent titles, genre, covers, lyrics, room placement and
withdrawal; revisions reuse unchanged assets. Source YAML and review history stay
intact. **Library → Import old showcase** imports the old porto tree on the host,
including MP3-only and flat Easter folders, retaining IDs and share tokens.

Configure **Settings → Publishing · R2 and website** once: the existing public
bucket's S3 API endpoint, bucket name, public media URL and website URL. Enter
the R2 access/secret keys locally; blank fields retain saved credentials. An AWS
profile or `GBR_R2_ACCESS_KEY_ID` / `GBR_R2_SECRET_ACCESS_KEY` also works. Manually saved
keys live only in the ignored device runtime and are never returned by the API,
included in a release or committed. Use a token scoped to the public bucket.
If the old uploader already works on this PC, choose **Use saved rclone r2
connection** instead. GBR reads that existing R2 connection locally at publication
time; no second key copy is created and rotating the keys in rclone takes effect
on the next job. You can also enter `r2` in the endpoint field and save. The
original rclone configuration is never changed. Manual keys and AWS profiles
remain available for devices that do not use rclone.
**Check public connection** verifies a small upload, exact readback, public URL
and CORS. Allow the website origin (normally `https://stst368-code.github.io`)
for GET/HEAD with Range in the bucket CORS settings. No bucket is created or synced.
For a different public media domain, update `GBR_RELEASE_CATALOGUE` and
`GBR_RELEASE_RESEARCH` in `showcase-host.js` and deploy the website with that change.

Objects live at `gbr/v2/objects/<hash-prefix>/<sha256>.<extension>`; a verified,
conditional update to `gbr/v2/catalogue.json` makes them visible. Immutable
catalogue snapshots preserve release history. Upload/check failures retain the
previous catalogue and local preview for explicit retry. An uncertain response
is reconciled by release ID on retry. Successful publication removes verified
local web derivatives; **Discard preview** removes unused previews. **Withdraw
from website** removes the entry without deleting historical objects. Legacy
`showcase/` objects and share identities remain unchanged.

The public player merges these releases with its saved catalogue and falls back
to that catalogue if R2 is unavailable. **Publish research snapshot** exports the
shared database through the existing public allow-list, uploads immutable research
JSON and updates `gbr/v2/research.json`. Analytics combines it with matching Porto
data. Private Reasons, reviewer names, credentials,
workstation paths and raw YAML are excluded. This introduces no new DB or schema.

`_data/catalogue.json` retains 168 main and nine hidden recordings. Public R2
`showcase/` object keys, catalogue identities and share tokens stay stable.
The local source folders use the repository's lowercase naming convention:
`_templates`, `_analytics`, `_content/_folders`, `_data` and `_tools`.

Refresh only from a complete curated media collection:

```powershell
py -3.12 -m pip install -r _96_website/requirements.txt
py -3.12 _96_website/build.py --refresh-catalogue --showcase "E:\curated-showcase"
```

This reads legacy variant folders and new flat recording bundles. The shared
`_01_writing/_references/styles.csv` controls current cluster/style ordering;
the older colour taxonomy is a fallback for published historical tracks.
`source.yaml` is excluded as a playable entry. The completed YAML, language,
explicit flag, song/variant IDs and generation date stay associated with the
recording. Per-recording sidecars are kept distinct. No source YAML is rewritten.

To restrict a refresh to review selections, add `--publishing-manifest PATH`
using the existing review app manifest. It matches selected/published recordings
by completed-YAML SHA256, requires one matching recipe with audio per selection,
and stops before replacing the catalogue if selections are absent or ambiguous.
This is a complete catalogue refresh, so the manifest must include every main
recording intended for the refreshed player. A folder scan alone does not prove
audio identity; media preparation/upload remains an explicit publishing step.

`--refresh-easter` explicitly reads hidden-track metadata via rclone. Ordinary
builds never scan the inbox/review archive, duplicate audio or remove R2 objects.
Public routes remain `analytics/`, `data/analytics/` and `content-source/folders/`.

## Deployment and checks

`.github/workflows/website.yml` tests and builds the public artifact. A website
push to the repository's current default branch publishes that tested artifact;
manual **GBR website → Deploy to GitHub Pages** also works on that branch.
PR checks never deploy. The duplicate repository-root uploader was removed.
Serve only `_site`; database/configuration,
original inputs, review archives, environments and local media are excluded.
A failed build retains the last completed site and cleans temporary staging.

Run `python -m unittest discover -s _96_website/_tests` for schema/export/build
regressions. `_tests/ui_website.py --browser PATH` checks root/nested routes and
mobile/desktop playback, share links, knowledge and analytics using synthetic
media. `_tests/ui_platform.py --browser PATH` checks the shared-schema projection,
response/tag filters, telemetry and source switching on desktop and mobile.
