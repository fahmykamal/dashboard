import { useEffect, useMemo } from 'react'
import { useQuery } from '@tanstack/react-query'
import { datasetsApi } from '../../lib/api'
import { PALETTES } from '../../components/charts/themes'
import { CHART_LABELS, CHART_SPECS } from './chartSpecs'
import type {
  Aggregate,
  ChartType,
  ColumnRef,
  DatasetColumn,
  QuerySpec,
  WidgetConfig,
} from '../../lib/types'

interface ChartBuilderProps {
  widget: WidgetConfig
  onChange: (patch: Partial<WidgetConfig>) => void
}

const ROLE_FOR_X: Record<string, string[]> = {
  dimension: ['dimension'],
  temporal: ['temporal'],
  geo: ['geo'],
}

/**
 * The panel that configures one widget.
 *
 * It edits the widget's `QuerySpec` and its visual options. The query is
 * rebuilt from scratch on every change so the spec can never drift into an
 * invalid shape.
 */
export function ChartBuilder({ widget, onChange }: ChartBuilderProps) {
  const spec = widget.query

  const datasets = useQuery({
    queryKey: ['datasets'],
    queryFn: ({ signal }) => datasetsApi.list(signal),
  })

  const datasetId = spec?.dataset_id ?? ''
  const sheetId = spec?.sheet_id ?? ''

  const dataset = useQuery({
    queryKey: ['dataset', datasetId],
    queryFn: ({ signal }) => datasetsApi.get(datasetId, signal),
    enabled: Boolean(datasetId),
  })

  const capabilities = useQuery({
    queryKey: ['capabilities', datasetId, sheetId],
    queryFn: ({ signal }) => datasetsApi.capabilities(datasetId, sheetId, signal),
    enabled: Boolean(datasetId && sheetId),
  })

  const columns = useMemo<DatasetColumn[]>(() => {
    const sheet = dataset.data?.sheets.find((s) => s.id === sheetId)
    return sheet?.columns ?? []
  }, [dataset.data, sheetId])

  const chartSpec = CHART_SPECS[widget.type as ChartType] ?? CHART_SPECS.bar

  const xOptions = columns.filter((column) => {
    if (chartSpec.x === 'none') return false
    const roles = ROLE_FOR_X[chartSpec.x] ?? []
    return roles.includes(column.semantic_role)
  })

  const seriesOptions = columns.filter((column) => column.semantic_role === 'dimension')
  const measureOptions = columns.filter((column) => column.semantic_role === 'measure')

  // When the widget's dataset or sheet changes, the old column keys no longer
  // exist, so the query has to be rebuilt from the new schema.
  useEffect(() => {
    if (!spec) return
    const stale = [
      spec.axes.x?.key,
      spec.axes.series?.key,
      ...spec.axes.y.map((y) => y.key),
    ].filter((key): key is string => Boolean(key))

    const known = new Set(columns.map((column) => column.key))
    if (stale.length > 0 && stale.every((key) => known.has(key))) return

    const next = buildQuery({

      datasetId: spec.dataset_id,
      sheetId: spec.sheet_id,
      columns,
      chartSpec,
      previous: spec,
    })
    onChange({ query: next })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [columns, sheetId, datasetId])

  if (!spec) {
    return <p className="muted">This widget has no query yet.</p>
  }

  function patchAxes(patch: Partial<QuerySpec['axes']>) {
    onChange({ query: { ...spec!, axes: { ...spec!.axes, ...patch } } })
  }

  function setChartType(type: ChartType) {
    const next = buildQuery({
      datasetId: spec!.dataset_id,
      sheetId: spec!.sheet_id,
      columns,
      chartSpec: CHART_SPECS[type],
      previous: spec!,
    })
    onChange({ type, query: next })
  }

  function setX(key: string) {
    patchAxes({ x: key ? { key } : null })
  }

  function setSeries(key: string) {
    patchAxes({ series: key ? { key } : null })
  }

  function setMeasure(index: number, patch: Partial<ColumnRef>) {
    const y = [...spec!.axes.y]
    y[index] = { ...y[index], ...patch }
    patchAxes({ y })
  }

  function setAggregate(index: number, agg: Aggregate) {
    setMeasure(index, { agg })
  }

  const chartTypes = capabilities.data?.chart_types ?? []

  return (
    <div className="builder">
      <section className="builder-section">
        <h3>Chart</h3>

        <label className="field">
          <span>Type</span>
          <select value={widget.type} onChange={(event) => setChartType(event.target.value as ChartType)}>
            {chartTypes.length === 0
              ? Object.entries(CHART_LABELS).map(([type, label]) => (
                  <option key={type} value={type}>
                    {label}
                  </option>
                ))
              : chartTypes.map((entry) => (
                  <option key={entry.type} value={entry.type} disabled={!entry.enabled}>
                    {CHART_LABELS[entry.type as ChartType] ?? entry.type}
                    {entry.enabled ? '' : ' — unavailable'}
                  </option>
                ))}
          </select>
          {chartTypes.find((entry) => entry.type === widget.type && !entry.enabled)?.reason ? (
            <small className="muted">
              {chartTypes.find((entry) => entry.type === widget.type && !entry.enabled)?.reason}
            </small>
          ) : null}
        </label>

        <label className="field">
          <span>Dataset</span>
          <select
            value={datasetId}
            onChange={(event) => {
              const next = datasets.data?.find((d) => d.id === event.target.value)
              const nextSheet = next?.sheets[0]
              onChange({
                query: buildQuery({

                  datasetId: event.target.value,
                  sheetId: nextSheet?.id ?? '',
                  columns: nextSheet?.columns ?? [],
                  chartSpec,
                  previous: null,
                }),
              })
            }}
          >
            <option value="">Select a dataset…</option>
            {datasets.data?.map((option) => (
              <option key={option.id} value={option.id}>
                {option.name}
              </option>
            ))}
          </select>
        </label>

        <label className="field">
          <span>Sheet</span>
          <select
            value={sheetId}
            onChange={(event) => {
              const sheet = dataset.data?.sheets.find((s) => s.id === event.target.value)
              onChange({
                query: buildQuery({

                  datasetId,
                  sheetId: event.target.value,
                  columns: sheet?.columns ?? [],
                  chartSpec,
                  previous: null,
                }),
              })
            }}
          >
            <option value="">Select a sheet…</option>
            {dataset.data?.sheets.map((sheet) => (
              <option key={sheet.id} value={sheet.id}>
                {sheet.name}
              </option>
            ))}
          </select>
        </label>
      </section>

      {chartSpec.x !== 'none' ? (
        <section className="builder-section">
          <h3>Axes</h3>

          <label className="field">
            <span>Category axis</span>
            <select value={spec.axes.x?.key ?? ''} onChange={(event) => setX(event.target.value)}>
              <option value="">None</option>
              {xOptions.map((column) => (
                <option key={column.key} value={column.key}>
                  {column.name}
                </option>
              ))}
            </select>
          </label>

          {chartSpec.series ? (
            <label className="field">
              <span>Split by</span>
              <select
                value={spec.axes.series?.key ?? ''}
                onChange={(event) => setSeries(event.target.value)}
              >
                <option value="">None</option>
                {seriesOptions.map((column) => (
                  <option key={column.key} value={column.key}>
                    {column.name}
                  </option>
                ))}
              </select>
            </label>
          ) : null}
        </section>
      ) : null}

      <section className="builder-section">
        <h3>Measures</h3>

        {spec.axes.y.map((measure, index) => (
          <div key={index} className="measure-row">
            <label className="field">
              <span>{spec.axes.y.length > 1 ? `Measure ${index + 1}` : 'Measure'}</span>
              <select
                value={measure.key}
                onChange={(event) => setMeasure(index, { key: event.target.value })}
              >
                <option value="">Select…</option>
                {measureOptions.map((column) => (
                  <option key={column.key} value={column.key}>
                    {column.name}
                  </option>
                ))}
              </select>
            </label>

            <label className="field">
              <span>Aggregate</span>
              <select
                value={measure.agg ?? 'sum'}
                onChange={(event) => setAggregate(index, event.target.value as Aggregate)}
              >
                {chartSpec.aggregates.map((agg) => (
                  <option key={agg} value={agg}>
                    {agg.replace('_', ' ')}
                  </option>
                ))}
              </select>
            </label>
          </div>
        ))}

        {spec.axes.y.length === 0 ? <p className="muted small">This chart has no measures yet.</p> : null}
      </section>

      <section className="builder-section">
        <h3>Appearance</h3>

        <label className="field">
          <span>Palette</span>
          <select
            value={widget.visual.palette}
            onChange={(event) =>
              onChange({ visual: { ...widget.visual, palette: event.target.value } })
            }
          >
            {Object.keys(PALETTES).map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </select>
        </label>

        <label className="field">
          <span>Number format</span>
          <select
            value={widget.visual.numberFormat.style}
            onChange={(event) =>
              onChange({
                visual: {
                  ...widget.visual,
                  numberFormat: { ...widget.visual.numberFormat, style: event.target.value as never },
                },
              })
            }
          >
            {['decimal', 'currency', 'percent', 'compact', 'duration', 'bytes'].map((style) => (
              <option key={style} value={style}>
                {style}
              </option>
            ))}
          </select>
        </label>

        <label className="checkbox">
          <input
            type="checkbox"
            checked={widget.visual.showLegend}
            onChange={(event) =>
              onChange({ visual: { ...widget.visual, showLegend: event.target.checked } })
            }
          />
          <span>Show legend</span>
        </label>

        <label className="checkbox">
          <input
            type="checkbox"
            checked={widget.visual.showLabels}
            onChange={(event) =>
              onChange({ visual: { ...widget.visual, showLabels: event.target.checked } })
            }
          />
          <span>Show value labels</span>
        </label>

        <label className="checkbox">
          <input
            type="checkbox"
            checked={widget.visual.smoothLines}
            onChange={(event) =>
              onChange({ visual: { ...widget.visual, smoothLines: event.target.checked } })
            }
          />
          <span>Smooth lines</span>
        </label>

        <label className="field">
          <span>Title</span>
          <input
            type="text"
            value={widget.title ?? ''}
            placeholder="Untitled widget"
            onChange={(event) => onChange({ title: event.target.value })}
          />
        </label>
      </section>
    </div>
  )
}

interface BuildQueryInput {
  datasetId: string
  sheetId: string
  columns: DatasetColumn[]
  chartSpec: (typeof CHART_SPECS)[ChartType]
  previous: QuerySpec | null
}

/**
 * Build a QuerySpec for a chart type, reusing the previous selection where it
 * still makes sense.
 */
export function buildQuery({
  datasetId,
  sheetId,
  columns,
  chartSpec,
  previous,
}: BuildQueryInput): QuerySpec {
  const dimensions = columns.filter((column) => column.semantic_role === 'dimension')
  const temporals = columns.filter((column) => column.semantic_role === 'temporal')
  const geos = columns.filter((column) => column.semantic_role === 'geo')
  const measures = columns.filter((column) => column.semantic_role === 'measure')

  const wantedXRole =
    chartSpec.x === 'temporal' ? 'temporal' : chartSpec.x === 'geo' ? 'geo' : 'dimension'
  const xPool =
    wantedXRole === 'temporal' ? temporals : wantedXRole === 'geo' ? geos : dimensions

  const previousX = previous?.axes.x?.key
  const xKey =
    previousX && xPool.some((column) => column.key === previousX)
      ? previousX
      : (xPool[0]?.key ?? null)

  const previousSeries = previous?.axes.series?.key
  const seriesKey =
    previousSeries && dimensions.some((column) => column.key === previousSeries)
      ? previousSeries
      : null

  const agg = chartSpec.aggregates[0] ?? 'sum'

  const previousY = previous?.axes.y ?? []
  const y: ColumnRef[] = []

  for (let index = 0; index < chartSpec.measures; index += 1) {
    const previousMeasure = previousY[index]
    const reuse =
      previousMeasure && measures.some((column) => column.key === previousMeasure.key)
        ? previousMeasure
        : null
    const column = reuse ? measures.find((m) => m.key === reuse.key)! : measures[index]
    if (!column) break
    y.push({
      key: column.key,
      agg: reuse?.agg ?? agg,
      alias: reuse?.alias ?? null,
    })
  }

  const sort =
    y.length > 0 && chartSpec.x === 'dimension'
      ? { by: { key: y[0].key }, dir: 'desc' as const }
      : null

  return {
    dataset_id: datasetId,
    sheet_id: sheetId,
    axes: {
      x: xKey ? { key: xKey } : null,
      series: seriesKey ? { key: seriesKey } : null,
      y,
    },
    filters: previous?.filters ?? [],
    sort,
    limit: chartSpec.raw ? 5000 : 1000,
    offset: 0,
    time: { grain: 'auto' as const },
    options: {
      top_n: chartSpec.x === 'dimension' ? 25 : null,
      include_other: true,
      fill_missing: 'zero' as const,
    },
  }
}
