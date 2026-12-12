// How DoD buys, over time: Other Transactions and contract pricing type (fixed-price vs cost-reimbursement).
// Two measures of different scale are never put on one axis: dollars and shares get separate charts.
import { useState } from 'react'
import { Link } from 'react-router-dom'
import type { PricingScope, Trends } from '../services/ontology'
import { ChartOrTable, ColumnChart, TrendLine, type SeriesPoint } from './charts'
import { int, usdShort } from './format'

const fy = (y: number) => `FY${String(y).slice(2)}`
const pct = (v: number | null | undefined) => (v == null ? '–' : `${v.toFixed(1)}%`)
const latest = (t: Trends) => Math.max(...(t.ot?.years ?? []).map((r) => r.fiscal_year), ...(t.deals?.all?.all ?? t.pricing.all ?? []).map((r) => r.fiscal_year))
const th = 'px-2 py-1 text-left font-mono text-[10.5px] uppercase tracking-[0.06em] text-muted'
const td = 'px-2 py-1 tabular'

/** A plain-language headline over a chart: what changed, in one sentence, with the two numbers that matter. */
function Headline({ from, to, label, note }: { from: string; to: string; label: string; note?: string }) {
  return (
    <div className="mb-2">
      <div className="flex items-baseline gap-2"><span className="text-[13px] text-muted tabular">{from}</span><span className="text-muted">→</span>
        <span className="text-[22px] font-semibold tabular text-ink">{to}</span></div>
      <p className="text-[12.5px] text-ink-2">{label}</p>
      {note && <p className="text-[11px] text-muted">{note}</p>}
    </div>
  )
}

// ------------------------------------------------------------------------------------------------ Other Transactions
export function OtTrend({ t, compact = false }: { t: Trends; compact?: boolean }) {
  const ys = (t.ot?.years ?? []).filter((r) => r.contracts)
  if (!ys.length) return <p className="text-[12px] text-muted">Other Transaction data is not in this build.</p>
  const last = latest(t)
  const first = ys[0], end = ys[ys.length - 1], prev = ys.find((r) => r.fiscal_year === last - 1)
  const share: SeriesPoint[] = ys.map((r) => ({ x: fy(r.fiscal_year), 'OT share': r.ot_share ?? 0 }))
  const dollars: SeriesPoint[] = ys.map((r) => ({ x: fy(r.fiscal_year), Prototype: r.prototype, Production: r.production }))
  const faded = (x: string) => x === fy(last)
  const table = (
    <table className="w-full text-[12px]"><thead><tr className="border-b border-line"><th className={th}>Year</th><th className={th}>Prototype OTs</th><th className={th}>Production OTs</th><th className={th}>Contracts</th><th className={th}>OT share</th></tr></thead>
      <tbody>{ys.map((r) => <tr key={r.fiscal_year} className="border-b border-line last:border-0"><td className={td}>{fy(r.fiscal_year)}{r.fiscal_year === last ? '*' : ''}</td><td className={td}>{usdShort(r.prototype)}</td><td className={td}>{usdShort(r.production)}</td><td className={td}>{usdShort(r.contracts)}</td><td className={`${td} font-medium`}>{pct(r.ot_share)}</td></tr>)}</tbody></table>
  )
  return (
    <div>
      <Headline from={`${pct(first.ot_share)} in ${fy(first.fiscal_year)}`} to={`${pct(prev?.ot_share ?? end.ot_share)} in ${fy(prev?.fiscal_year ?? end.fiscal_year)}`}
        label="of DoD's contract and OT dollars went through Other Transactions"
        note={`${fy(last)} reads ${pct(end.ot_share)} but is provisional (90-day reporting delay).`} />
      {compact
        ? <TrendLine data={share} series={['OT share']} measure="percent" height={150} faded={faded} />
        : <div className="grid gap-4 lg:grid-cols-2">
            <div><div className="mb-1 text-[11.5px] font-medium text-ink-2">Share of DoD contract + OT obligations</div>
              <ChartOrTable chart={<TrendLine data={share} series={['OT share']} measure="percent" height={220} faded={faded} />} table={table} /></div>
            <div><div className="mb-1 text-[11.5px] font-medium text-ink-2">OT obligations by type (dollars)</div>
              <ChartOrTable chart={<ColumnChart data={dollars} series={['Prototype', 'Production']} measure="dollars" height={220} />} table={table} /></div>
          </div>}
    </div>
  )
}

// ------------------------------------------------------------------------------------------------ pricing type
// Shares are of deals (contract awards signed in the year), not of dollars.
const SCOPES: [PricingScope, string][] = [['all', 'All contracts'], ['product', 'Products'], ['service', 'Services'], ['rd', 'R&D']]
const VARIANTS: ['all' | 'definitive', string, string][] = [
  ['definitive', 'Definitive contracts', 'Standalone negotiated contracts only (award type D), without orders placed under existing vehicles.'],
  ['all', 'All awards incl. orders', 'Every contract award signed in the year: purchase orders, delivery orders, BPA calls and definitive contracts. Small orders are most of the count, so nearly all are fixed-price.'],
]

export function PricingTrend({ t, compact = false }: { t: Trends; compact?: boolean }) {
  const [variant, setVariant] = useState<'all' | 'definitive'>('definitive')
  const [scope, setScope] = useState<PricingScope>('all')
  const deals = t.deals?.[variant]
  if (!deals?.all?.length) return <p className="text-[12px] text-muted">Contract counts by pricing type are not in this build. Run <code>python -m backend.cli ib-pricing</code>, then <code>ontology-build</code>.</p>
  const last = latest(t)
  const scopes = SCOPES.filter(([k]) => deals[k]?.length)
  const rows = deals[scope] ?? deals.all
  // Fixed-price vs cost-plus, as shares of the contracts signed each year (same axis: both are % of the same count).
  const lines: SeriesPoint[] = rows.map((r) => ({ x: fy(r.fiscal_year), 'Fixed-price': r.share.fixed, 'Cost-plus': r.share.cost_plus }))
  const counts: SeriesPoint[] = rows.map((r) => ({ x: fy(r.fiscal_year), 'Fixed-price': r.deals?.fixed ?? 0, 'Cost-plus': r.deals?.cost_plus ?? 0,
    'Other cost-type': r.deals?.cost_other ?? 0, 'Time & materials': r.deals?.tm ?? 0 }))
  const first = rows[0], prev = rows.find((r) => r.fiscal_year === last - 1) ?? rows[rows.length - 1]
  const scopeName = SCOPES.find(([k]) => k === scope)![1].toLowerCase()
  const what = variant === 'all' ? 'contract awards' : 'definitive contracts'
  const table = (
    <table className="w-full text-[12px]"><thead><tr className="border-b border-line"><th className={th}>Year</th><th className={th}>Contracts signed</th><th className={th}>Fixed-price</th><th className={th}>Cost-plus</th><th className={th}>Other cost-type</th><th className={th}>T&amp;M / labor-hour</th><th className={th}>Fixed per cost-plus</th></tr></thead>
      <tbody>{rows.map((r) => <tr key={r.fiscal_year} className="border-b border-line last:border-0"><td className={td}>{fy(r.fiscal_year)}{r.fiscal_year === last ? '*' : ''}</td><td className={td}>{int(r.total)}</td>
        <td className={td}>{int(r.deals?.fixed)} ({pct(r.share.fixed)})</td><td className={td}>{int(r.deals?.cost_plus)} ({pct(r.share.cost_plus)})</td>
        <td className={td}>{int(r.deals?.cost_other)}</td><td className={td}>{int(r.deals?.tm)}</td>
        <td className={td}>{r.deals?.cost_plus ? `${(r.deals.fixed / r.deals.cost_plus).toFixed(1)} : 1` : '–'}</td></tr>)}</tbody></table>
  )
  const btn = (on: boolean) => `border px-1.5 py-0.5 text-[11px] ${on ? 'border-accent text-accent-ink' : 'border-line text-muted hover:text-ink'}`
  const controls = (
    <div className="mb-2 flex flex-wrap items-center gap-x-3 gap-y-1">
      <span className="flex gap-1">{VARIANTS.map(([k, l, help]) => <button key={k} title={help} onClick={() => setVariant(k)} className={btn(variant === k)}>{l}</button>)}</span>
      <span className="flex gap-1">{scopes.map(([k, l]) => <button key={k} onClick={() => setScope(k)} className={btn(scope === k)}>{l}</button>)}</span>
    </div>
  )
  return (
    <div>
      <div className="mb-2">
        <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
          <span><span className="text-[22px] font-semibold tabular text-ink">{pct(prev.share.fixed)}</span> <span className="text-[12.5px] text-ink-2">fixed-price</span></span>
          <span><span className="text-[22px] font-semibold tabular text-ink">{pct(prev.share.cost_plus)}</span> <span className="text-[12.5px] text-ink-2">cost-plus</span></span>
          <span className="text-[12px] text-muted">in {fy(prev.fiscal_year)}, vs {pct(first.share.fixed)} and {pct(first.share.cost_plus)} in {fy(first.fiscal_year)}</span>
        </div>
        <p className="text-[12.5px] text-ink-2">Share of {scope === 'all' ? '' : `${scopeName} `}{what} signed each year, by number of contracts (not dollars).</p>
        <p className="text-[11px] text-muted">{fy(last)} is provisional (90-day reporting delay). Cost-plus = fixed, incentive or award fee.</p>
      </div>
      {controls}
      {compact
        ? <TrendLine data={lines} series={['Fixed-price', 'Cost-plus']} measure="percent" height={150} yMax={100} faded={(x) => x === fy(last)} />
        : <div className="grid gap-4 lg:grid-cols-2">
            <div><div className="mb-1 text-[11.5px] font-medium text-ink-2">Share of contracts signed: fixed-price vs cost-plus</div>
              <ChartOrTable chart={<TrendLine data={lines} series={['Fixed-price', 'Cost-plus']} measure="percent" height={240} yMax={100} faded={(x) => x === fy(last)} />} table={table} /></div>
            <div><div className="mb-1 text-[11.5px] font-medium text-ink-2">Number of contracts signed, by pricing type</div>
              <ChartOrTable chart={<ColumnChart data={counts} series={['Fixed-price', 'Cost-plus', 'Other cost-type', 'Time & materials']} measure="award_count" height={240} />} table={table} /></div>
          </div>}
    </div>
  )
}

/** Both trends side by side, each linking to its finding page (method, denominator, caveats). */
export function HowDoDBuys({ t, compact = false }: { t: Trends | null | undefined; compact?: boolean }) {
  if (!t) return null
  const box = 'border border-line bg-surface p-4'
  return (
    <div className={`grid gap-4 ${compact ? 'lg:grid-cols-2' : ''}`}>
      <div className={box}><div className="mb-2 flex items-baseline justify-between"><h3 className="text-[14px] font-semibold text-ink">Is DoD using more Other Transactions?</h3>
        <Link to="/findings/ot-use" className="text-[12px] text-accent-ink hover:underline">Details →</Link></div><OtTrend t={t} compact={compact} /></div>
      <div className={box}><div className="mb-2 flex items-baseline justify-between"><h3 className="text-[14px] font-semibold text-ink">Fixed-price or cost-plus?</h3>
        <Link to="/findings/fixed-price-use" className="text-[12px] text-accent-ink hover:underline">Details →</Link></div><PricingTrend t={t} compact={compact} /></div>
    </div>
  )
}
