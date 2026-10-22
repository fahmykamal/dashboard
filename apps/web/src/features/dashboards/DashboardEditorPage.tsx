import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ResponsiveGridLayout, useContainerWidth, type Layout as GridLayout } from 'react-grid-layout'
import { dashboardsApi } from '../../lib/api'
import { errorMessage } from '../../lib/api/client'
import { PALETTES } from '../../components/charts/themes'
import { AddWidgetDialog } from './AddWidgetDialog'
import { ChartBuilder } from './ChartBuilder'
import { useEditorStore, toGridItem, type GridLayoutItem } from './editorStore'
import { WidgetFrame } from './WidgetFrame'
import type { WidgetConfig } from '../../lib/types'

const BREAKPOINTS = { lg: 1200, md: 900, sm: 0 }
const COLS = { lg: 24, md: 12, sm: 1 }

/** react-grid-layout's layout carries extra fields; the document stores the four that matter. */
function toGridLayouts(
  layouts: Partial<Record<string, GridLayout>>,
): Record<string, GridLayoutItem[]> {
  return Object.fromEntries(
    Object.entries(layouts).map(([breakpoint, items]) => [
      breakpoint,
      (items ?? []).map((item) => ({
        i: item.i,
        x: item.x,
        y: item.y,
        w: item.w,
        h: item.h,
      })),
    ]),
  )
}

export function DashboardEditorPage() {
  const { dashboardId = '' } = useParams()
  const client = useQueryClient()
  const [adding, setAdding] = useState(false)
  const { containerRef, width } = useContainerWidth({ initialWidth: 1280 })
  const layoutBaseline = useRef<string | null>(null)

  const config = useEditorStore((state) => state.config)
  const selectedId = useEditorStore((state) => state.selectedId)
  const dirty = useEditorStore((state) => state.dirty)
  const load = useEditorStore((state) => state.load)
  const select = useEditorStore((state) => state.select)
  const addWidget = useEditorStore((state) => state.addWidget)
  const updateWidget = useEditorStore((state) => state.updateWidget)
  const removeWidget = useEditorStore((state) => state.removeWidget)
  const setLayouts = useEditorStore((state) => state.setLayouts)
  const setTitle = useEditorStore((state) => state.setTitle)
  const setPalette = useEditorStore((state) => state.setPalette)
  const markSaved = useEditorStore((state) => state.markSaved)

  const dashboard = useQuery({
    queryKey: ['dashboard', dashboardId],
    queryFn: ({ signal }) => dashboardsApi.get(dashboardId, signal),
    enabled: Boolean(dashboardId),
  })

  useEffect(() => {
    if (dashboard.data) {
      load(dashboard.data.config)
      layoutBaseline.current = null
    }
  }, [dashboard.data, load])

  const save = useMutation({
    mutationFn: (payload: NonNullable<typeof config>) => dashboardsApi.update(dashboardId, payload),
    onSuccess: (document) => {
      markSaved()
      client.setQueryData(['dashboard', dashboardId], document)
      client.invalidateQueries({ queryKey: ['dashboards'] })
    },
  })

  const selected = useMemo(
    () => config?.widgets.find((widget) => widget.id === selectedId) ?? null,
    [config, selectedId],
  )

  const layouts = useMemo(() => {
    const fromConfig = config?.layouts ?? {}
    const fallback = (config?.widgets ?? []).map((widget) =>
      toGridItem(widget.id, widget.layout),
    )
    return { ...fromConfig, lg: fromConfig.lg ?? fallback }
  }, [config])

  if (dashboard.isPending) {
    return <p className="muted">Loading dashboard…</p>
  }

  if (dashboard.isError) {
    return <p className="error-text">{errorMessage(dashboard.error)}</p>
  }

  if (!config) {
    return <p className="muted">Loading dashboard…</p>
  }

  function patchWidget(id: string, patch: Partial<WidgetConfig>) {
    updateWidget(id, patch)
  }

  return (
    <div className="editor">
      <header className="editor-toolbar">
        <div className="editor-toolbar-left">
          <Link to="/dashboards" className="button ghost">
            ← Dashboards
          </Link>
          <input
            className="title-input"
            value={config.title}
            onChange={(event) => setTitle(event.target.value)}
            aria-label="Dashboard title"
          />
          <select
            value={config.theme.palette}
            onChange={(event) => setPalette(event.target.value)}
            aria-label="Palette"
          >
            {Object.keys(PALETTES).map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </select>
        </div>

        <div className="editor-toolbar-right">
          <button type="button" className="button" onClick={() => setAdding(true)}>
            Add widget
          </button>
          <button
            type="button"
            className="button primary"
            onClick={() => save.mutate(config)}
            disabled={!dirty || save.isPending}
          >
            {save.isPending ? 'Saving…' : dirty ? 'Save' : 'Saved'}
          </button>
        </div>
      </header>

      {save.isError ? <p className="error-text">{errorMessage(save.error)}</p> : null}

      <div className="editor-body">
        <div className="editor-canvas" ref={containerRef}>
          {config.widgets.length === 0 ? (
            <div className="empty-state">
              <h2>This dashboard is empty</h2>
              <p className="muted">Add a widget and pick the data to plot.</p>
              <button type="button" className="button primary" onClick={() => setAdding(true)}>
                Add a widget
              </button>
            </div>
          ) : (
            <ResponsiveGridLayout
              width={width}
              layouts={layouts}
              breakpoints={BREAKPOINTS}
              cols={COLS}
              rowHeight={40}
              margin={[16, 16]}
              containerPadding={[16, 16]}
              dragConfig={{ handle: '.widget-header', cancel: '.widget-actions' }}
              resizeConfig={{ handles: ['se'] }}
              onLayoutChange={(_, nextLayouts) => {
                const converted = toGridLayouts(nextLayouts)
                const key = JSON.stringify(converted)
                // The grid reports its layout on mount, which is not a user
                // change. Only a layout that differs from the last one we
                // recorded counts as an edit.
                if (key === layoutBaseline.current) return
                layoutBaseline.current = key
                setLayouts(converted)
              }}
            >
              {config.widgets.map((widget) => (
                <div key={widget.id}>
                  <WidgetFrame
                    widget={widget}
                    selected={widget.id === selectedId}
                    onSelect={() => select(widget.id)}
                    onEdit={() => select(widget.id)}
                    onRemove={() => removeWidget(widget.id)}
                  />
                </div>
              ))}
            </ResponsiveGridLayout>
          )}
        </div>

        <aside className="editor-panel">
          {selected ? (
            <>
              <div className="editor-panel-header">
                <h2>Edit widget</h2>
                <button type="button" className="icon-button" onClick={() => select(null)}>
                  Close
                </button>
              </div>
              <ChartBuilder
                widget={selected}
                onChange={(patch) => patchWidget(selected.id, patch)}
              />
            </>
          ) : (
            <div className="empty-state small">
              <p className="muted">Select a widget to edit it.</p>
            </div>
          )}
        </aside>
      </div>

      {adding ? (
        <AddWidgetDialog
          onAdd={(widget) => {
            addWidget(widget)
            setAdding(false)
          }}
          onCancel={() => setAdding(false)}
        />
      ) : null}
    </div>
  )
}
