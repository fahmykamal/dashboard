# Data Sources & Connectors

> The product is a **dashboard platform**. Excel is the first connector, not the
> product boundary. This document defines the connector interface that every source
> conforms to, so adding CSV, Google Sheets, or a database connector changes
> nothing in the query layer, the chart layer, or the editor.

## 1. The central distinction

```
DataSource  ──▶  Dataset  ──▶  Sheet  ──▶  Column  ──▶  Parquet
(connection)    (snapshot)      (tab)      (typed)     (the rows)
```

| Concept | Meaning | Cardinality |
| --- | --- | --- |
| **DataSource** | A *configured connection* the user set up: a Drive folder, an S3 prefix, a database + query, a repeatable upload slot. | Many datasets over time |
| **Dataset** | An **immutable snapshot** of a source at a point in time. Has a schema, stats, and Parquet rows. | The unit dashboards point at |
| **Sheet** | A logical tab within a dataset. For a database source, each query result is one sheet. | |
| **Column** | A typed, role-annotated column. | |

This distinction is what makes *refresh* work uniformly. A dataset never changes
underneath a dashboard; a refresh creates a **new dataset version** and repoints the
dashboards, with the schema-drift handling described in `01-data-model.md` §4.

## 2. Why this matters commercially

| Source | When it matters |
| --- | --- |
| **File upload** (Excel, CSV) | MVP. The user's data is a snapshot they control. |
| **Google Sheets / Excel Online** | The customer's "source of truth" is a live sheet. Huge for the target market — this is where the re-upload pain disappears. |
| **Database (Postgres, MySQL, SQL Server)** | The customer has a warehouse and wants the dashboard on top of it. Read-only, query-pushdown mode. |
| **S3 / object storage** | Large exports landing on a schedule. |
| **CSV in a watched folder** | Ops teams and ERP exports. |
| **SaaS APIs** (Stripe, Shopify, HubSpot) | High-value but each needs a bespoke connector. Explicitly post-MVP. |

Every one of them lands as: *a set of tabular rows with typed columns*. Once the
connector has produced that, the rest of the product is identical. That is the
whole point of the abstraction.

## 3. The connector interface

A connector implements one interface. The rest of the system knows nothing about
where the data came from.

```python
class Connector(Protocol):
    kind: str                       # "google_sheets", "postgres", "csv", ...

    def validate_config(self, config: dict) -> ConfigResult:
        """Check credentials, permissions, and that the source is reachable."""

    def discover(self, config: dict) -> list[SourceObject]:
        """List what could become a dataset: sheets, tables, files."""

    def snapshot(self, config: dict, selector: Selector) -> Snapshot:
        """Materialise the selected object(s) into rows + a schema.

        Returns:
            rows       - an iterator of row batches (dicts or Arrow tables)
            schema     - ordered column definitions (name, raw type)
            meta       - source-specific metadata (sheet id, table name, row count)
        """

    def capabilities(self) -> Capabilities:
        """What this connector supports: incremental sync? schema discovery?
        row limits? scheduled refresh? write-back?"""
```

### Capabilities

```python
@dataclass
class Capabilities:
    supports_discovery: bool = True       # can list sheets/tables
    supports_incremental: bool = False     # can fetch only new/changed rows
    supports_schedule: bool = True        # can be re-run on a cron
    supports_writeback: bool = False       # can push data back (future)
    max_rows_per_snapshot: int | None = None
    max_snapshots_per_day: int | None = None
```

The UI reads `capabilities()` to decide what to show. Google Sheets shows a
"Schedule refresh" toggle; the file-upload connector does not (a file upload is
inherently manual).

## 4. Connector catalogue

### 4.1 `file_upload` — implemented in `02-excel-ingestion.md`

- **Input**: a file uploaded through the browser, or a CSV in a watched folder.
- **Sync**: manual. One upload = one dataset.
- **Capabilities**: discovery (sheets within the workbook), no incremental, no schedule.
- **Refresh**: the user re-uploads; the app matches columns by key and repoints
  dashboards (see `01-data-model.md` §4).

### 4.2 `google_sheets` — Phase 2 (highest-value connector)

- **Input**: a spreadsheet ID, optionally a sheet range (`Sheet1!A1:F1000`).
- **Sync**: manual + scheduled (hourly/daily).
- **Discovery**: list all sheets in the spreadsheet, with row counts.
- **Incremental**: Google Sheets doesn't expose a change log cheaply. Practical
  approach: fingerprint the sheet (a hash of the values in the last N rows plus the
  sheet's `spreadsheetId`/`version`), and re-fetch only when the fingerprint
  changes. Cheap and effective for the common "append a row each day" pattern.
- **Auth**: Google OAuth 2.0, `spreadsheets.readonly` scope. Token refresh handled by
  the worker. Tokens encrypted at rest with a KMS-managed key.
- **Rate limits**: Google Sheets API — 60 requests/minute/user, 100k reads/100s.
  Batch reads via `spreadsheets.values.batchGet` and cache aggressively.

### 4.3 `postgres` / `mysql` — Phase 2 (query pushdown mode)

Two modes, and choosing between them is the important design decision:

**Mode A — Snapshot (default).** Run the user's query once, materialise the rows to
Parquet. Simple, uniform, works for every downstream feature, and the dashboard is
fast and stable. Cost: the data is a snapshot.

**Mode B — Live (query pushdown).** Store the connection + query, and run it against
the live database on every dashboard view. Cost: the dashboard is only as fast and
as available as the customer's database, we take on connection-pool pressure, and
every query must be re-validated on each request.

**Recommendation: ship Mode A only in Phase 2.** Mode B is a large addition to the
query layer (per-tenant connection pools, credential rotation, query timeouts
against a customer DB, schema drift detection at query time) and it degrades the
guarantees the rest of the system is built on. Revisit only if customers demand it.

For a SQL source, "sheets" map to the tables/views in the saved query, and
discovery runs `information_schema` queries against the catalog.

### 4.4 `s3_object` — Phase 3

- A bucket prefix + a key pattern. Each matching object (CSV/Parquet) becomes a
  dataset. Scheduled sync with a partition-by-date convention.
- Credentials: an IAM role the customer attaches to their bucket, or per-tenant
  scoped keys. Never long-lived AWS keys in our database.

### 4.5 `csv_watch` — Phase 3

- An S3 (or FTP) prefix polled for new files. Each file = a dataset.
- Simple, and covers a lot of ERP/manual-export workflows.

### 4.6 SaaS API connectors — Phase 3+

Each needs bespoke work (auth, pagination, rate limits, field mapping). Worth it
for the right integration, but never a core dependency.

## 5. Refresh & sync semantics

```
DataSource.last_synced_at
        │
        ▼
   ┌─────────┐   new snapshot    ┌──────────────────┐
   │  Sync   │──────────────────▶│ Dataset (v2)     │
   │  job    │                    │ new parquet rows │
   └─────────┘                    └──────────────────┘
        │                                    │
        │ 1. compare column keys              │ 2. re-validate dashboards
        │ 2. if identical schema → fast swap │ 3. repoint dashboards
        ▼                                    ▼
   ┌─────────────────────────────────────────────────────────┐
   │ Dashboards keep working; changed columns become "broken" │
   │ widgets flagged in place, never silently dropped        │
   └─────────────────────────────────────────────────────────┘
```

### Fast path vs. slow path

| Case | Behaviour |
| --- | --- |
| Schema identical (same column keys, same types) | Dashboards repoint to the new dataset automatically. Users see nothing change. |
| Column added | Available immediately in the column picker. Existing widgets unaffected. |
| Column renamed (normalised key differs) | The old widget breaks; the wizard offers a "rename mapping" suggestion by fuzzy-matching names |
| Column removed | Widget flagged broken with a reason, stays in place with a "Fix" action |
| Type changed (number → string) | Flagged; the widget keeps its previous cached result until fixed, with a "data changed" badge |

### Sync scheduling

| Plan | Minimum interval |
| --- | --- |
| Free | Manual only |
| Starter | Daily |
| Team | Hourly |
| Business | Every 15 minutes |

Scheduled syncs run in the worker with a distributed lock per data source so only
one instance syncs a given source at a time (Redis `SET NX` with a TTL, or a
Postgres advisory lock — prefer the advisory lock, since it dies with the process).

Every sync writes an audit entry: `{source_id, dataset_id, rows, duration, status}`.

## 6. Failure handling

| Failure | Behaviour |
| --- | --- |
| Source unreachable at sync time | The **previous dataset stays live and keeps serving dashboards**. The sync fails, is logged, and the UI shows "Last refresh failed 2 hours ago — Retry". Dashboards never break because a source is down. This is the single most important property of the snapshot model. |
| Auth expired | Mark the source `needs_reauth`, notify the owner, keep serving the last snapshot |
| Schema changed unexpectedly | Treated as schema drift (above) — never auto-destructively applied |
| Partial write | Atomic publish: the new dataset's Parquet is written to a temp prefix and moved into place only on success |
| Quota exceeded mid-sync | The sync stops, the old dataset remains, the user is told |

The snapshot model means **a broken connector degrades freshness, never availability**.
That property is why the design favours snapshots over live queries.

## 7. Credentials & secrets

| Source | Credential storage |
| --- | --- |
| Google OAuth | Access + refresh tokens, encrypted at rest (KMS), per-tenant key |
| Database | Host, port, database, user, password → encrypted at rest. TLS required, certificate pinning optional |
| S3 | Prefer IAM roles / per-tenant scoped keys. Long-lived keys discouraged |
| CSV watch | S3 credentials as above |

- Secrets live in `data_sources.config`, encrypted with a KMS-managed envelope key.
  The application decrypts only at connect time; plaintext is never logged.
- The API never returns secret fields to the client — responses carry a masked
  form (`"password": "••••••••"`).
- The audit log records credential *changes* (never values).

## 8. Adding a new connector — the checklist

1. Implement `Connector` (validate / discover / snapshot / capabilities).
2. Implement `Ingestor` for that kind: turn the snapshot's rows into typed Arrow
   tables and Parquet. Reuse the existing profiling and type-inference pipeline
   (`02-excel-ingestion.md` §5-6) — it operates on column values, not on Excel.
3. Add the kind to `data_sources.kind` and to the plan/feature matrix.
4. Add a config form to the UI, driven by `capabilities()`.
5. Add the auth flow (OAuth, or credentials form).
6. Add an API route group under `/api/v1/connectors/{kind}`.
7. Add fixture-based tests: a small fake source producing a known dataset, and a
   schema-drift test.
8. Add a "connect" entry point in the dataset list UI.

**The profiling, type inference, role inference, query layer, chart layer, and
editor are reused unchanged.** If a new connector requires changing those, the
abstraction is wrong — fix the abstraction instead.

## 9. Data model changes

See `01-data-model.md` §2.2. `data_sources` is a new table; `datasets` gains a
nullable `source_id` (a file upload creates a source-less dataset, or a
"named upload slot" source if the user wants refresh semantics).

```
data_sources ──1:N──▶ datasets ──1:N──▶ dataset_sheets ──1:N──▶ dataset_columns
```

`datasets.source_*` fields remain, because a dataset always records the snapshot it
was materialised from — filename, format, bytes, checksum. For a database source
those fields are simply null and `data_sources.config` carries the provenance.
