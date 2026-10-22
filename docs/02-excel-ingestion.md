# Excel Ingestion

> **This is connector #1.** The `file_upload` connector. It implements the
> `Connector` interface described in `09-data-sources.md`, and everything after
> "here is a set of rows with headers" — profiling, type inference, role inference,
> Parquet writing — is **source-agnostic** and shared with every future connector.
> A database connector reuses §5, §6 and §7 verbatim.

This is where the product is won or lost. Excel files are not tables; they are human
documents that happen to be stored in a grid. The strategy is:

> **Never fully automate. Infer aggressively, then let a human confirm in 20 seconds.**

A wrong automatic guess that the user never sees produces a chart with wrong numbers.
A guess that the user confirms in 20 seconds is invisible friction.

## 1. File handling

### Accepted formats

| Format | Extension | Library support | Notes |
| --- | --- | --- | --- |
| Excel 2007+ | `.xlsx` | calamine | Primary target |
| Excel 97-2003 | `.xls` | calamine | Legacy, but customers still send these |
| Macro-enabled | `.xlsm` | calamine | **Macros are never executed**; we only read cell values |
| Excel binary | `.xlsb` | calamine | Rare, but cheap to support |
| OpenDocument | `.ods` | calamine | LibreOffice users |
| CSV | `.csv` | builtin | Out of scope for MVP; trivial to add later |

### Library choice: `python-calamine`

Chosen over `openpyxl` because:
- Rust-backed; roughly 5-20x faster on large workbooks (openpyxl is pure Python and
  dominated by cell-by-cell overhead).
- Reads every format we accept through one API.
- Returns strongly-typed cells (`DateTime`, `Float`, `String`, `Bool`, `Error`),
  which is exactly what type inference needs.

`openpyxl` remains a fallback for `.xlsm` if calamine mishandles a specific file —
decided during the spike (see `08-roadmap.md`).

### Security checks before parsing

Performed on the raw bytes, before any parsing library touches the file:

1. **Magic-byte check**, not just extension. `.xlsx`/`.xlsm`/`.xlsb` are ZIP
   containers (`PK\x03\x04`); `.xls`/`.ods` have their own signatures.
2. **ZIP-bomb guard**: for OOXML files, read the central directory and sum the
   declared uncompressed sizes. Reject if the ratio exceeds ~100x or the total
   uncompressed size exceeds a hard cap (e.g. 2 GB) — before extraction.
3. **Entry-count cap**: reject ZIPs with more than e.g. 5,000 entries.
4. **Password-protected files**: detect and fail fast with a clear message
   ("this file is password protected — remove the password and re-upload").
5. **Size cap** by plan, enforced at the presigned-upload layer.
6. **No macro execution, ever.** We never shell out to Excel, never use COM
   automation, never load VBA. Macros are simply not read.

### Upload path

```
Browser → POST /api/v1/datasets/uploads (init)
            ← { upload_url, dataset_id, headers: {...} }   # S3 presigned PUT
Browser → PUT upload_url (direct to S3, file never touches our servers)
Browser → POST /api/v1/datasets/{id}/ingest   { source_filename }
            → dataset.status = 'queued'
            → arq enqueue(parse_dataset, dataset_id)
Worker  → parse → profile → parquet → dataset.status = 'ready'
Browser → GET  /api/v1/datasets/{id}          # poll status
```

Direct-to-S3 upload means large files never proxy through the API, which keeps API
instances small and makes the ingest bandwidth cost linear with S3 only. The API
issues a presigned PUT scoped to `tenants/{tenant_id}/datasets/{dataset_id}/source/`
— the client cannot write anywhere else.

## 2. Sheet selection

A workbook often has many sheets, most of them irrelevant (cover pages, notes,
pivot scratch areas). The importer ranks sheets and presents the best one first.

Score each sheet:

```
score = 0.35 * density          # non-empty cells / (rows * cols)
      + 0.25 * tabularity       # rows that share the same non-empty column pattern
      + 0.20 * column_count_norm# log-scaled number of columns
      + 0.10 * recency          # later sheets often contain the actual export
      + 0.10 * data_purity      # ratio of numeric cells
```

Sheets whose used range is tiny (e.g. ≤ 3 non-empty cells) are filtered out
entirely. The user can override the selection; the wizard shows all sheets ranked
with their row/column counts so the choice is informed.

## 3. Header detection

The header is often not on row 1. Real files have a title row, a blank row, a
reporting-period row, and then the header.

Algorithm — for each candidate row in the first 30 rows:

```
+  score if the row is mostly non-empty
+  score if values are mostly strings (headers rarely contain numbers)
+  score if values are unique (headers rarely repeat)
+  score if the row below it is dense (data usually follows the header)
-  heavy penalty if the row contains few cells relative to the sheet's median
-  penalty if any value looks like a date (row 1 is often "as of 2026-03-31")
```

Tie-break toward the row that maximises (non-empty string count) while requiring the
next row to have ≥ 50% of its cells populated.

**Always surface the guess.** The wizard shows the detected header row highlighted in
a preview grid, and the user can click any other row to re-detect from there. This is
a single, high-leverage interaction.

### Header hygiene

Once the header row is chosen:

- Trim whitespace and control characters from each name.
- Collapse internal runs of whitespace to a single space.
- Replace empty headers with `Column N` (preserving ordinal so it stays stable).
- Detect duplicate headers → suffix `#2`, `#3` and flag in the UI so the user can
  rename. Duplicates are fatal for group-by, so this must be visible.
- Keep the **original** text in `source_name`; the cleaned version goes in `name`.
  Dashboards reference the stable `key`.

## 4. Data region detection

Excel's "used range" includes cells that were merely formatted or once contained
data. Trusting it yields hundreds of empty phantom columns.

Algorithm:
1. Read the sheet with a generous max row/col bound.
2. For each row, compute the highest index of a non-empty cell → `row_extent`.
3. For each column, compute the highest index of a non-empty cell → `col_extent`.
4. Trim trailing rows and columns where the extent collapses (i.e. beyond the last
   row/column that has any non-empty value), then also trim trailing rows/columns
   that are ≥ 99% empty inside the remaining range.
5. Rows entirely empty inside the region are dropped (and counted, shown to the user:
   "12 empty rows skipped").

## 5. Type inference

For each column, over the data region (sampled):

### Sampling

- Rows ≤ 200,000 → use all rows.
- Rows > 200,000 → deterministic sample of the first 200,000 rows plus a strided
  sample across the remainder (every Nth row) so the sample isn't biased to the
  head of the file. The *full* dataset is always what gets written to Parquet;
  sampling only affects profiling.

### Inference ladder

For each value, in order:

1. **Empty** → null (blank, empty string after strip, or Excel error cells).
2. **Boolean** → `TRUE`/`FALSE`/`Yes`/`No`/`Y`/`N`/`0`/`1` — only when the column is
   near-uniformly boolean (≥ 95% parse rate *and* ≤ 2 distinct values).
3. **Datetime** → try, in order:
   - Python `datetime` / `date` objects already produced by calamine (cell was
     date-formatted) — highest confidence.
   - ISO 8601 (`2026-03-31`, `2026-03-31T10:20:00Z`).
   - A curated set of common formats (`%Y-%m-%d`, `%d/%m/%Y`, `%m/%d/%Y`,
     `%d-%m-%Y`, `%Y/%m/%d`, `%b %d, %Y`, `%d %b %Y`, `%Y-%m-%d %H:%M:%S`).
   - Excel serial number **only if** the column is also flagged date-formatted.
4. **Integer** → parses cleanly as an integer and round-trips exactly.
5. **Float** → parses as a float. Handles `"1,234.56"`, `"€1,234.56"`, `"(1,234.56)"`
   (accounting negatives), `"12%"` (percent → divide by 100 and remember the unit),
   trailing `-`/`+`, and non-breaking spaces.
6. **String** → everything else.

A column's final type is decided by **consensus with a threshold**: a type wins if it
parses for ≥ 90% of non-null values. Below that, the column falls back to string.
Values that fail to parse are stored as null with the raw text kept in a
`parse_errors` sidecar (never silently coerced).

### Locale hazard

`dd/mm/yyyy` vs `mm/dd/yyyy` is genuinely ambiguous for values ≤ 12. Resolution:
- If any value in the column has a day component > 12, the format is unambiguous.
- If ambiguous, and the workbook/locale is unknown, default to **ISO-like**
  `yyyy-mm-dd` first, then `dd/mm/yyyy` (European default), and flag the column
  `ambiguous_date_format` in the wizard so the user can pick. The wizard shows a
  preview of parsed dates — a human resolves this in two seconds.

## 6. Semantic role inference

Type is not enough; the product needs to know what a column is *for*.

| Role | Rule |
| --- | --- |
| `temporal` | data_type is date/datetime |
| `boolean` | data_type is bool |
| `identifier` | distinct_ratio ≥ 0.98 **and** row_count ≥ 50, **or** name matches `^(id\|.*_id\|.*id)$`, `code`, `sku`, `ref`, `uuid`, `zip`, `postal`, `phone`, `email` |
| `measure` | data_type is int/float/decimal **and** not an identifier **and** (distinct_ratio ≤ 0.5 or name matches numeric-ish hints like `amount`, `price`, `qty`, `count`, `total`, `sum`, `revenue`, `cost`, `rate`) |
| `geo` | name matches `country`, `region`, `city`, `state`, `province`, `latitude`, `longitude` — a hint only, flagged for future map charts |
| `dimension` | everything else (strings, low-cardinality numbers) |

Ambiguity worth handling explicitly: **an integer column with high cardinality** is
usually an ID (`CustomerID`, `OrderNumber`). Rule: integer + distinct_ratio > 0.5 +
name not matching a measure hint → `identifier`, not `measure`. Users can override.

The `unit` field is inferred from the name suffix (`Revenue (USD)` → `USD`,
`Margin %` → `%`) and used by the number-formatting layer.

## 7. Profiling

Computed during ingest and stored in `dataset_columns`:

| Stat | For | Used for |
| --- | --- | --- |
| `null_count`, `null_ratio` | all | data-quality badge, filter UI |
| `distinct_count`, `distinct_ratio` | all | role inference, chart suitability |
| `min`, `max` | numeric/date | axis hints, filter defaults |
| `mean`, `stddev` | numeric | distribution, KPI display |
| `top_values` (top 20) | categorical | quick filter chips, "top N" suggestions |
| `sample_values` (first 10 non-null) | all | column preview |
| `numeric` histogram summary (min/max/bins) | numeric | automatic histogram chart |

`distinct_count` uses an exact count when `row_count ≤ 1,000,000`, otherwise
HyperLogLog (approximate, ±2%) — the distinction is surfaced in the API as
`distinct_exact: bool`.

## 8. The import wizard (UX)

Four steps. The system pre-fills everything; the user's job is to *spot the wrong
thing*, not to fill in a form.

### Step 1 — Sheet & header row

- Sheet list on the left, ranked, each showing `rows × cols` and a score badge
  ("likely data").
- On the right, a preview grid of the selected sheet with the **candidate header
  row highlighted**. Clicking any row selects it as the header.
- A banner explains *why* a row was chosen: "Row 3 looks like a header — 12 unique
  text labels, with data below."
- Toggle: "First column is a row label" (adds an implicit index dimension, common
  in survey exports).

### Step 2 — Column types

A table of columns:

```
| Column        | Detected type | Role       | Sample values               | ⚑ |
| Region        | text          | dimension  | North, South, East…         |   |
| OrderDate     | date          | temporal   | 2026-01-14, 2026-02-02…     |   |
| Revenue       | number (2 dp) | measure    | 1204.50, 990.10…            |   |
| CustomerID    | integer       | identifier | 88121, 88122…               | ⚑ |
| OrderDate (2) | date ?        | temporal   | …                           | ⚑ |
```

Each row has a type dropdown (text / number / integer / currency / percent / date /
datetime / boolean) and a role dropdown (dimension / measure / temporal / identifier).
Edits are instant and local; nothing is re-parsed. Changed rows get a `⚑` marker and
`is_user_adjusted = true` is persisted so the importer never overrides them on
refresh.

### Step 3 — Rows & trimming

- "We skipped 12 completely empty rows and 3 trailing empty columns."
- Option to drop rows where *all* selected dimension columns are null (common with
  subtotal rows) — default on.
- Option to skip the first N rows (repeated headers in appended exports).
- Sheet-level include/exclude.

### Step 4 — Confirm

Summary: `3 sheets included · 48,201 rows · 12 columns · estimated size 6.2 MB`.
A green **"Create dataset"** button. The full detail view of the profile is available
afterwards on the dataset page.

### Why the wizard is the product

It converts an unsolvable automation problem into a solvable human-in-the-loop
problem, and it makes the user feel informed rather than at the mercy of a black box.
Every real BI tool that skips this step has a support burden proportional to file
messiness.

## 9. Ingest pipeline (worker)

```python
async def parse_dataset(dataset_id: UUID) -> None:
    ds = await mark(dataset_id, status="parsing", detail="Downloading source…")
    raw = await download_source(ds.source_key)          # memory-bounded streaming

    await mark(dataset_id, status="parsing", detail="Validating workbook…")
    validate_container(raw)                              # zip-bomb, signature, password

    await mark(dataset_id, status="parsing", detail="Reading sheets…")
    sheets = read_workbook(raw)                          # calamine

    for sheet in sheets:
        region = detect_data_region(sheet)
        header = detect_header(sheet, region)
        columns, rows = profile_columns(sheet, region, header)
        await write_parquet(sheet, columns, rows)        # to S3, temp then move
        await save_sheet_metadata(sheet, columns)

    await mark(dataset_id, status="ready", parsed_at=now())
```

Operational details:
- All work is streaming/chunked. Peak memory bounded by ~a few hundred MB regardless
  of file size, by reading in row batches and writing Parquet row groups
  incrementally.
- **Atomic publish**: Parquet is written to a temp prefix and moved into place on
  success, so a crashed job never leaves a half-written sheet that a query could
  read.
- Idempotency: the job key is `dataset_id`; re-running it re-parses from scratch
  (safe, and lets us add a "re-parse" button).
- Failures store `error_code` + `error_message` shown verbatim in the UI:
  `PARSE_FAILED`, `PASSWORD_PROTECTED`, `ZIP_BOMB`, `UNSUPPORTED_FORMAT`,
  `EMPTY_FILE`, `NO_DATA_ROWS`.
- Progress: `status_detail` updated as the work advances; the UI polls with a 2s
  interval and stops on a terminal state.

## 10. Performance targets

| Input | Target ingest time | Notes |
| --- | --- | --- |
| 10 MB, 50k rows, 3 sheets | < 15 s | |
| 50 MB, 500k rows, 1 sheet | < 90 s | |
| 200 MB, 2M rows | < 6 min | Rejected above the plan limit anyway |
| Query (1M rows, grouped, 10 groups) | < 500 ms | DuckDB over Parquet, cached |

If ingest exceeds the timeout for a customer's file, the job is retried with a larger
budget, then fails with a message suggesting the file be split or reduced — never a
silent timeout.
