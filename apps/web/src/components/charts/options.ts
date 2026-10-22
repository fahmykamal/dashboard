/**
 * Turning a query result into an ECharts option.
 *
 * The server returns tidy long-format rows: `x` for the category axis,
 * `series` for the series split, and `y_0`, `y_1`, ... for the measures. This
 * module reshapes those into whatever the chosen chart type needs.
 */

import type { EChartsOption } from 'echarts'
import type { ResultColumn, WidgetConfig } from '../../lib/types'
import { formatAxisValue, formatDate, formatNumber, truncate } from '../../lib/format'
import {
  CHART_AXIS_LINE,
  CHART_GRID_LINE,
  CHART_TEXT,
  CHART_TEXT_STRONG,
  FONT_FAMILY,
  type Palette,
} from './themes'

export interface Normalised {
  categories: string[]
  /** One entry per measure, or per series when the result is split. */
  series: { name: string; data: (number | null)[] }[]
  /** The raw rows, for charts that need individual values. */
  rows: Record<string, unknown>[]
  columns: ResultColumn[]
}

function numeric(value: unknown): number | null {
  if (value === null || value === undefined || value === '') return null
  const parsed = typeof value === 'number' ? value : Number(value)
  return Number.isFinite(parsed) ? parsed : null
}

function label(value: unknown, isTemporal: boolean): string {
  if (value === null || value === undefined) return '(blank)'
  if (isTemporal) return formatDate(value, 'MMM yyyy')
  return String(value)
}

/** Reshape the server's long-format rows into categories plus series. */
export function normalise(
  response: { rows: Record<string, unknown>[]; columns: ResultColumn[] },
): Normalised {
  const { rows, columns } = response

  const xColumn = columns.find((c) => c.key === 'x')
  const isTemporal = xColumn?.type === 'date' || xColumn?.type === 'datetime'
  const measureColumns = columns.filter((c) => c.key.startsWith('y_'))
  const hasSeriesSplit = columns.some((c) => c.key === 'series')

  const categories: string[] = []
  const seen = new Set<string>()
  for (const row of rows) {
    const key = label(row.x, isTemporal)
    if (!seen.has(key)) {
      seen.add(key)
      categories.push(key)
    }
  }

  if (hasSeriesSplit) {
    const splitNames: string[] = []
    const splitSeen = new Set<string>()
    for (const row of rows) {
      const name = row.series === null || row.series === undefined ? '(blank)' : String(row.series)
      if (!splitSeen.has(name)) {
        splitSeen.add(name)
        splitNames.push(name)
      }
    }

    // category -> split name -> measure key -> value
    const buckets = new Map<string, Map<string, Map<string, number | null>>>()
    for (const row of rows) {
      const category = label(row.x, isTemporal)
      const split =
        row.series === null || row.series === undefined ? '(blank)' : String(row.series)
      if (!buckets.has(category)) buckets.set(category, new Map())
      const splits = buckets.get(category)!
      if (!splits.has(split)) splits.set(split, new Map())
      const measuresForSplit = splits.get(split)!
      for (const measure of measureColumns) {
        const existing = measuresForSplit.get(measure.key)
        const value = numeric(row[measure.key])
        measuresForSplit.set(
          measure.key,
          existing === null || existing === undefined ? value : existing,
        )
      }
    }

    // One ECharts series per (split, measure) pair, so a stacked bar with a
    // split reads correctly.
    const series: Normalised['series'] = []
    for (const measure of measureColumns) {
      for (const split of splitNames) {
        series.push({
          name: measureColumns.length > 1 ? `${split} · ${measure.name}` : split,
          data: categories.map((category) => {
            const value = buckets.get(category)?.get(split)?.get(measure.key)
            return value === undefined ? null : value
          }),
        })
      }
    }
    return { categories, series, rows, columns }
  }

  const series = measureColumns.map((measure) => ({
    name: measure.name,
    data: rows.map((row) => numeric(row[measure.key])),
  }))

  return { categories, series, rows, columns }
}

/** The raw numeric values of one measure, for distribution charts. */
export function rawValues(data: Normalised, index = 0): number[] {
  const series = data.series[index]
  if (!series) return []
  return series.data.filter((v): v is number => v !== null)
}

function baseTextStyle() {
  return { fontFamily: FONT_FAMILY, color: CHART_TEXT, fontSize: 12 }
}

function tooltipFormatter(widget: WidgetConfig, palette: Palette) {
  const format = widget.visual.numberFormat
  return (params: unknown): string => {
    const items = Array.isArray(params) ? params : [params]
    if (items.length === 0) return ''
    const first = items[0] as { axisValueLabel?: string; name?: string; value?: unknown; dataIndex?: number }
    const title = first.axisValueLabel ?? first.name ?? ''
    const lines = items.map((item) => {
      const entry = item as { marker?: string; seriesName?: string; value?: unknown }
      const value = entry.value
      const text =
        typeof value === 'number' ? formatNumber(value, format) : String(value ?? '—')
      return `${entry.marker ?? ''}${entry.seriesName ?? ''}: <b>${text}</b>`
    })
    void palette
    return [title, ...lines].join('<br/>')
  }
}

function legendConfig(widget: WidgetConfig) {
  if (!widget.visual.showLegend) return { show: false }
  const position = widget.visual.legendPosition
  const map = {
    top: { top: 0, left: 'center' },
    bottom: { bottom: 0, left: 'center' },
    left: { left: 0, top: 'middle', orient: 'vertical' as const },
    right: { right: 0, top: 'middle', orient: 'vertical' as const },
  }
  return {
    show: true,
    ...map[position],
    textStyle: baseTextStyle(),
    type: 'scroll' as const,
  }
}

function axisLabelConfig(widget: WidgetConfig, isTemporal: boolean) {
  const { axisLabel, dateFormat } = widget.visual
  return {
    show: axisLabel.show,
    rotate: axisLabel.rotate,
    color: CHART_TEXT,
    fontFamily: FONT_FAMILY,
    fontSize: 11,
    hideOverlap: true,
    formatter: (value: string) => {
      const text = isTemporal ? formatDate(value, dateFormat) : truncate(value, axisLabel.truncate)
      return text
    },
  }
}

function valueAxisConfig(widget: WidgetConfig) {
  const { numberFormat, logScale, yAxisInverse } = widget.visual
  return {
    type: 'value' as const,
    name: '',
    inverse: yAxisInverse,
    axisLine: { show: false },
    axisTick: { show: false },
    splitLine: { lineStyle: { color: CHART_GRID_LINE } },
    axisLabel: {
      color: CHART_TEXT,
      fontFamily: FONT_FAMILY,
      fontSize: 11,
      formatter: (value: number) => formatAxisValue(value, numberFormat),
    },
    ...(logScale ? { type: 'log' as const } : {}),
  }
}

function gridConfig(widget: WidgetConfig) {
  const { grid } = widget.visual
  return {
    left: grid.left,
    right: grid.right,
    top: grid.top,
    bottom: grid.bottom,
    containLabel: grid.containLabel,
  }
}

function markLines(widget: WidgetConfig) {
  const lines = widget.visual.referenceLines.filter((line) => line.axis === 'y')
  if (lines.length === 0) return undefined
  return {
    silent: true,
    symbol: 'none' as const,
    label: { color: CHART_TEXT, fontFamily: FONT_FAMILY, fontSize: 11 },
    data: lines.map((line) => ({
      yAxis: line.value,
      lineStyle: {
        color: CHART_AXIS_LINE,
        type: (line.style ?? 'dashed') as 'solid' | 'dashed' | 'dotted',
      },
      label: { formatter: line.label ?? formatNumber(line.value, widget.visual.numberFormat) },
    })),
  }
}

// --- Chart builders --------------------------------------------------------

function barOption(
  widget: WidgetConfig,
  data: Normalised,
  palette: Palette,
  horizontal: boolean,
  stacked: boolean,
): EChartsOption {
  const isTemporal = data.columns.find((c) => c.key === 'x')?.type === 'date'
  const categoryAxis = {
    type: 'category' as const,
    data: data.categories,
    axisLine: { lineStyle: { color: CHART_AXIS_LINE } },
    axisTick: { show: false },
    axisLabel: axisLabelConfig(widget, isTemporal),
  }
  const valueAxis = valueAxisConfig(widget)

  return {
    color: palette.colors,
    textStyle: baseTextStyle(),
    grid: gridConfig(widget),
    legend: legendConfig(widget),
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      formatter: tooltipFormatter(widget, palette),
    },
    xAxis: horizontal ? valueAxis : categoryAxis,
    yAxis: horizontal ? categoryAxis : valueAxis,
    series: data.series.map((s) => ({
      name: s.name,
      type: 'bar' as const,
      data: s.data,
      stack: stacked ? 'total' : undefined,
      emphasis: { focus: 'series' as const },
      barMaxWidth: 36,
      itemStyle: { opacity: widget.visual.opacity },
      label: widget.visual.showLabels
        ? {
            show: true,
            position: horizontal ? ('right' as const) : ('top' as const),
            formatter: (params: { value?: unknown }) =>
              formatNumber(params.value, widget.visual.numberFormat),
            color: CHART_TEXT_STRONG,
            fontFamily: FONT_FAMILY,
            fontSize: 11,
          }
        : { show: false },
      markLine: markLines(widget),
    })),
  }
}

function lineOption(
  widget: WidgetConfig,
  data: Normalised,
  palette: Palette,
  area: boolean,
): EChartsOption {
  const isTemporal = data.columns.find((c) => c.key === 'x')?.type === 'date'
  const showPoints =
    widget.visual.showPoints === 'always'
      ? true
      : widget.visual.showPoints === 'never'
        ? false
        : data.categories.length <= 40

  return {
    color: palette.colors,
    textStyle: baseTextStyle(),
    grid: gridConfig(widget),
    legend: legendConfig(widget),
    tooltip: {
      trigger: 'axis',
      formatter: tooltipFormatter(widget, palette),
    },
    xAxis: {
      type: 'category',
      boundaryGap: false,
      data: data.categories,
      axisLine: { lineStyle: { color: CHART_AXIS_LINE } },
      axisTick: { show: false },
      axisLabel: axisLabelConfig(widget, isTemporal),
    },
    yAxis: valueAxisConfig(widget),
    series: data.series.map((s) => ({
      name: s.name,
      type: 'line' as const,
      data: s.data,
      smooth: widget.visual.smoothLines,
      showSymbol: showPoints,
      symbolSize: widget.visual.pointSize,
      connectNulls: false,
      areaStyle: area ? { opacity: 0.25 } : undefined,
      lineStyle: { width: 2 },
      itemStyle: { opacity: widget.visual.opacity },
      markLine: markLines(widget),
    })),
  }
}

function pieOption(
  widget: WidgetConfig,
  data: Normalised,
  palette: Palette,
  donut: boolean,
): EChartsOption {
  const series = data.series[0]
  const maxSlices = Number(widget.options.maxSlices ?? 7)
  let items = data.categories.map((name, index) => ({
    name,
    value: series?.data[index] ?? 0,
  }))
  let otherNote: string | null = null

  if (items.length > maxSlices) {
    const sorted = [...items].sort((a, b) => (b.value ?? 0) - (a.value ?? 0))
    const head = sorted.slice(0, maxSlices)
    const tail = sorted.slice(maxSlices)
    const tailTotal = tail.reduce((sum, item) => sum + (item.value ?? 0), 0)
    items = [...head, { name: 'Other', value: tailTotal }]
    otherNote = `The top ${maxSlices} categories are shown; the rest are grouped as "Other".`
  }

  return {
    color: palette.colors,
    textStyle: baseTextStyle(),
    tooltip: {
      trigger: 'item',
      formatter: (params: unknown) => {
        const entry = params as { name?: string; value?: unknown; percent?: number }
        return `${entry.name}<br/><b>${formatNumber(entry.value, widget.visual.numberFormat)}</b> (${
          entry.percent ?? 0
        }%)`
      },
    },
    legend: legendConfig(widget),
    series: [
      {
        type: 'pie',
        radius: donut ? ['45%', '70%'] : '68%',
        center: ['50%', '50%'],
        avoidLabelOverlap: true,
        itemStyle: { borderRadius: 4, opacity: widget.visual.opacity },
        label: widget.visual.showLabels
          ? { show: true, formatter: '{b}\n{d}%', color: CHART_TEXT_STRONG, fontSize: 11 }
          : { show: false },
        data: items,
        ...(otherNote ? { name: otherNote } : {}),
      },
    ],
  }
}

function scatterOption(widget: WidgetConfig, data: Normalised, palette: Palette): EChartsOption {
  const [first, second] = data.series
  const points = data.rows
    .map((row, index) => ({
      value: [first?.data[index] ?? 0, second?.data[index] ?? 0],
      name: String(row.x ?? index),
    }))
    .filter((point) => point.value[0] !== null && point.value[1] !== null)

  return {
    color: palette.colors,
    textStyle: baseTextStyle(),
    grid: gridConfig(widget),
    tooltip: {
      trigger: 'item',
      formatter: (params: unknown) => {
        const entry = params as { value: [number, number] }
        return `${first?.name}: <b>${formatNumber(entry.value[0], widget.visual.numberFormat)}</b><br/>${
          second?.name
        }: <b>${formatNumber(entry.value[1], widget.visual.numberFormat)}</b>`
      },
    },
    xAxis: {
      type: 'value',
      name: first?.name ?? '',
      nameLocation: 'middle' as const,
      nameGap: 28,
      nameTextStyle: { color: CHART_TEXT, fontFamily: FONT_FAMILY, fontSize: 11 },
      axisLine: { show: false },
      axisTick: { show: false },
      splitLine: { lineStyle: { color: CHART_GRID_LINE } },
      axisLabel: {
        color: CHART_TEXT,
        fontFamily: FONT_FAMILY,
        fontSize: 11,
        formatter: (value: number) => formatAxisValue(value, widget.visual.numberFormat),
      },
    },
    yAxis: {
      ...valueAxisConfig(widget),
      name: second?.name ?? '',
      nameLocation: 'end' as const,
      nameGap: 12,
      nameTextStyle: { color: CHART_TEXT, fontSize: 11, align: 'left' },
    },
    series: [
      {
        type: 'scatter',
        symbolSize: widget.visual.pointSize * 3,
        itemStyle: { opacity: widget.visual.opacity },
        data: points,
      },
    ],
  }
}

function histogramOption(
  widget: WidgetConfig,
  data: Normalised,
  palette: Palette,
): EChartsOption {
  const values = rawValues(data, 0)
  const binCount = Number(widget.options.binCount ?? 20)

  let bins: { label: string; count: number }[] = []
  if (values.length > 0) {
    const min = Math.min(...values)
    const max = Math.max(...values)
    const width = max - min || 1
    const step = width / binCount
    const counts = new Array<number>(binCount).fill(0)
    for (const value of values) {
      const index = Math.min(binCount - 1, Math.floor((value - min) / step))
      counts[index] += 1
    }
    bins = counts.map((count, index) => {
      const low = min + index * step
      const high = low + step
      return {
        label: `${formatNumber(low, widget.visual.numberFormat)} – ${formatNumber(high, widget.visual.numberFormat)}`,
        count,
      }
    })
  }

  return {
    color: palette.colors,
    textStyle: baseTextStyle(),
    grid: gridConfig(widget),
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      formatter: (params: unknown) => {
        const entry = (Array.isArray(params) ? params[0] : params) as {
          name?: string
          value?: unknown
        }
        return `${entry.name}<br/>Count: <b>${entry.value}</b>`
      },
    },
    xAxis: {
      type: 'category',
      data: bins.map((b) => b.label),
      axisLine: { lineStyle: { color: CHART_AXIS_LINE } },
      axisTick: { show: false },
      axisLabel: {
        show: true,
        rotate: widget.visual.axisLabel.rotate,
        color: CHART_TEXT,
        fontFamily: FONT_FAMILY,
        fontSize: 10,
        hideOverlap: true,
      },
    },
    yAxis: {
      type: 'value',
      axisLine: { show: false },
      axisTick: { show: false },
      splitLine: { lineStyle: { color: CHART_GRID_LINE } },
      axisLabel: { color: CHART_TEXT, fontFamily: FONT_FAMILY, fontSize: 11 },
    },
    series: [
      {
        name: 'Count',
        type: 'bar',
        data: bins.map((b) => b.count),
        barMaxWidth: 28,
        itemStyle: { opacity: widget.visual.opacity },
      },
    ],
  }
}

function boxplotOption(
  widget: WidgetConfig,
  data: Normalised,
  palette: Palette,
): EChartsOption {
  const values = rawValues(data, 0).slice().sort((a, b) => a - b)

  const quantile = (q: number): number => {
    if (values.length === 0) return 0
    const position = (values.length - 1) * q
    const lower = Math.floor(position)
    const upper = Math.ceil(position)
    if (lower === upper) return values[lower]
    return values[lower] + (values[upper] - values[lower]) * (position - lower)
  }

  const box = values.length
    ? [values[0], quantile(0.25), quantile(0.5), quantile(0.75), values[values.length - 1]]
    : [0, 0, 0, 0, 0]

  return {
    color: palette.colors,
    textStyle: baseTextStyle(),
    grid: gridConfig(widget),
    tooltip: {
      trigger: 'item',
      formatter: () => {
        const labels = ['Min', 'Q1', 'Median', 'Q3', 'Max']
        return labels
          .map(
            (labelText, index) =>
              `${labelText}: <b>${formatNumber(box[index], widget.visual.numberFormat)}</b>`,
          )
          .join('<br/>')
      },
    },
    xAxis: {
      type: 'value',
      axisLine: { show: false },
      axisTick: { show: false },
      splitLine: { lineStyle: { color: CHART_GRID_LINE } },
      axisLabel: {
        color: CHART_TEXT,
        fontFamily: FONT_FAMILY,
        fontSize: 11,
        formatter: (value: number) => formatAxisValue(value, widget.visual.numberFormat),
      },
    },
    yAxis: {
      type: 'category',
      data: [data.series[0]?.name ?? 'value'],
      axisLine: { lineStyle: { color: CHART_AXIS_LINE } },
      axisTick: { show: false },
      axisLabel: { color: CHART_TEXT, fontFamily: FONT_FAMILY, fontSize: 11 },
    },
    series: [
      {
        type: 'boxplot',
        data: [box],
        itemStyle: { opacity: widget.visual.opacity, borderWidth: 1 },
      },
    ],
  }
}

function heatmapOption(
  widget: WidgetConfig,
  data: Normalised,
  palette: Palette,
): EChartsOption {
  const points: { value: [string, string, number]; index: number }[] = data.rows
    .map((row, index) => {
      const category = String(row.x ?? '')
      const split = row.series === null || row.series === undefined ? '' : String(row.series)
      const value = numeric(row.y_0) ?? 0
      return { value: [category, split, value] as [string, string, number], index }
    })
    .filter((point) => point.value[0] !== '')

  const categories = [...new Set(points.map((p) => p.value[0]))]
  const splits = [...new Set(points.map((p) => p.value[1]))]

  const values = points.map((p) => p.value[2])
  const min = values.length ? Math.min(...values) : 0
  const max = values.length ? Math.max(...values) : 1

  return {
    textStyle: baseTextStyle(),
    grid: gridConfig(widget),
    tooltip: {
      trigger: 'item',
      formatter: (params: unknown) => {
        const entry = params as { value: [string, string, number] }
        return `${entry.value[0]}${entry.value[1] ? ` · ${entry.value[1]}` : ''}<br/><b>${formatNumber(
          entry.value[2],
          widget.visual.numberFormat,
        )}</b>`
      },
    },
    xAxis: {
      type: 'category',
      data: categories,
      splitArea: { show: true },
      axisLine: { lineStyle: { color: CHART_AXIS_LINE } },
      axisTick: { show: false },
      axisLabel: axisLabelConfig(widget, false),
    },
    yAxis: {
      type: 'category',
      data: splits,
      splitArea: { show: true },
      axisLine: { lineStyle: { color: CHART_AXIS_LINE } },
      axisTick: { show: false },
      axisLabel: { color: CHART_TEXT, fontFamily: FONT_FAMILY, fontSize: 11 },
    },
    visualMap: {
      min,
      max,
      calculable: true,
      orient: 'horizontal',
      left: 'center',
      bottom: 0,
      inRange: { color: palette.sequential },
      textStyle: { color: CHART_TEXT, fontFamily: FONT_FAMILY, fontSize: 11 },
    },
    series: [
      {
        type: 'heatmap',
        data: points.map((p) => p.value),
        itemStyle: { borderColor: '#fff', borderWidth: 1 },
        emphasis: { itemStyle: { shadowBlur: 6, shadowColor: 'rgba(0,0,0,0.2)' } },
      },
    ],
  }
}

function funnelOption(widget: WidgetConfig, data: Normalised, palette: Palette): EChartsOption {
  const series = data.series[0]
  const items = data.categories.map((name, index) => ({
    name,
    value: series?.data[index] ?? 0,
  }))

  return {
    color: palette.colors,
    textStyle: baseTextStyle(),
    tooltip: {
      trigger: 'item',
      formatter: (params: unknown) => {
        const entry = params as { name?: string; value?: unknown }
        return `${entry.name}<br/><b>${formatNumber(entry.value, widget.visual.numberFormat)}</b>`
      },
    },
    legend: legendConfig(widget),
    series: [
      {
        type: 'funnel',
        left: '10%',
        right: '10%',
        top: 16,
        bottom: 16,
        sort: 'descending',
        gap: 3,
        label: { show: true, position: 'inside', color: '#fff', fontSize: 11 },
        data: items,
      },
    ],
  }
}

function treemapOption(widget: WidgetConfig, data: Normalised, palette: Palette): EChartsOption {
  const series = data.series[0]
  const items = data.categories.map((name, index) => ({
    name,
    value: series?.data[index] ?? 0,
  }))

  return {
    color: palette.colors,
    textStyle: baseTextStyle(),
    tooltip: {
      trigger: 'item',
      formatter: (params: unknown) => {
        const entry = params as { name?: string; value?: unknown }
        return `${entry.name}<br/><b>${formatNumber(entry.value, widget.visual.numberFormat)}</b>`
      },
    },
    series: [
      {
        type: 'treemap',
        roam: false,
        nodeClick: false,
        breadcrumb: { show: false },
        label: { show: true, color: '#fff', fontSize: 11 },
        upperLabel: { show: false },
        itemStyle: { borderColor: '#fff', borderWidth: 1 },
        data: items,
      },
    ],
  }
}

function radarOption(widget: WidgetConfig, data: Normalised, palette: Palette): EChartsOption {
  const indicator = data.categories.slice(0, 8).map((name) => ({ name, max: undefined }))
  const series = data.series.map((s) => ({
    name: s.name,
    value: s.data.slice(0, 8),
  }))

  return {
    color: palette.colors,
    textStyle: baseTextStyle(),
    tooltip: {
      trigger: 'item',
      formatter: () =>
        series
          .map(
            (s) =>
              `${s.name}: <b>${formatNumber(
                s.value.reduce<number>((sum, v) => sum + (v ?? 0), 0),
                widget.visual.numberFormat,
              )}</b>`,
          )
          .join('<br/>'),
    },
    legend: legendConfig(widget),
    radar: {
      indicator,
      radius: '65%',
      axisName: { color: CHART_TEXT, fontFamily: FONT_FAMILY, fontSize: 11 },
      splitArea: { areaStyle: { color: ['#fff', '#F9FAFB'] } },
      splitLine: { lineStyle: { color: CHART_GRID_LINE } },
      axisLine: { lineStyle: { color: CHART_GRID_LINE } },
    },
    series: [
      {
        type: 'radar',
        data: series,
        areaStyle: { opacity: 0.2 },
        lineStyle: { width: 2 },
        itemStyle: { opacity: widget.visual.opacity },
      },
    ],
  }
}

function gaugeOption(widget: WidgetConfig, data: Normalised, palette: Palette): EChartsOption {
  const series = data.series[0]
  const value = series?.data.find((v) => v !== null) ?? 0
  const max = Math.max(...(series?.data.filter((v): v is number => v !== null) ?? [value, 0]), value)

  return {
    color: palette.colors,
    textStyle: baseTextStyle(),
    tooltip: { show: false },
    series: [
      {
        type: 'gauge',
        min: 0,
        max: max || 1,
        progress: { show: true, width: 12 },
        axisLine: { lineStyle: { width: 12, color: [[1, CHART_GRID_LINE]] } },
        axisTick: { show: false },
        splitLine: { length: 8, lineStyle: { color: CHART_AXIS_LINE } },
        axisLabel: { color: CHART_TEXT, fontSize: 10 },
        pointer: { width: 4, length: '60%', itemStyle: { color: CHART_TEXT_STRONG } },
        detail: {
          valueAnimation: true,
          fontSize: 18,
          fontFamily: FONT_FAMILY,
          color: CHART_TEXT_STRONG,
          formatter: (v: number) => formatNumber(v, widget.visual.numberFormat),
        },
        data: [{ value }],
      },
    ],
  }
}

/**
 * A geographic ranking.
 *
 * Drawing real country outlines needs a GeoJSON asset, which the app does not
 * ship. Until one exists, the map renders as a labelled bubble ranking of the
 * geo codes, which conveys the same ordering without pretending to be a map.
 */
function geoRankingOption(widget: WidgetConfig, data: Normalised, palette: Palette): EChartsOption {
  const series = data.series[0]
  const items = data.categories
    .map((name, index) => ({ name, value: series?.data[index] ?? 0 }))
    .filter((item) => item.value !== null)
    .sort((a, b) => (b.value ?? 0) - (a.value ?? 0))
    .slice(0, 30)

  const max = Math.max(...items.map((item) => item.value ?? 0), 1)

  return {
    color: palette.colors,
    textStyle: baseTextStyle(),
    grid: { left: 8, right: 60, top: 16, bottom: 24, containLabel: true },
    tooltip: {
      trigger: 'item',
      formatter: (params: unknown) => {
        const entry = params as { name?: string; value?: unknown }
        return `${entry.name}<br/><b>${formatNumber(entry.value, widget.visual.numberFormat)}</b>`
      },
    },
    xAxis: {
      type: 'value',
      axisLine: { show: false },
      axisTick: { show: false },
      splitLine: { lineStyle: { color: CHART_GRID_LINE } },
      axisLabel: {
        color: CHART_TEXT,
        fontFamily: FONT_FAMILY,
        fontSize: 11,
        formatter: (value: number) => formatAxisValue(value, widget.visual.numberFormat),
      },
    },
    yAxis: {
      type: 'category',
      data: items.map((item) => item.name).reverse(),
      axisLine: { lineStyle: { color: CHART_AXIS_LINE } },
      axisTick: { show: false },
      axisLabel: { color: CHART_TEXT, fontFamily: FONT_FAMILY, fontSize: 11 },
    },
    series: [
      {
        type: 'scatter',
        symbolSize: (value: number) => 8 + 22 * Math.sqrt((value ?? 0) / max),
        label: {
          show: true,
          position: 'right',
          formatter: (params: { name?: string }) => params.name ?? '',
          color: CHART_TEXT_STRONG,
          fontFamily: FONT_FAMILY,
          fontSize: 11,
        },
        itemStyle: { opacity: widget.visual.opacity },
        data: items.map((item) => ({ name: item.name, value: [item.value, item.name] })),
      },
    ],
  }
}

// --- Entry point -----------------------------------------------------------

export function buildChartOption(
  widget: WidgetConfig,
  response: { rows: Record<string, unknown>[]; columns: ResultColumn[] },
  palette: Palette,
): EChartsOption {
  const data = normalise(response)

  switch (widget.type) {
    case 'bar':
      return barOption(widget, data, palette, false, false)
    case 'hbar':
      return barOption(widget, data, palette, true, false)
    case 'stackedBar':
      return barOption(widget, data, palette, false, true)
    case 'line':
      return lineOption(widget, data, palette, false)
    case 'area':
      return lineOption(widget, data, palette, true)
    case 'pie':
      return pieOption(widget, data, palette, false)
    case 'donut':
      return pieOption(widget, data, palette, true)
    case 'scatter':
      return scatterOption(widget, data, palette)
    case 'histogram':
      return histogramOption(widget, data, palette)
    case 'boxplot':
      return boxplotOption(widget, data, palette)
    case 'heatmap':
      return heatmapOption(widget, data, palette)
    case 'funnel':
      return funnelOption(widget, data, palette)
    case 'treemap':
      return treemapOption(widget, data, palette)
    case 'radar':
      return radarOption(widget, data, palette)
    case 'gauge':
      return gaugeOption(widget, data, palette)
    case 'map':
      return geoRankingOption(widget, data, palette)
    default:
      return barOption(widget, data, palette, false, false)
  }
}
