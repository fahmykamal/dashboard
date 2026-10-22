"""Compile a QuerySpec into SQL.

Safety model (docs/03-query-layer.md section 3):

* The FROM clause is a Parquet glob the **server** builds from the tenant's own
  dataset and sheet ids. The client never supplies a path.
* Column identifiers never come from the client. The client sends a stable
  column *key*; the server resolves it against the dataset's catalog to a
  physical Parquet column name that it already owns, then validates it against a
  strict pattern before quoting.
* Every value is a bound parameter.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.services.query.spec import (
    ROLE_MEASURE,
    ROLE_TEMPORAL,
    Aggregate,
    ColumnRef,
    Filter,
    QuerySpec,
)

_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

_AGGREGATE_SQL: dict[str, str] = {
    "sum": "SUM({col})",
    "avg": "AVG({col})",
    "count": "COUNT(*)",
    "count_distinct": "COUNT(DISTINCT {col})",
    "min": "MIN({col})",
    "max": "MAX({col})",
    "median": "MEDIAN({col})",
    "p90": "QUANTILE_CONT({col}, 0.9)",
    "stddev": "STDDEV({col})",
    # "raw" selects the value itself instead of aggregating it. It is how the
    # client gets individual rows for a scatter plot, a histogram or a boxplot.
    "raw": "{col}",
}

_TIME_TRUNC: dict[str, str] = {
    "hour": "hour",
    "day": "day",
    "week": "week",
    "month": "month",
    "quarter": "quarter",
    "year": "year",
}


class QueryValidationError(Exception):
    def __init__(self, code: str, message: str, meta: dict | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.meta = meta or {}


@dataclass
class CatalogColumn:
    """A column as the server knows it."""

    key: str
    physical_name: str
    name: str
    data_type: str
    semantic_role: str
    unit: str | None = None
    distinct_count: int = 0


@dataclass
class CompiledQuery:
    sql: str
    params: list
    output_columns: list[dict]
    group_columns: list[str]
    warnings: list[str]


def quote_ident(name: str) -> str:
    """Quote an identifier that the server owns.

    The physical column names are generated at ingest time (`col_0007`) and are
    validated here, so there is no path from client input to an identifier.
    """
    if not _IDENTIFIER_RE.match(name):
        raise QueryValidationError("QUERY_VALIDATION_FAILED", f"Invalid column reference: {name!r}")
    return '"' + name + '"'


def _resolve(catalog: dict[str, CatalogColumn], key: str) -> CatalogColumn:
    column = catalog.get(key)
    if column is None:
        raise QueryValidationError(
            "COLUMN_NOT_FOUND", f"Column '{key}' does not exist in this dataset."
        )
    return column


def _where_clause(filters: list[Filter], catalog: dict[str, CatalogColumn], params: list) -> str:
    clauses: list[str] = []
    for f in filters:
        column = _resolve(catalog, f.key)
        ident = quote_ident(column.physical_name)

        if f.op == "is_null":
            clauses.append(f"{ident} IS NULL")
            continue
        if f.op == "not_null":
            clauses.append(f"{ident} IS NOT NULL")
            continue

        if f.op == "between":
            value = f.value
            if not isinstance(value, (list, tuple)) or len(value) != 2:
                raise QueryValidationError(
                    "QUERY_VALIDATION_FAILED", "A 'between' filter needs two values."
                )
            params.append(value[0])
            params.append(value[1])
            clauses.append(f"{ident} BETWEEN ? AND ?")
            continue

        if f.op in {"in", "nin"}:
            values = f.value if isinstance(f.value, (list, tuple)) else [f.value]
            if not values:
                clauses.append("1 = 0" if f.op == "in" else "1 = 1")
                continue
            placeholders = ", ".join("?" for _ in values)
            params.extend(values)
            clauses.append(f"{ident} {'IN' if f.op == 'in' else 'NOT IN'} ({placeholders})")
            continue

        if f.op in {"contains", "starts_with", "ends_with"}:
            pattern = str(f.value)
            if f.op == "contains":
                pattern = f"%{pattern}%"
            elif f.op == "starts_with":
                pattern = f"{pattern}%"
            else:
                pattern = f"%{pattern}"
            params.append(pattern)
            clauses.append(f"CAST({ident} AS VARCHAR) ILIKE ?")
            continue

        operator = {
            "eq": "=",
            "neq": "<>",
            "gt": ">",
            "gte": ">=",
            "lt": "<",
            "lte": "<=",
        }.get(f.op)
        if operator is None:
            raise QueryValidationError(
                "QUERY_VALIDATION_FAILED", f"Unsupported filter operator: {f.op}"
            )
        params.append(f.value)
        clauses.append(f"{ident} {operator} ?")

    return " AND ".join(clauses) if clauses else ""


def _grain_for(role: str, grain: str) -> str | None:
    if role != ROLE_TEMPORAL or grain == "auto":
        return None
    return _TIME_TRUNC.get(grain)


def compile_query(
    spec: QuerySpec,
    catalog: dict[str, CatalogColumn],
    parquet_glob: str,
    resolved_grain: str | None = None,
    limit_override: int | None = None,
) -> CompiledQuery:
    """Compile a QuerySpec into executable SQL."""
    params: list = []
    warnings: list[str] = []
    output_columns: list[dict] = []
    group_columns: list[str] = []

    select_parts: list[str] = []
    group_exprs: list[str] = []

    # --- X axis -------------------------------------------------------------
    x_ref: ColumnRef | None = spec.axes.x
    x_alias = "x"
    if x_ref is not None:
        column = _resolve(catalog, x_ref.key)
        if column.semantic_role == ROLE_MEASURE:
            raise QueryValidationError(
                "COLUMN_ROLE_MISMATCH",
                f"'{column.name}' is a measure and cannot be used as an axis.",
            )
        grain = _grain_for(column.semantic_role, resolved_grain or spec.time.grain)
        if grain:
            truncated = f"date_trunc('{grain}', {quote_ident(column.physical_name)})"
            if column.data_type == "date":
                # date_trunc returns a TIMESTAMP; keep the axis a DATE so the
                # client receives "2026-01-01" rather than a full timestamp.
                truncated = f"CAST({truncated} AS DATE)"
            select_parts.append(f'{truncated} AS "{x_alias}"')
        else:
            select_parts.append(f'{quote_ident(column.physical_name)} AS "{x_alias}"')
        group_exprs.append("1")
        output_columns.append(
            {"key": x_alias, "name": column.name, "type": column.data_type, "unit": column.unit}
        )
        group_columns.append(x_alias)

    # --- Series ------------------------------------------------------------
    series_ref: ColumnRef | None = spec.axes.series
    if series_ref is not None:
        column = _resolve(catalog, series_ref.key)
        if column.semantic_role == ROLE_MEASURE:
            raise QueryValidationError(
                "COLUMN_ROLE_MISMATCH",
                f"'{column.name}' is a measure and cannot be used to split a series.",
            )
        select_parts.append(f'{quote_ident(column.physical_name)} AS "series"')
        group_exprs.append(str(len(group_exprs) + 1))
        output_columns.append(
            {"key": "series", "name": column.name, "type": column.data_type, "unit": column.unit}
        )
        group_columns.append("series")

    # --- Measures ----------------------------------------------------------
    # Aggregations that work on any column, not just measures.
    _ANY_COLUMN_AGGS = {"count_distinct", "raw"}

    y_outputs: list[tuple[str, CatalogColumn, str]] = []

    for index, y_ref in enumerate(spec.axes.y):
        column = _resolve(catalog, y_ref.key)
        agg: Aggregate = y_ref.agg or "sum"
        if agg not in _ANY_COLUMN_AGGS and column.semantic_role != ROLE_MEASURE:
            raise QueryValidationError(
                "COLUMN_ROLE_MISMATCH",
                f"'{column.name}' is not a measure, so it cannot be aggregated.",
            )
        template = _AGGREGATE_SQL.get(agg)
        if template is None:
            raise QueryValidationError("QUERY_VALIDATION_FAILED", f"Unsupported aggregation: {agg}")
        alias = y_ref.alias or column.name
        key = f"y_{index}"
        select_parts.append(f'{template.format(col=quote_ident(column.physical_name))} AS "{key}"')
        output_columns.append({"key": key, "name": alias, "type": "number", "unit": column.unit})
        y_outputs.append((key, column, agg))

    if not select_parts:
        raise QueryValidationError(
            "QUERY_VALIDATION_FAILED", "A query must select at least one column."
        )

    # A raw selection returns individual rows, so it cannot be grouped.
    if any(agg == "raw" for _, _, agg in y_outputs) and (spec.axes.x or spec.axes.series):
        raise QueryValidationError(
            "QUERY_VALIDATION_FAILED",
            "A raw value selection cannot be grouped. Remove the category axis, "
            "or use an aggregate instead.",
        )

    sql = f"SELECT {', '.join(select_parts)}\nFROM read_parquet(?)"
    params.append(parquet_glob)

    where = _where_clause(spec.filters, catalog, params)
    if where:
        sql += f"\nWHERE {where}"

    if group_exprs:
        sql += f"\nGROUP BY {', '.join(group_exprs)}"

    # --- Ordering ----------------------------------------------------------
    if spec.sort is not None:
        sort_column = _resolve(catalog, spec.sort.by.key)
        direction = "DESC" if spec.sort.dir == "desc" else "ASC"

        if sort_column.semantic_role == ROLE_MEASURE or any(
            column.key == sort_column.key for _, column, _ in y_outputs
        ):
            # Order by the aggregate, matched to the output alias that carries it.
            alias = next(
                (key for key, column, _ in y_outputs if column.key == sort_column.key),
                None,
            )
            if alias:
                sql += f'\nORDER BY "{alias}" {direction}'
            else:
                sql += f"\nORDER BY {quote_ident(sort_column.physical_name)} {direction}"
        elif group_columns and group_columns[0] == "x":
            sql += f'\nORDER BY "x" {direction}'
        else:
            sql += f"\nORDER BY {quote_ident(sort_column.physical_name)} {direction}"
    elif "x" in group_columns:
        # Without an explicit sort, a chart axis is ordered by that axis. A
        # timeline that comes back in an arbitrary order is not a timeline.
        # DuckDB sorts nulls last, so the rows with no date land at the end
        # instead of at the front.
        sql += '\nORDER BY "x" ASC'

    sql += f"\nLIMIT {int(limit_override if limit_override is not None else spec.limit)}"
    if spec.offset:
        sql += f" OFFSET {int(spec.offset)}"

    return CompiledQuery(
        sql=sql,
        params=params,
        output_columns=output_columns,
        group_columns=group_columns,
        warnings=warnings,
    )
