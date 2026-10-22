/**
 * The table renderer.
 *
 * A table is the escape hatch: whatever the data is, it can be shown as rows
 * and columns. It is also the fallback for a widget whose chart type the
 * renderer does not know.
 */

import { useMemo, useState } from 'react'
import { formatNumber, truncate } from '../../lib/format'
import type { WidgetConfig, ResultColumn } from '../../lib/types'

interface TableProps {
  widget: WidgetConfig
  response: { rows: Record<string, unknown>[]; columns: ResultColumn[] }
}

const PAGE_SIZE = 50

export function TableRenderer({ widget, response }: TableProps) {
  const [limit, setLimit] = useState(PAGE_SIZE)

  const columns = useMemo(() => {
    const visible = response.columns.filter((column) => column.key !== 'series')
    return visible
  }, [response.columns])

  const rows = response.rows.slice(0, limit)
  const hasMore = response.rows.length > limit

  return (
    <div className="table-wrapper">
      <table className="data-table">
        <thead>
          <tr>
            {columns.map((column) => (
              <th key={column.key} scope="col">
                {column.name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={index}>
              {columns.map((column) => {
                const value = row[column.key]
                const text =
                  typeof value === 'number'
                    ? formatNumber(value, widget.visual.numberFormat)
                    : value === null || value === undefined
                      ? '—'
                      : truncate(value, 80)
                return (
                  <td key={column.key} title={value === null ? undefined : String(value)}>
                    {text}
                  </td>
                )
              })}
            </tr>
          ))}
          {rows.length === 0 ? (
            <tr>
              <td colSpan={columns.length} className="empty-cell">
                No rows matched.
              </td>
            </tr>
          ) : null}
        </tbody>
      </table>
      {hasMore ? (
        <button type="button" className="button ghost" onClick={() => setLimit((l) => l + PAGE_SIZE)}>
          Show more ({response.rows.length - limit} remaining)
        </button>
      ) : null}
    </div>
  )
}
