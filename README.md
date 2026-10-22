# Dashboard — Data to Interactive Dashboards

> Multi-tenant SaaS that turns tabular data — spreadsheets today, live sources
> tomorrow — into interactive, customizable dashboards. Users connect a source,
> confirm what the system inferred, pick chart types and columns, and share the
> result.

**Status: planning.** No code written yet — this repo currently contains the
specification.

## The idea in one paragraph

A business user has `FY26 Sales.xlsx`. They upload it. The system guesses which row
is the header, which columns are measures versus categories versus dates, and shows
them a preview they can correct in 20 seconds. From there they drag charts onto a
canvas, pick bar/line/pie, and share a read-only link. No SQL, no BI training, no
waiting on an analyst.

## Not just Excel

Excel is the **first connector**, not the product boundary. Everything upstream of
the dashboard is a pluggable connector behind one interface:

```
DataSource ──▶ Dataset ──▶ Sheet ──▶ Column ──▶ Parquet
(connection)   (snapshot)     (tab)     (typed)     (the rows)
```

File upload ships first. Google Sheets, CSV folders, S3 and databases follow, and
each one lands as *the same thing the Excel connector produces* — rows with typed
columns. The profiling, type inference, query layer, chart layer and editor are
reused unchanged. See [`docs/09-data-sources.md`](docs/09-data-sources.md).

The design consequence: **a dataset is an immutable snapshot**. Dashboards never
break because a source went down; a failed refresh degrades freshness, never
availability.

## Core design decision

**A dashboard is a JSON document, not a program.**

```jsonc
{
  "id": "w_8f3a",
  "type": "bar",
  "title": "Revenue by Region",
  "query":  { "axes": { "x": { "key": "region" }, "y": [{ "key": "revenue", "agg": "sum" }] } },
  "visual": { "palette": "brand", "numberFormat": { "style": "currency", "currency": "USD" } },
  "layout": { "x": 0, "y": 0, "w": 6, "h": 4 }
}
```

One generic renderer draws every widget from that config. A new chart type is one
registry entry — never a new page, API, or editor panel. The server validates the
config against the dataset's schema, so an invalid chart is impossible to save, not
merely broken on screen.

## Stack

| Layer | Choice |
| --- | --- |
| Frontend | React 18 + TypeScript + Vite, **Apache ECharts**, `react-grid-layout`, TanStack Query, Zustand |
| Backend | FastAPI (Python), Pydantic v2, SQLAlchemy 2, Alembic |
| Excel | `python-calamine` (fast, handles xls/xlsx/xlsm/ods/xlsb) + `pyarrow` |
| Connectors | Pluggable `Connector` interface — file upload first, then Google Sheets, S3, databases |
| Query engine | DuckDB over Parquet |
| Metadata | PostgreSQL 16 with row-level security |
| Storage | S3 (MinIO in dev) — raw uploads + Parquet, per-tenant prefixes |
| Jobs | Redis + `arq` |
| Billing | Stripe |
| Deploy | Docker; ECS/Fargate or Fly.io in prod |

## Documentation

| Doc | Contents |
| --- | --- |
| [`00-overview.md`](docs/00-overview.md) | Product scope, non-goals, architecture, stack, core journeys |
| [`01-data-model.md`](docs/01-data-model.md) | Postgres schema, Parquet layout, column identity & schema drift |
| [`02-excel-ingestion.md`](docs/02-excel-ingestion.md) | Parsing, header detection, type inference, the import wizard (connector #1) |
| [`03-query-layer.md`](docs/03-query-layer.md) | Structured query → SQL, DuckDB, guardrails, caching, cross-filtering |
| [`04-chart-spec.md`](docs/04-chart-spec.md) | Widget config schema, chart catalogue & validity rules, ECharts mapping |
| [`05-api.md`](docs/05-api.md) | REST endpoints, auth, quotas, Stripe webhooks |
| [`06-security.md`](docs/06-security.md) | Threat model, tenant isolation, upload hardening, compliance posture |
| [`07-frontend.md`](docs/07-frontend.md) | Folder structure, state, canvas, builder UX, a11y, performance budget |
| [`08-roadmap.md`](docs/08-roadmap.md) | Milestones, risks, open questions, validation metrics |
| [`09-data-sources.md`](docs/09-data-sources.md) | Connector interface, source catalogue, refresh & sync semantics |

## Where to start

**M0 — the spike (5 days), before any scaffolding.** It answers the questions the
whole product depends on:

1. Is `calamine` fast enough, and does it read every format we need?
2. How accurate is header detection on *real* customer spreadsheets?
3. Is DuckDB-over-S3-Parquet fast enough?
4. Can an ECharts option built purely from JSON look good without per-type tuning?
5. Is the `QuerySpec` → SQL builder simple enough to validate server-side?

The single most valuable asset to build early is a **corpus of real messy
spreadsheets** (`tests/fixtures/excel/`). Every parser bug found in production
becomes a fixture, and the corpus grows relentlessly.

## Milestones

M0 Spike (5d) → M1 Ingestion (2w) → M2 Query + Charts (2.5w) → M3 Dashboard Editor
(2w) → M4 Multi-tenant SaaS (3w) → M5 Launch hardening (2w).

~12 weeks for a small team. M0–M3 produce something usable before any auth or
billing exists.

## The five risks worth knowing up front

1. **Excel is messy.** Mitigation: infer aggressively, confirm with the human in
   20 seconds. Never fully automate.
2. **Scope creep into "a full BI tool".** Mitigation: the non-goals list is explicit
   and enforced.
3. **Cross-tenant data leak.** Mitigation: four independent isolation layers plus a
   release-blocking test suite.
4. **Users will want joins and calculated columns.** Mitigation: they're the top of
   the post-MVP backlog; don't pretend they don't matter.
5. **The declarative config could become a straitjacket.** Mitigation: only the
   *config* is constrained; each chart type's builder can do anything ECharts can.
