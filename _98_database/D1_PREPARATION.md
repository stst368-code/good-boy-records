# Repair history and prepare a private Cloudflare migration

These are built-in GBR launcher commands. They do not start inference, alter audio,
publish a website, contact Cloudflare or require database contents to be shared.
Use Python 3.11 or later. Stop GBR and close DbVisualizer before repair/preparation;
the normal application process lock prevents either command running beside GBR.

## Repair the operational database

From the repository root:

```powershell
py -3 _97_app/run_gbr.py inspect-database
py -3 _97_app/run_gbr.py repair-database
```

Inspection is optional and read-only. Repair:

1. Locks the database against another GBR process and other SQLite writers.
2. Creates a consistent backup under `_98_database/backups/history-repair-*`,
   including committed WAL data and any existing private payload objects.
3. Archives history JSON larger than 64 KiB to immutable, compressed objects in
   `_98_database/_payloads`. Every original UTF-8 byte is preserved and SHA-256
   verified before its database field is replaced with a compact summary/link.
4. Reconciles every table's row count and typed-value fingerprint, including row
   identities, with archived history resolved back to its original content.
   Integrity and declared foreign-key checks must pass before commit.
5. Runs VACUUM and checkpoints the WAL to reclaim the freed database pages.

IDs, actions, dates, ratings, source YAMLs, lyric timing/approval, generation
metadata, audio and artwork are preserved. Repeating repair is safe. If vacuum
is blocked by an old reader, history is already safely archived; close that
reader and repeat the command. Failures do not discard the original backup or
the verified payloads. The printed report gives the backup and measured sizes.

The database and its `_payloads` folder now belong together. Settings' backup
download and the existing review CLI backup include both in a portable ZIP when
payloads exist. Extract `gbr.sqlite3` and `_payloads` beside each other to restore.
Audio and artwork still require their normal project/media backup.

## Prevent recurrence

Generation cleanup retains its full temporary undo journal until the existing
forget action. Its permanent database audit now stores changed fields and a
SHA-256 guard, rather than duplicating the entire old metadata row. Large changed
text and byte values are stored once by content hash, with their original types
recorded in references. The same bytes in YAML text and its BLOB representation
share one object. Large audit inventories are bounded as well. Actual review
history remains available through the existing review JSON transfer.

## Build a D1/R2 import package

```powershell
py -3 _97_app/run_gbr.py prepare-d1 --output "_98_database/_exports/d1-ready"
py -3 _97_app/run_gbr.py verify-d1 --output "_98_database/_exports/d1-ready"
```

Use `--database PATH` for a non-default operational database. A missing output
argument creates a dated package. An interrupted package resumes its original
snapshot and reuses verified objects. Repeating a completed output verifies that
snapshot; choose a new output folder to include later reviews or edits.

If SQL replay validation fails, the package remains incomplete and the operational
database is unchanged. Keep the output folder, install the exporter fix with
`git pull --ff-only origin main`, and repeat `prepare-d1` with the same `--output`.
It rebuilds the projection and SQL from the existing snapshot; history repair does
not need repeating. A successful retry still represents that original snapshot.

The package contains:

- `source.sqlite3`: the untouched consistent operational snapshot.
- `database.sqlite3`: the compact D1 projection, **not** a replacement for the
  operational database or a database to open with the current local app.
- `objects/`: every required private compressed payload, including the existing
  repair archive. The manifest supplies each R2 key and both content and stored
  checksums. Originals are preserved without lossy truncation.
- `import.sql`: SQL preserving original row IDs, table definitions, indexes,
  views, triggers and data. Large non-key fields use `_gbr_payload_refs`; small
  JSON projections retain useful query fields. Identity, unique-key and foreign-key
  columns are never silently substituted.
- `manifest.json`: counts, typed fingerprints, object checksums, size limits,
  import checksum and integer-read requirements. It includes no record contents.

The exporter checks all typed values against the snapshot, then replays the SQL
into an empty SQLite database with D1's 2 MB row/value, 100-column, 100-parameter,
100 KB statement and five-compound-term limits. Statements target a safer 90 KB.
Both the projected and replayed database must fit the paid 10 GB limit. The SQL
file is bounded below the 5 GB import-file limit. Unsupported table layouts,
cross-table foreign-key cycles, non-finite SQL numbers and oversized protected
keys fail explicitly, leaving the operational database intact.

## Cloud cutover is a separate step

This command prepares and validates a package; it does not configure an account,
create a billable service, upload data or replace the running application's DB.
For a new cloud deployment:

1. Upload every manifest object to a **private** R2 bucket and verify its stored
   SHA-256 before importing the associated SQL.
2. Import `import.sql` into a new empty D1 database with Wrangler. The raw SQLite
   file is not itself a D1 import format.
3. The cloud API must resolve `_gbr_payload_refs` when full fields are requested.
   The manifest identifies SQL integers beyond JavaScript's exact range: select
   these as TEXT so values such as nanosecond mtimes remain exact. The SQL import
   itself preserves their full integer values.
4. Run live D1 integration checks, authenticate access and reconcile a fresh
   snapshot before switching clients. Offline editing/synchronisation and the
   cloud API remain separate work; existing local clients keep using SQLite.

The private database/package must never enter the public showcase bucket or Git.
Existing public media URLs and publishing are unchanged by these commands.
