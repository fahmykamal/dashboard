"""Execute compiled queries against Parquet with DuckDB.

DuckDB is embedded - there is no service to run. One connection per thread,
reused across requests.
"""

from __future__ import annotations

import datetime as dt
import threading
import time
from decimal import Decimal
from typing import Any

import duckdb

from app.core.config import get_settings
from app.services.query.builder import (
    CatalogColumn,
    CompiledQuery,
    QueryValidationError,
    compile_query,
    quote_ident,
)
from app.services.query.spec import QueryResponse, QuerySpec

_local = threading.local()

GRAIN_BY_SPAN = (
    (2, "hour"),
    (90, "day"),
    (400, "week"),
    (1200, "month"),
    (4000, "quarter"),
)


class GroupLimitExceeded(QueryValidationError):
    def __init__(self, count: int, limit: int) -> None:
        super().__init__(
            "GROUP_LIMIT_EXCEEDED",
            f"This chart would produce {count:,} groups. Add a filter or use a summary table.",
            {"group_count": count, "limit": limit},
        )
        self.group_count = count
        self.limit = limit


def get_connection() -> duckdb.DuckDBPyConnection:
    con = getattr(_local, "con", None)
    if con is None:
        get_settings()
        con = duckdb.connect(
            config={
                "threads": 4,
                "memory_limit": "1GB",
                "enable_external_access": True,
            }
        )
        _local.con = con
    return con


def _jsonify(value: Any) -> Any:
    if isinstance(value, (dt.datetime, dt.date, dt.time)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (bytes, bytearray)):
        return value.decode("utf-8", errors="replace")
    return value


def resolve_time_grain(parquet_glob: str, column: CatalogColumn, requested: str = "auto") -> str:
    """Pick a time grain.

    `auto` chooses one that keeps the number of buckets under ~120, based on the
    span between the column's minimum and maximum.
    """
    if requested != "auto":
        return requested

    con = get_connection()
    ident = quote_ident(column.physical_name)
    try:
        row = con.execute(
            f"SELECT MIN({ident}), MAX({ident}) FROM read_parquet(?)",
            [parquet_glob],
        ).fetchone()
    except duckdb.Error:
        return "day"

    if not row or row[0] is None or row[1] is None:
        return "day"

    minimum, maximum = row[0], row[1]
    if isinstance(minimum, dt.datetime):
        minimum = minimum.date()
    if isinstance(maximum, dt.datetime):
        maximum = maximum.date()

    span_days = (maximum - minimum).days + 1
    for threshold, grain in GRAIN_BY_SPAN:
        if span_days <= threshold:
            return grain
    return "year"


def run_query(
    spec: QuerySpec,
    catalog: dict[str, CatalogColumn],
    parquet_glob: str,
) -> QueryResponse:
    """Compile and execute a query, returning tidy long-format rows."""
    settings = get_settings()
    started = time.perf_counter()

    resolved_grain = None
    if spec.axes.x is not None:
        x_column = catalog.get(spec.axes.x.key)
        if x_column is not None and x_column.semantic_role == "temporal":
            resolved_grain = resolve_time_grain(parquet_glob, x_column, spec.time.grain)

    # Clamp the limit so a runaway group count is detectable without scanning
    # the whole table.
    limit_override = None
    if spec.limit > settings.max_query_groups:
        limit_override = settings.max_query_groups + 1

    compiled: CompiledQuery = compile_query(
        spec, catalog, parquet_glob, resolved_grain=resolved_grain, limit_override=limit_override
    )

    con = get_connection()
    try:
        result = con.execute(compiled.sql, compiled.params)
        # duckdb returns description entries as objects in recent versions and
        # as plain tuples in older ones.
        names = [
            getattr(d, "name", None) or (d[0] if isinstance(d, (tuple, list)) else str(d))
            for d in result.description
        ]
        raw_rows = result.fetchall()
    except duckdb.Error as exc:
        raise QueryValidationError("QUERY_FAILED", str(exc)) from exc

    elapsed_ms = int((time.perf_counter() - started) * 1000)
    warnings = list(compiled.warnings)

    if limit_override is not None and len(raw_rows) > settings.max_query_groups:
        raise GroupLimitExceeded(len(raw_rows), settings.max_query_groups)

    rows = [
        {name: _jsonify(value) for name, value in zip(names, row, strict=True)} for row in raw_rows
    ]

    if spec.options.include_other and spec.options.top_n and len(rows) == spec.options.top_n:
        warnings.append(
            f"Showing the top {spec.options.top_n}; the remaining categories are not displayed."
        )

    return QueryResponse(
        columns=compiled.output_columns,
        rows=rows,
        meta={
            "row_count": len(rows),
            "truncated": len(rows) >= (limit_override or spec.limit),
            "elapsed_ms": elapsed_ms,
            "cached": False,
            "warnings": warnings,
        },
    )


def distinct_values(
    parquet_glob: str,
    column: CatalogColumn,
    search: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Distinct values of a column, for filter dropdowns."""
    con = get_connection()
    ident = quote_ident(column.physical_name)
    sql = f"SELECT {ident} AS value, COUNT(*) AS n FROM read_parquet(?) WHERE {ident} IS NOT NULL"
    params: list = [parquet_glob]
    if search:
        sql += f" AND CAST({ident} AS VARCHAR) ILIKE ?"
        params.append(f"%{search}%")
    sql += f" GROUP BY 1 ORDER BY n DESC, value ASC LIMIT {int(limit)}"

    try:
        result = con.execute(sql, params)
        rows = result.fetchall()
    except duckdb.Error:
        return []

    return [{"value": _jsonify(value), "count": int(count)} for value, count in rows]
