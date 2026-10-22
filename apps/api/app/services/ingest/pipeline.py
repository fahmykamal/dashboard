"""The ingest pipeline.

    workbook -> detect -> infer types -> profile -> Parquet

Everything here is source-agnostic. It operates on a rectangular grid of Python
values, so the file-upload connector and a future database connector share it
verbatim (docs/09-data-sources.md).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from app.services.ingest.detect import (
    Region,
    clean_header,
    detect_region,
    normalize_key,
    score_sheet,
)
from app.services.ingest.reader import SheetData, Workbook, WorkbookError, is_empty, open_workbook
from app.services.ingest.typing import ColumnType, infer_column_type

MAX_PROFILE_ROWS = 200_000
TOP_VALUES_LIMIT = 20


@dataclass
class IngestedColumn:
    ordinal: int
    source_name: str
    name: str
    key: str
    data_type: str
    semantic_role: str
    unit: str | None = None
    null_count: int = 0
    distinct_count: int = 0
    distinct_exact: bool = True
    min_value: str | None = None
    max_value: str | None = None
    mean_value: float | None = None
    stddev_value: float | None = None
    top_values: list[dict[str, Any]] = field(default_factory=list)
    sample_values: list[Any] = field(default_factory=list)
    ambiguous_date: bool = False
    parse_rate: float = 0.0


@dataclass
class IngestedSheet:
    name: str
    ordinal: int
    header_row: int
    data_start_row: int
    row_count: int
    column_count: int
    columns: list[IngestedColumn]
    parquet_files: list[str]
    score: float = 0.0
    skipped_empty_rows: int = 0
    candidate_scores: list[tuple[int, float]] = field(default_factory=list)


@dataclass
class IngestResult:
    sheets: list[IngestedSheet]
    total_rows: int
    total_columns: int
    source_format: str


# --- Arrow schema ---------------------------------------------------------

_ARROW_TYPES = {
    "string": pa.string(),
    "integer": pa.int64(),
    "float": pa.float64(),
    "boolean": pa.bool_(),
    "date": pa.date32(),
    "datetime": pa.timestamp("ms"),
}


def _arrow_schema(columns: list[IngestedColumn]) -> pa.Schema:
    fields = []
    for col in columns:
        fields.append(pa.field(col.key, _ARROW_TYPES[col.data_type], nullable=True))
    return pa.schema(fields)


def _coerce_value(raw: Any, column_type: ColumnType) -> Any:
    if is_empty(raw):
        return None
    if column_type.data_type == "date":
        value = column_type.coerce(raw)
        return value
    if column_type.data_type == "datetime":
        if isinstance(raw, dt.datetime):
            return raw
        value = column_type.coerce(raw)
        return dt.datetime.combine(value, dt.time()) if value else None
    if column_type.data_type == "boolean":
        return column_type.coerce(raw)
    if column_type.data_type == "integer":
        return column_type.coerce(raw)
    if column_type.data_type == "float":
        return column_type.coerce(raw)
    return column_type.coerce(raw)


def _profile_column(
    name: str,
    ordinal: int,
    values: list[Any],
    column_type: ColumnType,
) -> IngestedColumn:
    """Type, role and statistics for one column."""
    key = normalize_key(name) or f"column_{ordinal + 1}"
    column = IngestedColumn(
        ordinal=ordinal,
        source_name=name,
        name=name,
        key=key,
        data_type=column_type.data_type,
        semantic_role=column_type.semantic_role,
        unit=column_type.unit,
        ambiguous_date=column_type.ambiguous_date,
        parse_rate=round(column_type.parse_rate, 4),
    )

    coerced = [_coerce_value(v, column_type) for v in values]
    non_null = [v for v in coerced if v is not None]
    column.null_count = len(coerced) - len(non_null)

    if not non_null:
        return column

    # Distinct count and top values via Arrow's hash-based counting.
    try:
        array = pa.array(non_null, type=_ARROW_TYPES[column_type.data_type])
        counts = pc.value_counts(array)
        values = counts.field("values").to_pylist()
        frequencies = counts.field("counts").to_pylist()
        pairs = list(zip(values, frequencies, strict=True))
        column.distinct_count = len(pairs)
        column.distinct_exact = len(coerced) <= 1_000_000
        pairs.sort(key=lambda p: (-p[1], str(p[0])))
        column.top_values = [
            {"value": _jsonable(v), "count": int(c)} for v, c in pairs[:TOP_VALUES_LIMIT]
        ]
        column.sample_values = [_jsonable(v) for v, _ in pairs[:10]]
    except (pa.ArrowInvalid, pa.ArrowTypeError):
        uniques = {repr(v): v for v in non_null}
        column.distinct_count = len(uniques)
        column.sample_values = [_jsonable(v) for v in list(uniques.values())[:10]]

    # Numeric statistics.
    if column_type.data_type in {"integer", "float"}:
        try:
            array = pa.array(non_null, type=_ARROW_TYPES[column_type.data_type])
            column.min_value = str(pc.min(array).as_py())
            column.max_value = str(pc.max(array).as_py())
            column.mean_value = pc.mean(array).as_py()
            column.stddev_value = pc.stddev(array).as_py()
        except (pa.ArrowInvalid, pa.ArrowTypeError):
            pass
    elif column_type.data_type in {"date", "datetime"}:
        try:
            array = pa.array(non_null, type=_ARROW_TYPES[column_type.data_type])
            column.min_value = str(pc.min(array).as_py())
            column.max_value = str(pc.max(array).as_py())
        except (pa.ArrowInvalid, pa.ArrowTypeError):
            pass

    return column


def _jsonable(value: Any) -> Any:
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _unique_keys(names: list[str]) -> list[str]:
    """Stable, unique column keys."""
    seen: dict[str, int] = {}
    keys: list[str] = []
    for name in names:
        base = normalize_key(name) or "column"
        seen[base] = seen.get(base, 0) + 1
        keys.append(base if seen[base] == 1 else f"{base}_{seen[base]}")
    return keys


def build_sheet(
    sheet: SheetData,
    region: Region,
    parquet_dir: Path,
    row_group_size: int = 50_000,
) -> IngestedSheet:
    """Infer, profile and write one sheet to Parquet."""
    header_names = region.header_values[: region.last_column + 1]
    keys = _unique_keys(header_names)

    sample = region.data_rows[:MAX_PROFILE_ROWS]
    types: list[ColumnType] = []
    for i in range(len(header_names)):
        column_values = [row[i] if i < len(row) else None for row in sample]
        types.append(infer_column_type(header_names[i], column_values))

    columns: list[IngestedColumn] = []
    for i, (name, ctype) in enumerate(zip(header_names, types, strict=True)):
        column = _profile_column(
            name, i, [row[i] if i < len(row) else None for row in region.data_rows], ctype
        )
        column.key = keys[i]
        columns.append(column)

    schema = _arrow_schema(columns)

    parquet_dir.mkdir(parents=True, exist_ok=True)
    parquet_files: list[str] = []
    writer: pq.ParquetWriter | None = None
    buffer: list[dict[str, Any]] = []
    written = 0

    def flush() -> None:
        nonlocal writer, buffer, written
        if not buffer:
            return
        table = pa.Table.from_pylist(buffer, schema=schema)
        path = parquet_dir / f"part-{written // row_group_size:04d}.parquet"
        if writer is None:
            writer = pq.ParquetWriter(path, schema, compression="zstd")
        writer.write_table(table)
        parquet_files.append(str(path))
        written += len(buffer)
        buffer = []

    try:
        for row in region.data_rows:
            record: dict[str, Any] = {}
            for i, column in enumerate(columns):
                raw = row[i] if i < len(row) else None
                record[column.key] = _coerce_value(raw, types[i])
            buffer.append(record)
            if len(buffer) >= row_group_size:
                flush()
        flush()
    finally:
        if writer is not None:
            writer.close()

    return IngestedSheet(
        name=sheet.name,
        ordinal=sheet.ordinal,
        header_row=region.header_row,
        data_start_row=region.data_start_row,
        row_count=len(region.data_rows),
        column_count=len(columns),
        columns=columns,
        parquet_files=parquet_files,
        score=score_sheet(sheet),
        skipped_empty_rows=region.skipped_empty_rows,
        candidate_scores=region.candidate_scores,
    )


def ingest_workbook(
    path: Path,
    output_root: Path,
    header_row_override: int | None = None,
    sheet_names: list[str] | None = None,
    header_rows: dict[str, int] | None = None,
) -> IngestResult:
    """Read a workbook and materialise it as Parquet.

    `output_root` is the directory that will hold one subdirectory per sheet.
    `header_rows` maps a sheet name to the row the user confirmed as the header,
    which overrides the automatic detection for that sheet only.
    """
    workbook: Workbook = open_workbook(path)

    selected = [s for s in workbook.sheets if not s.hidden]
    if sheet_names:
        wanted = set(sheet_names)
        selected = [s for s in selected if s.name in wanted]

    sheets: list[IngestedSheet] = []
    for sheet in selected:
        override = None
        if header_rows and sheet.name in header_rows:
            override = header_rows[sheet.name]
        elif header_row_override:
            override = header_row_override

        region = detect_region(sheet, override - 1 if override else None)
        if not region.data_rows:
            continue
        # A single column of prose is a notes tab, not a data tab.
        if len(region.header_values) < 2:
            continue
        sheet_dir = output_root / f"sheet_{sheet.ordinal}"
        built = build_sheet(sheet, region, sheet_dir)
        if built.row_count == 0:
            continue
        sheets.append(built)

    if not sheets:
        raise WorkbookError("NO_DATA_ROWS", "No sheet in this file contains any data rows.")

    return IngestResult(
        sheets=sheets,
        total_rows=sum(s.row_count for s in sheets),
        total_columns=max((s.column_count for s in sheets), default=0),
        source_format=path.suffix.lstrip(".").lower(),
    )


def preview_rows(
    path: Path,
    sheet_name: str,
    limit: int = 100,
    header_row: int | None = None,
) -> tuple[list[str], list[list[Any]]]:
    """Raw preview of a sheet, used by the import wizard."""
    workbook = open_workbook(path)
    sheet = next((s for s in workbook.sheets if s.name == sheet_name), None)
    if sheet is None:
        raise WorkbookError("SHEET_NOT_FOUND", f"No sheet named '{sheet_name}'.")

    region = detect_region(sheet, header_row - 1 if header_row else None)
    headers = [clean_header(h) for h in region.header_values[: region.last_column + 1]]
    rows = [list(row) for row in region.data_rows[:limit]]
    return headers, rows
