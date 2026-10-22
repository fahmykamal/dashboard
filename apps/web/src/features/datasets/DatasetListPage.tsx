import { useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { datasetsApi } from '../../lib/api'
import { errorMessage } from '../../lib/api/client'
import { formatBytes } from '../../lib/format'
import type { Dataset, UploadResponse } from '../../lib/types'
import { ImportWizard } from './ImportWizard'

const datasetsKey = ['datasets'] as const

export function DatasetListPage() {
  const client = useQueryClient()
  const fileInput = useRef<HTMLInputElement | null>(null)
  const [pending, setPending] = useState<UploadResponse | null>(null)
  const [dragging, setDragging] = useState(false)

  const datasets = useQuery({
    queryKey: datasetsKey,
    queryFn: ({ signal }) => datasetsApi.list(signal),
  })

  const upload = useMutation({
    mutationFn: (file: File) => datasetsApi.upload(file),
    onSuccess: (response) => {
      setPending(response)
      client.invalidateQueries({ queryKey: datasetsKey })
    },
  })

  function accept(file: File | undefined) {
    if (!file) return
    upload.mutate(file)
  }

  return (
    <div className="page">
      <header className="page-header">
        <div>
          <h1>Datasets</h1>
          <p className="muted">Upload a spreadsheet and turn it into charts.</p>
        </div>
      </header>

      <section
        className={`dropzone${dragging ? ' dragging' : ''}`}
        onDragOver={(event) => {
          event.preventDefault()
          setDragging(true)
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(event) => {
          event.preventDefault()
          setDragging(false)
          accept(event.dataTransfer.files?.[0])
        }}
      >
        <input
          ref={fileInput}
          type="file"
          accept=".xlsx,.xlsm,.xlsb,.xls,.ods,.csv"
          className="visually-hidden"
          onChange={(event) => accept(event.target.files?.[0])}
        />
        <div>
          <h2>Drop a file here</h2>
          <p className="muted">Excel, OpenDocument or CSV. Up to 50 MB.</p>
        </div>
        <button
          type="button"
          className="button primary"
          onClick={() => fileInput.current?.click()}
          disabled={upload.isPending}
        >
          {upload.isPending ? 'Uploading…' : 'Choose a file'}
        </button>
        {upload.isError ? <p className="error-text">{errorMessage(upload.error)}</p> : null}
      </section>

      {pending ? (
        <ImportWizard
          datasetId={pending.dataset.id}
          datasetName={pending.dataset.name}
          detected={pending.detected_sheets}
          onDone={() => {
            setPending(null)
            client.invalidateQueries({ queryKey: datasetsKey })
          }}
        />
      ) : null}

      <section className="card-list">
        {datasets.isPending ? <p className="muted">Loading datasets…</p> : null}
        {datasets.isError ? <p className="error-text">{errorMessage(datasets.error)}</p> : null}
        {datasets.data?.length === 0 ? (
          <p className="muted">No datasets yet. Upload a spreadsheet to get started.</p>
        ) : null}

        {datasets.data?.map((dataset) => (
          <DatasetCard key={dataset.id} dataset={dataset} />
        ))}
      </section>
    </div>
  )
}

function DatasetCard({ dataset }: { dataset: Dataset }) {
  const sheetCount = dataset.sheets.length

  return (
    <Link to={`/datasets/${dataset.id}`} className="card card-link">
      <div className="card-header">
        <div>
          <h3>{dataset.name}</h3>
          <p className="muted small">
            {dataset.source_filename ?? 'Uploaded file'}
            {dataset.source_bytes ? ` · ${formatBytes(dataset.source_bytes)}` : ''}
          </p>
        </div>
        <span className={`status status-${dataset.status}`}>{dataset.status}</span>
      </div>

      {dataset.error_message ? <p className="error-text small">{dataset.error_message}</p> : null}

      <dl className="stat-row">
        <div>
          <dt>Sheets</dt>
          <dd>{sheetCount}</dd>
        </div>
        <div>
          <dt>Rows</dt>
          <dd>{dataset.total_rows?.toLocaleString() ?? '—'}</dd>
        </div>
        <div>
          <dt>Columns</dt>
          <dd>{dataset.total_columns ?? '—'}</dd>
        </div>
      </dl>
    </Link>
  )
}
