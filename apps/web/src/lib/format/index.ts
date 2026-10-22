/**
 * Number and date formatting.
 *
 * The server sends raw values and a format spec; the client formats. Pre-
 * formatted numbers cannot be re-formatted, so they are never sent.
 */

import type { NumberFormat } from '../types'

const DEFAULT_FORMAT: NumberFormat = {
  style: 'decimal',
  decimals: null,
  compact: false,
  prefix: '',
  suffix: '',
}

export function formatNumber(value: unknown, format?: Partial<NumberFormat> | null): string {
  if (value === null || value === undefined || value === '') return '—'

  const spec = { ...DEFAULT_FORMAT, ...(format ?? {}) }
  const numeric = typeof value === 'number' ? value : Number(value)
  if (!Number.isFinite(numeric)) return String(value)

  const decimals =
    spec.decimals ?? (spec.style === 'currency' ? 2 : Number.isInteger(numeric) ? 0 : 2)

  let body: string
  switch (spec.style) {
    case 'currency':
      body = new Intl.NumberFormat(undefined, {
        style: 'currency',
        currency: spec.currency ?? 'USD',
        minimumFractionDigits: decimals,
        maximumFractionDigits: decimals,
      }).format(numeric)
      break
    case 'percent':
      body = new Intl.NumberFormat(undefined, {
        style: 'percent',
        minimumFractionDigits: decimals,
        maximumFractionDigits: decimals,
      }).format(numeric)
      break
    case 'compact':
      body = new Intl.NumberFormat(undefined, {
        notation: 'compact',
        maximumFractionDigits: 1,
      }).format(numeric)
      break
    case 'bytes': {
      const units = ['B', 'KB', 'MB', 'GB', 'TB']
      let size = Math.abs(numeric)
      let unit = 0
      while (size >= 1024 && unit < units.length - 1) {
        size /= 1024
        unit += 1
      }
      body = `${size.toFixed(unit === 0 ? 0 : 1)} ${units[unit]}`
      break
    }
    case 'duration': {
      const seconds = Math.abs(Math.round(numeric))
      const hours = Math.floor(seconds / 3600)
      const minutes = Math.floor((seconds % 3600) / 60)
      body =
        hours > 0
          ? `${hours}h ${minutes}m`
          : minutes > 0
            ? `${minutes}m`
            : `${seconds}s`
      break
    }
    default:
      body = new Intl.NumberFormat(undefined, {
        minimumFractionDigits: decimals,
        maximumFractionDigits: decimals,
      }).format(numeric)
  }

  return `${spec.prefix}${body}${spec.suffix}`
}

/** A compact form for axes, where space is tight. */
export function formatAxisValue(value: unknown, format?: Partial<NumberFormat> | null): string {
  const spec = { ...DEFAULT_FORMAT, ...(format ?? {}) }
  if (spec.style === 'percent') return formatNumber(value, spec)
  if (typeof value === 'number' && Math.abs(value) >= 10_000) {
    return new Intl.NumberFormat(undefined, { notation: 'compact', maximumFractionDigits: 1 }).format(
      value,
    )
  }
  return formatNumber(value, spec)
}

export function formatDate(value: unknown, pattern = 'MMM yyyy'): string {
  if (value === null || value === undefined || value === '') return '—'
  const date = new Date(String(value))
  if (Number.isNaN(date.getTime())) return String(value)

  const months = [
    'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
    'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec',
  ]

  return pattern
    .replace('yyyy', String(date.getFullYear()))
    .replace('MMM', months[date.getMonth()] ?? '')
    .replace('MM', String(date.getMonth() + 1).padStart(2, '0'))
    .replace('dd', String(date.getDate()).padStart(2, '0'))
}

/** A short label for an axis category. */
export function truncate(value: unknown, max = 30): string {
  const text = value === null || value === undefined ? '—' : String(value)
  return text.length > max ? `${text.slice(0, max - 1)}…` : text
}

export function formatBytes(bytes: number): string {
  return formatNumber(bytes, { style: 'bytes' })
}
