import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { datasetsApi } from '../../lib/api'
import { CHART_LABELS, CHART_SPECS } from './chartSpecs'
import { buildQuery } from './ChartBuilder'
import { newWidgetId } from './editorStore'
import type { ChartType, WidgetConfig } from '../../lib/types'

interface AddWidgetDialogProps {
  onAdd: (widget: WidgetConfig) => void
  onCancel: () => void
}

/**
 * Adding a widget starts with the data, not the chart type: pick a dataset
 * and a sheet, and only then does the app know which charts are possible.
 */
export function AddWidgetDialog({ onAdd, onCancel }: AddWidgetDialogProps) {
  const datasets = useQuery({
    queryKey: ['datasets'],
    queryFn: ({ signal }) => datasetsApi.list(signal),
  })

  const [datasetId, setDatasetId] = useState('')
  const [sheetId, setSheetId] = useState('')
  const [chartType, setChartType] = useState<ChartType>('bar')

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

  const columns = useMemo(() => {
    const sheet = dataset.data?.sheets.find((s) => s.id === sheetId)
    return sheet?.columns ?? []
  }, [dataset.data, sheetId])

  const enabledTypes = new Set(
    (capabilities.data?.chart_types ?? [])
      .filter((entry) => entry.enabled)
      .map((entry) => entry.type),
  )

  function add() {
    const query = buildQuery({

      datasetId,
      sheetId,
      columns,
      chartSpec: CHART_SPECS[chartType],
      previous: null,
    })

    const measureName =
      columns.find((column) => column.key === query.axes.y[0]?.key)?.name ?? 'Value'
    const xName = columns.find((column) => column.key === query.axes.x?.key)?.name

    onAdd({
      id: newWidgetId(),
      type: chartType,
      title: xName ? `${measureName} by ${xName}` : measureName,
      subtitle: null,
      datasetId: datasetId,
      sheetId: sheetId,
      query,
      visual: {
        palette: 'brand',
        showLegend: true,
        legendPosition: 'bottom',
        showLabels: false,
        labelPosition: 'outside',
        smoothLines: false,
        showPoints: 'auto',
        pointSize: 4,
        opacity: 1,
        colorBy: null,
        numberFormat: { style: 'decimal', decimals: null, compact: false, prefix: '', suffix: '' },
        dateFormat: 'MMM yyyy',
        axisLabel: { show: true, rotate: 0, truncate: 30 },
        grid: { left: 8, right: 16, top: 24, bottom: 8, containLabel: true },
        yAxisInverse: false,
        logScale: false,
        referenceLines: [],
        legend: { maxCategories: 12 },
      },
      options: {},
      layout: { x: 0, y: 0, w: 6, h: 6 },
      interactions: { crossFilter: true, tooltip: { show: true, formatter: 'default' } },
      broken: null,
    })
  }

  const sheetChosen = Boolean(datasetId && sheetId)

  return (
    <div className="modal-backdrop" onClick={onCancel}>
      <div className="modal" onClick={(event) => event.stopPropagation()}>
        <div className="card-header">
          <h2>Add a widget</h2>
        </div>

        <div className="stack">
          <label className="field">
            <span>Dataset</span>
            <select
              value={datasetId}
              onChange={(event) => {
                setDatasetId(event.target.value)
                setSheetId('')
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
              onChange={(event) => setSheetId(event.target.value)}
              disabled={!datasetId}
            >
              <option value="">Select a sheet…</option>
              {dataset.data?.sheets.map((sheet) => (
                <option key={sheet.id} value={sheet.id}>
                  {sheet.name}
                </option>
              ))}
            </select>
          </label>

          <label className="field">
            <span>Chart type</span>
            <select
              value={chartType}
              onChange={(event) => setChartType(event.target.value as ChartType)}
              disabled={!sheetChosen}
            >
              {(capabilities.data?.chart_types ?? []).map((entry) => (
                <option key={entry.type} value={entry.type} disabled={!entry.enabled}>
                  {CHART_LABELS[entry.type as ChartType] ?? entry.type}
                  {entry.enabled ? '' : ' — unavailable'}
                </option>
              ))}
            </select>
            {capabilities.data?.chart_types.find((entry) => entry.type === chartType && !entry.enabled)
              ?.reason ? (
              <small className="muted">
                {
                  capabilities.data.chart_types.find(
                    (entry) => entry.type === chartType && !entry.enabled,
                  )?.reason
                }
              </small>
            ) : null}
          </label>

          {sheetChosen && enabledTypes.size === 0 ? (
            <p className="muted small">This sheet has no usable columns yet.</p>
          ) : null}
        </div>

        <div className="wizard-actions">
          <button type="button" className="button ghost" onClick={onCancel}>
            Cancel
          </button>
          <button
            type="button"
            className="button primary"
            onClick={add}
            disabled={!sheetChosen || !enabledTypes.has(chartType)}
          >
            Add widget
          </button>
        </div>
      </div>
    </div>
  )
}
