import { ChartRenderer } from '../../components/charts/ChartRenderer'
import { errorMessage } from '../../lib/api/client'
import type { WidgetConfig } from '../../lib/types'
import { useWidgetQuery } from './useWidgetQuery'

interface WidgetFrameProps {
  widget: WidgetConfig
  selected: boolean
  onSelect: () => void
  onRemove: () => void
  onEdit: () => void
}

export function WidgetFrame({
  widget,
  selected,
  onSelect,
  onRemove,
  onEdit,
}: WidgetFrameProps) {
  const query = useWidgetQuery(widget)
  const broken = widget.broken

  return (
    <section
      className={`widget${selected ? ' selected' : ''}`}
      onClick={onSelect}
      aria-label={widget.title ?? widget.type}
    >
      <header className="widget-header">
        <div className="widget-titles">
          <h3>{widget.title ?? widget.type}</h3>
          {widget.subtitle ? <p className="muted small">{widget.subtitle}</p> : null}
        </div>
        <div className="widget-actions">
          <button
            type="button"
            className="icon-button"
            title="Edit widget"
            aria-label="Edit widget"
            onClick={(event) => {
              event.stopPropagation()
              onEdit()
            }}
          >
            Edit
          </button>
          <button
            type="button"
            className="icon-button danger"
            title="Remove widget"
            aria-label="Remove widget"
            onClick={(event) => {
              event.stopPropagation()
              onRemove()
            }}
          >
            Remove
          </button>
        </div>
      </header>

      <div className="widget-body">
        {broken ? (
          <div className="widget-broken">
            <p className="error-text">{broken.message}</p>
            {broken.missingKeys.length > 0 ? (
              <p className="muted small">Missing columns: {broken.missingKeys.join(', ')}</p>
            ) : null}
          </div>
        ) : query.isPending ? (
          <div className="widget-placeholder">
            <div className="spinner small" aria-hidden="true" />
          </div>
        ) : query.isError ? (
          <div className="widget-broken">
            <p className="error-text">{errorMessage(query.error)}</p>
          </div>
        ) : query.data ? (
          <ChartRenderer widget={widget} response={query.data} />
        ) : (
          <p className="muted">This widget has no data yet.</p>
        )}
      </div>

      {query.data?.meta.warnings.length ? (
        <footer className="widget-footer muted small">{query.data.meta.warnings.join(' ')}</footer>
      ) : null}
    </section>
  )
}
