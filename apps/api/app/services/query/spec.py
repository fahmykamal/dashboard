"""The structured query model.

The client never sends SQL. It sends a `QuerySpec`, which the server validates
against the dataset's column catalog and compiles into SQL. That keeps injection
impossible by construction and makes chart configs verifiable.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

Aggregate = Literal[
    "sum", "avg", "count", "count_distinct", "min", "max", "median", "p90", "stddev", "raw"
]
FilterOp = Literal[
    "eq",
    "neq",
    "in",
    "nin",
    "gt",
    "gte",
    "lt",
    "lte",
    "between",
    "contains",
    "starts_with",
    "ends_with",
    "is_null",
    "not_null",
]
TimeGrain = Literal["auto", "hour", "day", "week", "month", "quarter", "year"]
SortDirection = Literal["asc", "desc"]

ROLE_DIMENSION = "dimension"
ROLE_MEASURE = "measure"
ROLE_TEMPORAL = "temporal"


class ColumnRef(BaseModel):
    """A reference to a column, by its stable key."""

    key: str = Field(min_length=1, max_length=255)
    role: str | None = None
    agg: Aggregate | None = None
    alias: str | None = Field(default=None, max_length=255)


class Filter(BaseModel):
    key: str = Field(min_length=1, max_length=255)
    op: FilterOp
    value: Any = None

    @field_validator("value")
    @classmethod
    def _normalise(cls, v: Any) -> Any:
        if isinstance(v, list):
            return [str(x) for x in v]
        return v


class SortSpec(BaseModel):
    by: ColumnRef
    dir: SortDirection = "desc"


class TimeSpec(BaseModel):
    grain: TimeGrain = "auto"


class QueryOptions(BaseModel):
    top_n: int | None = Field(default=None, ge=1, le=1000)
    include_other: bool = True
    fill_missing: Literal["zero", "gap", "none"] = "zero"


class Axes(BaseModel):
    x: ColumnRef | None = None
    series: ColumnRef | None = None
    y: list[ColumnRef] = Field(default_factory=list)


class QuerySpec(BaseModel):
    dataset_id: str
    sheet_id: str
    axes: Axes = Field(default_factory=Axes)
    filters: list[Filter] = Field(default_factory=list, max_length=20)
    sort: SortSpec | None = None
    limit: int = Field(default=1000, ge=1, le=100_000)
    offset: int = Field(default=0, ge=0)
    time: TimeSpec = Field(default_factory=TimeSpec)
    options: QueryOptions = Field(default_factory=QueryOptions)


class ResultColumn(BaseModel):
    key: str
    name: str
    type: str
    unit: str | None = None


class QueryMeta(BaseModel):
    row_count: int
    truncated: bool = False
    elapsed_ms: int = 0
    cached: bool = False
    warnings: list[str] = Field(default_factory=list)


class QueryResponse(BaseModel):
    columns: list[ResultColumn]
    rows: list[dict[str, Any]]
    meta: QueryMeta
