import { useQuery } from '@tanstack/react-query'
import { queryApi } from '../../lib/api'
import type { WidgetConfig } from '../../lib/types'

/**
 * The data behind one widget.
 *
 * Each widget is its own query so that changing one chart does not refetch
 * the whole dashboard.
 */
export function useWidgetQuery(widget: WidgetConfig | null | undefined) {
  const spec = widget?.query
  return useQuery({
    queryKey: ['widget-data', widget?.id, spec],
    queryFn: ({ signal }) => queryApi.run(spec!, signal),
    enabled: Boolean(spec?.dataset_id && spec?.sheet_id && spec.axes.y.length > 0),
    staleTime: 30_000,
  })
}
