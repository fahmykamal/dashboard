/**
 * The chart registry.
 *
 * One renderer per chart type, dispatched from a single place. A widget whose
 * type is unknown falls back to the table, which can always render the data.
 */

import { useMemo } from 'react'
import type { EChartsOption } from 'echarts'
import type { QueryResponse, WidgetConfig } from '../../lib/types'
import { EChart } from './EChart'
import { KpiRenderer } from './KpiRenderer'
import { TableRenderer } from './TableRenderer'
import { buildChartOption } from './options'
import { getPalette } from './themes'

interface ChartRendererProps {
  widget: WidgetConfig
  response: QueryResponse
  /** Clicking a category can cross-filter the other widgets. */
  onSelect?: (params: { category: string; series?: string; value?: unknown }) => void
}

export function ChartRenderer({ widget, response, onSelect }: ChartRendererProps) {
  const palette = useMemo(() => getPalette(widget.visual.palette), [widget.visual.palette])

  const option = useMemo<EChartsOption | null>(() => {
    if (widget.type === 'kpi' || widget.type === 'table') return null
    return buildChartOption(widget, response, palette)
  }, [widget, response, palette])

  const events = useMemo(() => {
    if (!onSelect) return undefined
    return {
      click: (params: unknown) => {
        const entry = params as { name?: string; seriesName?: string; value?: unknown }
        onSelect({
          category: String(entry.name ?? ''),
          series: entry.seriesName,
          value: entry.value,
        })
      },
    }
  }, [onSelect])

  if (widget.type === 'kpi') {
    return <KpiRenderer widget={widget} response={response} />
  }

  if (widget.type === 'table') {
    return <TableRenderer widget={widget} response={response} />
  }

  if (!option) {
    return (
      <div className="chart-empty">
        <p>This chart type is not available yet. Showing the data as a table.</p>
        <TableRenderer widget={widget} response={response} />
      </div>
    )
  }

  return (
    <div className="chart-canvas-wrapper">
      <EChart option={option} resetKey={widget.type} onEvents={events} />
    </div>
  )
}
