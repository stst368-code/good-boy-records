# Approved lyric catalogue migration

Run from the paired Dorne workstation with the approved `gbr-lyric-migration-plan.json` downloaded locally. This file contains identity decisions and checksums, not lyrics; the original verified R2 payloads provide the text. Keep the plan and a D1 export privately.

1. Stop new generation submissions, finish/cancel queued or running Cloud Studio generation and active pair plans, and pause desktop syncing during the operation. Do not edit Writing while staging.
2. Pull the repository and deploy the new schema and Worker:

       git pull
       py -3 _97_app/run_gbr.py cloud-deploy --update

3. Make a D1 backup using the normal Cloudflare account. Ensure R2 original objects are retained. Nothing in this command deletes R2 payloads, recordings, ratings or release media.
4. Verify and stage the plan:

       py -3 _97_app/run_gbr.py cloud-migrate-lyrics "C:\path\gbr-lyric-migration-plan.json"

   The command checks the exact original lyric checksums, revisions, availability and catalogue titles. Staging writes private content-addressed R2 objects and migration rows only; live Writing and recording relationships remain unchanged. Expect 271 verified entries, 243 retained approved revisions and 128 variant heads. Any older revisions not in the export are preserved, appended as historical revisions, and counted separately. A mismatch is an error, not permission to delete data. Re-run staging after a transient failure; it is idempotent.

5. Apply the verified plan. If an earlier apply returned an error, inspect the commit marker without restaging:

       py -3 _97_app/run_gbr.py cloud-migrate-lyrics "C:\path\gbr-lyric-migration-plan.json" --status

   An `applied` object means D1 committed. Otherwise, a verified preview with no issues means the plan is staged and can be applied. Either way, the following command is safe to retry for the same plan:

       py -3 _97_app/run_gbr.py cloud-migrate-lyrics "C:\path\gbr-lyric-migration-plan.json" --apply

   D1 switches catalogue and recording relationships in one batch, guarded against edits since staging and active generation/publication. Old input/revision payload references are retained in the migration audit tables. Existing review, audio, publication and processing IDs do not change. The completed marker prevents reapplying a number swap. Public player metadata refreshes after the D1 commit via the existing compare-and-swap publisher; rerun the same apply command if public refresh reports a warning. Cloudflare's D1 export remains the rollback mechanism for a committed migration.

6. Refresh Studio and verify Writing, Library, Research, Preparation and Releases. Re-run the existing identity-repair preview for genuinely unlinked recordings, including those whose original lyric identity can only be established from YAML/FLAC evidence:

       py -3 _97_app/run_gbr.py cloud-repair-identities --report post-lyric-migration-preview.json

   Inspect its findings before applying. Historical YAMLs and embedded FLAC workflows are immutable provenance, not current writing definitions. The migration retains exact lyric fingerprints so old desktop imports can resolve reused IDs without recreating obsolete entries. It does not rewrite the original files on Dorne or in R2.

Catalogue variants use the approved current revision's display name and enabled state. Additional historical revisions are not made current. Legacy genre/style metadata is removed from migrated catalogue projections; frozen generation/caption metadata is retained. The migration does not delete unrelated catalogue-only songs or guess missing recording relationships.
