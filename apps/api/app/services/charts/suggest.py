"""Widget suggestions.

When the user adds a widget, the system proposes one that is meaningful for the
dataset rather than an empty shell. When a dataset is first imported, it
proposes a starter dashboard. The user lands on something useful and deletes
what they do not need - this is the highest-leverage onboarding feature in the
product (docs/04-chart-spec.md section 7).
"""

from __future__ import annotations

import uuid

from app.schemas.dashboard import Layout, VisualSpec, WidgetConfig
from app.services.query.builder import CatalogColumn
from app.services.query.spec import Axes, ColumnRef, QueryOptions, QuerySpec, SortSpec


def _widget_id() -> str:
    return f"w_{uuid.uuid4().hex[:8]}"


def _meaningful(column: CatalogColumn) -> bool:
    """True when the column has a name a human would recognise."""
    name = column.name.strip()
    if not name:
        return False
    return not (name.lower().startswith("column ") and name[7:].isdigit())


def best_dimension(catalog: dict[str, CatalogColumn]) -> CatalogColumn | None:
    """The lowest-cardinality dimension that has a name worth showing."""
    candidates = [c for c in catalog.values() if c.semantic_role == "dimension" and _meaningful(c)]
    if not candidates:
        candidates = [c for c in catalog.values() if c.semantic_role == "dimension"]
    if not candidates:
        return None
    return min(candidates, key=lambda c: (c.distinct_count, c.name))


def best_temporal(catalog: dict[str, CatalogColumn]) -> CatalogColumn | None:
    """The most recent date column."""
    candidates = [c for c in catalog.values() if c.semantic_role == "temporal"]
    if not candidates:
        return None
    return max(candidates, key=lambda c: (c.name,))


def best_measure(catalog: dict[str, CatalogColumn]) -> CatalogColumn | None:
    candidates = [c for c in catalog.values() if c.semantic_role == "measure" and _meaningful(c)]
    if not candidates:
        candidates = [c for c in catalog.values() if c.semantic_role == "measure"]
    if not candidates:
        return None
    return min(candidates, key=lambda c: (c.name,))


def _query(
    dataset_id: str,
    sheet_id: str,
    x: CatalogColumn | None,
    series: CatalogColumn | None,
    measures: list[CatalogColumn],
    agg: str = "sum",
    sort_by_measure: bool = True,
) -> QuerySpec:
    axes = Axes(
        x=ColumnRef(key=x.key) if x else None,
        series=ColumnRef(key=series.key) if series else None,
        y=[ColumnRef(key=m.key, agg=agg) for m in measures],
    )
    sort = None
    if sort_by_measure and measures:
        sort = SortSpec(by=ColumnRef(key=measures[0].key), dir="desc")
    return QuerySpec(
        dataset_id=dataset_id,
        sheet_id=sheet_id,
        axes=axes,
        sort=sort,
        limit=1000,
        options=QueryOptions(top_n=25 if x else None),
    )


def suggest_widget(
    catalog: dict[str, CatalogColumn],
    dataset_id: str,
    sheet_id: str,
    chart_type: str | None = None,
) -> WidgetConfig:
    """Propose a widget that renders meaningfully for this dataset."""
    measures = [c for c in catalog.values() if c.semantic_role == "measure"]
    temporals = [c for c in catalog.values() if c.semantic_role == "temporal"]
    dimensions = [c for c in catalog.values() if c.semantic_role == "dimension"]

    if chart_type is None:
        if temporals and measures:
            chart_type = "line"
        elif dimensions and measures:
            chart_type = "bar"
        elif measures:
            chart_type = "kpi"
        else:
            chart_type = "table"

    x: CatalogColumn | None = None
    series: CatalogColumn | None = None
    chosen: list[CatalogColumn] = []
    options: dict = {}
    title: str | None = None

    if chart_type in {"line", "area"}:
        x = best_temporal(catalog)
        chosen = [best_measure(catalog)] if best_measure(catalog) else []
        title = f"{chosen[0].name} over time" if chosen else "Trend"
    elif chart_type in {"bar", "hbar", "stackedBar"}:
        x = best_dimension(catalog)
        chosen = [best_measure(catalog)] if best_measure(catalog) else []
        title = f"{chosen[0].name} by {x.name}" if (chosen and x) else "Breakdown"
    elif chart_type in {"pie", "donut", "funnel", "treemap"}:
        x = best_dimension(catalog)
        chosen = [best_measure(catalog)] if best_measure(catalog) else []
        options = {"maxSlices": 7, "showPercent": True}
        title = f"{chosen[0].name} share by {x.name}" if (chosen and x) else "Breakdown"
    elif chart_type == "kpi":
        chosen = [best_measure(catalog)] if best_measure(catalog) else []
        options = {"sparkline": True}
        title = chosen[0].name if chosen else "Total"
    elif chart_type == "scatter":
        chosen = measures[:2]
        title = "Correlation"
    elif chart_type == "histogram":
        chosen = [best_measure(catalog)] if best_measure(catalog) else []
        options = {"binCount": 20}
        title = f"{chosen[0].name} distribution" if chosen else "Distribution"
    elif chart_type == "heatmap":
        x = best_dimension(catalog)
        chosen = [best_measure(catalog)] if best_measure(catalog) else []
        title = "Heatmap"
    elif chart_type == "table":
        x = best_dimension(catalog)
        chosen = measures[:3]
        title = "Data"
    else:
        chosen = [best_measure(catalog)] if best_measure(catalog) else []

    if chart_type in {"bar", "hbar", "stackedBar", "pie", "donut"} and x is not None:
        series = None
    elif chart_type in {"line", "area"} and dimensions:
        # A second dimension makes a nicer trend, but only if it is small.
        series = best_dimension(catalog)

    widget = WidgetConfig(
        id=_widget_id(),
        type=chart_type,
        title=title,
        datasetId=dataset_id,
        sheetId=sheet_id,
        query=_query(dataset_id, sheet_id, x, series, chosen),
        visual=VisualSpec(),
        options=options,
        layout=Layout(x=0, y=0, w=6, h=4),
    )
    return widget


def suggest_starter_dashboard(
    catalog: dict[str, CatalogColumn],
    dataset_id: str,
    sheet_id: str,
) -> list[WidgetConfig]:
    """The 3-4 widgets a newly imported dataset starts with."""
    [c for c in catalog.values() if c.semantic_role == "measure"]
    dimensions = [c for c in catalog.values() if c.semantic_role == "dimension"]
    temporals = [c for c in catalog.values() if c.semantic_role == "temporal"]

    widgets: list[WidgetConfig] = []

    measure = best_measure(catalog)
    if measure:
        kpi = suggest_widget(catalog, dataset_id, sheet_id, "kpi")
        kpi.layout = Layout(x=0, y=0, w=6, h=3)
        widgets.append(kpi)

    if temporals and measure:
        trend = suggest_widget(catalog, dataset_id, sheet_id, "line")
        trend.layout = Layout(x=6, y=0, w=12, h=6)
        widgets.append(trend)

    if dimensions and measure:
        breakdown = suggest_widget(catalog, dataset_id, sheet_id, "bar")
        breakdown.layout = Layout(x=0, y=3, w=12, h=6)
        widgets.append(breakdown)

    table = suggest_widget(catalog, dataset_id, sheet_id, "table")
    table.layout = Layout(x=0, y=9, w=24, h=6)
    widgets.append(table)

    return widgets
