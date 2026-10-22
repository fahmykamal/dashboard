/**
 * Editor state.
 *
 * The dashboard document is the source of truth; this store holds the working
 * copy while the user edits, and the page writes it back to the API on save.
 */

import { create } from 'zustand'
import type { DashboardConfig, Layout, WidgetConfig } from '../../lib/types'

export interface GridLayoutItem {
  i: string
  x: number
  y: number
  w: number
  h: number
}

interface EditorState {
  config: DashboardConfig | null
  selectedId: string | null
  dirty: boolean

  load: (config: DashboardConfig) => void
  setTitle: (title: string) => void
  setDescription: (description: string) => void
  setPalette: (palette: string) => void
  select: (id: string | null) => void
  addWidget: (widget: WidgetConfig) => void
  updateWidget: (id: string, patch: Partial<WidgetConfig>) => void
  removeWidget: (id: string) => void
  setLayouts: (layouts: Record<string, GridLayoutItem[]>) => void
  markSaved: () => void
}

function cloneConfig(config: DashboardConfig): DashboardConfig {
  return structuredClone(config)
}

export const useEditorStore = create<EditorState>((set) => ({
  config: null,
  selectedId: null,
  dirty: false,

  load: (config) =>
    set({
      config: cloneConfig(config),
      selectedId: null,
      dirty: false,
    }),

  setTitle: (title) =>
    set((state) =>
      state.config ? { config: { ...state.config, title }, dirty: true } : state,
    ),

  setDescription: (description) =>
    set((state) =>
      state.config ? { config: { ...state.config, description }, dirty: true } : state,
    ),

  setPalette: (palette) =>
    set((state) =>
      state.config
        ? {
            config: {
              ...state.config,
              theme: { ...state.config.theme, palette },
            },
            dirty: true,
          }
        : state,
    ),

  select: (id) => set({ selectedId: id }),

  addWidget: (widget) =>
    set((state) => {
      if (!state.config) return state
      const widgets = [...state.config.widgets, widget]
      const layouts = { ...state.config.layouts }
      const current = layouts.lg ?? []
      layouts.lg = [...current, toGridItem(widget.id, widget.layout)]
      return {
        config: { ...state.config, widgets, layouts },
        selectedId: widget.id,
        dirty: true,
      }
    }),

  updateWidget: (id, patch) =>
    set((state) => {
      if (!state.config) return state
      const widgets = state.config.widgets.map((widget) =>
        widget.id === id ? { ...widget, ...patch } : widget,
      )
      return { config: { ...state.config, widgets }, dirty: true }
    }),

  removeWidget: (id) =>
    set((state) => {
      if (!state.config) return state
      const widgets = state.config.widgets.filter((widget) => widget.id !== id)
      const layouts = Object.fromEntries(
        Object.entries(state.config.layouts).map(([breakpoint, items]) => [
          breakpoint,
          items.filter((item) => item.i !== id),
        ]),
      )
      return {
        config: { ...state.config, widgets, layouts },
        selectedId: state.selectedId === id ? null : state.selectedId,
        dirty: true,
      }
    }),

  setLayouts: (layouts) =>
    set((state) => {
      if (!state.config) return state
      // react-grid-layout reports the layout back after every change, so an
      // unchanged layout must not produce a new document.
      if (sameLayouts(state.config.layouts, layouts)) return state
      const widgets = state.config.widgets.map((widget) => {
        const item = layouts.lg?.find((entry) => entry.i === widget.id)
        if (!item) return widget
        const layout: Layout = { x: item.x, y: item.y, w: item.w, h: item.h }
        return { ...widget, layout }
      })
      return { config: { ...state.config, widgets, layouts }, dirty: true }
    }),

  markSaved: () => set({ dirty: false }),
}))

export function toGridItem(id: string, layout: Layout): GridLayoutItem {
  return { i: id, x: layout.x, y: layout.y, w: layout.w, h: layout.h }
}

function sameLayouts(
  left: Record<string, GridLayoutItem[]>,
  right: Record<string, GridLayoutItem[]>,
): boolean {
  const breakpoints = new Set([...Object.keys(left), ...Object.keys(right)])
  for (const breakpoint of breakpoints) {
    const a = left[breakpoint] ?? []
    const b = right[breakpoint] ?? []
    if (a.length !== b.length) return false
    for (let index = 0; index < a.length; index += 1) {
      const itemA = a[index]
      const itemB = b[index]
      if (
        !itemA ||
        !itemB ||
        itemA.i !== itemB.i ||
        itemA.x !== itemB.x ||
        itemA.y !== itemB.y ||
        itemA.w !== itemB.w ||
        itemA.h !== itemB.h
      ) {
        return false
      }
    }
  }
  return true
}

/** A widget id that cannot collide with a user's imagination. */
export function newWidgetId(): string {
  return `w_${Math.random().toString(36).slice(2, 10)}`
}
