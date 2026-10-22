"""Chart validity rules.

Validity is *decidable*: given the dataset's column roles, the set of legal
chart types can be computed. The editor uses this to disable impossible options
before the user tries them, and the server runs the same code on save so a
hand-edited config can never produce a broken chart.

See docs/04-chart-spec.md section 3.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from app.services.query.builder import CatalogColumn
from app.services.query.spec import Axes

ROLE_DIMENSION = "dimension"
ROLE_MEASURE = "measure"
ROLE_TEMPORAL = "temporal"
ROLE_IDENTIFIER = "identifier"
ROLE_GEO = "geo"

# --- Result codes (docs/04-chart-spec.md section 3.2) ------------------------

OK = "OK"
NEEDS_DIMENSION = "NEEDS_DIMENSION"
NEEDS_TEMPORAL = "NEEDS_TEMPORAL"
NEEDS_MEASURE = "NEEDS_MEASURE"
NEEDS_SINGLE_MEASURE = "NEEDS_SINGLE_MEASURE"
NEEDS_SINGLE_DIMENSION = "NEEDS_SINGLE_DIMENSION"
NEEDS_TWO_MEASURES = "NEEDS_TWO_MEASURES"
NEEDS_TWO_DIMENSIONS = "NEEDS_TWO_DIMENSIONS"
TOO_MANY_AXES = "TOO_MANY_AXES"
IDENTIFIER_NOT_MEASURABLE = "IDENTIFIER_NOT_MEASURABLE"
CATEGORY_AXIS_ON_LINE = "CATEGORY_AXIS_ON_LINE"
TOO_MANY_SLICES = "TOO_MANY_SLICES"


@dataclass
class Issue:
    code: str
    message: str
    blocking: bool = True


@dataclass
class ValidationResult:
    issues: list[Issue] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not any(issue.blocking for issue in self.issues)

    @property
    def code(self) -> str:
        for issue in self.issues:
            if issue.blocking:
                return issue.code
        return OK

    @property
    def message(self) -> str:
        for issue in self.issues:
            if issue.blocking:
                return issue.message
        return ""

    @property
    def warnings(self) -> list[Issue]:
        return [issue for issue in self.issues if not issue.blocking]

    def blocking_issues(self) -> list[Issue]:
        return [issue for issue in self.issues if issue.blocking]


Validator = Callable[[Axes, dict[str, CatalogColumn]], ValidationResult]


def _role(catalog: dict[str, CatalogColumn], key: str | None) -> str | None:
    if key is None:
        return None
    column = catalog.get(key)
    return column.semantic_role if column else None


def _label(catalog: dict[str, CatalogColumn], key: str | None) -> str:
    if key is None:
        return ""
    column = catalog.get(key)
    return column.name if column else key


# --- Individual rules ------------------------------------------------------


def _categorical(axes: Axes, catalog: dict[str, CatalogColumn]) -> ValidationResult:
    """bar / hbar / stackedBar."""
    result = ValidationResult()
    x_role = _role(catalog, axes.x.key if axes.x else None)
    if axes.x is None:
        result.issues.append(Issue(NEEDS_DIMENSION, "Choose a category for the horizontal axis."))
    elif x_role not in (ROLE_DIMENSION, ROLE_TEMPORAL):
        if x_role == ROLE_MEASURE:
            message = (
                f"'{_label(catalog, axes.x.key)}' is a measure - it cannot be used as "
                "an axis. Choose a category column instead."
            )
        elif x_role == ROLE_IDENTIFIER:
            message = (
                f"'{_label(catalog, axes.x.key)}' is an identifier - it has too many "
                "distinct values to group by."
            )
        else:
            message = (
                f"'{_label(catalog, axes.x.key)}' cannot be grouped on a bar chart - "
                "it is not a category."
            )
        result.issues.append(Issue(NEEDS_DIMENSION, message))
    if not axes.y:
        result.issues.append(Issue(NEEDS_MEASURE, "Choose a numeric column to plot."))
    return result


def _continuous(axes: Axes, catalog: dict[str, CatalogColumn]) -> ValidationResult:
    """line / area."""
    result = ValidationResult()
    x_role = _role(catalog, axes.x.key if axes.x else None)
    if axes.x is None:
        result.issues.append(
            Issue(NEEDS_TEMPORAL, "A line chart needs a date column on the horizontal axis.")
        )
    elif x_role == ROLE_DIMENSION:
        result.issues.append(
            Issue(
                CATEGORY_AXIS_ON_LINE,
                "Line charts sort by value; a date column gives a true time axis.",
                blocking=False,
            )
        )
    elif x_role != ROLE_TEMPORAL:
        result.issues.append(
            Issue(NEEDS_TEMPORAL, "A line chart needs a date column on the horizontal axis.")
        )
    if not axes.y:
        result.issues.append(Issue(NEEDS_MEASURE, "Choose a numeric column to plot."))
    return result


def _single_measure_by_category(axes: Axes, catalog: dict[str, CatalogColumn]) -> ValidationResult:
    """pie / donut / funnel / treemap."""
    result = ValidationResult()
    x_role = _role(catalog, axes.x.key if axes.x else None)
    if axes.x is None:
        result.issues.append(
            Issue(NEEDS_SINGLE_DIMENSION, "This chart groups by exactly one column.")
        )
    elif x_role != ROLE_DIMENSION:
        result.issues.append(
            Issue(
                NEEDS_SINGLE_DIMENSION,
                "This chart groups by exactly one category column.",
            )
        )
    if len(axes.y) != 1:
        result.issues.append(Issue(NEEDS_SINGLE_MEASURE, "This chart plots exactly one measure."))
    return result


def _two_measures(axes: Axes, catalog: dict[str, CatalogColumn]) -> ValidationResult:
    """scatter."""
    result = ValidationResult()
    if len(axes.y) != 2:
        result.issues.append(Issue(NEEDS_TWO_MEASURES, "A scatter plot needs two numeric columns."))
    return result


def _single_measure(axes: Axes, catalog: dict[str, CatalogColumn]) -> ValidationResult:
    """histogram / kpi / gauge / boxplot."""
    result = ValidationResult()
    if len(axes.y) != 1:
        result.issues.append(Issue(NEEDS_SINGLE_MEASURE, "This chart plots exactly one measure."))
    return result


def _heatmap(axes: Axes, catalog: dict[str, CatalogColumn]) -> ValidationResult:
    result = ValidationResult()
    x_role = _role(catalog, axes.x.key if axes.x else None)
    if axes.x is None:
        result.issues.append(Issue(NEEDS_TWO_DIMENSIONS, "A heatmap needs two axes."))
    elif x_role not in (ROLE_DIMENSION, ROLE_TEMPORAL):
        result.issues.append(
            Issue(NEEDS_TWO_DIMENSIONS, "A heatmap needs two category or date axes.")
        )
    if len(axes.y) != 1:
        result.issues.append(
            Issue(NEEDS_SINGLE_MEASURE, "A heatmap colours by exactly one measure.")
        )
    return result


def _radar(axes: Axes, catalog: dict[str, CatalogColumn]) -> ValidationResult:
    result = _single_measure_by_category(axes, catalog)
    if result.ok and axes.x is not None:
        column = catalog.get(axes.x.key)
        if column and column.distinct_count > 8:
            result.issues.append(
                Issue(TOO_MANY_AXES, "A radar chart supports up to 8 axes.", blocking=False)
            )
    return result


def _map(axes: Axes, catalog: dict[str, CatalogColumn]) -> ValidationResult:
    result = ValidationResult()
    if _role(catalog, axes.x.key if axes.x else None) != ROLE_GEO:
        result.issues.append(Issue(NEEDS_DIMENSION, "A map needs a country or region code column."))
    if len(axes.y) != 1:
        result.issues.append(Issue(NEEDS_SINGLE_MEASURE, "A map plots exactly one measure."))
    return result


def _always_valid(axes: Axes, catalog: dict[str, CatalogColumn]) -> ValidationResult:
    return ValidationResult()


# --- Catalogue -------------------------------------------------------------

CHART_TYPES = (
    "kpi",
    "table",
    "bar",
    "hbar",
    "line",
    "area",
    "stackedBar",
    "pie",
    "donut",
    "scatter",
    "histogram",
    "heatmap",
    "funnel",
    "treemap",
    "gauge",
    "radar",
    "boxplot",
    "map",
)


@dataclass
class ChartRule:
    """How one chart type decides whether it can render."""

    name: str
    validate: Validator
    max_slices: int | None = None


CHART_RULES: dict[str, ChartRule] = {
    "kpi": ChartRule("kpi", _single_measure),
    "table": ChartRule("table", _always_valid),
    "bar": ChartRule("bar", _categorical),
    "hbar": ChartRule("hbar", _categorical),
    "stackedBar": ChartRule("stackedBar", _categorical),
    "line": ChartRule("line", _continuous),
    "area": ChartRule("area", _continuous),
    "pie": ChartRule("pie", _single_measure_by_category, max_slices=7),
    "donut": ChartRule("donut", _single_measure_by_category, max_slices=7),
    "funnel": ChartRule("funnel", _single_measure_by_category),
    "treemap": ChartRule("treemap", _single_measure_by_category),
    "scatter": ChartRule("scatter", _two_measures),
    "histogram": ChartRule("histogram", _single_measure),
    "heatmap": ChartRule("heatmap", _heatmap),
    "gauge": ChartRule("gauge", _single_measure),
    "radar": ChartRule("radar", _radar),
    "boxplot": ChartRule("boxplot", _single_measure),
    "map": ChartRule("map", _map),
}


def validate_axes(
    chart_type: str,
    axes: Axes,
    catalog: dict[str, CatalogColumn],
) -> ValidationResult:
    """Validate one widget's column selection against the dataset schema."""
    rule = CHART_RULES.get(chart_type)
    if rule is None:
        return ValidationResult(
            [Issue("UNKNOWN_CHART_TYPE", f"Unknown chart type '{chart_type}'.")]
        )

    referenced = []
    if axes.x:
        referenced.append(axes.x.key)
    if axes.series:
        referenced.append(axes.series.key)
    referenced.extend(y.key for y in axes.y)

    missing = [key for key in referenced if key not in catalog]
    if missing:
        return ValidationResult(
            [
                Issue(
                    "COLUMN_NOT_FOUND",
                    "These columns no longer exist: "
                    + ", ".join(_label(catalog, key) for key in missing)
                    + ".",
                )
            ]
        )

    identifier_issues = [
        Issue(
            IDENTIFIER_NOT_MEASURABLE,
            f"'{_label(catalog, y.key)}' is an identifier - it can't be summed.",
        )
        for y in axes.y
        if _role(catalog, y.key) == ROLE_IDENTIFIER
    ]

    result = rule.validate(axes, catalog)

    if identifier_issues:
        result = ValidationResult(identifier_issues + result.issues)

    # Pie and donut get a readability warning when they would be a mess.
    if rule.max_slices and axes.x:
        column = catalog[axes.x.key]
        if column.distinct_count > rule.max_slices:
            result.issues.append(
                Issue(
                    TOO_MANY_SLICES,
                    f"This pie would have {column.distinct_count} slices. "
                    f"Showing the top {rule.max_slices} and grouping the rest.",
                    blocking=False,
                )
            )

    return result


def available_chart_types(catalog: dict[str, CatalogColumn]) -> list[dict]:
    """Which chart types this dataset can support, and why not for the rest.

    The editor uses this to enable and disable options.
    """
    dimensions = [c for c in catalog.values() if c.semantic_role == ROLE_DIMENSION]
    temporals = [c for c in catalog.values() if c.semantic_role == ROLE_TEMPORAL]
    measures = [c for c in catalog.values() if c.semantic_role == ROLE_MEASURE]
    geos = [c for c in catalog.values() if c.semantic_role == ROLE_GEO]

    supported: list[dict] = []
    for name in CHART_TYPES:
        if name == "table":
            supported.append({"type": name, "enabled": True, "reason": None})
            continue
        if name in {"kpi", "gauge", "histogram", "boxplot"}:
            enabled = bool(measures)
            reason = None if enabled else "This dataset has no numeric column to plot."
        elif name == "scatter":
            enabled = len(measures) >= 2
            reason = None if enabled else "A scatter plot needs two numeric columns."
        elif name in {"pie", "donut", "funnel", "treemap", "radar"}:
            enabled = bool(dimensions and measures)
            reason = None if enabled else "This chart needs a category column and a measure."
        elif name == "heatmap":
            enabled = len(dimensions + temporals) >= 2 and bool(measures)
            reason = None if enabled else "A heatmap needs two category axes and a measure."
        elif name == "map":
            enabled = bool(geos and measures)
            reason = None if enabled else "This dataset has no country or region code column."
        else:
            enabled = bool(dimensions or temporals) and bool(measures)
            reason = None if enabled else "This chart needs a category column and a measure."
        supported.append({"type": name, "enabled": enabled, "reason": reason})

    return supported
