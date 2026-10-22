# Frontend Architecture

React 18 + TypeScript + Vite. The frontend is the product for the user — every
second of friction here is a churn event.

## 1. Folder structure

```
apps/web/
├─ public/
├─ index.html
├─ vite.config.ts
├─ tsconfig.json
├─ eslint.config.js
└─ src/
   ├─ main.tsx
   ├─ App.tsx
   ├─ app/
   │  ├─ router.tsx              # React Router routes + lazy loading
   │  ├─ providers.tsx           # QueryClient, Theme, Auth, Toast
   │  └─ layout/
   │     ├─ AppShell.tsx         # sidebar + topbar
   │     ├─ WorkspaceSwitcher.tsx
   │     └─ PageContainer.tsx
   │
   ├─ components/                # shared, product-agnostic
   │  ├─ ui/                     # Button, Dialog, Select, Popover, Tabs, Tooltip, ...
   │  ├─ charts/                 # THE CHART LAYER
   │  │  ├─ ChartRenderer.tsx    # one component; dispatches on widget.type
   │  │  ├─ registry.ts          # type -> { buildOption, validate, defaults }
   │  │  ├─ themes/              # echarts light/dark themes
   │  │  ├─ KpiRenderer.tsx
   │  │  ├─ TableRenderer.tsx
   │  │  └─ useChartInstance.ts  # init/resize/dispose lifecycle
   │  ├─ dataset/                # ColumnPicker, TypeSelect, DataPreview, ProfileTable
   │  └─ layout/                 # GridCanvas, WidgetFrame, FilterChips
   │
   ├─ features/
   │  ├─ auth/                   # LoginPage, SignupPage, ForgotPassword, session hooks
   │  ├─ sources/                # CONNECTOR UX (generic across kinds)
   │  │  ├─ pages/               # SourcesListPage, ConnectSourcePage, SourceDetailPage
   │  │  ├─ form/                # ConfigForm driven by /connectors/{kind}/schema
   │  │  ├─ DiscoverStep.tsx     # pick sheets/tables/files to snapshot
   │  │  └─ api.ts
   │  ├─ datasets/
   │  │  ├─ pages/               # DatasetListPage, DatasetDetailPage
   │  │  ├─ wizard/              # ImportWizard + steps (Sheet, Columns, Rows, Confirm)
   │  │  └─ api.ts
   │  ├─ dashboards/
   │  │  ├─ pages/               # DashboardListPage, DashboardEditorPage, SharePage
   │  │  ├─ builder/             # ChartBuilder drawer, ColumnPicker, AggregationSelect
   │  │  └─ api.ts
   │  ├─ query/                  # useQuerySpec, crossFilter store
   │  └─ billing/                # PlanPage, CheckoutPage
   │
   ├─ lib/
   │  ├─ api/                    # fetch wrapper, error normalisation, csrf
   │  ├─ format/                 # numberFormat, dateFormat, duration
   │  ├─ types/                  # generated from the OpenAPI schema
   │  └─ utils/
   │
   ├─ stores/                    # zustand
   │  ├─ editorStore.ts          # selection, dirty state, undo/redo
   │  └─ filterStore.ts          # cross-filters
   │
   └─ styles/                    # design tokens, global css
```

The **chart layer is the important part** of this structure. `registry.ts` is a map
from widget type to a descriptor:

```ts
export interface ChartDefinition {
  type: ChartType;
  label: string;
  icon: string;
  requirements: Requirements;      // for enable/disable + messaging
  defaults(dataset: DatasetProfile): WidgetConfig;
  buildOption(spec: ResolvedWidget, theme: 'light' | 'dark'): EChartsOption;
  validate(spec: WidgetSpec): ValidationResult;
}

export const registry: Record<ChartType, ChartDefinition> = {
  bar: barDefinition,
  line: lineDefinition,
  pie: pieDefinition,
  /* … */
};
```

Adding a chart type = one file + one registry entry. No changes to the editor, the
renderer, the API, or the validation plumbing.

## 2. State management

Three kinds of state, three tools — don't blur them.

| Kind | Tool | Examples |
| --- | --- | --- |
| Server state | TanStack Query | datasets, dashboard config, query results |
| Editor state | Zustand | selected widget, open drawer, dirty flag, undo stack |
| Ephemeral UI | local `useState` | a popover's open flag, a search box |

### Server state

```ts
export const useDataset = (id: string) =>
  useQuery({ queryKey: ['dataset', id], queryFn: () => api.getDataset(id),
             refetchInterval: (q) => q.state.data?.status === 'parsing' ? 2000 : false });
```

Ingest polling stops automatically once the status is terminal — no leaked intervals.

### Editor state and undo/redo

The dashboard config is a single JSON document. Undo/redo is a **history stack of
config snapshots**, which is trivial to implement and always correct:

```ts
interface EditorState {
  config: DashboardConfig;
  past: DashboardConfig[];
  future: DashboardConfig[];
  selectedWidgetId: string | null;
  dirty: boolean;
  push(next: DashboardConfig): void;   // for a discrete change
  replace(next: DashboardConfig): void;// for a drag (coalesced)
}
```

During a grid drag, `replace` is used (so the drag isn't 40 undo steps); on drop,
`push` is used. Autosave is debounced at 1.5 s after the last change, using
`If-Match: version` — on `409`, show a conflict dialog.

## 3. The dashboard canvas

`react-grid-layout` with `WidthProvider`.

```tsx
<ResponsiveGrid
  layouts={config.layouts}                       // { lg, md, sm }
  breakpoints={{ lg: 1200, md: 996, sm: 768 }}
  cols={{ lg: 12, md: 10, sm: 6 }}
  rowHeight={48}
  margin={[16, 16]}
  onLayoutChange={(layouts) => updateLayouts(layouts)}
  draggableHandle=".widget-drag-handle"
  isDraggable={mode === 'edit'}
  isResizable={mode === 'edit'}
>
  {config.widgets.map(w => (
    <div key={w.id}>
      <WidgetFrame widget={w} ...>
        <ChartRenderer widget={w} />
      </WidgetFrame>
    </div>
  ))}
</ResponsiveGrid>
```

### Two modes

| Mode | Behaviour |
| --- | --- |
| **View** | No drag handles, no resize, no edit chrome. Widgets render only. This is what a shared link shows. |
| **Edit** | Drag handles, resize corners, an edit menu per widget, an "Add widget" button, and a filter bar. |

Mode is a URL query param (`?mode=edit`), so an editor can share a specific view.

### Widget frame

Each widget is wrapped in a frame that handles: title, subtitle, loading skeleton,
error state, empty state, the warning badge, the cross-filter highlight, and the
context menu (Configure, Duplicate, Delete, View data, Copy link).

The frame is a **separate component** from the chart so the chart stays purely
about rendering data.

## 4. Rendering a widget

```tsx
export function ChartRenderer({ widget }: { widget: WidgetConfig }) {
  const spec = useResolvedSpec(widget);      // resolves keys -> columns, applies cross-filters
  const { data, isLoading, error } = useQuerySpec(spec);

  if (widget.broken) return <BrokenWidget widget={widget} />;
  if (isLoading)   return <ChartSkeleton />;
  if (error)       return <WidgetError error={error} onRetry={…} />;
  if (!data?.rows.length) return <EmptyState />;

  const definition = registry[widget.type];
  const option = useMemo(
    () => definition.buildOption({ ...spec, rows: data.rows }, theme),
    [spec, data, theme]
  );

  return <EChart option={option} />;
}
```

`useResolvedSpec` merges the widget's own filters with the dashboard's global
filters and cross-filters, and resolves column keys against the dataset profile.
It is memoised so a cross-filter on widget A doesn't re-render widget B's query.

### ECharts instance lifecycle

```ts
export function useChartInstance(el: RefObject<HTMLDivElement>) {
  const chart = useRef<echarts.ECharts>();
  useEffect(() => {
    if (!el.current) return;
    chart.current = echarts.init(el.current, themeId, { renderer: 'canvas' });
    const ro = new ResizeObserver(() => chart.current?.resize());
    ro.observe(el.current);
    return () => { ro.disconnect(); chart.current?.dispose(); chart.current = undefined; };
  }, [el, themeId]);
  return chart;
}
```

**Disposal is mandatory.** ECharts instances retain their DOM and event handlers;
a dashboard with 12 widgets that are remounted on every filter change will leak
badly. This is the single most common ECharts bug — keep the dispose call in the
cleanup function and never skip it.

## 5. The chart builder

A right-hand drawer, not a modal — the user needs to see the chart update live
while they configure it.

```
┌─ Configure widget ──────────────────┐
│ [bar][line][pie][area][kpi][table]…  │  ← only valid types enabled
│                                     │
│ Horizontal axis   [ Region      ▾ ]  │  ← filtered to dimension/temporal
│ Split by          [ None        ▾ ]  │  ← optional series dimension
│ Values            [ Revenue     ▾ ]  │  ← filtered to measure
│                   [ + Add value    ]  │
│ Aggregate        [ Sum          ▾ ]  │
│                                     │
│ ▸ Visual options                   │  ← collapsible sections
│ ▸ Filters                          │
│ ▸ Number format                    │
│                                     │
│ [Delete widget]        [Done]      │
└─────────────────────────────────────┘
```

### Live preview

Every change re-runs the query and re-renders the chart in the background (a
watermark-style preview in the drawer) and updates the real widget on the canvas.
Debounced at 300 ms to avoid firing a query per keystroke.

### Guarding invalid states

As the user changes the selection, the registry's `validate()` runs on every change
and drives:

- which chart type buttons are enabled,
- inline messages ("A pie chart plots exactly one measure — currently 2 selected"),
- whether the widget shows a "fix it" state.

The user is never allowed to reach an invalid configuration. The server re-validates
on save as a backstop.

### Filters builder

```
[ Add filter ]  →  [ column ▾ ] [ operator ▾ ] [ value … ]
```

For a dimension with known `top_values`, the value control is a searchable
multi-select populated from `POST /query/filter-values`. For a temporal column it
is a date range picker. For a measure it is a min/max slider built from the
profile's min/max.

## 6. The import wizard

A 4-step wizard in a full-screen route (`/datasets/:id/import`), because the
preview grid needs space.

| Step | Component | Notes |
| --- | --- | --- |
| 1 Sheet & header | `SheetStep` | Sheet list + preview grid with a clickable header row |
| 2 Columns | `ColumnsStep` | Type/role table with inline dropdowns |
| 3 Rows | `RowsStep` | Empty-row/column trimming options |
| 4 Confirm | `ConfirmStep` | Summary + create |

State is local to the wizard (React Hook Form) and only persisted on confirm, via
`PATCH /datasets/{id}/columns/{column_id}` for each adjustment.

### Preview grid

Rendered with a **virtualised** table (TanStack Virtual) — a preview of a 200k-row
sheet must not lock the browser. Only the first ~200 rows are rendered; a message
notes that.

## 7. Data preview on the dataset page

- A virtualised table of the first 100 rows.
- Column header controls: type badge, role badge, and a filter icon (adds a
  dashboard-level filter).
- Clicking a column header opens a small popover with the profile stats
  (distinct count, min/max, top values) — this is the "what is this column?"
  affordance that stops users from guessing.

## 8. Design system

- **Tokens** in CSS custom properties, one source for light and dark.
- **Colour**: a brand palette plus a categorical series palette derived from
  Okabe-Ito (colour-vision-deficiency safe). The categorical palette is applied to
  series in a fixed order so the same series keeps the same colour across widgets
  and across dashboards — an important trust signal.
- **Components**: build in-house on Radix UI primitives (accessible behaviour,
  no visual opinion) + Tailwind for styling. Avoid a heavy component library that
  fights the brand.
- **Icons**: Lucide React.
- **Charts**: ECharts, with the theme matching the product tokens.

## 9. Routing

```
/                       → redirect to /dashboards (or /datasets if empty)
/login  /signup  /forgot-password
/sources                → connected sources list
/sources/new            → connect a source (kind picker → config form → discover)
/sources/:id            → source detail: status, last sync, refresh, datasets produced
/datasets               → dataset list
/datasets/new           → upload + wizard
/datasets/:id           → dataset detail (preview, profile, dashboards)
/dashboards             → dashboard list
/dashboards/:id         → dashboard editor (or view mode)
/dashboards/:id?mode=edit
/share/:token           → public read-only dashboard (no auth)
/templates              → template gallery
/settings/:section      → profile / members / billing / security
```

Route-level code splitting: the editor bundle is loaded only when a dashboard is
opened. The wizard and the connector config form are separate chunks.

## 10. The connect flow (generic across connector kinds)

The connector UI is **not** built per kind. `GET /connectors/{kind}/schema`
describes the config form (fields, types, required, secret flags), and one generic
`ConfigForm` renders it. Then `POST /connectors/{kind}/discover` lists the objects
that could become datasets, and one generic `DiscoverStep` lets the user pick
which sheets/tables/files to snapshot.

```
/sources/new
  → KindPicker      (cards: Upload a file | Google Sheets | S3 folder | Database)
  → ConfigForm      (rendered from the kind's schema)
  → DiscoverStep    (pick objects to snapshot)
  → (for file uploads) ImportWizard
```

Only the `KindPicker` and the file-upload `ImportWizard` are kind-specific. Every
other screen is shared, which is what keeps adding connectors cheap.

## 11. Error handling

- A global error boundary catches render errors and shows a friendly "something
  broke" panel with a copyable reference id.
- API errors are normalised into `ApiError { code, message, detail, meta }` and
  rendered contextually — `GROUP_LIMIT_EXCEEDED` shows a "filter this chart" action,
  `QUOTA_EXCEEDED` shows an upgrade button, `RATE_LIMITED` shows a countdown.
- Sentry for unhandled errors, with PII scrubbing (dataset names and cell values
  are stripped; only structural metadata is sent).

## 12. Accessibility

- Full keyboard navigation: the builder is reachable with Tab, the column selects
  are real comboboxes, and the canvas supports keyboard-based widget movement.
- Charts have an accessible fallback: a visually-hidden data table per widget,
  plus `aria` enabled in the ECharts option.
- Colour is never the only signal.
- Focus rings are visible and consistent.
- Target WCAG 2.1 AA.

## 13. Performance budget

| Metric | Budget |
| --- | --- |
| Initial JS (gzip) | < 250 KB |
| Editor route JS (lazy) | < 400 KB |
| LCP (dashboard view) | < 2.0 s on a warm cache |
| Interaction to next paint on a filter | < 200 ms |
| 12-widget dashboard, cold | < 3 s to first paint |
| ECharts instance count | Exactly one per widget, disposed on unmount |

Enforced with bundle-size checks in CI (`size-limit`) and Lighthouse budgets.
