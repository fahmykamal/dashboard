# Query Layer

The server turns a **structured query** into SQL, runs it against Parquet with
DuckDB, and returns rows. The client never sends SQL or a file path.

## 1. Why structured queries, not SQL strings

Allowing users to type SQL is tempting for a BI product but is the wrong trade for
the MVP:

- It is an injection surface unless the whole thing is sandboxed, and sandboxing
  DuckDB's SQL dialect for arbitrary users is its own project.
- It exposes physical table names and storage layout.
- It cannot be validated against a column schema, so a typo fails at query time
  instead of in the editor.
- It turns every support conversation into "what did you type?".

A `QuerySpec` is JSON, fully schema-validated with pydantic, and it maps 1:1 onto
what the chart builder UI can produce. It also gives us a clean place to add
aggregation pushdown, limits, and caching.

**Later**, we can add a SQL escape hatch: a read-only mode where user SQL is parsed,
validated against an allowlist of tables/functions, and rewritten to point at the
tenant's Parquet. The `QuerySpec` layer stays as the default path.

## 2. The `QuerySpec`

```jsonc
{
  "dataset_id": "9f2c…",
  "sheet_id":   "3a71…",

  "axes": {
    "x":      { "key": "region",       "role": "dimension" },
    "series": { "key": "product_line", "role": "dimension" },  // optional
    "y": [
      { "key": "revenue", "role": "measure", "agg": "sum", "alias": "Revenue" }
    ]
  },

  "filters": [
    { "key": "year",  "op": "eq",  "value": 2025 },
    { "key": "region","op": "in",  "value": ["North", "South"] }
  ],

  "sort":   { "by": { "key": "revenue" }, "dir": "desc" },
  "limit":  10,
  "offset": 0,

  "time": { "grain": "auto" },      // hour|day|week|month|quarter|year|auto
  "options": { "top_n": 10, "include_other": true, "fill_missing": "zero" }
}
```

Every `key` refers to a column in `dataset_columns`. The server resolves `key` →
stored Parquet column name and validates the role matches what the query asks for.

### Filter operators

| Op | Applies to | SQL |
| --- | --- | --- |
| `eq`, `neq` | any | `col = $1` |
| `in`, `nin` | any | `col IN ($1,$2,…)` |
| `gt`, `gte`, `lt`, `lte` | numeric, date | `col > $1` |
| `between` | numeric, date | `col BETWEEN $1 AND $2` |
| `contains`, `starts_with`, `ends_with` | string | `col ILIKE $1` (value wrapped in `%`) |
| `is_null`, `not_null` | any | `col IS NULL` / `IS NOT NULL` |
| `in_range` (slider) | numeric, date | `col BETWEEN $1 AND $2` |

## 3. SQL generation

### 3.1 Identifier safety

Column identifiers cannot be parameterised, so they are validated against an
allowlist and then quoted:

```python
def quote_ident(name: str) -> str:
    # name comes from our own catalog, never from the client
    if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', name):
        raise QueryValidationError("invalid column name")
    return '"' + name.replace('"', '""') + '"'
```

The physical column names in Parquet are generated at ingest time by the importer
(`col_0007`, `col_0012`, …) and are guaranteed to match the regex. Display names
live only in Postgres. So **there is no path from client input to an identifier** —
the client supplies a `key`, the server maps it to a physical name it already owns.

### 3.2 Example

Input:

```jsonc
{
  "axes": {
    "x": { "key": "region", "role": "dimension" },
    "y": [ { "key": "revenue", "role": "measure", "agg": "sum" } ]
  },
  "filters": [ { "key": "year", "op": "eq", "value": 2025 } ],
  "sort": { "by": { "key": "revenue" }, "dir": "desc" },
  "limit": 10
}
```

Generated SQL:

```sql
SELECT
    "col_0003"                      AS "x",
    SUM("col_0007")                 AS "y_0"
FROM read_parquet($1)              -- ['s3://bucket/tenants/{tid}/datasets/{did}/sheets/{sid}/*.parquet']
WHERE "col_0011" = $2              -- 2025
GROUP BY 1
ORDER BY 2 DESC
LIMIT 11
```

Parameters are bound, never interpolated.

### 3.3 Aggregations

| `agg` | SQL | Notes |
| --- | --- | --- |
| `sum` | `SUM(x)` | |
| `avg` | `AVG(x)` | |
| `count` | `COUNT(*)` | Row count; ignores the measure column entirely |
| `count_distinct` | `COUNT(DISTINCT x)` | |
| `min` / `max` | `MIN(x)` / `MAX(x)` | |
| `median` | `MEDIAN(x)` | DuckDB has `MEDIAN`; also `QUANTILE_CONT(x, 0.5)` |
| `p90` | `QUANTILE_CONT(x, 0.9)` | |
| `stddev` | `STDDEV(x)` | |

`count` on a measure column counts non-null values (`COUNT(x)`); `count_distinct` on a
dimension counts distinct members.

### 3.4 Time grain

`grain: "auto"` picks the grain from the span between min and max of the temporal
column:

| Span | Grain |
| --- | --- |
| ≤ 2 days | `hour` |
| ≤ 90 days | `day` |
| ≤ 2 years | `week` or `month` (whichever yields ≤ 120 buckets) |
| > 2 years | `month` or `quarter` (whichever yields ≤ 120 buckets) |

```sql
date_trunc('month', "col_0009") AS "x"
```

`fill_missing` (`zero` | `gap` | `none`) controls whether empty periods are emitted
as zeros or left as gaps. Time series with `gap` look honest; with `zero` they look
continuous. Default `zero` for bars, `gap` for lines.

### 3.5 Series (grouped/stacked)

```jsonc
"axes": {
  "x":      { "key": "month",   "role": "temporal" },
  "series": { "key": "channel", "role": "dimension" },
  "y": [ { "key": "revenue", "role": "measure", "agg": "sum" } ]
}
```

```sql
SELECT date_trunc('month', "col_0009") AS "x",
       "col_0004"                     AS "series",
       SUM("col_0007")                AS "y_0"
FROM read_parquet($1)
GROUP BY 1, 2
ORDER BY 1
```

The result is returned as a **long/tidy** format — `{x, series, y_0}` rows — which the
ECharts adapter pivots into per-series arrays. Long format is the right wire format:
it is stable across series counts and trivially aggregatable.

### 3.6 Top-N with "Other"

For bar/pie charts with many categories:

```sql
WITH ranked AS (
  SELECT "col_0003" AS k, SUM("col_0007") AS v
  FROM read_parquet($1)
  GROUP BY 1
),
top AS (SELECT k, v FROM ranked ORDER BY v DESC LIMIT $2)
SELECT CASE WHEN r.k IN (SELECT k FROM top) THEN r.k ELSE '__other__' END AS k,
       SUM(r.v) AS v
FROM ranked r
GROUP BY 1
```

Default `top_n = 10` for bars, `7` for pies (with `__other__` collapsing the tail).

## 4. Safety, limits, and quotas

### Query guardrails

| Guard | Value | Purpose |
| --- | --- | --- |
| Max rows returned | 5,000 | Protect the browser |
| Max raw rows scanned | 50,000,000 | Stop a runaway scan |
| Max query wall time | 30 s | DuckDB `SET statement_timeout` / interrupt |
| Max concurrent queries per tenant | 5 | Fairness |
| Max filters | 20 | Prevent pathological filter strings |
| Max groups returned | 1,000 | Protect the browser and the chart |
| `LIMIT` always applied | yes | Defence in depth |

A query that would exceed the group cap is **not** silently truncated. It returns
`409 GROUP_LIMIT_EXCEEDED` with the actual distinct count and a hint: "This chart
would produce 12,438 groups. Add a filter or switch to a summary table."

### DuckDB execution

```python
con = duckdb.connect(config={"enable_external_access": True,
                             "threads": 4,
                             "memory_limit": "2GB"})
```

- The Parquet glob is constructed server-side from the tenant's own dataset/sheet ids.
  The client cannot influence the path.
- `enable_external_access` is on (we need S3/HTTP reads) but **write paths are never
  exposed**, and no user-supplied path can reach the FROM clause.
- Reads over S3 use the same IAM credentials as the API, but scoped by a prefix.
  Where the platform allows it, prefer per-tenant credentials or a signed-prefix
  helper so a bug cannot read another tenant's prefix.
- Every connection is closed after use; a small pool is kept warm (DuckDB connections
  are cheap but not free).

### Caching

Query results are cached in Redis keyed by a hash of
`(tenant_id, dataset_version, sheet_id, canonical_query_spec)`.

- TTL: 60 s for interactive queries, 300 s for dashboard "share link" renders.
- Invalidation: bumping a dataset version clears that dataset's cache entries.
  Redis keys are namespaced `q:{tenant_id}:{dataset_id}:*` so invalidation is a
  `SCAN` over the prefix or a version token embedded in the key. Prefer the version
  token: include `dataset.version` in the key and bump it on re-ingest — then old
  entries expire naturally and invalidation is O(1).

## 5. Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/api/v1/query` | Run a `QuerySpec`, return rows |
| `POST` | `/api/v1/query/preview` | Same, but returns a shape summary + a small sample without scanning |
| `POST` | `/api/v1/filter-values` | Distinct values of a column for a filter dropdown (uses `top_values` when cached, else a `LIMIT`ed `GROUP BY`) |

### Response shape

```jsonc
{
  "columns": [
    { "key": "x",      "name": "Month",   "type": "date" },
    { "key": "series", "name": "Channel", "type": "string" },
    { "key": "y_0",    "name": "Revenue", "type": "number", "unit": "USD" }
  ],
  "rows": [
    { "x": "2026-01-01", "series": "Direct", "y_0": 18230.4 },
    { "x": "2026-01-01", "series": "Partner", "y_0": 9310.1 }
  ],
  "meta": {
    "row_count": 24,
    "truncated": false,
    "elapsed_ms": 143,
    "cached": false,
    "warnings": []
  }
}
```

`warnings` carries non-fatal advisories surfaced in the UI, e.g.
`"12 categories grouped into 'Other'"`, `"Date format was ambiguous; interpreted as dd/mm/yyyy"`.

## 6. Cross-filtering

Clicking a bar applies a filter to *other* widgets on the same dashboard.

Design:

- The dashboard holds a `crossFilter` list of active filters, each
  `{ sourceWidgetId, key, op, value }`.
- A widget's effective query = its own `filters` + the cross-filters that apply to it.
- By default a cross-filter is **excluded from the widget that produced it**
  (standard BI behaviour: the clicked bar stays highlighted, not filtered to one
  segment). Users can opt into "filter this chart too".
- Filters are shown as removable chips above the canvas: `Region = North  ✕`.
- "Reset filters" clears all cross-filters.

Implementation: the client computes the effective `QuerySpec` per widget and issues
one query per widget. With N widgets, N queries — acceptable for N ≤ 12, and the
Redis cache absorbs repeats. Do **not** try to solve cross-widget totals or
"highlight shared categories" in the MVP; that is a full BI calculation engine.

## 7. Error model

```jsonc
{
  "error": {
    "code": "GROUP_LIMIT_EXCEEDED",
    "message": "This chart would produce 12,438 groups.",
    "detail": "Add a filter, or use a summary table instead of a chart.",
    "recoverable": true,
    "meta": { "group_count": 12438, "limit": 1000 }
  }
}
```

| Code | HTTP | Meaning |
| --- | --- | --- |
| `QUERY_VALIDATION_FAILED` | 422 | The `QuerySpec` is malformed |
| `COLUMN_NOT_FOUND` | 422 | A referenced column key doesn't exist in this dataset |
| `COLUMN_ROLE_MISMATCH` | 422 | Column exists but has the wrong semantic role |
| `GROUP_LIMIT_EXCEEDED` | 409 | Too many distinct groups |
| `QUERY_TIMEOUT` | 504 | Exceeded the 30 s budget |
| `DATASET_NOT_READY` | 409 | Still ingesting |
| `DATASET_DELETED` | 410 | Gone |
| `QUOTA_EXCEEDED` | 402 | Plan limit reached |
| `RATE_LIMITED` | 429 | Too many queries |

All errors are machine-readable by code so the frontend can react precisely (e.g.
`GROUP_LIMIT_EXCEEDED` opens a "filter this chart" prompt instead of a generic
error toast).
