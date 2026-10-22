"""Query layer tests.

The invariants that matter:
  * a query never interpolates client input into SQL;
  * a column key that is not in the dataset is rejected, not queried;
  * a measure cannot be used as an axis and a dimension cannot be aggregated;
  * a runaway group count is refused instead of exhausting memory.
"""

from __future__ import annotations

import pytest

from app.services.query.builder import (
    QueryValidationError,
    compile_query,
)
from app.services.query.runner import GroupLimitExceeded, resolve_time_grain, run_query
from app.services.query.spec import (
    Axes,
    ColumnRef,
    Filter,
    QuerySpec,
    SortSpec,
    TimeSpec,
)


def spec(**kwargs) -> QuerySpec:
    base = {"dataset_id": "ds", "sheet_id": "sh"}
    base.update(kwargs)
    return QuerySpec(**base)


def by_region(agg: str = "sum") -> QuerySpec:
    return spec(
        axes=Axes(x=ColumnRef(key="region"), y=[ColumnRef(key="revenue", agg=agg)]),
        sort=SortSpec(by=ColumnRef(key="revenue"), dir="desc"),
    )


class TestCompilation:
    def test_parameters_are_bound_not_interpolated(self, messy_catalog):
        query = spec(
            axes=Axes(x=ColumnRef(key="region"), y=[ColumnRef(key="revenue")]),
            filters=[Filter(key="region", op="eq", value="North'; DROP TABLE x --")],
        )
        compiled = compile_query(query, messy_catalog, "/tmp/x/*.parquet")
        assert "DROP TABLE" not in compiled.sql
        assert "North" not in compiled.sql
        assert "North'; DROP TABLE x --" in compiled.params

    def test_client_cannot_choose_the_file(self, messy_catalog):
        compiled = compile_query(by_region(), messy_catalog, "/server/owned/path/*.parquet")
        assert "/server/owned/path/*.parquet" in compiled.params
        assert "read_parquet(?)" in compiled.sql

    def test_unknown_column_is_rejected(self, messy_catalog):
        query = spec(axes=Axes(x=ColumnRef(key="nope"), y=[ColumnRef(key="revenue")]))
        with pytest.raises(QueryValidationError) as exc:
            compile_query(query, messy_catalog, "/tmp/x/*.parquet")
        assert exc.value.code == "COLUMN_NOT_FOUND"

    def test_measure_cannot_be_an_axis(self, messy_catalog):
        query = spec(axes=Axes(x=ColumnRef(key="revenue"), y=[ColumnRef(key="units")]))
        with pytest.raises(QueryValidationError) as exc:
            compile_query(query, messy_catalog, "/tmp/x/*.parquet")
        assert exc.value.code == "COLUMN_ROLE_MISMATCH"

    def test_dimension_cannot_be_aggregated(self, messy_catalog):
        query = spec(axes=Axes(x=ColumnRef(key="region"), y=[ColumnRef(key="region")]))
        with pytest.raises(QueryValidationError) as exc:
            compile_query(query, messy_catalog, "/tmp/x/*.parquet")
        assert exc.value.code == "COLUMN_ROLE_MISMATCH"

    def test_empty_query_is_rejected(self, messy_catalog):
        with pytest.raises(QueryValidationError):
            compile_query(spec(), messy_catalog, "/tmp/x/*.parquet")

    def test_raw_selection_cannot_be_grouped(self, messy_catalog):
        query = spec(
            axes=Axes(x=ColumnRef(key="region"), y=[ColumnRef(key="revenue", agg="raw")])
        )
        with pytest.raises(QueryValidationError) as exc:
            compile_query(query, messy_catalog, "/tmp/x/*.parquet")
        assert exc.value.code == "QUERY_VALIDATION_FAILED"


class TestExecution:
    def test_revenue_by_region(self, messy_catalog, messy_glob):
        response = run_query(by_region(), messy_catalog, messy_glob)
        assert response.meta.row_count == 6  # 5 regions + "SUBTOTAL"
        assert {row["x"] for row in response.rows} >= {"North", "South"}
        values = [row["y_0"] for row in response.rows]
        assert values == sorted(values, reverse=True)

    def test_aggregation_is_correct(self, messy_catalog, messy_glob):
        import duckdb

        con = duckdb.connect()
        expected = con.execute("SELECT SUM(revenue) FROM read_parquet(?)", [messy_glob]).fetchone()[
            0
        ]

        response = run_query(
            spec(axes=Axes(y=[ColumnRef(key="revenue", agg="sum")])), messy_catalog, messy_glob
        )
        assert len(response.rows) == 1
        assert response.rows[0]["y_0"] == pytest.approx(expected)

    def test_count_distinct(self, messy_catalog, messy_glob):
        response = run_query(
            spec(axes=Axes(y=[ColumnRef(key="customerid", agg="count_distinct")])),
            messy_catalog,
            messy_glob,
        )
        assert response.rows[0]["y_0"] >= 100

    def test_raw_selection_returns_individual_rows(self, messy_catalog, messy_glob):
        # A scatter plot or a histogram needs the individual values, not an
        # aggregate, so "raw" selects the column as-is.
        response = run_query(
            spec(axes=Axes(y=[ColumnRef(key="revenue", agg="raw")]), limit=500),
            messy_catalog,
            messy_glob,
        )
        assert response.meta.row_count > 1
        assert response.columns[0].key == "y_0"
        assert all(isinstance(row["y_0"], (int, float)) for row in response.rows)

    def test_filter_reduces_rows(self, messy_catalog, messy_glob):
        unfiltered = run_query(by_region(), messy_catalog, messy_glob)
        filtered = run_query(
            spec(
                axes=Axes(x=ColumnRef(key="region"), y=[ColumnRef(key="revenue")]),
                filters=[Filter(key="region", op="eq", value="North")],
            ),
            messy_catalog,
            messy_glob,
        )
        assert filtered.meta.row_count < unfiltered.meta.row_count
        assert all(row["x"] == "North" for row in filtered.rows)

    def test_in_filter(self, messy_catalog, messy_glob):
        response = run_query(
            spec(
                axes=Axes(x=ColumnRef(key="region"), y=[ColumnRef(key="revenue")]),
                filters=[Filter(key="region", op="in", value=["North", "South"])],
            ),
            messy_catalog,
            messy_glob,
        )
        assert {row["x"] for row in response.rows} <= {"North", "South"}

    def test_series_splits_the_result(self, messy_catalog, messy_glob):
        response = run_query(
            spec(
                axes=Axes(
                    x=ColumnRef(key="region"),
                    series=ColumnRef(key="channel"),
                    y=[ColumnRef(key="revenue")],
                )
            ),
            messy_catalog,
            messy_glob,
        )
        assert response.meta.row_count > 6
        assert "series" in response.rows[0]

    def test_temporal_axis_is_truncated(self, messy_catalog, messy_glob):
        response = run_query(
            spec(
                axes=Axes(x=ColumnRef(key="orderdate"), y=[ColumnRef(key="revenue")]),
                time=TimeSpec(grain="month"),
            ),
            messy_catalog,
            messy_glob,
        )
        assert response.meta.row_count > 0
        dated = [row for row in response.rows if row["x"] is not None]
        assert dated
        for row in dated:
            assert len(row["x"]) == 10  # YYYY-MM-DD
            assert row["x"].endswith("-01")

    def test_null_buckets_are_kept_not_dropped(self, messy_catalog, messy_glob):
        # Subtotal rows carry no date. Dropping them silently would hide data,
        # so the null bucket survives into the result.
        response = run_query(
            spec(
                axes=Axes(x=ColumnRef(key="orderdate"), y=[ColumnRef(key="revenue")]),
                time=TimeSpec(grain="month"),
            ),
            messy_catalog,
            messy_glob,
        )
        assert any(row["x"] is None for row in response.rows)

    def test_timeline_is_chronological_without_an_explicit_sort(self, messy_catalog, messy_glob):
        # A chart axis that comes back in an arbitrary order is not a chart.
        response = run_query(
            spec(
                axes=Axes(x=ColumnRef(key="orderdate"), y=[ColumnRef(key="revenue")]),
                time=TimeSpec(grain="month"),
            ),
            messy_catalog,
            messy_glob,
        )
        dated = [row["x"] for row in response.rows if row["x"] is not None]
        assert dated == sorted(dated)

    def test_explicit_sort_wins_over_the_axis_order(self, messy_catalog, messy_glob):
        response = run_query(
            spec(
                axes=Axes(x=ColumnRef(key="region"), y=[ColumnRef(key="revenue")]),
                sort=SortSpec(by=ColumnRef(key="revenue"), dir="desc"),
            ),
            messy_catalog,
            messy_glob,
        )
        values = [row["y_0"] for row in response.rows]
        assert values == sorted(values, reverse=True)

    def test_auto_grain_is_chosen_from_the_span(self, messy_catalog, messy_glob):
        column = messy_catalog["orderdate"]
        grain = resolve_time_grain(messy_glob, column, "auto")
        assert grain in {"day", "week", "month", "quarter", "year"}

    def test_group_limit_is_enforced(self, messy_catalog, messy_glob, monkeypatch):
        from app.core.config import get_settings

        settings = get_settings()
        monkeypatch.setattr(settings, "max_query_groups", 3, raising=False)

        query = spec(
            axes=Axes(x=ColumnRef(key="customerid"), y=[ColumnRef(key="revenue")]),
            limit=1000,
        )
        with pytest.raises(GroupLimitExceeded) as exc:
            run_query(query, messy_catalog, messy_glob)
        assert exc.value.limit == 3

    def test_limit_is_respected(self, messy_catalog, messy_glob):
        response = run_query(
            spec(
                axes=Axes(x=ColumnRef(key="region"), y=[ColumnRef(key="revenue")]),
                limit=2,
            ),
            messy_catalog,
            messy_glob,
        )
        assert response.meta.row_count == 2
