/**
 * Types mirroring the API's schemas (docs/05-api.md).
 *
 * These are hand-written rather than generated: the API surface is small and
 * stable, and a codegen step in the build would cost more than it saves.
 */

export type SemanticRole =
  | 'dimension'
  | 'measure'
  | 'temporal'
  | 'identifier'
  | 'boolean'
  | 'geo'

export type DataType = 'string' | 'integer' | 'float' | 'boolean' | 'date' | 'datetime'

export type Aggregate =
  | 'sum'
  | 'avg'
  | 'count'
  | 'count_distinct'
  | 'min'
  | 'max'
  | 'median'
  | 'p90'
  | 'stddev'
  | 'raw'

export type FilterOp =
  | 'eq'
  | 'neq'
  | 'in'
  | 'nin'
  | 'gt'
  | 'gte'
  | 'lt'
  | 'lte'
  | 'between'
  | 'contains'
  | 'starts_with'
  | 'ends_with'
  | 'is_null'
  | 'not_null'

export type TimeGrain = 'auto' | 'hour' | 'day' | 'week' | 'month' | 'quarter' | 'year'

export type ChartType =
  | 'kpi'
  | 'table'
  | 'bar'
  | 'hbar'
  | 'line'
  | 'area'
  | 'stackedBar'
  | 'pie'
  | 'donut'
  | 'scatter'
  | 'histogram'
  | 'heatmap'
  | 'funnel'
  | 'treemap'
  | 'gauge'
  | 'radar'
  | 'boxplot'
  | 'map'

export interface TopValue {
  value: unknown
  count: number
}

export interface DatasetColumn {
  id: string
  ordinal: number
  source_name: string
  name: string
  key: string
  data_type: DataType
  semantic_role: SemanticRole
  unit: string | null
  null_count: number | null
  distinct_count: number | null
  distinct_exact: boolean
  min_value: string | null
  max_value: string | null
  mean_value: number | null
  stddev_value: number | null
  top_values: TopValue[]
  sample_values: unknown[]
  is_user_adjusted: boolean
}

export interface DatasetSheet {
  id: string
  ordinal: number
  name: string
  is_visible: boolean
  header_row: number
  data_start_row: number
  row_count: number | null
  column_count: number | null
  columns: DatasetColumn[]
}

export interface Dataset {
  id: string
  name: string
  description: string | null
  source_filename: string | null
  source_format: string | null
  source_bytes: number
  status: 'uploaded' | 'ready' | 'failed' | string
  status_detail: string | null
  error_code: string | null
  error_message: string | null
  total_rows: number | null
  total_columns: number | null
  created_at: string | null
  updated_at: string | null
  sheets: DatasetSheet[]
}

export interface DetectedSheet {
  name: string
  ordinal: number
  header_row: number
  data_start_row: number
  column_count: number
  row_count: number
  preview_headers: string[]
  preview_rows: unknown[][]
  score: number
  skipped: boolean
  skip_reason: string | null
}

export interface UploadResponse {
  dataset: Dataset
  detected_sheets: DetectedSheet[]
}

export interface ChartTypeAvailability {
  type: ChartType
  enabled: boolean
  reason: string | null
}

export interface DatasetCapabilities {
  chart_types: ChartTypeAvailability[]
  dimensions: string[]
  measures: string[]
  temporal: string[]
}

export interface PreviewResponse {
  sheet_id: string
  headers: string[]
  rows: unknown[][]
  row_count: number
}

// --- Query ---------------------------------------------------------------

export interface ColumnRef {
  key: string
  role?: string | null
  agg?: Aggregate | null
  alias?: string | null
}

export interface QueryFilter {
  key: string
  op: FilterOp
  value?: unknown
}

export interface Axes {
  x?: ColumnRef | null
  series?: ColumnRef | null
  y: ColumnRef[]
}

export interface QuerySpec {
  dataset_id: string
  sheet_id: string
  axes: Axes
  filters?: QueryFilter[]
  sort?: { by: ColumnRef; dir: 'asc' | 'desc' } | null
  limit?: number
  offset?: number
  time?: { grain: TimeGrain }
  options?: { top_n?: number | null; include_other?: boolean; fill_missing?: string }
}

export interface ResultColumn {
  key: string
  name: string
  type: string
  unit: string | null
}

export interface QueryResponse {
  columns: ResultColumn[]
  rows: Record<string, unknown>[]
  meta: {
    row_count: number
    truncated: boolean
    elapsed_ms: number
    cached: boolean
    warnings: string[]
  }
}

// --- Dashboard ------------------------------------------------------------

export interface NumberFormat {
  style: 'decimal' | 'currency' | 'percent' | 'compact' | 'duration' | 'bytes'
  currency?: string | null
  decimals?: number | null
  compact?: boolean
  prefix?: string
  suffix?: string
}

export interface VisualSpec {
  palette: string
  showLegend: boolean
  legendPosition: 'top' | 'right' | 'bottom' | 'left'
  showLabels: boolean
  labelPosition: string
  smoothLines: boolean
  showPoints: 'auto' | 'always' | 'never'
  pointSize: number
  opacity: number
  colorBy: string | null
  numberFormat: NumberFormat
  dateFormat: string
  axisLabel: { show: boolean; rotate: number; truncate: number }
  grid: { left: number; right: number; top: number; bottom: number; containLabel: boolean }
  yAxisInverse: boolean
  logScale: boolean
  referenceLines: { axis: 'x' | 'y'; value: number; label?: string | null; style?: string }[]
  legend: { maxCategories: number }
}

export interface Layout {
  x: number
  y: number
  w: number
  h: number
}

export interface WidgetConfig {
  id: string
  type: ChartType
  title?: string | null
  subtitle?: string | null
  datasetId?: string | null
  sheetId?: string | null
  query?: QuerySpec | null
  visual: VisualSpec
  options: Record<string, unknown>
  layout: Layout
  interactions: { crossFilter: boolean; tooltip: { show: boolean; formatter: string } }
  broken: { reason: string; message: string; missingKeys: string[] } | null
}

export interface DashboardConfig {
  version: number
  title: string
  description?: string | null
  theme: { palette: string; mode: 'light' | 'dark' | 'auto'; fontFamily: string; background: string | null }
  globalFilters: { key: string; op: string; value: unknown; label?: string | null }[]
  crossFilter: { enabled: boolean; filters: { key: string; op: string; value: unknown; label?: string | null }[] }
  widgets: WidgetConfig[]
  layouts: Record<string, { i: string; x: number; y: number; w: number; h: number }[]>
}

export interface DashboardDocument {
  id: string
  config: DashboardConfig
  created_at: string | null
  updated_at: string | null
}

export interface DashboardSummary {
  id: string
  title: string
  description: string | null
  created_at: string | null
  updated_at: string | null
  widget_count: number
}

export interface WidgetIssue {
  widget_id: string
  code: string
  message: string
  blocking: boolean
}

// --- Auth -----------------------------------------------------------------

export interface Tenant {
  id: string
  slug: string
  name: string
  plan: string
}

export interface User {
  id: string
  email: string
  name: string
  role: string
  tenant: Tenant
}
