export function num(v: string | number | null | undefined): number | null {
  if (v === null || v === undefined || v === '') return null
  const n = typeof v === 'number' ? v : Number(v)
  return Number.isFinite(n) ? n : null
}

/** Exact dollars, e.g. $499,144,082 */
export function usd(v: string | number | null | undefined): string {
  const n = num(v)
  if (n === null) return '-'
  return n.toLocaleString('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: n % 1 ? 2 : 0 })
}

/** Compact dollars, e.g. $499.1M */
export function usdShort(v: string | number | null | undefined): string {
  const n = num(v)
  if (n === null) return '-'
  const a = Math.abs(n)
  if (a >= 1e9) return `$${(n / 1e9).toFixed(a >= 1e10 ? 1 : 2)}B`
  if (a >= 1e6) return `$${(n / 1e6).toFixed(a >= 1e8 ? 0 : 1)}M`
  if (a >= 1e3) return `$${(n / 1e3).toFixed(0)}K`
  return `$${n.toFixed(0)}`
}

export function int(v: number | null | undefined): string {
  return v === null || v === undefined ? '-' : v.toLocaleString('en-US')
}

export function pct(v: string | number | null | undefined, digits = 0): string {
  const n = num(v)
  return n === null ? '-' : `${(n * 100).toFixed(digits)}%`
}

export function date(v: string | null | undefined): string {
  if (!v) return '-'
  const d = new Date(v.length === 10 ? `${v}T00:00:00` : v)
  return d.toLocaleDateString('en-US', { year: 'numeric', month: 'short', day: 'numeric' })
}

export function datetime(v: string | null | undefined): string {
  if (!v) return '-'
  return new Date(v).toLocaleString('en-US', { dateStyle: 'medium', timeStyle: 'short' })
}

export const label = (s: string | null | undefined) => (s ? s.replace(/_/g, ' ') : '-')

export const VALUE_TYPE_LABEL: Record<string, string> = {
  single_award: 'Single award',
  collective_ceiling: 'Shared ceiling',
  collective_announced: 'Shared value',
  per_contractor_each: 'Each contractor',
  modification_amount: 'Modification',
  option_amount: 'Option',
  order_amount: 'Order',
  maximum: 'Maximum',
  estimated: 'Estimated',
  total_with_options: 'Incl. options',
  correction_reference: 'Correction',
  unknown: 'Unknown',
}
