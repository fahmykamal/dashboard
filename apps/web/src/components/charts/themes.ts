/**
 * Colour palettes and shared ECharts styling.
 *
 * Palettes live here rather than in CSS because ECharts needs the raw values,
 * and because a dashboard's palette must survive a round trip through JSON.
 */

export interface Palette {
  name: string
  colors: string[]
  sequential: string[]
  diverging: string[]
}

export const PALETTES: Record<string, Palette> = {
  brand: {
    name: 'brand',
    colors: ['#4C6FFF', '#00B8A9', '#F5A623', '#7B61FF', '#FF6B6B', '#2D98DA', '#48C774', '#F76F8E'],
    sequential: ['#E8EDFF', '#C3D0FF', '#94A9FF', '#5B7BFF', '#3352E0', '#1E34A8'],
    diverging: ['#1E34A8', '#5B7BFF', '#C3D0FF', '#F2F4F8', '#FFC7B0', '#FF6B6B', '#B3221F'],
  },
  categorical: {
    name: 'categorical',
    colors: [
      '#4E79A7', '#F28E2B', '#E15759', '#76B7B2', '#59A14F',
      '#EDC948', '#B07AA1', '#FF9DA7', '#9C755F', '#BAB0AC',
    ],
    sequential: ['#F3F6FA', '#DCE5EF', '#B5C6DC', '#8AA5C4', '#5F82A8', '#2F5D8C'],
    diverging: ['#2F5D8C', '#7FA3C4', '#C9D9E8', '#F3F6FA', '#F7C9B4', '#D9826B', '#8C3A2B'],
  },
  sequential: {
    name: 'sequential',
    colors: ['#0B3C5D', '#135E8C', '#2A7FA8', '#4FA3C4', '#7FC5DC', '#B4E0EC', '#E8F6FA'],
    sequential: ['#E8F6FA', '#C3E3EE', '#94C8DD', '#5FA6C6', '#2A7FA8', '#135E8C', '#0B3C5D'],
    diverging: ['#0B3C5D', '#3D86AE', '#8FC1D8', '#EAF4F8', '#F5D6C0', '#D98357', '#8C3F1E'],
  },
  diverging: {
    name: 'diverging',
    colors: ['#B3221F', '#E2684B', '#F0A183', '#FBD9C9', '#F2F4F8', '#C7DDEA', '#7BA9C6', '#2F5D8C'],
    sequential: ['#FBD9C9', '#F0A183', '#E2684B', '#B3221F', '#7A1A18', '#4A100E'],
    diverging: ['#B3221F', '#E2684B', '#F0A183', '#FBD9C9', '#F2F4F8', '#C7DDEA', '#7BA9C6', '#2F5D8C'],
  },
  monochrome: {
    name: 'monochrome',
    colors: ['#1F2937', '#374151', '#4B5563', '#6B7280', '#9CA3AF', '#D1D5DB', '#E5E7EB'],
    sequential: ['#F3F4F6', '#E5E7EB', '#D1D5DB', '#9CA3AF', '#6B7280', '#4B5563', '#1F2937'],
    diverging: ['#1F2937', '#4B5563', '#9CA3AF', '#E5E7EB', '#F9FAFB', '#F3D4D4', '#B3221F'],
  },
}

export function getPalette(name: string | null | undefined): Palette {
  return PALETTES[name ?? 'brand'] ?? PALETTES.brand
}

export const CHART_TEXT = '#4B5563'
export const CHART_TEXT_STRONG = '#111827'
export const CHART_GRID_LINE = '#E5E7EB'
export const CHART_AXIS_LINE = '#D1D5DB'

export const FONT_FAMILY =
  'Inter, ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif'
