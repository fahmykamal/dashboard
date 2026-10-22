# Dashboard — Data to Interactive Dashboards

> Multi-tenant SaaS that turns tabular data — spreadsheets today, live sources
> tomorrow — into interactive, customizable dashboards. Users connect a source,
> confirm what the system inferred, pick chart types and columns, and share the
> result.

**Status: working vertical slice.** The specification is here, and so is a running
implementation of the core loop: upload a spreadsheet, confirm what the system
inferred, build a dashboard from it, and see the charts render. See
[Running it](#running-it) below.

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
| Frontend | React 19 + TypeScript + Vite 7, **Apache ECharts 6**, `react-grid-layout` 2, TanStack Query, Zustand |
| Backend | FastAPI (Python), Pydantic v2, SQLAlchemy 2 |
| Excel | `python-calamine` (fast, handles xls/xlsx/xlsm/ods/xlsb) + `pyarrow` |
| Connectors | Pluggable `Connector` interface — file upload first, then Google Sheets, S3, databases |
| Query engine | DuckDB over Parquet |
| Metadata | SQLite locally, PostgreSQL 16 in production |
| Storage | Local volume in development, S3 (MinIO in dev) in production |
| Jobs | Redis + `arq` (planned) |
| Billing | Stripe (planned) |
| Deploy | Docker; ECS/Fargate or Fly.io in prod |

## Running it

### With Docker

```bash
docker compose up --build
```

The frontend is then on <http://localhost:8081> and the API on
<http://localhost:8000>. The API keeps its metadata in SQLite and its uploads
and Parquet files in a named volume, so the data survives a restart.

### On the server

The app runs on the same VM as the portfolio and the URL shortener. Caddy is the
only public entrypoint: it reverse-proxies `dashboard.fahmykamal.site` to this
stack's published web port and puts a password in front of it, because the
API's sign-up is open to anyone.

```bash
git clone https://github.com/fahmykamal/dashboard.git ~/dashboard
cd ~/dashboard
cp .env.example .env          # then set DASH_SESSION_SECRET
docker compose up -d --build
```

`.env` is never committed. It carries the session secret and the port bindings:
the API stays on loopback (the web container reaches it over the compose
network) and the web container is published on `8081` for Caddy to proxy to.

Pushes to `main` run CI (compose validate + image build) and then deploy over
SSH, but only after the build passes. The images are built on the VM, so a
deploy takes a few minutes.

### Locally

Two terminals, Python 3.12+ and Node 20+:

```bash
# API
cd apps/api
uv venv && uv pip install -e ".[dev]"
uvicorn app.main:app --reload --port 8000

# Frontend
cd apps/web
npm install
npm run dev
```

The frontend is on <http://localhost:5173> and proxies `/api` to the API, so
the session cookie works without any CORS configuration.

### Tests

```bash
cd apps/api && pytest tests -q      # 75 backend tests
cd apps/api && ruff check app tests
cd apps/web && npm run typecheck && npm run build

# End-to-end through the API.
python scripts/smoke_test.py

# End-to-end through a real browser (needs the app running).
cd apps/web && npm run test:browser

# Editor regression: chart resizing and widget removal.
cd apps/web && npm run test:regression
```

The browser test drives Chrome: it signs up, uploads the messy fixture,
imports it, opens the dataset, creates a dashboard, adds a widget, checks
that the chart actually painted pixels, saves, reloads and checks that the
widget came back.

The regression test seeds its dataset through the API from inside the signed-in
session and then works on the editor: it drags the resize handle and checks the
chart grows, and it removes a widget and checks it leaves the canvas and the
server. It needs the app running too, and `WEB_BASE` points it at a different
stack.

### Layout

```
apps/
  api/         FastAPI service: ingest, query, charts, auth, datasets, dashboards
  web/         React app: upload, dataset browser, dashboard editor, chart renderer
docs/          The specification this implementation follows
scripts/       End-to-end smoke test against a running API
```

## What works today

- Upload Excel/ODS/CSV, with header-row detection you can correct before
  anything is ingested.
- Column profiling with inferred types and roles: dimension, measure, temporal,
  identifier, boolean.
- A structured query layer. The client sends axes and aggregates, never SQL
  or a file path; the server resolves columns against the dataset catalog,
  compiles to SQL with bound parameters and runs it with DuckDB.
- Chart validity rules: the API says which chart types a dataset can support
  and why not for the rest.
- A dashboard editor with a drag-and-resize canvas, a widget builder, and
  eighteen chart types rendered from one ECharts path.
- Multi-tenant sessions, and every lookup scoped by the tenant that owns it.

## What is not built yet

- Sharing: there is no public, read-only dashboard link yet.
- Live sources: only file upload exists. The connector interface the other
  sources will implement is specified but not coded.
- PostgreSQL, S3, background jobs and billing: the configuration is ready for
  them, the code is not written.
- The `map` chart is a labelled bubble ranking, not a geographic projection.
  It needs a GeoJSON asset that is not in the repository yet.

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

The questions the whole product depends on, and where each one is answered now:

1. Is `calamine` fast enough, and does it read every format we need? — **Yes.**
   `python-calamine` reads xls, xlsx, xlsm, ods and xlsb.
2. How accurate is header detection on *real* customer spreadsheets? — **Not yet.**
   The detector handles titles above the header, blank leading rows and unit
   rows, but it has only been tested against our own fixtures.
3. Is DuckDB-over-Parquet fast enough? — **Yes**, over a local volume. S3 is not
   wired up.
4. Can an ECharts option built purely from JSON look good without per-type
   tuning? — **Mostly.** Eighteen chart types render from one path; the per-type
   polish in `docs/04-chart-spec.md` is not finished.
5. Is the `QuerySpec` → SQL builder simple enough to validate server-side? —
   **Yes.** It is validated before it compiles.

The single most valuable asset to build early is a **corpus of real messy
spreadsheets** (`apps/api/tests/fixtures/`). Every parser bug found in production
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
