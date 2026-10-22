import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { dashboardsApi } from '../../lib/api'
import { errorMessage } from '../../lib/api/client'

export function DashboardListPage() {
  const client = useQueryClient()
  const navigate = useNavigate()
  const [title, setTitle] = useState('')

  const dashboards = useQuery({
    queryKey: ['dashboards'],
    queryFn: ({ signal }) => dashboardsApi.list(signal),
  })

  const create = useMutation({
    mutationFn: () =>
      dashboardsApi.create({
        version: 1,
        title: title.trim() || 'Untitled dashboard',
        description: null,
        theme: { palette: 'brand', mode: 'light', fontFamily: 'Inter', background: null },
        globalFilters: [],
        crossFilter: { enabled: true, filters: [] },
        widgets: [],
        layouts: {},
      }),
    onSuccess: (document) => {
      client.invalidateQueries({ queryKey: ['dashboards'] })
      navigate(`/dashboards/${document.id}`)
    },
  })

  const remove = useMutation({
    mutationFn: (id: string) => dashboardsApi.remove(id),
    onSuccess: () => client.invalidateQueries({ queryKey: ['dashboards'] }),
  })

  const duplicate = useMutation({
    mutationFn: (id: string) => dashboardsApi.duplicate(id),
    onSuccess: (document) => {
      client.invalidateQueries({ queryKey: ['dashboards'] })
      navigate(`/dashboards/${document.id}`)
    },
  })

  return (
    <div className="page">
      <header className="page-header">
        <div>
          <h1>Dashboards</h1>
          <p className="muted">Combine charts into a shareable view.</p>
        </div>
      </header>

      <section className="card">
        <div className="inline-create">
          <input
            type="text"
            placeholder="New dashboard name"
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter') create.mutate()
            }}
            aria-label="New dashboard name"
          />
          <button
            type="button"
            className="button primary"
            onClick={() => create.mutate()}
            disabled={create.isPending}
          >
            {create.isPending ? 'Creating…' : 'Create dashboard'}
          </button>
        </div>
        {create.isError ? <p className="error-text small">{errorMessage(create.error)}</p> : null}
      </section>

      <section className="card-list">
        {dashboards.isPending ? <p className="muted">Loading dashboards…</p> : null}
        {dashboards.isError ? <p className="error-text">{errorMessage(dashboards.error)}</p> : null}
        {dashboards.data?.length === 0 ? (
          <p className="muted">No dashboards yet. Create one above.</p>
        ) : null}

        {dashboards.data?.map((dashboard) => (
          <article key={dashboard.id} className="card card-row">
            <div className="card-header">
              <div>
                <h3>
                  <Link to={`/dashboards/${dashboard.id}`}>{dashboard.title}</Link>
                </h3>
                <p className="muted small">
                  {dashboard.widget_count} widget{dashboard.widget_count === 1 ? '' : 's'}
                  {dashboard.updated_at ? ` · updated ${formatWhen(dashboard.updated_at)}` : ''}
                </p>
              </div>
            </div>
            <div className="card-actions">
              <button
                type="button"
                className="button ghost"
                onClick={() => duplicate.mutate(dashboard.id)}
                disabled={duplicate.isPending}
              >
                Duplicate
              </button>
              <button
                type="button"
                className="button danger ghost"
                onClick={() => {
                  if (window.confirm(`Delete "${dashboard.title}"? This cannot be undone.`)) {
                    remove.mutate(dashboard.id)
                  }
                }}
              >
                Delete
              </button>
            </div>
          </article>
        ))}
      </section>
    </div>
  )
}

function formatWhen(value: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  return date.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' })
}
