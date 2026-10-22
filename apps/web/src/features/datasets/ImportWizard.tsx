import { useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { datasetsApi } from '../../lib/api'
import { errorMessage } from '../../lib/api/client'
import type { DetectedSheet } from '../../lib/types'

interface ImportWizardProps {
  datasetId: string
  datasetName: string
  detected: DetectedSheet[]
  onDone: () => void
}

/**
 * Step 2 of the import: confirm what each sheet contains.
 *
 * The header row detection is a guess. A spreadsheet often has a title above
 * the real header, so the user gets to correct it before anything is
 * ingested.
 */
export function ImportWizard({
  datasetId,
  datasetName,
  detected,
  onDone,
}: ImportWizardProps) {
  const [selections, setSelections] = useState<Record<string, { include: boolean; headerRow: number }>>(
    () =>
      Object.fromEntries(
        detected.map((sheet) => [sheet.name, { include: !sheet.skipped, headerRow: sheet.header_row }]),
      ),
  )

  const ingest = useMutation({
    mutationFn: (sheets: { sheet_name: string; header_row: number }[]) =>
      datasetsApi.ingest(datasetId, sheets),
    onSuccess: onDone,
  })

  function toggle(name: string) {
    setSelections((current) => ({
      ...current,
      [name]: { ...current[name], include: !current[name].include },
    }))
  }

  function setHeaderRow(name: string, headerRow: number) {
    setSelections((current) => ({
      ...current,
      [name]: { ...current[name], headerRow },
    }))
  }

  function confirm() {
    const sheets = Object.entries(selections)
      .filter(([, selection]) => selection.include)
      .map(([name, selection]) => ({ sheet_name: name, header_row: selection.headerRow }))
    ingest.mutate(sheets)
  }

  return (
    <section className="card wizard">
      <div className="card-header">
        <div>
          <h2>Check “{datasetName}”</h2>
          <p className="muted">
            We found {detected.length} sheet{detected.length === 1 ? '' : 's'}. Confirm the header
            row for each one, then import.
          </p>
        </div>
      </div>

      <div className="sheet-list">
        {detected.map((sheet) => {
          const selection = selections[sheet.name]
          return (
            <article key={sheet.name} className="sheet-item">
              <div className="sheet-item-header">
                <label className="checkbox">
                  <input
                    type="checkbox"
                    checked={selection.include}
                    onChange={() => toggle(sheet.name)}
                  />
                  <span>{sheet.name}</span>
                </label>

                <label className="inline-field">
                  <span>Header row</span>
                  <input
                    type="number"
                    min={1}
                    max={1000}
                    value={selection.headerRow}
                    onChange={(event) =>
                      setHeaderRow(sheet.name, Math.max(1, Number(event.target.value) || 1))
                    }
                    disabled={!selection.include}
                  />
                </label>

                <span className="muted">
                  {sheet.row_count.toLocaleString()} rows · {sheet.column_count} columns
                </span>
              </div>

              {sheet.preview_headers.length > 0 ? (
                <div className="preview-scroll">
                  <table className="data-table compact">
                    <thead>
                      <tr>
                        {sheet.preview_headers.map((header, index) => (
                          <th key={index} scope="col">
                            {header}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {sheet.preview_rows.slice(0, 4).map((row, rowIndex) => (
                        <tr key={rowIndex}>
                          {row.map((cell, cellIndex) => (
                            <td key={cellIndex}>{cell === null ? '—' : String(cell)}</td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="muted small">{sheet.skip_reason ?? 'No preview available.'}</p>
              )}
            </article>
          )
        })}
      </div>

      {ingest.isError ? <p className="error-text">{errorMessage(ingest.error)}</p> : null}

      <div className="wizard-actions">
        <button type="button" className="button ghost" onClick={onDone}>
          Skip for now
        </button>
        <button type="button" className="button primary" onClick={confirm} disabled={ingest.isPending}>
          {ingest.isPending ? 'Importing…' : 'Import'}
        </button>
      </div>
    </section>
  )
}
