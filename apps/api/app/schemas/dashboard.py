"""Dashboard and widget schemas.

A dashboard is a JSON document (docs/04-chart-spec.md section 2). These models
are the contract between the editor, the API, and the renderer.

Unknown keys are preserved rather than rejected, so a document written by a
newer client survives a round trip through an older server.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.services.query.spec import QuerySpec

CONFIG_VERSION = 1


class Base(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="allow")


# --- Visual ----------------------------------------------------------------


class NumberFormat(Base):
    style: Literal["decimal", "currency", "percent", "compact", "duration", "bytes"] = "decimal"
    currency: str | None = None
    decimals: int | None = Field(default=None, ge=0, le=10)
    compact: bool = False
    prefix: str = ""
    suffix: str = ""


class AxisLabel(Base):
    show: bool = True
    rotate: int = Field(default=0, ge=-90, le=90)
    truncate: int = Field(default=30, ge=4, le=200)


class Grid(Base):
    left: int = 8
    right: int = 16
    top: int = 24
    bottom: int = 8
    containLabel: bool = True


class ReferenceLine(Base):
    axis: Literal["x", "y"] = "y"
    value: float
    label: str | None = None
    style: Literal["solid", "dashed", "dotted"] = "dashed"


class LegendSpec(Base):
    maxCategories: int = Field(default=12, ge=1, le=100)


class VisualSpec(Base):
    palette: Literal["brand", "categorical", "sequential", "diverging", "monochrome"] = "brand"
    showLegend: bool = True
    legendPosition: Literal["top", "right", "bottom", "left"] = "bottom"
    showLabels: bool = False
    labelPosition: Literal["inside", "outside", "top", "bottom", "left", "right"] = "outside"
    smoothLines: bool = False
    showPoints: Literal["auto", "always", "never"] = "auto"
    pointSize: int = Field(default=4, ge=1, le=40)
    opacity: float = Field(default=1.0, ge=0.0, le=1.0)
    colorBy: str | None = None
    numberFormat: NumberFormat = Field(default_factory=NumberFormat)
    dateFormat: str = "MMM yyyy"
    axisLabel: AxisLabel = Field(default_factory=AxisLabel)
    grid: Grid = Field(default_factory=Grid)
    yAxisInverse: bool = False
    logScale: bool = False
    referenceLines: list[ReferenceLine] = Field(default_factory=list)
    legend: LegendSpec = Field(default_factory=LegendSpec)


# --- Widget ----------------------------------------------------------------


class Layout(Base):
    x: int = Field(default=0, ge=0, le=23)
    y: int = Field(default=0, ge=0)
    w: int = Field(default=6, ge=1, le=24)
    h: int = Field(default=4, ge=1, le=100)


class TooltipSpec(Base):
    show: bool = True
    formatter: str = "default"


class Interactions(Base):
    crossFilter: bool = True
    tooltip: TooltipSpec = Field(default_factory=TooltipSpec)


class BrokenInfo(Base):
    reason: str
    message: str
    missingKeys: list[str] = Field(default_factory=list)


class WidgetConfig(Base):
    id: str
    type: str
    title: str | None = None
    subtitle: str | None = None
    datasetId: str | None = None
    sheetId: str | None = None
    query: QuerySpec | None = None
    visual: VisualSpec = Field(default_factory=VisualSpec)
    options: dict[str, Any] = Field(default_factory=dict)
    layout: Layout = Field(default_factory=Layout)
    interactions: Interactions = Field(default_factory=Interactions)
    broken: BrokenInfo | None = None


# --- Dashboard -------------------------------------------------------------


class ThemeSpec(Base):
    palette: str = "brand"
    mode: Literal["light", "dark", "auto"] = "light"
    fontFamily: str = "Inter"
    background: str | None = None


class GlobalFilter(Base):
    key: str
    op: str
    value: Any = None
    label: str | None = None


class CrossFilterState(Base):
    enabled: bool = True
    filters: list[GlobalFilter] = Field(default_factory=list)


class DashboardConfig(Base):
    version: int = CONFIG_VERSION
    title: str = "Untitled dashboard"
    description: str | None = None
    theme: ThemeSpec = Field(default_factory=ThemeSpec)
    globalFilters: list[GlobalFilter] = Field(default_factory=list)
    crossFilter: CrossFilterState = Field(default_factory=CrossFilterState)
    widgets: list[WidgetConfig] = Field(default_factory=list)
    layouts: dict[str, list[dict[str, Any]]] = Field(default_factory=dict)

    @field_validator("widgets")
    @classmethod
    def _unique_widget_ids(cls, widgets: list[WidgetConfig]) -> list[WidgetConfig]:
        seen: set[str] = set()
        for widget in widgets:
            if widget.id in seen:
                raise ValueError(f"Duplicate widget id: {widget.id}")
            seen.add(widget.id)
        return widgets


class GridLayoutItem(Base):
    i: str
    x: int = 0
    y: int = 0
    w: int = 6
    h: int = 4


# --- API envelopes ---------------------------------------------------------


class DashboardSummary(Base):
    id: str
    title: str
    description: str | None = None
    created_at: Any = None
    updated_at: Any = None
    widget_count: int = 0


class DashboardDocument(Base):
    id: str
    config: DashboardConfig
    created_at: Any = None
    updated_at: Any = None


class WidgetIssue(Base):
    widget_id: str
    code: str
    message: str
    blocking: bool = True
