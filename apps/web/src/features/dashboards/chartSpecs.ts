/**
 * What each chart type needs.
 *
 * The rules mirror the server's (apps/api/app/services/charts/rules.py). The
 * client uses them to build the query and to show only the controls that
 * matter; the server uses them to reject anything invalid.
 */

import type { Aggregate, ChartType } from '../../lib/types'

export interface ChartSpec {
  /** Which column may sit on the category axis. */
  x: 'none' | 'dimension' | 'temporal' | 'geo'
  /** Whether a second dimension may split the series. */
  series: boolean
  /** How many measures the chart plots. */
  measures: 1 | 2 | 3
  /** Whether the measure is read raw instead of aggregated. */
  raw: boolean
  /** The aggregations offered for the measure. */
  aggregates: Aggregate[]
}

const SUMMED: Aggregate[] = ['sum', 'avg', 'min', 'max', 'median', 'p90', 'stddev', 'count']

export const CHART_SPECS: Record<ChartType, ChartSpec> = {
  kpi: { x: 'none', series: false, measures: 1, raw: false, aggregates: SUMMED },
  table: { x: 'dimension', series: false, measures: 3, raw: false, aggregates: ['sum', 'avg', 'count'] },
  bar: { x: 'dimension', series: false, measures: 2, raw: false, aggregates: SUMMED },
  hbar: { x: 'dimension', series: false, measures: 2, raw: false, aggregates: SUMMED },
  stackedBar: { x: 'dimension', series: true, measures: 1, raw: false, aggregates: SUMMED },
  line: { x: 'temporal', series: true, measures: 2, raw: false, aggregates: SUMMED },
  area: { x: 'temporal', series: true, measures: 2, raw: false, aggregates: SUMMED },
  pie: { x: 'dimension', series: false, measures: 1, raw: false, aggregates: SUMMED },
  donut: { x: 'dimension', series: false, measures: 1, raw: false, aggregates: SUMMED },
  scatter: { x: 'none', series: false, measures: 2, raw: true, aggregates: ['raw'] },
  histogram: { x: 'none', series: false, measures: 1, raw: true, aggregates: ['raw'] },
  heatmap: { x: 'dimension', series: true, measures: 1, raw: false, aggregates: SUMMED },
  funnel: { x: 'dimension', series: false, measures: 1, raw: false, aggregates: SUMMED },
  treemap: { x: 'dimension', series: false, measures: 1, raw: false, aggregates: SUMMED },
  gauge: { x: 'none', series: false, measures: 1, raw: false, aggregates: SUMMED },
  radar: { x: 'dimension', series: false, measures: 1, raw: false, aggregates: SUMMED },
  boxplot: { x: 'none', series: false, measures: 1, raw: true, aggregates: ['raw'] },
  map: { x: 'geo', series: false, measures: 1, raw: false, aggregates: SUMMED },
}

export const CHART_LABELS: Record<ChartType, string> = {
  kpi: 'KPI',
  table: 'Table',
  bar: 'Bar',
  hbar: 'Horizontal bar',
  stackedBar: 'Stacked bar',
  line: 'Line',
  area: 'Area',
  pie: 'Pie',
  donut: 'Donut',
  scatter: 'Scatter',
  histogram: 'Histogram',
  heatmap: 'Heatmap',
  funnel: 'Funnel',
  treemap: 'Treemap',
  gauge: 'Gauge',
  radar: 'Radar',
  boxplot: 'Box plot',
  map: 'Map',
}
