# GBR Studio: exporting data and using Power BI Desktop

## Studio exports

Research → Export data → choose the dataset and CSV or Parquet. The recording
dataset uses the same active root, relative date, rating/publication, search
and chart-selection filters as Research, including selected songs in Song
lineage. Zoom is a visual viewport, not a data filter. Export waits for the
complete research load. Chart summaries honour the measure and minimum sample
without truncating to the first 24 categories. Caption components additionally
offer a recording-to-component table; timeline views offer actual release data
when available. Playground exports matching candidates or selected comparisons
and the measurements currently available.

Library → Export data fetches all pages for the current filter and sort, not
only loaded rows. You can also export selected recordings or filtered catalogue
exceptions. Library rows are recording registrations; Research uses one row per
distinct PCM audio identity, with aliases in generation_ids. Join by
generation_id or expand the generation_ids JSON array where necessary. The
Library does not fetch every individual generation-details endpoint in a bulk
export; use Research for generation parameters and analytical measurements.

Parquet is uncompressed, typed and suitable for Power BI imports; CSV is UTF-8
with headers, quoted text and spreadsheet formula protection. Nested records
become dot-separated columns and arrays are JSON text (Power Query
Json.Document can expand them). Missing values remain null in Parquet, blank in
CSV. Columns with only nulls have string type and mixed-type columns are
represented as text. Seeds and IDs should remain text; if importing CSV,
disable automatic detection or explicitly set their types to Text.

## Direct D1 read with SQL (Power BI import, not DirectQuery)

D1 is SQL/SQLite-compatible, but has an HTTP API rather than a SQL Server
connection endpoint. Use Power Query's Web connector with a POST JSON request;
do not put the D1 URL in the SQL Server connector.

1. In Cloudflare dashboard find the **account ID** and the GBR Studio D1
   **database ID**. Create a custom API token with Account → D1 → Read and
   restrict it to the required account. This is account-level access; do not
   share the token or workbook with other users. Do not use an edit token.
2. In Power BI Desktop: Get data → Blank query → Transform data → Manage
   Parameters. Create text parameters `D1AccountId`, `D1DatabaseId` and
   `D1ReadToken`.
3. In Advanced Editor paste the following M query. Choose Anonymous for
   https://api.cloudflare.com when prompted: the actual authentication is the
   Bearer header, and Web.Contents POST requires this connector setting.
4. Close & Apply. Refresh re-executes the paginated SQL queries.

```powerquery
let
    PageSize = 500,
    ReadPage = (After as text) as list =>
        let
            Sql = "SELECT audio_id, computed_at, " &
                  "json_extract(payload_json,'$.generation_id') AS generation_id, " &
                  "json_extract(payload_json,'$.song_id') AS song_id, " &
                  "json_extract(payload_json,'$.variant_id') AS variant_id, " &
                  "json_extract(payload_json,'$.title') AS title, " &
                  "json_extract(payload_json,'$.cluster') AS genre_root, " &
                  "json_extract(payload_json,'$.version') AS caption_style, " &
                  "CASE WHEN lower(trim(coalesce(json_extract(payload_json,'$.caption_source'),''))) IN ('sample','official','minimax') THEN 'Official' ELSE 'Custom' END AS caption_source, " &
                  "json_extract(payload_json,'$.generation_timestamp') AS generated_at, " &
                  "json_extract(payload_json,'$.quality_score') AS quality_score, " &
                  "json_extract(payload_json,'$.duration') AS duration_seconds, " &
                  "json_extract(payload_json,'$.model') AS model, " &
                  "json_extract(payload_json,'$.dit') AS dit, " &
                  "json_extract(payload_json,'$.text_encoder') AS text_encoder, " &
                  "json_extract(payload_json,'$.vae') AS vae, " &
                  "json_extract(payload_json,'$.gpu_name') AS gpu, " &
                  "json_extract(payload_json,'$.sampler') AS sampler, " &
                  "json_extract(payload_json,'$.scheduler') AS scheduler, " &
                  "json_extract(payload_json,'$.sampler_steps') AS sampler_steps " &
                  "FROM gbr_research_projection WHERE audio_id > ? AND payload_json <> 'null' ORDER BY audio_id LIMIT " &
                  Number.ToText(PageSize, "0", "en-US"),
            Response = Json.Document(Web.Contents("https://api.cloudflare.com",
                [RelativePath = "client/v4/accounts/" & D1AccountId &
                    "/d1/database/" & D1DatabaseId & "/query",
                 Headers = [Authorization = "Bearer " & D1ReadToken,
                            #"Content-Type" = "application/json"],
                 Content = Json.FromValue([sql = Sql, params = {After}])])),
            Result = if Response[success] and Response[result]{0}[success]
                     then Response[result]{0}[results]
                     else error Error.Record("D1", "Query failed", Response)
        in Result,
    Pages = List.Generate(
        () => ReadPage(""),
        each not List.IsEmpty(_),
        each ReadPage(List.Last(_)[audio_id])
    ),
    Rows = List.Combine(Pages),
    Data = Table.FromRecords(Rows)
in
    Data
```

This query reads the persistent Research projection, not raw source history.
The projection is refreshed incrementally and historical backfill must finish
before relying on completeness. The `computed_at` column is Unix seconds of
cache computation, not generation time. To inspect your database schema, use
`SELECT name FROM sqlite_master WHERE type='table' ORDER BY name` instead of
the paginated query, or inspect specific tables via `PRAGMA table_info(...)`.

Keep the PBIX private: M parameters are not secure credential storage. For a
shared or published reporting solution, prefer a restricted authenticated
reporting API or local exports; avoid publishing a PBIX with a live D1 account
token. API queries incur D1 reads; limit refresh frequency.

References:
- https://developers.cloudflare.com/d1/best-practices/query-d1/
- https://developers.cloudflare.com/api/d1/methods/query/
- https://learn.microsoft.com/en-us/powerquery-m/web-contents
