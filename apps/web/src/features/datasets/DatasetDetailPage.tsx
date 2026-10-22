import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { dashboardsApi, datasetsApi } from '../../lib/api'
import { errorMessage } from '../../lib/api/client'
import { formatBytes, formatNumber } from '../../lib/format'
import type { Dataset, SemanticRole } from '../../lib/types'

const ROLES: SemanticRole[] = [
  'dimension',
  'measure',
  'temporal',
  'identifier',
  'boolean',
  'geo',
]

export function DatasetDetailPage() {
  const { datasetId = '' } = useParams()
  const navigate = useNavigate()
  const client = useQueryClient()
  const [sheetId, setSheetId] = useState<string | null>(null)

  const dataset = useQuery({
    queryKey: ['dataset', datasetId],
    queryFn: ({ signal }) => datasetsApi.get(datasetId, signal),
    enabled: Boolean(datasetId),
  })

  const activeSheet =
    dataset.data?.sheets.find((sheet) => sheet.id === sheetId) ?? dataset.data?.sheets[0]

  const preview = useQuery({
    queryKey: ['preview', datasetId, activeSheet?.id],
    queryFn: ({ signal }) => datasetsApi.preview(datasetId, activeSheet!.id, 50, signal),
    enabled: Boolean(datasetId && activeSheet?.id),
  })

  const updateColumn = useMutation({
    mutationFn: ({
      key,
      body,
    }: {
      key: string
      body: { name?: string; semantic_role?: SemanticRole; unit?: string | null }
    }) => datasetsApi.updateColumn(datasetId, activeSheet!.id, key, body),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: ['dataset', datasetId] })
    },
  })

  const createDashboard = useMutation({
    mutationFn: async () => {
      const document = await dashboardsApi.create({
        version: 1,
        title: `${dataset.data?.name ?? 'New'} dashboard`,
        description: null,
        theme: { palette: 'brand', mode: 'light', fontFamily: 'Inter', background: null },
        globalFilters: [],
        crossFilter: { enabled: true, filters: [] },
        widgets: [],
        layouts: {},
      })
      navigate(`/dashboards/${document.id}`)
    },
  })

  if (dataset.isPending) {
    return <p className="muted">Loading dataset…</p>
  }

  if (dataset.isError) {
    return <p className="error-text">{errorMessage(dataset.error)}</p>
  }

  const data = dataset.data

  return (
    <div className="page">
      <header className="page-header">
        <div>
          <h1>{data.name}</h1>
          <p className="muted">
            {data.source_filename ?? 'Uploaded file'}
            {data.source_bytes ? ` · ${formatBytes(data.source_bytes)}` : ''}
            {data.total_rows ? ` · ${data.total_rows.toLocaleString()} rows` : ''}
          </p>
        </div>
        <div className="page-header-actions">
          <button
            type="button"
            className="button primary"
            onClick={() => createDashboard.mutate()}
            disabled={createDashboard.isPending}
          >
            {createDashboard.isPending ? 'Creating…' : 'New dashboard'}
          </button>
        </div>
      </header>

      {createDashboard.isError ? <p className="error-text">{errorMessage(createDashboard.error)}</p> : null}
      {data.status === 'failed' ? <p className="error-text">{data.error_message}</p> : null}

      {data.sheets.length === 0 ? (
        <p className="muted">
          This dataset has no ingested sheets yet. <Link to="/datasets">Upload it again</Link> and
          confirm the sheets.
        </p>
      ) : null}

      {data.sheets.length > 1 ? (
        <div className="tabs" role="tablist">
          {data.sheets.map((sheet) => (
            <button
              key={sheet.id}
              type="button"
              role="tab"
              aria-selected={sheet.id === activeSheet?.id}
              className={`tab${sheet.id === activeSheet?.id ? ' active' : ''}`}
              onClick={() => setSheetId(sheet.id)}
            >
              {sheet.name}
              <span className="muted small">{sheet.row_count ?? 0} rows</span>
            </button>
          ))}
        </div>
      ) : null}

      {activeSheet ? (
        <>
          <section className="card">
            <div className="card-header">
              <h2>Columns</h2>
              <p className="muted small">
                Roles decide how a column can be used. Fix anything we got wrong.
              </p>
            </div>

            <table className="data-table">
              <thead>
                <tr>
                  <th scope="col">Name</th>
                  <th scope="col">Role</th>
                  <th scope="col">Type</th>
                  <th scope="col">Distinct</th>
                  <th scope="col">Nulls</th>
                  <th scope="col">Range</th>
                </tr>
              </thead>
              <tbody>
                {activeSheet.columns.map((column) => (
                  <tr key={column.key}>
                    <td>{column.name}</td>
                    <td>
                      <select
                        value={column.semantic_role}
                        onChange={(event) =>
                          updateColumn.mutate({
                            key: column.key,
                            body: { semantic_role: event.target.value as SemanticRole },
                          })
                        }
                        disabled={updateColumn.isPending}
                        aria-label={`Role for ${column.name}`}
                      >
                        {ROLES.map((role) => (
                          <option key={role} value={role}>
                            {role}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td className="muted">{column.data_type}</td>
                    <td>
                      {column.distinct_count?.toLocaleString() ?? '—'}
                      {column.distinct_exact ? '' : '+'}
                    </td>
                    <td>{column.null_count?.toLocaleString() ?? '—'}</td>
                    <td className="muted small">
                      {column.min_value !== null ? `${column.min_value} … ${column.max_value}` : '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {updateColumn.isError ? (
              <p className="error-text small">{errorMessage(updateColumn.error)}</p>
            ) : null}
          </section>

          <section className="card">
            <div className="card-header">
              <h2>Preview</h2>
              <p className="muted small">
                The first {preview.data?.rows.length ?? 0} of{' '}
                {(preview.data?.row_count ?? 0).toLocaleString()} rows.
              </p>
            </div>

            {preview.isPending ? <p className="muted">Loading preview…</p> : null}
            {preview.isError ? <p className="error-text">{errorMessage(preview.error)}</p> : null}

            {preview.data ? (
              <div className="preview-scroll">
                <table className="data-table">
                  <thead>
                    <tr>
                      {preview.data.headers.map((header, index) => (
                        <th key={index} scope="col">
                          {header}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {preview.data.rows.map((row, rowIndex) => (
                      <tr key={rowIndex}>
                        {row.map((cell, cellIndex) => (
                          <td key={cellIndex}>
                            {typeof cell === 'number'
                              ? formatNumber(cell, { style: 'decimal' })
                              : cell === null
                                ? '—'
                                : String(cell)}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : null}
          </section>
        </>
      ) : null}
    </div>
  )
}

export type { Dataset }
