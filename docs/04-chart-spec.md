# Chart & Widget Specification

This is the contract between the editor, the API, and the renderer. Everything here
is serialisable JSON — a dashboard is a document, not a program.

## 1. Design goals

1. **One renderer.** Every widget type is drawn by the same component from a
   declarative config. No per-chart-type components with bespoke fetching.
2. **Validity is decidable.** Given the dataset's column roles, the set of legal
   chart types is computable. The editor disables impossible options *before* the
   user tries them, and the server re-checks on save.
3. **The config survives data changes.** Widgets reference columns by stable key, so
   a re-uploaded file doesn't invalidate the dashboard.
4. **Visual defaults are good.** A new widget with sensible defaults renders
   something meaningful without the user touching anything.

## 2. Dashboard config

```jsonc
{
  "version": 1,
  "title": "Q3 Sales Review",
  "description": "Regional performance for FY26 Q3",
  "theme": {
    "palette": "brand",
    "mode": "light",            // light | dark | auto
    "fontFamily": "Inter",
    "background": "#ffffff"
  },
  "globalFilters": [
    { "key": "year", "op": "eq", "value": 2026, "label": "Year = 2026" }
  ],
  "crossFilter": {              // runtime state, persisted optionally
    "enabled": true,
    "filters": []
  },
  "widgets": [
    {
      "id": "w_8f3a",
      "type": "bar",
      "title": "Revenue by Region",
      "subtitle": "FY26 to date",
      "datasetId": "9f2c…",
      "sheetId": "3a71…",
      "query": { /* QuerySpec — see 03-query-layer.md §2 */ },
      "visual": { /* VisualSpec — see §5 */ },
      "options": { /* ChartTypeOptions — see §6 */ },
      "layout": { "x": 0, "y": 0, "w": 6, "h": 4 },
      "interactions": {
        "crossFilter": true,
        "tooltip": { "show": true, "formatter": "default" }
      },
      "broken": null              // null | { "reason": "COLUMN_NOT_FOUND", "message": "…", "missingKeys": ["region"] }
    }
  ],
  "layouts": {                   // responsive breakpoints for react-grid-layout
    "lg": [ /* per-widget {i, x, y, w, h} */ ],
    "md": [ /* … */ ],
    "sm": [ /* … */ ]
  }
}
```

`widgets[].layout` is the canonical single-breakpoint layout; `layouts` holds
per-breakpoint overrides. The editor writes both.

## 3. The widget type catalogue

Each type declares its requirements. The editor uses these to (a) enable/disable
options and (b) explain *why* something is not allowed.

Legend: **D** = dimension, **M** = measure, **T** = temporal, **I** = identifier.

| Type | X | Series | Y | Notes |
| --- | --- | --- | --- | --- |
| `kpi` | — | — | 1 M | Big single number with optional trend vs. a comparison period |
| `table` | optional D/T | optional D | optional M | Raw or aggregated rows, sortable, paginated |
| `bar` | 1 D or T | 0-1 D | 1-n M | Grouped or stacked |
| `hbar` | 1 D or T | 0-1 D | 1-n M | Horizontal orientation of `bar` |
| `line` | 1 T (or 1 D) | 0-1 D | 1-n M | Requires a continuous axis; `area` variant supported by option |
| `area` | 1 T | 0-1 D | 1-n M | |
| `stackedBar` | 1 D or T | 0-1 D | 1-n M | `bar` with `stack` forced on |
| `pie` | 1 D | — | 1 M | Exactly one dimension and one measure |
| `donut` | 1 D | — | 1 M | `pie` with inner radius |
| `scatter` | — | — | 2 M | Optional 1 D for point labels |
| `histogram` | — | — | 1 M | Auto-binned; optional 1 D for a grouped histogram |
| `heatmap` | 2 D (or 1 D × 1 T) | — | 1 M | Colour scale by measure |
| `funnel` | 1 D | — | 1 M | Ordered stages |
| `treemap` | 1 D | — | 1 M | Hierarchical-looking layout of a flat dimension |
| `gauge` | — | — | 1 M | Single value against a target/min-max |
| `radar` | 1 D | — | 1-n M | A few axes, ≤ 8 dimensions |
| `boxplot` | optional D | — | 1 M | Distribution of a measure, split by a dimension |
| `map` | 1 geo D | — | 1 M | Deferred to Phase 2; requires geo role + region map data |

### 3.1 Validity rules (the algorithm)

Given a candidate `x`, `series`, and `y` selection, a type is valid iff:

```
bar / hbar / stackedBar:
    (x is D or T)  and  (|y| >= 1 and all y are M)

line / area:
    (x is T)  and  (|y| >= 1 and all y are M)
    -- x as plain D is allowed but flagged: "A categorical axis on a line chart
       sorts alphabetically. Use a date column for a meaningful trend."

pie / donut / funnel / treemap:
    (x is D)  and  (|y| == 1 and y[0] is M)
    -- exactly one measure: a pie of two measures is meaningless

scatter:
    (|y| == 2 and all y are M)

histogram:
    (|y| == 1 and y[0] is M)

heatmap:
    (|x| >= 2 and all x are D or T)  and  (|y| == 1 and y[0] is M)

kpi:
    (|y| == 1 and y[0] is M)

gauge:
    (|y| == 1 and y[0] is M)  and  target/min/max provided in options

radar:
    (x is D)  and  (|y| >= 1 and all y are M)  and  (distinct x values <= 8)

boxplot:
    (|y| == 1 and y[0] is M)

table:
    always valid

map:
    (x is geo)  and  (|y| == 1 and y[0] is M)
```

### 3.2 Result codes

Validity is not a boolean — it returns a code plus a human message, because the UI
needs to explain itself:

| Code | Message shown |
| --- | --- |
| `OK` | — |
| `NEEDS_DIMENSION` | "Choose a category for the horizontal axis." |
| `NEEDS_TEMPORAL` | "A line chart needs a date column on the horizontal axis." |
| `NEEDS_MEASURE` | "Choose a numeric column to plot." |
| `NEEDS_SINGLE_MEASURE` | "A pie chart plots exactly one measure." |
| `NEEDS_SINGLE_DIMENSION` | "A pie chart groups by exactly one column." |
| `NEEDS_TWO_MEASURES` | "A scatter plot needs two numeric columns." |
| `NEEDS_TWO_DIMENSIONS` | "A heatmap needs two axes." |
| `TOO_MANY_AXES` | "A radar chart supports up to 8 axes." |
| `IDENTIFIER_NOT_MEASURABLE` | "`CustomerID` is an identifier — it can't be summed." |
| `CATEGORY_AXIS_ON_LINE` | "Line charts sort by value; a date column gives a true time axis." (warning, not blocking) |
| `TOO_MANY_SLICES` | "This pie would have 42 slices. Showing the top 7 and grouping the rest." (warning) |

The server runs the same validator on save and rejects invalid widgets with the
code, so a hand-edited or imported config can never produce a broken chart.

## 4. Data → chart mapping

### 4.1 Pivot

The query returns long-format rows (`x`, `series`, `y_0`, `y_1`, …). The adapter
pivots to ECharts' native formats:

```
Bar / Line (single series):
  { xAxis: [...], series: [{ name: 'Revenue', data: [...] }] }

Bar / Line (with series dimension):
  { xAxis: [...], series: [{ name: 'Direct', data: [...] }, { name: 'Partner', data: [...] }] }

Pie:
  { series: [{ name: 'Revenue', data: [{ name: 'North', value: 1234 }, …] }] }

KPI:
  { value: 1234, formatted: '1,234', delta: +3.2% }
```

### 4.2 Tooltips

- Content is built as plain text, **not HTML**, unless the user opts into HTML.
- XSS defence: user data (category names, series names) is escaped before it ever
  reaches a DOM sink. ECharts `tooltip.renderMode: 'richText'` avoids `innerHTML`
  entirely — use it by default and only allow `renderMode: 'html'` with sanitised
  content.
- Tooltip shows the value formatted per the widget's number format, plus the
  category, plus (when the dataset has one) the raw row count contributing to the
  aggregate: "North — 1,204 orders · $182,304.10".

### 4.3 Number formatting

A `numberFormat` on the visual spec drives both the axis and the tooltip:

```jsonc
{ "style": "currency", "currency": "USD", "decimals": 2, "compact": false,
  "prefix": "", "suffix": "" }
```

| Style | Example |
| --- | --- |
| `decimal` | `1,204.56` |
| `currency` | `$1,204.56` |
| `percent` | `12.4%` |
| `compact` | `1.2K`, `3.4M` |
| `duration` | `2h 15m` |
| `bytes` | `1.4 GB` |

Implementation: `Intl.NumberFormat` on the client, with the server supplying raw
values and the format spec. The server never pre-formats numbers for charts — raw
values are needed for tooltips and exports.

### 4.4 Empty and edge states

| Situation | Behaviour |
| --- | --- |
| No rows match the filters | Friendly empty state in the widget: "No data matches these filters" + a "Clear filters" action |
| All values null | "This column has no values" + a link to open the dataset profile |
| Single data point on a line | Render a dot, not a line |
| One category in a pie | Render as a KPI instead, with a note (a 100% pie is a lie) |
| > 7 categories in a pie | Top 7 + "Other", with a footnote |
| Very long category names | Truncate with an ellipsis in the axis; full text in the tooltip |
| Negative values on a bar chart | Bar baseline at zero; correct orientation preserved |
| Mixed magnitudes (1 vs 1,000,000) | Offer a log-scale toggle; warn that log scale cannot show negatives |
| Query failed | Widget shows the error code and a Retry button; other widgets keep working |

## 5. `VisualSpec`

```jsonc
{
  "palette": "brand",             // brand | categorical | sequential | diverging | monochrome
  "showLegend": true,
  "legendPosition": "bottom",     // top | right | bottom | left
  "showLabels": false,            // data labels on marks
  "labelPosition": "outside",     // inside | outside | top | bottom | left | right
  "smoothLines": false,
  "showPoints": "auto",           // auto | always | never
  "pointSize": 4,
  "opacity": 1,
  "colorBy": null,                // { key } — colour a series by a dimension
  "numberFormat": { "style": "decimal", "decimals": 0 },
  "dateFormat": "MMM yyyy",
  "axisLabel": { "show": true, "rotate": 0, "truncate": 30 },
  "grid": { "left": 8, "right": 16, "top": 24, "bottom": 8, "containLabel": true },
  "yAxisInverse": false,
  "logScale": false,
  "referenceLines": [             // e.g. a target or a budget
    { "axis": "y", "value": 50000, "label": "Target", "style": "dashed" }
  ],
  "legend": { "maxCategories": 12 }
}
```

## 6. `ChartTypeOptions`

Per-type settings live in `options`, keyed by type. Unrecognised keys are ignored
(forward compatible).

```jsonc
// bar
{ "orientation": "vertical", "stack": "value", "showTotal": false }

// line / area
{ "smooth": 0.25, "areaOpacity": 0.15, "connectNulls": false }

// pie / donut
{ "innerRadius": 0.6, "maxSlices": 7, "showPercent": true, "sort": "valueDesc" }

// scatter
{ "bubbleSize": false, "trendline": false, "maxPoints": 2000 }

// histogram
{ "binCount": 20, "overlay": false }

// heatmap
{ "colorScale": "viridis", "min": null, "max": null }

// kpi
{ "comparison": { "type": "previousPeriod", "key": null }, "sparkline": false, "suffix": "" }

// gauge
{ "min": 0, "max": 100, "target": 80, "thresholds": [0, 50, 80] }

// table
{ "pageSize": 50, "sortable": true, "showRowNumbers": true, "density": "comfortable" }

// boxplot
{ "method": "tukey", "showOutliers": true }
```

## 7. Default widget generation

When the user adds a widget, the system proposes a sensible one for the dataset
rather than an empty shell. This is the difference between "10 minutes of setup" and
"60 seconds of setup".

```python
def suggest_widget(dataset_profile, chart_type=None) -> WidgetConfig:
    measures   = [c for c in columns if c.role == "measure"]
    temporals  = [c for c in columns if c.role == "temporal"]
    dimensions = [c for c in columns if c.role == "dimension"]

    if chart_type is None:
        chart_type = "line" if temporals and measures else \
                     "bar"  if dimensions and measures else \
                     "kpi"  if measures else "table"

    if chart_type == "line":
        return widget(chart_type, x=best_temporal(temporals), y=measures[:1])
    if chart_type in ("bar", "stackedBar"):
        return widget(chart_type, x=best_dimension(dimensions), y=measures[:1])
    if chart_type == "pie":
        return widget("pie", x=best_low_cardinality_dimension(dimensions),
                      y=measures[:1], options={"maxSlices": 7})
    if chart_type == "kpi":
        return widget("kpi", y=measures[:1], options={"sparkline": True})
    ...
```

`best_dimension` prefers the lowest-cardinality dimension with a meaningful name
(not `Column 7`); `best_temporal` prefers the most recent date column. If a
suggestion can't be made, the widget opens in an empty builder with a hint rather
than a broken chart.

**Also**: when a dataset is first imported, the system auto-generates a starter
dashboard with 3-4 widgets (a KPI, a trend, a breakdown by top dimension, a table).
The user lands on something useful and can delete what they don't need. This is
probably the single highest-leverage onboarding feature in the product.

## 8. Chart type → ECharts mapping

| Widget type | ECharts series type | Notes |
| --- | --- | --- |
| `bar` | `bar` | `barMaxWidth: 32`, `barCategoryGap` tuned for density |
| `hbar` | `bar` + `yAxis.type: 'category'`, `xAxis.type: 'value'` | |
| `stackedBar` | `bar` with `stack: 'total'` | |
| `line` | `line` | `showSymbol` per `showPoints`, `smooth` per option |
| `area` | `line` with `areaStyle` | |
| `pie` | `pie` with `radius: ['0%', '68%']` | `label` with percent |
| `donut` | `pie` with `radius: ['58%', '78%']` | |
| `scatter` | `scatter` | `symbolSize` per `pointSize`; `large: true` above 5k points |
| `histogram` | `bar` over server-computed bins | Binning is done in SQL, not the client |
| `heatmap` | `heatmap` with `visualMap` | |
| `funnel` | `funnel` | `sort: 'desc'`, `gap: 2` |
| `treemap` | `treemap` | |
| `gauge` | `gauge` with `progress` | |
| `radar` | `radar` | |
| `boxplot` | `boxplot` | Server computes the five-number summary |
| `kpi` | *not a chart* | A formatted number component with optional sparkline (`line` series, mini) |
| `table` | *not a chart* | An HTML table component |

### Shared ECharts conventions

- **Theme**: one `registerTheme` for light and one for dark, matching the product's
  design tokens. Widgets specify a theme id; the renderer passes it to
  `echarts.init(dom, themeId)`.
- **Instance lifecycle**: one ECharts instance per widget, `notMerge: true` on
  `setOption` so removing a series doesn't leave artefacts.
- **Resize**: `ResizeObserver` on the widget body, debounced to one frame.
- **Disposal**: `dispose()` on unmount. ECharts instances leak if not disposed — this
  is the #1 source of memory bugs in ECharts dashboards.
- **Animation**: disabled on first paint for large series (> 2,000 points) to avoid
  a janky load; enabled for transitions afterwards.
- **Accessibility**: `aria: { enabled: true }` on the ECharts option; plus a visually
  hidden data table alternative per widget.
- **Colour**: the categorical palette is checked for perceptual distinguishability
  and is CVD-safe (Okabe-Ito derived). Never rely on colour alone — the pie uses
  labels, the bar uses axis labels, and every chart has a data table fallback.
- **`dataZoom`**: on line/area charts whose point count exceeds 200, a slider is
  enabled by default. This is what makes a 3-year daily series usable.

## 9. Server-side validation of a whole dashboard

```python
def validate_dashboard(config: DashboardConfig, dataset_columns: dict) -> list[Issue]:
    issues = []
    for w in config.widgets:
        spec = build_query_spec(w)          # raises on unknown column keys
        rule = CHART_RULES[w.type]
        result = rule.validate(spec, dataset_columns)
        if not result.ok:
            issues.append(Issue(widget_id=w.id, code=result.code,
                                message=result.message, blocking=True))
        else:
            for warning in result.warnings:
                issues.append(Issue(widget_id=w.id, code=warning.code,
                                    message=warning.message, blocking=False))
    return issues
```

On `PUT /dashboards/{id}`:
- Blocking issues → `422` with the per-widget issues. The client keeps the editor
  open and marks the offending widgets.
- Non-blocking warnings → the dashboard saves, and the widget renders with an
  inline warning badge.
- Widgets already marked `broken` (missing columns) → the dashboard still saves.
  Broken widgets are preserved, not deleted.

## 10. Import/export of dashboards

A dashboard config is plain JSON, so it is portable:

- **Export** `.json` (the config only) and `.png`/`.pdf` (a rendered snapshot).
- **Import** a `.json` config: the importer remaps column keys to the target
  dataset, reporting unmatched columns as broken widgets. This powers
  "dashboard templates" and "duplicate this dashboard for a different dataset".
- **Copy** between workspaces, with a column-mapping step.

Because the config is versioned (`"version": 1`), future schema changes get a
migration function `migrate(config, from_version) -> config`.
