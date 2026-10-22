# Roadmap, Risks & Open Questions

## 1. Milestones

The ordering principle: **de-risk the two unknowns first** (Excel parsing quality,
and whether the declarative chart config is actually pleasant to build), before
investing in auth, billing, and multi-tenancy.

### M0 — Spike (5 days)

The whole product's feasibility rests on this. Throwaway code, hard questions
answered.

Questions:
1. Can `calamine` read all four target formats fast enough? Benchmark against
   `openpyxl` on a real 50 MB workbook.
2. How accurate is header detection on 20 real customer spreadsheets? Collect a
   test corpus from actual users (the most valuable asset of this project).
3. Can DuckDB query Parquet over S3 with acceptable latency, and how does it
   compare to loading Parquet into memory?
4. Does an ECharts option built purely from a JSON config produce good-looking
   charts for bar/line/pie without per-type hand-tuning?
5. Is the `QuerySpec` → SQL builder straightforward enough that a chart config
   can be validated server-side?

Deliverable: a short document with answers, timings, and 5-10 sample dashboards
rendered from real messy files. **This spike should happen before any scaffolding.**

### M1 — Ingestion pipeline (2 weeks)

- Define the `Connector` interface (`09-data-sources.md` §3) and the shared
  profiling/type-inference pipeline it feeds. **Do this even though only the file
  connector ships in the MVP** — retrofitting the abstraction later is a rewrite.
- Upload flow: presigned S3 upload, dataset model, worker, status polling.
- Parsing with calamine; sheet selection; header detection; data-region detection.
- Type inference and semantic role inference.
- Profiling stats written to Postgres.
- Parquet writer with ZSTD.
- API endpoints from `05-api.md` §4.
- A minimal UI: upload → status → a raw preview table (no charts yet).

**Exit criteria:** a user uploads a messy real file and sees the right data in a
preview table within 60 seconds, without a human correcting anything.

### M2 — Query + charts (2.5 weeks)

- `QuerySpec` schema, SQL builder, DuckDB runner, filters, aggregations, time
  grain, top-N, caching.
- `POST /query` endpoint.
- The chart layer: registry, `ChartRenderer`, ECharts themes, the ECharts option
  builders for bar, line, area, pie, donut, KPI, table.
- The chart builder drawer with live preview, driven by the validity rules.
- Dataset page: column profile display.

**Exit criteria:** a user can pick a chart type, pick columns, and see a correct
chart. Invalid combinations are impossible to reach.

### M3 — Dashboard editor (2 weeks)

- Grid canvas with drag/resize, view/edit modes, responsive breakpoints.
- Widget frame: title, menu, states, warnings, cross-filter highlight.
- Global filters and cross-filtering with chips.
- Save/load, autosave, undo/redo, version conflict handling.
- Starter dashboard auto-generation.
- Dashboard list and detail pages.

**Exit criteria:** a user builds a 5-widget dashboard from a spreadsheet, saves
it, reloads it, and shares a read-only link.

### M4 — Multi-tenant SaaS (3 weeks)

- Auth: signup, login, sessions, password reset, email verification.
- Workspaces, memberships, roles.
- Postgres RLS enabled and the isolation test suite written.
- Quota service + plan limits.
- Audit log.
- Billing: Stripe checkout, webhooks, portal.
- Admin: tenant search, suspend, impersonate.

**Exit criteria:** two workspaces on the same deployment cannot see each other's
data (proven by the test suite), and a real card payment upgrades a workspace.

### M5 — Launch hardening (2 weeks)

- Public share links + expiry.
- PNG/PDF export (sandboxed renderer).
- Dashboard JSON export/import, templates gallery.
- Rate limiting, query guardrails, observability, error tracking.
- Security pass against `06-security.md` §14.
- Landing page, docs site, onboarding.
- External penetration test.

**Exit criteria:** the pre-launch checklist is green and a beta customer can onboard
without hand-holding.

### Post-MVP backlog (ordered by likely demand)

| Feature | Why |
| --- | --- |
| **Google Sheets connector** | The customer's source of truth is a live sheet. Removes the re-upload chore entirely — highest-value connector by far |
| Derived / calculated columns | Extremely common need ("revenue minus cost") |
| Global dashboard date filters | Already have the machinery |
| Database connector (snapshot mode) | Customers with a warehouse want the dashboard on top of it |
| Map charts | Sales data is geographic |
| Anomaly / trend annotations | Differentiator |
| Scheduled refresh for connected sources | Makes "refresh" invisible to the user |
| Alerts (email on threshold) | Retention driver |
| CSV folder / S3 connectors | ERP and ops exports |
| Query SQL escape hatch (read-only) | Power users will ask |
| Datasets joins | Powerful but complex |
| White-label embeddable dashboards | A distribution channel |
| Mobile view-only | Cheap to add, improves stickiness |

### Connector roadmap

| Connector | Phase | Effort | Why this order |
| --- | --- | --- | --- |
| `file_upload` (Excel/CSV) | **MVP (M1)** | 2 weeks | Proves the pipeline |
| `google_sheets` | Phase 2 | 2 weeks | Highest demand; OAuth + fingerprint-based change detection |
| `postgres` / `mysql` | Phase 2 | 3 weeks | Snapshot mode only — no live query pushdown |
| `csv_watch` (S3 folder) | Phase 3 | 1 week | Cheap once the connector interface exists |
| `s3_object` | Phase 3 | 1.5 weeks | Overlaps with `csv_watch` |
| SaaS APIs (Stripe, Shopify) | Phase 3+ | Per connector | Bespoke work; only when a specific customer needs it |

Each connector is ~1-3 weeks of work once the interface exists, and **none of them
touch the query layer, chart layer, or editor**. If a connector requires changing
those, the abstraction is wrong — fix the abstraction instead.

### Rough timeline

M0 → M5 is roughly **12-13 weeks** of focused work for a small team (2-3 engineers).
Solo, expect 6-8 months. The important thing is that M0-M3 produce something usable
before any of the SaaS machinery is built.

## 2. Risks

| # | Risk | Likelihood | Impact | Mitigation |
| --- | --- | --- | --- | --- |
| R1 | Excel files are far messier than expected; inference is wrong often | **High** | High | The import wizard (human confirmation). Collect a corpus of real files early and test against it continuously. Never fully automate |
| R2 | The declarative chart config becomes a straitjacket — some charts need real code | Medium | High | The registry pattern allows a per-type builder to do anything ECharts can. Only the *config* is constrained, not the renderer |
| R3 | Query performance on large datasets is insufficient | Medium | Medium | Aggregation pushdown, Parquet + ZSTD, DuckDB columnar, caching, group limits. Fall back to sampling with a clear UI notice if needed |
| R4 | Cross-tenant data leak | Low | **Critical** | Four independent isolation layers + a blocking test suite. Non-negotiable |
| R5 | Scope creep into "a full BI tool" | **High** | High | The non-goals list in `00-overview.md` §3. Say no out loud. Excel → dashboard, nothing else |
| R6 | Users expect joins/calculated fields and churn without them | High | Medium | Ship derived columns and refresh early in the post-MVP backlog; the wording in marketing should set expectations |
| R7 | ECharts memory leaks degrade the editor over time | Medium | Medium | Mandatory `dispose()` in the effect cleanup; a widget-remount stress test in CI |
| R8 | First users' files break the parser in ways we didn't anticipate | **High** | Medium | Defensive error handling with clear messages; a "report this file" button; fast iteration on the parser |
| R9 | Multi-tenant cost per customer exceeds the price | Medium | High | Track per-tenant storage and query cost from day one; the quota service makes it enforceable; add a plan with hard limits |
| R10 | Building the backend is too slow to validate the product | Medium | Medium | M0-M2 can be built as a **client-only prototype** (parse in the browser, store in IndexedDB, no auth) to validate the UX with users in weeks |
| R11 | Security review or penetration test finds something late | Low | High | Follow `06-security.md` from day one; budget for an external pentest before launch |
| R12 | Team has no Excel-domain expertise | Medium | Medium | Get a spreadsheet-heavy person in the user interviews; the import wizard's copy should be reviewed by them |

## 3. Open questions to resolve

These need answers before or during M0/M1.

| # | Question | Why it matters | Suggested owner |
| --- | --- | --- | --- |
| Q1 | Which formats does the target market actually use — `.xlsx` only, or do we need `.xls`/`.ods`? | Affects parser scope and test corpus | Product |
| Q2 | How large are typical files? Rows, MB, sheets? | Determines the performance budget and whether we need sampling | Product / spike |
| Q3 | Do we need multi-sheet datasets (cross-sheet relationships)? | Big architectural impact | Product |
| Q4 | Is the data usually "wide" (many columns) or "long"/tidy (few columns, many rows)? | Affects chart defaults and the pivot strategy | Product |
| Q5 | Will customers connect live sources (Google Sheets, a database) in the first 6 months, or is file upload enough to start? | Determines whether the Google Sheets connector is Phase 2 or later — but the **abstraction must exist in the MVP either way** | Product |
| Q6 | Which region must data be hosted in (EU/US) for the initial customers? | Affects infra region and the compliance posture | Product |
| Q7 | Do we need white-label / embedded dashboards in v1? | Affects the frontend routing and auth model | Product |
| Q8 | Pricing: per seat, per dataset, per workspace, or usage-based? | Affects the quota design and the Stripe integration | Product / Finance |
| Q9 | Do we need an audit trail visible to customers (SOC 2-style) or is the internal log enough? | Affects the audit UI | Product |
| Q10 | Should the free tier be a real usable product or a trial? | Affects acquisition strategy and cost exposure | Product |

## 4. Validation plan — how do we know it's working?

Metrics tracked from the first beta:

| Metric | Target | Why it's the right signal |
| --- | --- | --- |
| Time to first chart | < 3 min | The core promise |
| Upload → correct preview without manual correction | > 70% of files | Inference quality |
| Files needing ≥ 3 manual corrections in the wizard | < 15% | If this is high, the importer needs work |
| Dashboards created per workspace per week | > 2 | Real usage, not a demo |
| Week-4 workspace retention | > 40% | The only metric that really matters |
| Queries per dashboard view | 3-8 | Too few = empty dashboards; too many = performance problem |
| Support tickets about wrong numbers | < 5% of tickets | Correctness |

### A weekly "file of the week" review

Every week, take the 10 worst files users tried to upload and study what broke.
Keep a regression corpus in `tests/fixtures/excel/` and add a failing file for every
parser bug found. This corpus is the single most valuable testing asset in the
project — grow it relentlessly.

## 5. Repository layout (target)

```
/
├─ apps/
│  ├─ web/                     # React + Vite + TS
│  └─ api/                     # FastAPI
├─ packages/
│  └─ shared/                  # shared TS types (widget config, query spec)
│     └─ src/
│        ├─ chart-spec.ts      # the canonical types
│        └─ rules/              # validation rules mirrored from the server
├─ infra/
│  ├─ docker/
│  ├─ compose/                 # compose.yaml (dev), compose.prod.yaml
│  ├─ alembic/                 # migrations
│  └─ scripts/
├─ tests/
│  ├─ fixtures/excel/          # THE CORPUS — real-world messy files
│  ├─ integration/             # API + DB + DuckDB
│  └─ e2e/                     # Playwright
└─ docs/                       # these documents
```

### Monorepo tooling

- **pnpm workspaces** for the JS side; **uv** for the Python side.
- **Turborepo** (or Nx) for task orchestration and caching.
- Shared types are generated: the API's pydantic models → OpenAPI → TypeScript
  types (`openapi-typescript`), so the frontend never drifts from the backend.
  The chart-spec types are the exception — they are authored in
  `packages/shared` and imported by both sides (Python reads them via a generated
  Pydantic mirror).

### Local development

```bash
docker compose up -d postgres minio redis     # infrastructure only
pnpm dev                                     # Vite on :5173, FastAPI on :8000
```

One command brings up the full stack with pre-baked seed data: a workspace, a demo
user, and a demo dataset (a deliberately messy spreadsheet). The demo dataset is
both a dev convenience and a test fixture.
