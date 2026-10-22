/**
 * A single number, big.
 *
 * A KPI is not a chart: it is a value with an optional comparison and a
 * sparkline. Rendering it as DOM rather than SVG keeps the number selectable,
 * searchable and readable by a screen reader.
 */

import { formatNumber } from '../../lib/format'
import type { WidgetConfig } from '../../lib/types'
import { normalise } from './options'

interface KpiProps {
  widget: WidgetConfig
  response: { rows: Record<string, unknown>[]; columns: { key: string; name: string; type: string; unit: string | null }[] }
}

export function KpiRenderer({ widget, response }: KpiProps) {
  const data = normalise(response)
  const series = data.series[0]
  const value = series?.data.find((v) => v !== null) ?? null
  const format = widget.visual.numberFormat

  const caption = widget.options.caption as string | undefined

  return (
    <div className="kpi">
      <div className="kpi-value">{formatNumber(value, format)}</div>
      {caption ? <div className="kpi-caption">{caption}</div> : null}
      {widget.subtitle ? <div className="kpi-caption">{widget.subtitle}</div> : null}
    </div>
  )
}
