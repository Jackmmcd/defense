import { useEffect, useState, type ReactNode } from 'react'
import {
  Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis, type TooltipContentProps,
} from 'recharts'
import type { NameType, ValueType } from 'recharts/types/component/DefaultTooltipContent'
import { int, usd, usdShort } from './format'

// ------------------------------------------------------------------ theme --
const TOKENS = ['--s1', '--s2', '--s3', '--s4', '--s5', '--s6', '--s7', '--s8', '--other', '--grid', '--axis', '--muted',
  '--ink', '--ink-2', '--surface', '--accent'] as const
type Theme = Record<(typeof TOKENS)[number], string>

function readTheme(): Theme {
  const cs = getComputedStyle(document.documentElement)
  return Object.fromEntries(TOKENS.map((t) => [t, cs.getPropertyValue(t).trim()])) as Theme
}

/** Resolved CSS tokens (SVG presentation attributes cannot use var()). Re-reads on scheme change. */
export function useTheme(): Theme {
  const [theme, setTheme] = useState<Theme>(readTheme)
  useEffect(() => {
    const mq = window.matchMedia('(prefers-color-scheme: dark)')
    const update = () => setTheme(readTheme())
    mq.addEventListener('change', update)
    const obs = new MutationObserver(update)
    obs.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] })
    return () => { mq.removeEventListener('change', update); obs.disconnect() }
  }, [])
  return theme
}

/** Categorical slots in fixed order; anything beyond 7 groups folds into "Other". */
export const MAX_SERIES = 7
export function seriesColor(theme: Theme, i: number, isOther = false) {
  if (isOther) return theme['--other']
  return theme[`--s${(i % 8) + 1}` as keyof Theme]
}

// --------------------------------------------------------------- tooltip ---
function TipBox({ title, rows }: { title: ReactNode; rows: { name: string; value: string; color?: string }[] }) {
  return (
    <div className="rounded-md border border-line bg-surface px-3 py-2 text-xs shadow-lg">
      <div className="mb-1 font-semibold text-ink">{title}</div>
      {rows.map((r) => (
        <div key={r.name} className="flex items-center justify-between gap-4">
          <span className="flex items-center gap-1.5 text-ink-2">
            {r.color && <span className="inline-block h-2 w-2 rounded-sm" style={{ background: r.color }} />}
            {r.name}
          </span>
          <span className="tabular text-ink">{r.value}</span>
        </div>
      ))}
    </div>
  )
}

export type Measure = 'announced_value' | 'dollars' | 'award_count' | 'percent' | 'decimal'
export const fmtMeasure = (m: Measure, v: number) =>
  m === 'announced_value' || m === 'dollars' ? usd(v) : m === 'percent' ? `${Number(v).toFixed(1)}%` : m === 'decimal' ? Number(v).toFixed(1) : int(v)
const fmtAxis = (m: Measure, v: number) =>
  m === 'announced_value' || m === 'dollars' ? usdShort(v) : m === 'percent' ? `${Math.round(v)}%` : m === 'decimal' ? String(Math.round(v * 10) / 10) : int(v)

// ------------------------------------------------------- column chart ------
export interface SeriesPoint { x: string; [series: string]: string | number }

export function ColumnChart({ data, series, measure, height = 260, xLabel }: {
  data: SeriesPoint[]; series: string[]; measure: Measure; height?: number; xLabel?: string
}) {
  const t = useTheme()
  const stacked = series.length > 1
  return (
    <div style={{ height }}>
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} margin={{ top: 8, right: 8, bottom: 4, left: 8 }} barCategoryGap="25%">
          <CartesianGrid vertical={false} stroke={t['--grid']} />
          <XAxis dataKey="x" tick={{ fill: t['--muted'], fontSize: 11 }} tickLine={false} axisLine={{ stroke: t['--axis'] }}
                 label={xLabel ? { value: xLabel, position: 'insideBottom', offset: -2, fill: t['--muted'], fontSize: 11 } : undefined} />
          <YAxis tick={{ fill: t['--muted'], fontSize: 11 }} tickLine={false} axisLine={false} width={64}
                 tickFormatter={(v: number) => fmtAxis(measure, v)} />
          <Tooltip cursor={{ fill: t['--grid'], opacity: 0.5 }} content={(p: TooltipContentProps<ValueType, NameType>) => {
            if (!p.active || !p.payload?.length) return null
            const rows = p.payload.filter((x) => Number(x.value) > 0).map((x) => ({ name: String(x.name), value: fmtMeasure(measure, Number(x.value)), color: x.color as string }))
            return <TipBox title={p.label} rows={rows.length ? rows : [{ name: 'No records', value: '' }]} />
          }} />
          {stacked && <Legend iconType="square" iconSize={9} wrapperStyle={{ fontSize: 11, color: t['--ink-2'] }} />}
          {series.map((s, i) => (
            <Bar key={s} dataKey={s} name={s} stackId={stacked ? 'a' : undefined}
                 fill={seriesColor(t, i, s === 'Other')} stroke={t['--surface']} strokeWidth={stacked ? 1 : 0}
                 radius={!stacked || i === series.length - 1 ? [4, 4, 0, 0] : 0} maxBarSize={48} isAnimationActive={false} />
          ))}
        </BarChart>
      </ResponsiveContainer>
    </div>
  )
}

// --------------------------------------------------------- trend lines -----
/** Change over time. 2px lines, crosshair tooltip and a legend for >= 2 series (end-of-line labels were dropped:
 *  lines that finish close together made them collide; identity also lives in the table view). `colorIndex` pins each series to its palette slot so colors follow the entity, not the order. */
export function TrendLine({ data, series, measure, height = 260, colorIndex, faded, yMax }: {
  data: SeriesPoint[]; series: string[]; measure: Measure; height?: number
  colorIndex?: Record<string, number>; faded?: (x: string) => boolean; yMax?: number
}) {
  const t = useTheme()
  const color = (s: string, i: number) => seriesColor(t, colorIndex?.[s] ?? i, s === 'Other')
  return (
    <div style={{ height }}>
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 10, right: 16, bottom: 4, left: 8 }}>
          <CartesianGrid vertical={false} stroke={t['--grid']} />
          <XAxis dataKey="x" tick={{ fill: t['--muted'], fontSize: 11 }} tickLine={false} axisLine={{ stroke: t['--axis'] }}
                 interval="preserveStartEnd" minTickGap={18} />
          <YAxis tick={{ fill: t['--muted'], fontSize: 11 }} tickLine={false} axisLine={false} width={56}
                 domain={yMax !== undefined ? [0, yMax] : undefined} allowDataOverflow={false}
                 tickFormatter={(v: number) => fmtAxis(measure, v)} />
          <Tooltip cursor={{ stroke: t['--axis'], strokeWidth: 1 }} content={(p: TooltipContentProps<ValueType, NameType>) => {
            if (!p.active || !p.payload?.length) return null
            const rows = p.payload.map((x) => ({ name: String(x.name), value: fmtMeasure(measure, Number(x.value)), color: x.color as string }))
            return <TipBox title={<>{p.label}{faded?.(String(p.label)) && <span className="ml-1 font-normal text-muted">(incomplete)</span>}</>} rows={rows} />
          }} />
          {series.length > 1 && <Legend iconType="plainline" iconSize={14} wrapperStyle={{ fontSize: 11, color: t['--ink-2'] }} />}
          {series.map((s, i) => (
            <Line key={s} type="monotone" dataKey={s} name={s} stroke={color(s, i)} strokeWidth={2} dot={false}
                  activeDot={{ r: 4, stroke: t['--surface'], strokeWidth: 2 }} isAnimationActive={false} />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </div>
  )
}

// ------------------------------------------------------- diverging bars ----
export interface DivRow { label: string; value: number; note?: string }

/** Polarity: growth above/below zero. Two opposite hues (blue up, orange down) around a neutral zero line,
 *  labels and values in text ink, every value printed so color is never the only cue. */
export function DivergingBars({ rows, suffix = '%' }: { rows: DivRow[]; suffix?: string }) {
  const max = Math.max(1, ...rows.map((r) => Math.abs(r.value)))
  const negMax = Math.max(0, ...rows.map((r) => -r.value))
  const zero = negMax ? Math.min(40, Math.max(12, (negMax / (max + negMax)) * 100)) : 0   // % of track left of zero
  const scale = (v: number) => (v < 0 ? (Math.abs(v) / (negMax || 1)) * zero : (v / max) * (100 - zero))
  return (
    <ul className="space-y-1.5">
      {rows.map((r) => {
        const neg = r.value < 0
        const w = Math.max(0.8, scale(r.value))
        return (
          <li key={r.label} className="grid grid-cols-[minmax(110px,34%)_1fr_auto] items-center gap-3 text-[13px]"
              title={`${r.label}: ${r.value > 0 ? '+' : ''}${r.value}${suffix}${r.note ? ` (${r.note})` : ''}`}>
            <span className="truncate text-ink">{r.label}</span>
            <div className="relative h-4">
              {zero > 0 && <div className="absolute -inset-y-0.5 w-px bg-[var(--axis)]" style={{ left: `${zero}%` }} />}
              <div className="absolute top-0.5 h-3" style={{
                left: neg ? `${zero - w}%` : `${zero}%`, width: `${w}%`,
                background: neg ? 'var(--s2)' : 'var(--s1)', borderRadius: neg ? '2px 0 0 2px' : '0 2px 2px 0' }} />
            </div>
            <span className={`text-right tabular text-[15px] font-semibold ${r.note ? 'w-28' : 'min-w-14 whitespace-nowrap'}`}
                  style={{ color: r.value === 0 ? 'var(--muted)' : neg ? 'var(--s2)' : 'var(--s1)' }}>
              {r.value > 0 ? '+' : ''}{r.value}{suffix}{r.note && <span className="ml-1 text-[12px] font-normal text-muted">{r.note}</span>}
            </span>
          </li>
        )
      })}
    </ul>
  )
}

// ----------------------------------------------------- ranking bars --------
export interface RankRow { label: string; value: number; secondary?: string; href?: string }

/** Horizontal ranking rendered in HTML (crisp labels, real links, keyboard focusable). */
export function RankingBars({ rows, measure, empty = 'No data', color }: { rows: RankRow[]; measure: Measure; empty?: string; color?: string }) {
  const max = Math.max(1, ...rows.map((r) => r.value))
  if (!rows.length) return <div className="py-6 text-center text-xs text-muted">{empty}</div>
  return (
    <ul className="space-y-1.5">
      {rows.map((r) => {
        const content = (
          <>
            <div className="flex items-baseline justify-between gap-3 text-[12px]">
              <span className="truncate text-ink" title={r.label}>{r.label}</span>
              <span className="shrink-0 tabular text-ink-2">{fmtMeasure(measure, r.value)}{r.secondary && <span className="ml-1 text-muted">{r.secondary}</span>}</span>
            </div>
            <div className="mt-0.5 h-2 rounded-sm bg-surface-2">
              <div className="h-2 rounded-r-[2px]" style={{ width: `${Math.max(1.5, (r.value / max) * 100)}%`, background: color ?? 'var(--s1)' }} />
            </div>
          </>
        )
        return (
          <li key={r.label} title={`${r.label}: ${fmtMeasure(measure, r.value)}`}>
            {r.href ? <a href={r.href} className="block rounded px-1 py-0.5 hover:bg-surface-2 focus:outline-2 focus:outline-accent">{content}</a>
              : <div className="px-1 py-0.5">{content}</div>}
          </li>
        )
      })}
    </ul>
  )
}

// ------------------------------------------------------- table toggle ------
export function ChartOrTable({ chart, table }: { chart: ReactNode; table: ReactNode }) {
  const [mode, setMode] = useState<'chart' | 'table'>('chart')
  return (
    <div>
      <div className="mb-2 flex justify-end gap-1 text-[11px]">
        {(['chart', 'table'] as const).map((m) => (
          <button key={m} onClick={() => setMode(m)}
                  className={`rounded px-2 py-0.5 ${mode === m ? 'bg-surface-2 text-ink font-medium' : 'text-muted hover:text-ink'}`}>
            {m === 'chart' ? 'Chart' : 'Table'}
          </button>
        ))}
      </div>
      {mode === 'chart' ? chart : <div className="max-h-80 overflow-auto">{table}</div>}
    </div>
  )
}

/** Pivot long rows into ColumnChart data, folding groups beyond MAX_SERIES into "Other" (by total). */
export function pivot<T>(rows: T[], x: (r: T) => string, group: (r: T) => string | null, value: (r: T) => number) {
  const totals = new Map<string, number>()
  rows.forEach((r) => { const g = group(r) ?? '(none)'; totals.set(g, (totals.get(g) ?? 0) + value(r)) })
  const ranked = [...totals.entries()].sort((a, b) => b[1] - a[1]).map(([g]) => g)
  const keep = new Set(ranked.slice(0, ranked.length > MAX_SERIES + 1 ? MAX_SERIES : ranked.length))
  const series = ranked.filter((g) => keep.has(g)).sort()
  if (keep.size < ranked.length) series.push('Other')
  const byX = new Map<string, SeriesPoint>()
  rows.forEach((r) => {
    const k = x(r)
    const g0 = group(r) ?? '(none)'
    const g = keep.has(g0) ? g0 : 'Other'
    const pt = byX.get(k) ?? { x: k }
    pt[g] = (Number(pt[g]) || 0) + value(r)
    byX.set(k, pt)
  })
  const data = [...byX.values()].sort((a, b) => String(a.x).localeCompare(String(b.x)))
  data.forEach((d) => series.forEach((s) => { if (d[s] === undefined) d[s] = 0 }))
  return { data, series }
}
