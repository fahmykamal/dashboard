# Product & Architecture Overview

> Multi-tenant SaaS that turns tabular data into interactive, customizable
> dashboards. File upload (Excel/CSV) is the first connector; the platform is
> source-agnostic by design.

## 1. Problem

Non-technical business users have data in spreadsheets, or in systems that can
export a spreadsheet. They want answers, but they don't want to send a file to an
analyst and wait. They also don't want to learn a query language. The product sits
between: *connect a source, get a dashboard, share it*.

## 2. What we are building (MVP)

1. **Upload** an Excel file (`.xlsx`, `.xls`, `.xlsm`, `.ods`).
2. **Import wizard** where the user confirms the sheet, the header row, and the
   column types. The system pre-fills sensible guesses; the human corrects them.
   This is the single most important UX decision in the product (see
   `02-excel-ingestion.md`).
3. **Data preview + profiling**: row/column counts, inferred types, distinct counts,
   null rates, sample values.
4. **Chart builder**: pick a chart type (bar / line / pie / area / KPI / table / and
   more), pick the columns, pick the aggregation. Invalid combinations are blocked
   with an explanation, not a broken chart.
5. **Dashboard canvas**: drag, resize, arrange widgets into a grid. Widget config
   persists as JSON.
6. **Save / share**: dashboards are per-tenant, with private or tenant-wide visibility.
7. **Cross-filtering**: clicking a bar segment filters the other widgets on the page.

### The platform is not Excel

Every stage above the ingest boundary is source-agnostic. A Google Sheet, a
database table, or an S3 object lands as exactly the same thing an Excel file
lands as: a **dataset** of typed columns. The profiling, type inference, query
layer, chart layer and editor are reused unchanged — see `09-data-sources.md` for
the connector interface and the connector roadmap.

MVP scope is file upload only. The abstraction exists from day one so that adding
a connector later is an additive change, not a refactor.

## 3. Non-goals (MVP)

Deliberately excluded so the product stays shippable:

| Excluded | Why | Revisit |
| --- | --- | --- |
| Free-form SQL editor | Injection surface, huge support burden | Phase 3, read-only sandboxed |
| Calculated / derived columns | Big complexity in query + storage layer | Phase 2 |
| Joins between datasets | Massive complexity; breaks the simple mental model | Phase 3 |
| Real-time / streaming ingest | Snapshots are the right unit of work | Never |
| Live query-pushdown to customer DBs | Degrades the guarantees the query layer provides | Phase 3, opt-in |
| Scheduled data refresh | Requires a stable connector concept | Phase 2 (Google Sheets) |
| Full pixel-perfect report designer | Not the wedge | Phase 3 |
| Alerting / anomaly detection | Needs history + stats pipeline | Phase 3 |
| Mobile editing | Editing on a phone is a different product | Phase 2 (view-only) |

## 4. Core architectural decision: the dashboard is *data*, not code

Every dashboard is a single JSON document. There is exactly **one** generic widget
renderer that interprets that JSON. Adding a new chart type means adding one renderer
branch — never adding a new page, API, or editor panel.

```
Dashboard (JSON) ──> WidgetConfig ──> QuerySpec ──> SQL ──> rows ──> ECharts option ──> canvas
                        │                │                                         ▲
                        └──> VisualSpec ─┘                                          │
                                                                          (one renderer)
```

Consequences:
- Dashboard JSON is portable, diffable, versionable, and shareable.
- The server can **validate** a dashboard against the dataset's schema and refuse
  invalid configs (rather than failing at render time in the user's browser).
- A dashboard can be cloned, templated, and shared as a "template" without code.

The full schema is in `04-chart-spec.md`.

## 5. System shape

```
                 ┌───────────────────────────────────────────┐
  Browser ──────▶│  React SPA (Vite)                         │
  (ECharts,      │  - dashboard canvas (react-grid-layout)   │
   react-grid-   │  - chart builder, import wizard           │
   layout)       └───────────────┬───────────────────────────┘
                                 │ HTTPS/JSON (+ cookie session)
                  ┌───────────────▼───────────────────────────┐
                  │  FastAPI app                              │
                  │  auth · tenancy · connectors · datasets · │
                  │  query · dashboards · charts · billing    │
                  └───┬────────────┬─────────────┬───────────┘
                      │            │             │
           ┌──────────▼──┐  ┌──────▼──────┐  ┌───▼────────────┐
           │ PostgreSQL  │  │ S3 / MinIO  │  │ Redis          │
           │ tenants,    │  │ raw source  │  │ queue, cache,  │
           │ users,      │  │ + parquet   │  │ rate limits    │
           │ data_sources│  │ (per tenant │  └────────────────┘
           │ datasets,   │  │  prefix)    │        │
           │ dashboards  │  └──────┬──────┘        │
           └─────────────┘         │                │
                   ┌───────────────▼────────────────▼──────────┐
                   │  Worker (arq)                            │
                   │  connector.snapshot() → profile →         │
                   │  write parquet → update dataset status    │
                   └───────────────┬──────────────────────────┘
                                   │ query
                   ┌───────────────▼──────────────────────────┐
                   │  DuckDB (query engine over parquet)      │
                   │  read_parquet('s3://.../tenant/{id}/...') │
                   └──────────────────────────────────────────┘
```

### Why this split

- **Ingest is CPU-heavy and unpredictable** → runs in a background worker, never in
  the request path. The client polls `dataset.status`.
- **Postgres holds identity and metadata** (who, what, permissions, configs). It is
  transactional and boring. It does *not* hold the data rows.
- **Data rows live as Parquet in object storage**, queried by DuckDB. Columnar,
  cheap to scan, no migration story, and it plays perfectly with the aggregation
  pushdown we need (see `03-query-layer.md`).
- **One DuckDB process can query many tenants** because every read is scoped to a
  tenant-prefixed Parquet glob that the server constructs — the client never supplies
  a path.
- **Connectors are pluggable** (`09-data-sources.md`). The worker calls
  `connector.snapshot()`, then the *same* profiling and Parquet-writing pipeline
  runs. Adding a source never touches the query or chart layers.


### Why DuckDB and not Postgres for the rows

Postgres could hold the rows. DuckDB is faster for the analytical access pattern we
have (scan + group by + aggregate over a wide, flat table), reads Parquet natively
with predicate pushdown, and avoids a heavy row-store write path on every ingest.
Postgres remains the source of truth for everything *about* the data.

Scale-up path (not MVP): if ingest volume or query concurrency outgrows a single
DuckDB node, the same Parquet files can be read by ClickHouse, MotherDuck, or
Athena with minimal changes, because we never coupled storage to the query engine.

## 6. Tech stack

| Layer | Choice | Rationale |
| --- | --- | --- |
| Frontend | React 18 + TypeScript + Vite | Ecosystem, fast HMR, typed API contract |
| Charts | **Apache ECharts** | Huge chart catalogue, canvas rendering for large series, `dataZoom`, config-driven option that maps 1:1 to our widget schema |
| Grid layout | `react-grid-layout` | Mature, supports responsive breakpoints, persists layout to JSON |
| Server state | TanStack Query | Per-widget fetching + caching, invalidation, retries |
| Client state | Zustand | Small, no boilerplate, good for editor/selection state |
| Forms | React Hook Form + Zod | Validation shared shape with API schema |
| Backend | FastAPI (Python 3.12+) | Async, auto OpenAPI, pydantic v2 validation, best-in-class Excel/data ecosystem |
| Excel read | `python-calamine` | Rust-backed, fast, reads xls/xlsx/xlsm/ods/xlsb; avoids openpyxl's slowness |
| Dataframes | `pyarrow` | Vectorised column profiling and Parquet writing |
| Query engine | DuckDB | In-process, columnar, Parquet-native, no separate service |
| Metadata DB | PostgreSQL 16 | Transactions, row-level security, JSONB for configs |
| Object storage | S3 (MinIO in dev) | Cheap, durable, presigned uploads, lifecycle rules |
| Queue | Redis + `arq` | Simple async jobs; Redis also serves rate limits + cache |
| Migrations | Alembic | Standard for SQLAlchemy |
| Auth | Argon2id + HttpOnly cookies (+ optional OIDC) | No vendor lock-in; see `05-security.md` |
| Billing | Stripe | Industry standard; see `05-api.md` |
| Observability | OpenTelemetry + Sentry + structured logs | Required for a paid product |
| Deploy | Docker + Docker Compose (dev), ECS/Fargate or Fly.io (prod) | Boring, portable |

## 7. Core user journeys

### 7.1 First upload (the make-or-break flow)

```
Landing → Sign up → (workspace created)
  → Upload .xlsx
  → [worker] parse + profile                (status: parsing → ready | error)
  → Import wizard
      Step 1  Choose sheet + confirm header row (pre-filled guess)
      Step 2  Review column types (pre-filled inference, per-column override)
      Step 3  Confirm
  → Dataset page: preview table + column profile + "Create dashboard" CTA
```

Time-to-first-chart target: **under 3 minutes** for a 50MB, 100k-row file with 3 sheets.

### 7.2 Building a dashboard

```
Dataset page → "Create dashboard"
  → Canvas opens with 1 empty widget slot
  → Add widget → Chart builder drawer
        1. Chart type (only *valid* types enabled for the current selection)
        2. X / axis column      (filtered by role: dimension / temporal)
        3. Y / value column(s)  (filtered by role: measure)
        4. Aggregation          (sum / avg / count / count distinct / min / max / median)
        5. Visual options       (stacked, orientation, number format, colour, labels)
  → Widget renders from live query
  → Drag / resize on the canvas
  → Save (Ctrl+S) → dashboard JSON persisted
```

### 7.3 Sharing

`Share` → visibility toggle (`private` / `workspace`) → optional share link with
read-only token → optional PNG/PDF export of the whole canvas.

## 8. Core entities (summary)

```
Tenant (workspace)
 ├── User ── membership & role (owner / admin / editor / viewer)
 ├── DataSource ── a configured connection (upload slot, Google Sheet, S3 prefix, DB)
 │    └── Dataset ── an immutable snapshot of that source
 │         ├── Sheet        ── one tab
 │         └── Column       ── inferred type, semantic role, stats
 ├── Dashboard ── JSON widget config
 ├── Subscription ── Stripe plan
 └── AuditLog
```

Full DDL-level detail in `01-data-model.md`; the connector model in
`09-data-sources.md`.

## 9. Semantic roles — the vocabulary the whole product speaks

Everything downstream (valid chart combinations, default widget suggestions, filter
UI, number formatting) keys off a small vocabulary assigned at ingest time:

| Role | Meaning | Example |
| --- | --- | --- |
| `dimension` | Categorical / groupable | `Region`, `Product`, `Channel` |
| `measure` | Numeric, aggregatable | `Revenue`, `Units`, `Cost` |
| `temporal` | Date/datetime | `OrderDate` |
| `identifier` | High-cardinality, not aggregatable | `CustomerID`, `SKU` |
| `boolean` | True/false flag | `IsActive` |
| `geo` | Country/region codes (future) | `CountryISO2` |

The importer assigns these; the user can override them in the wizard. This
vocabulary is what makes "which charts can I use?" answerable automatically instead of
by trial and error.

## 10. Documentation map

| Doc | Contents |
| --- | --- |
| `01-data-model.md` | Postgres schema, Parquet layout, column identity & schema drift |
| `02-excel-ingestion.md` | Parsing, profiling, type inference, the import wizard |
| `03-query-layer.md` | Structured query → SQL, DuckDB, pushdown, limits |
| `04-chart-spec.md` | Widget config schema, chart catalogue & validity rules, ECharts mapping |
| `05-api.md` | REST endpoints, auth flow, errors, quotas, billing hooks |
| `06-security.md` | Threat model, multi-tenancy isolation, upload hardening |
| `07-frontend.md` | Folder structure, state management, canvas, UX flows |
| `08-roadmap.md` | Milestones, spike plan, risks, open questions |
| `09-data-sources.md` | Connector interface, source catalogue, refresh & sync semantics |
