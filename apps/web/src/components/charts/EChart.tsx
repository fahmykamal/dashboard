/**
 * A thin React wrapper around ECharts.
 *
 * ECharts is imported piecemeal rather than as the whole library, so the
 * bundle only carries the chart types the app can actually produce.
 */

import { useEffect, useRef } from 'react'
import * as echarts from 'echarts/core'
import { BarChart, BoxplotChart, FunnelChart, GaugeChart, HeatmapChart, LineChart, PieChart, RadarChart, ScatterChart, TreemapChart } from 'echarts/charts'
import {
  DatasetComponent,
  GridComponent,
  LegendComponent,
  MarkLineComponent,
  RadarComponent,
  TitleComponent,
  TooltipComponent,
  TransformComponent,
  VisualMapComponent,
} from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import type { EChartsOption } from 'echarts'

echarts.use([
  BarChart,
  BoxplotChart,
  FunnelChart,
  GaugeChart,
  HeatmapChart,
  LineChart,
  PieChart,
  RadarChart,
  ScatterChart,
  TreemapChart,
  DatasetComponent,
  GridComponent,
  LegendComponent,
  MarkLineComponent,
  RadarComponent,
  TitleComponent,
  TooltipComponent,
  TransformComponent,
  VisualMapComponent,
  CanvasRenderer,
])

interface EChartProps {
  option: EChartsOption
  /** Changing this re-creates the chart instead of merging into it. */
  resetKey?: string
  onEvents?: Record<string, (params: unknown) => void>
}

export function EChart({ option, resetKey, onEvents }: EChartProps) {
  const container = useRef<HTMLDivElement | null>(null)
  const chart = useRef<echarts.ECharts | null>(null)

  useEffect(() => {
    if (!container.current) return
    const instance = echarts.init(container.current, undefined, { renderer: 'canvas' })
    chart.current = instance

    const observer = new ResizeObserver(() => instance.resize())
    observer.observe(container.current)

    return () => {
      observer.disconnect()
      instance.dispose()
      chart.current = null
    }
  }, [])

  useEffect(() => {
    const instance = chart.current
    if (!instance) return
    instance.setOption(option, { notMerge: Boolean(resetKey), lazyUpdate: true })
  }, [option, resetKey])

  useEffect(() => {
    const instance = chart.current
    if (!instance || !onEvents) return
    for (const [event, handler] of Object.entries(onEvents)) {
      instance.on(event, handler)
    }
    return () => {
      for (const event of Object.keys(onEvents)) {
        instance.off(event)
      }
    }
  }, [onEvents])

  return <div ref={container} className="chart-canvas" />
}
