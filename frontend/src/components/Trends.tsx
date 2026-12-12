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
const SCOPE_COLOR: Record<string, number> = { 'All contracts': 0, Products: 1, Services: 2, 'R&D': 3 }
const VARIANTS: ['all' | 'definitive', string, string][] = [
  ['all', 'All contract awards', 'Every contract award signed in the year: purchase orders, delivery orders, BPA calls and definitive contracts. Small orders are most of the count.'],
  ['definitive', 'Definitive contracts', 'Standalone negotiated contracts only (award type D), without orders placed under existing vehicles.'],
]

export function PricingTrend({ t, compact = false }: { t: Trends; compact?: boolean }) {
  const [variant, setVariant] = useState<'all' | 'definitive'>('all')
  const [scope, setScope] = useState<PricingScope>('all')
  const deals = t.deals?.[variant]
  const all = deals?.all ?? []
  if (!all.length) return <p className="text-[12px] text-muted">Deal counts by pricing type are not in this build. Run <code>python -m backend.cli ib-pricing</code>, then <code>ontology-build</code>.</p>
  const last = latest(t)
  const scopes = SCOPES.filter(([k]) => deals?.[k]?.length)
  const years = all.map((r) => r.fiscal_year)
  const shareOf = (k: PricingScope, y: number) => deals?.[k]?.find((r) => r.fiscal_year === y)?.share.fixed
  const lines: SeriesPoint[] = years.map((y) => Object.fromEntries([['x', fy(y)], ...scopes.map(([k, l]) => [l, shareOf(k, y) ?? 0])]) as SeriesPoint)
  const first = all[0], prev = all.find((r) => r.fiscal_year === last - 1) ?? all[all.length - 1]
  const def = t.deals?.definitive?.all ?? [], d0 = def[0], d1 = def.find((r) => r.fiscal_year === last - 1)
  const rows = deals?.[scope] ?? []
  const mix: SeriesPoint[] = rows.map((r) => ({ x: fy(r.fiscal_year), 'Fixed-price': r.deals?.fixed ?? 0, 'Cost-reimbursement': r.deals?.cost ?? 0, 'Time & materials': r.deals?.tm ?? 0 }))
  const table = (
    <table className="w-full text-[12px]"><thead><tr className="border-b border-line"><th className={th}>Year</th>{scopes.map(([, l]) => <th key={l} className={th}>{l}</th>)}</tr></thead>
      <tbody>{years.map((y) => <tr key={y} className="border-b border-line last:border-0"><td className={td}>{fy(y)}{y === last ? '*' : ''}</td>
        {scopes.map(([k, l]) => <td key={l} className={td}>{pct(shareOf(k, y))}</td>)}</tr>)}</tbody></table>
  )
  const mixTable = (
    <table className="w-full text-[12px]"><thead><tr className="border-b border-line"><th className={th}>Year</th><th className={th}>Fixed-price</th><th className={th}>Cost-reimb.</th><th className={th}>T&amp;M / labor-hour</th><th className={th}>Firm-fixed-price</th><th className={th}>All deals</th></tr></thead>
      <tbody>{rows.map((r) => <tr key={r.fiscal_year} className="border-b border-line last:border-0"><td className={td}>{fy(r.fiscal_year)}</td><td className={td}>{int(r.deals?.fixed)} ({pct(r.share.fixed)})</td>
        <td className={td}>{int(r.deals?.cost)} ({pct(r.share.cost)})</td><td className={td}>{int(r.deals?.tm)} ({pct(r.share.tm)})</td><td className={td}>{pct(r.share.ffp)}</td><td className={td}>{int(r.total)}</td></tr>)}</tbody></table>
  )
  const toggle = (
    <div className="mb-2 flex flex-wrap gap-1">{VARIANTS.map(([k, l, help]) => <button key={k} title={help} onClick={() => setVariant(k)}
      className={`border px-1.5 py-0.5 text-[11px] ${variant === k ? 'border-accent text-accent-ink' : 'border-line text-muted hover:text-ink'}`}>{l}</button>)}</div>
  )
  return (
    <div>
      <Headline from={`${pct(first.share.fixed)} in ${fy(first.fiscal_year)}`} to={`${pct(prev.share.fixed)} in ${fy(prev.fiscal_year)}`}
        label={variant === 'all' ? 'of new DoD contract awards were fixed-price' : 'of new DoD definitive contracts were fixed-price'}
        note={variant === 'all' && d0 && d1 ? `Definitive contracts only: ${pct(d0.share.fixed)} → ${pct(d1.share.fixed)}. Share of deals, not dollars; ${fy(last)} is provisional.`
          : `Share of deals, not dollars; ${fy(last)} is provisional.`} />
      {toggle}
      {compact
        ? <TrendLine data={lines} series={scopes.map(([, l]) => l)} measure="percent" height={150} yMax={100} colorIndex={SCOPE_COLOR} faded={(x) => x === fy(last)} />
        : <div className="grid gap-4 lg:grid-cols-2">
            <div><div className="mb-1 text-[11.5px] font-medium text-ink-2">Fixed-price share of new deals, by what is bought</div>
              <ChartOrTable chart={<TrendLine data={lines} series={scopes.map(([, l]) => l)} measure="percent" height={240} yMax={100} colorIndex={SCOPE_COLOR} faded={(x) => x === fy(last)} />} table={table} /></div>
            <div><div className="mb-1 flex flex-wrap items-center justify-between gap-2 text-[11.5px] font-medium text-ink-2"><span>New deals by pricing type (count)</span>
                <span className="flex gap-1">{scopes.map(([k, l]) => <button key={k} onClick={() => setScope(k)}
                  className={`border px-1.5 py-0.5 text-[11px] ${scope === k ? 'border-accent text-accent-ink' : 'border-line text-muted hover:text-ink'}`}>{l}</button>)}</span></div>
              <ChartOrTable chart={<ColumnChart data={mix} series={['Fixed-price', 'Cost-reimbursement', 'Time & materials']} measure="award_count" height={240} />} table={mixTable} /></div>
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
      <div className={box}><div className="mb-2 flex items-baseline justify-between"><h3 className="text-[14px] font-semibold text-ink">Is DoD buying more on fixed-price terms?</h3>
        <Link to="/findings/fixed-price-use" className="text-[12px] text-accent-ink hover:underline">Details →</Link></div><PricingTrend t={t} compact={compact} /></div>
    </div>
  )
}
