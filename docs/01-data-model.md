# Data Model

Two storage systems with a strict division of labour:

- **PostgreSQL** — identity, tenancy, metadata, permissions, dashboard configs.
- **Object storage (S3/MinIO)** — the actual data rows, as Parquet.

## 1. Division of responsibility

| Question | Lives in |
| --- | --- |
| Who is this user and what may they touch? | Postgres (`tenants`, `users`, `memberships`) |
| What sources are connected, and how are they configured? | Postgres (`data_sources`) |
| Which snapshots exist, and are they ready? | Postgres (`datasets`) |
| What columns exist, what are their types, what do they look like? | Postgres (`dataset_columns`) |
| What does each dashboard render? | Postgres (`dashboards.config` → JSONB) |
| What are the actual rows? | Parquet in S3 |
| What does the user currently see on a chart? | Computed on demand by DuckDB, cached in Redis |

## 2. Postgres schema

### 2.1 Tenancy

```sql
CREATE TABLE tenants (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    slug            TEXT NOT NULL UNIQUE,          -- URL-safe workspace slug
    name            TEXT NOT NULL,
    plan            TEXT NOT NULL DEFAULT 'free',   -- free | starter | team | business
    status          TEXT NOT NULL DEFAULT 'active',-- active | suspended | deleted
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    deleted_at      TIMESTAMPTZ
);

CREATE TABLE users (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email           CITEXT NOT NULL UNIQUE,
    password_hash   TEXT,                           -- Argon2id; NULL for SSO-only users
    name            TEXT NOT NULL,
    is_platform_admin BOOLEAN NOT NULL DEFAULT false,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_login_at   TIMESTAMPTZ
);

CREATE TABLE memberships (
    tenant_id       UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    user_id         UUID NOT NULL REFERENCES users(id)   ON DELETE CASCADE,
    role            TEXT NOT NULL,                  -- owner | admin | editor | viewer
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, user_id)
);
```

Roles: `owner` (billing, delete workspace, manage admins) › `admin` (manage members,
datasets, dashboards) › `editor` (create/edit datasets and dashboards) ›
`viewer` (view and share dashboards, cannot edit).

### 2.2 Sources & datasets

A **data source** is a configured connection; a **dataset** is an immutable snapshot
of that source. The split is what makes refresh work uniformly across connectors
(see `09-data-sources.md`).

```sql
CREATE TABLE data_sources (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    kind            TEXT NOT NULL,          -- file_upload | google_sheets | s3_object | postgres | csv_watch
    name            TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'active',  -- active | needs_reauth | error | deleted
    config          JSONB NOT NULL DEFAULT '{}'::jsonb,  -- kind-specific; secrets encrypted at rest
    sync_mode       TEXT NOT NULL DEFAULT 'manual',     -- manual | scheduled
    schedule        TEXT,                   -- cron expression when sync_mode = scheduled
    last_synced_at  TIMESTAMPTZ,
    last_error      TEXT,
    created_by      UUID REFERENCES users(id) ON DELETE SET NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    deleted_at      TIMESTAMPTZ
);

CREATE INDEX ON data_sources (tenant_id, kind) WHERE deleted_at IS NULL;
```

A plain file upload creates a `file_upload` source only if the user names it as a
repeatable "upload slot"; otherwise the upload produces a source-less dataset
(`datasets.source_id IS NULL`). Either way the snapshot provenance is recorded on
the dataset.

```sql
CREATE TABLE datasets (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    source_id       UUID REFERENCES data_sources(id) ON DELETE SET NULL,
    name            TEXT NOT NULL,
    description     TEXT,

    -- provenance of the snapshot
    source_filename TEXT,                   -- null for non-file sources
    source_format   TEXT,                   -- xlsx | xls | xlsm | ods | xlsb | csv | table
    source_key      TEXT,                   -- S3 key of the raw upload, when file-based
    source_bytes    BIGINT,
    source_sha256   TEXT,

    -- ingest state
    status          TEXT NOT NULL DEFAULT 'uploading',
        -- uploading | queued | parsing | profiling | ready | failed | deleted
    status_detail   TEXT,                           -- human-readable progress note
    error_code      TEXT,
    error_message   TEXT,

    -- derived stats
    total_rows      BIGINT,
    total_columns   INT,
    parsed_at       TIMESTAMPTZ,
    created_by      UUID REFERENCES users(id) ON DELETE SET NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    deleted_at      TIMESTAMPTZ
);

CREATE INDEX ON datasets (tenant_id, created_at DESC) WHERE deleted_at IS NULL;
```

`status_detail` powers a progress line in the UI ("Reading Sheet3…", "Profiling
column 12 of 34…"). Perceived speed is a product feature.

```sql
CREATE TABLE dataset_sheets (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    dataset_id      UUID NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
    ordinal         INT NOT NULL,
    name            TEXT NOT NULL,                  -- as it appears in the workbook
    normalized_name TEXT NOT NULL,                  -- trimmed/collapsed whitespace
    is_visible      BOOLEAN NOT NULL DEFAULT true,  -- user hid it in the wizard
    header_row      INT NOT NULL DEFAULT 1,         -- 1-based row of the header
    data_start_row  INT NOT NULL,                   -- 1-based first data row
    row_count       BIGINT,
    column_count    INT,
    parquet_prefix  TEXT,                           -- S3 prefix for this sheet's rows
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (dataset_id, normalized_name)
);
```

```sql
CREATE TABLE dataset_columns (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    dataset_id      UUID NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
    sheet_id        UUID NOT NULL REFERENCES dataset_sheets(id) ON DELETE CASCADE,

    ordinal         INT NOT NULL,                   -- position in the sheet
    source_name     TEXT NOT NULL,                  -- exact cell text in the header
    name            TEXT NOT NULL,                  -- display name, cleaned
    key             TEXT NOT NULL,                  -- stable identity key (see §4)

    data_type       TEXT NOT NULL,                  -- string|int|float|bool|date|datetime|decimal
    semantic_role   TEXT NOT NULL,                  -- dimension|measure|temporal|identifier|boolean|geo
    unit            TEXT,                           -- optional: USD, kg, %, ...

    -- profile stats
    null_count      BIGINT,
    distinct_count  BIGINT,
    distinct_ratio  FLOAT,
    min_value       TEXT,
    max_value       TEXT,
    mean_value      DOUBLE PRECISION,
    stddev_value    DOUBLE PRECISION,
    top_values      JSONB,                          -- [{value, count}] for categoricals
    sample_values   JSONB,                          -- [] first non-null values

    is_user_adjusted BOOLEAN NOT NULL DEFAULT false,-- user changed type/role in wizard
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (sheet_id, ordinal)
);

CREATE INDEX ON dataset_columns (dataset_id, key);
```

`top_values` powers a fast filter dropdown (facet) without re-scanning Parquet.

### 2.3 Dashboards

```sql
CREATE TABLE dashboards (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    name            TEXT NOT NULL,
    description     TEXT,
    visibility      TEXT NOT NULL DEFAULT 'private', -- private | workspace | public_link
    share_token     UUID UNIQUE,                    -- for public_link visibility
    config          JSONB NOT NULL DEFAULT '{}'::jsonb,
    version         INT NOT NULL DEFAULT 1,
    thumbnail_key   TEXT,                           -- S3 key of a rendered preview
    created_by      UUID REFERENCES users(id) ON DELETE SET NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    deleted_at      TIMESTAMPTZ
);

CREATE INDEX ON dashboards (tenant_id, updated_at DESC) WHERE deleted_at IS NULL;
```

`config` holds the widget list, layout, and global dashboard settings (see
`04-chart-spec.md` §2 for the full shape).

**Optimistic concurrency**: `version` is incremented on every write; the client sends
`If-Match: <version>`. A mismatch returns `409` with the current server copy so the
user can choose to overwrite or merge. Without this, two people editing the same
dashboard silently clobber each other.

### 2.4 Billing, quotas, audit

```sql
CREATE TABLE subscriptions (
    tenant_id            UUID PRIMARY KEY REFERENCES tenants(id) ON DELETE CASCADE,
    stripe_customer_id   TEXT,
    stripe_subscription_id TEXT,
    plan                 TEXT NOT NULL DEFAULT 'free',
    status               TEXT NOT NULL DEFAULT 'active', -- active | past_due | canceled
    current_period_end   TIMESTAMPTZ,
    seats                INT NOT NULL DEFAULT 1,
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE usage_counters (
    tenant_id   UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    metric      TEXT NOT NULL,   -- storage_bytes | dataset_count | query_count | member_count
    period      TEXT NOT NULL,   -- '2026-10' | '2026-10-22'
    value       BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY (tenant_id, metric, period)
);

CREATE TABLE audit_log (
    id          BIGSERIAL PRIMARY KEY,
    tenant_id   UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    actor_id    UUID REFERENCES users(id) ON DELETE SET NULL,
    action      TEXT NOT NULL,   -- dataset.upload, dashboard.create, user.invite, ...
    target_type TEXT,
    target_id   TEXT,
    metadata    JSONB,
    ip          INET,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX ON audit_log (tenant_id, created_at DESC);
```

## 3. Object storage layout

```
s3://{bucket}/
  tenants/
    {tenant_id}/
      sources/
        {source_id}/
          raw/{uuid}/{original_filename}      # raw pull from a connector, immutable
      datasets/
        {dataset_id}/
          source/
            {uuid}/{original_filename}          # raw upload, immutable
          sheets/
            {sheet_id}/
              part-0000.parquet
              part-0001.parquet
              _common_metadata.json              # schema, min/max stats for pruning
      dashboards/
        {dashboard_id}/
          thumbnail.png
      exports/
        {export_id}.png
```

**Why immutable raw sources**: re-parsing an updated file must never change what the
user sees until they explicitly refresh, and forensic debugging of "why is this number
wrong" requires the original bytes.

**Parquet layout choices**:
- One row group per ~100k rows; files capped at ~64 MB to keep parallelism sane.
- Compression: **ZSTD** (best speed/size ratio; Parquet-native, no decompression
  penalty at the DuckDB layer).
- Dictionary encoding on for low-cardinality dimensions, off for free-form text.
- `_common_metadata.json` written by PyArrow carries column statistics so DuckDB can
  prune row groups and files before reading them.

## 4. Column identity & schema drift

This is the subtle part, and it decides whether the product survives a customer
re-uploading "the same" spreadsheet next month.

### The key

Each column gets a stable `key`:

```
key = normalize(source_name) + "#" + sheet_ordinal_marker
normalize(s) = lower(trim(collapse_whitespace(strip_control_chars(s))))
```

e.g. `"  Revenue  "` → `revenue`. If two columns in a sheet normalize to the same
string, append `#2`, `#3`, etc. to keep them distinct.

Dashboards reference columns by `key`, **never** by ordinal and **never** by raw
header text.

### Re-ingest / refresh flow

```
user uploads a new file for dataset D
  → new dataset_sheets + dataset_columns rows created (new column ids)
  → we attempt to match new columns to old columns by key
  → dashboards of D are re-validated against the new schema
      ├─ every referenced key still exists → dashboard updated to new column ids, unchanged
      └─ a referenced key is missing     → widget marked broken
```

A broken widget is **not deleted**. It is flagged with `broken: true` and a reason
("Column `region_code` no longer exists in this file"). The UI shows it in place
with a "Fix" action that opens the builder with the column picker focused. Silently
dropping a chart is far worse than showing a broken one — the user may not notice
for a week and lose confidence in every number on the page.

Re-ingest is implemented by creating a **new dataset version** row and pointing
`datasets.current_version` at it; old versions are retained for 30 days so users can
roll back. (Simplified MVP: treat refresh as an explicit "Replace file" action with a
diff summary shown before applying.)

## 5. Data lifecycle

| Event | Action |
| --- | --- |
| Dataset created | Raw file → S3 (`source/`) |
| Dataset ready | Rows → Parquet under `sheets/{sheet_id}/` |
| Dataset deleted (soft) | `deleted_at` set; UI hidden; S3 retained 7 days for restore |
| Dataset purged (hard) | Rows + source deleted from S3; Postgres row deleted |
| Tenant deleted | Cascade Postgres; async S3 prefix wipe; Redis keys purged |
| Plan downgrade | Over-quota datasets marked `quota_exceeded`, ingestion blocked |

Retention policy per plan is a quota: free tier e.g. 500 MB stored and 3 datasets;
paid tiers configurable. Exceeding the quota **blocks new uploads** and surfaces the
upgrade path — it never silently deletes the customer's data.
