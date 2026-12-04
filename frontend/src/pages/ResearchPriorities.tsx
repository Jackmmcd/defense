import { useState, type ReactNode } from 'react'
import { ChartOrTable, ColumnChart, DivergingBars, RankingBars } from '../components/charts'
import { int, pct, usdShort } from '../components/format'
import { Badge, Loading, td, th } from '../components/ui'
import { useAsync } from '../hooks/useAsync'
import { neoApi, type MissionRow, type MissionsResponse, type NeoPriorities } from '../services/neo'

// Sections F and G of the Research page: the national-priority lens (2025 NSS / 2026 NSSTS) and the money flowing to
// the new entrants. Data: /api/tech/missions, /api/neo/* (backend/tech, backend/neo). Kept in its own file so the
// Research page only needs two lines to include it.

const fy = (y: number) => `FY${String(y).slice(2)}`
const signed = (v: number | null | undefined, s = '%') => (v == null ? '-' : `${v >= 0 ? '+' : ''}${Math.round(v * 10) / 10}${s}`)
const span = (r: number[]) => `${r[0]}–${String(r[1]).slice(2)}`
const titleCase = (s: string) => s.charAt(0) + s.slice(1).toLowerCase()
const GROUP_ORDER = ['battlefield_priority', 'battlefield', 'homeland', 'industrial_base']

function Section({ id, letter, q, note, children }: { id: string; letter: string; q: string; note: ReactNode; children: ReactNode }) {
  return (
    <section id={id} className="scroll-mt-20 border-t border-line pt-8">
      <p className="eyebrow mb-3">Section {letter} <span className="text-[var(--axis)]">//</span> {id}</p>
      <div className="flex items-start gap-3">
        <span className="mt-0.5 grid h-7 min-w-7 shrink-0 place-items-center border border-accent/60 bg-accent/10 px-1 font-mono text-[11px] font-semibold text-accent-ink">{letter}</span>
        <div className="min-w-0"><h2 className="text-lg font-semibold tracking-tight text-ink">{q}</h2><p className="mt-1 max-w-3xl text-[13px] text-ink-2">{note}</p></div>
      </div>
      <div className="mt-5">{children}</div>
    </section>
  )
}

function Panel({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  return (
    <div className="min-w-0 rounded-lg border border-line bg-surface p-4">
      <h3 className="text-[13px] font-semibold text-ink">{title}</h3>
      {note && <p className="mt-0.5 text-xs text-muted">{note}</p>}
      <div className="mt-3">{children}</div>
    </div>
  )
}

function neoShare(p: NeoPriorities | null | undefined, key: string, w: MissionsResponse['windows']) {
  if (!p) return null
  const rows = p.rows.filter((r) => r.kind === 'mission' && r.key === key && r.y >= w.contract_recent[0] && r.y <= w.contract_recent[1])
  const n = rows.reduce((s, r) => s + r.n, 0), neo = rows.reduce((s, r) => s + r.neo_n, 0)
  return n ? { share: neo / n, neo, n } : null
}

// ------------------------------------------------------------------- F ---
export function PrioritiesSection({ letter = 'F' }: { letter?: string }) {
  const ms = useAsync(() => neoApi.missions(), [])
  const np = useAsync(() => neoApi.priorities(), [])
  if (ms.error) return null
  if (!ms.data) return <Loading what="Reading inventions and contracts against the national priorities" />
  const d = ms.data, w = d.windows
  const byPatent = [...d.rows].filter((r) => r.share_change_pts !== null).sort((a, b) => (b.share_change_pts ?? 0) - (a.share_change_pts ?? 0))
  const byBuying = [...d.rows].filter((r) => r.contract_share_change_pts !== null).sort((a, b) => (b.contract_share_change_pts ?? 0) - (a.contract_share_change_pts ?? 0))
  const prio = d.rows.filter((r) => r.group === 'battlefield_priority')
  return (
    <Section id="priorities" letter={letter} q="Are invention and buying following the national priorities?"
      note={<>Missions named by the 2025 National Security Strategy, matched by the same rules in defense patent applications
        ({span(w.patent_prior)} → {span(w.patent_recent)}) and DoD contract announcements ({span(w.contract_prior)} → {span(w.contract_recent)}).
        Battlefield priorities: {prio.map((r) => `${r.name.toLowerCase()} ${signed(r.share_change_pts, ' pts')}`).join(', ')} in share of defense inventions.</>}>
      <div className="space-y-4">
        <div className="grid gap-4 lg:grid-cols-2">
          <Panel title="Change in share of defense patent applications" note="Percentage points of all defense (core) applications">
            <DivergingBars suffix=" pts" rows={byPatent.map((r) => ({ label: r.name, value: r.share_change_pts ?? 0 }))} />
          </Panel>
          <Panel title="Change in share of DoD contract awards" note="Percentage points of all announced awards ($7.5M+)">
            <DivergingBars suffix=" pts" rows={byBuying.map((r) => ({ label: r.name, value: r.contract_share_change_pts ?? 0 }))} />
          </Panel>
        </div>
        <details className="rounded-lg border border-line"><summary className="cursor-pointer px-3 py-2 text-[12px] text-ink-2">Mission by mission: counts, dollars, share won by neo-primes</summary>
        <div className="overflow-x-auto"><table className="w-full text-[12px]"><thead><tr className="border-b border-line">
          <th className={th}>Mission</th><th className={th}>Applications {span(w.patent_recent)}</th><th className={th}>Share change</th>
          <th className={th}>Awards {span(w.contract_recent)}</th><th className={th}>Share of awards</th><th className={th}>Announced $</th>
          <th className={th}>Won by neo-primes</th><th className={th}>Signal</th></tr></thead>
          <tbody>{GROUP_ORDER.filter((g) => d.rows.some((r) => r.group === g)).map((g) => [
            <tr key={g} className="border-b border-line bg-surface-2"><td colSpan={8} className="px-3 py-1 text-[11px] font-semibold uppercase tracking-wide text-muted">{d.groups[g]}</td></tr>,
            ...d.rows.filter((r) => r.group === g).map((r) => <MissionTr key={r.key} r={r} ns={neoShare(np.data, r.key, w)} />)])}</tbody></table></div></details>
      </div>
    </Section>
  )
}

function MissionTr({ r, ns }: { r: MissionRow; ns: { share: number; neo: number; n: number } | null }) {
  const pUp = (r.share_change_pts ?? 0) > 0, cUp = (r.contract_share_change_pts ?? 0) > 0
  const sig = r.contract_share_change_pts === null || r.share_change_pts === null ? null
    : pUp && cUp ? { l: 'Rising on both sides', t: 'good' as const } : pUp ? { l: 'Invention ahead of buying', t: 'info' as const }
    : cUp ? { l: 'Buying ahead of invention', t: 'warn' as const } : { l: 'Cooling', t: 'neutral' as const }
  return (
    <tr className="border-b border-line last:border-0">
      <td className={`${td} text-ink`}>{r.name}</td>
      <td className={`${td} tabular`}>{int(r.patents_recent)}</td>
      <td className={`${td} tabular`}>{signed(r.share_change_pts, ' pts')}</td>
      <td className={`${td} tabular`}>{int(r.contract_awards_recent)}</td>
      <td className={`${td} tabular`}>{r.contract_share_change_pts === null ? <span className="text-muted">few awards</span>
        : <>{pct(r.contract_share_recent, 1)} <span className="text-muted">{signed(r.contract_share_change_pts, ' pts')}</span></>}</td>
      <td className={`${td} tabular`}>{usdShort(r.contract_value_recent)}</td>
      <td className={`${td} tabular`}>{ns ? <>{pct(ns.share, 0)} <span className="text-muted">({ns.neo}/{ns.n})</span></> : '-'}</td>
      <td className={td}>{sig ? <Badge tone={sig.t}>{sig.l}</Badge> : '-'}</td>
    </tr>
  )
}

// ------------------------------------------------------------------- G ---
export function NeoMoneySection({ letter = 'G' }: { letter?: string }) {
  const ov = useAsync(() => neoApi.overview(), [])
  const [picked, setPicked] = useState<string | null>(null)
  if (ov.error) return null
  if (!ov.data) return <Loading what="Adding up DoD obligations to the new entrants" />
  const d = ov.data, ys = d.years
  const iProv = ys.indexOf(d.provisional_fy), iLast = iProv - 1, i5 = ys.indexOf(ys[iLast] - 5)
  const c = d.cohort.total, n = d.cohort_excl_scaled.total
  const x = (a: number[]) => (i5 >= 0 && a[i5] > 0 ? `${(a[iLast] / a[i5]).toFixed(1)}×` : '')
  return (
    <Section id="money" letter={letter} q="How fast are the new entrants winning DoD money?"
      note={<>DoD obligations to the neo-prime cohort (Anduril, Saronic, Shield AI, Epirus, Castelion and others; SpaceX and Palantir as scaled entrants).
        {' '}{fy(ys[iLast])}: {usdShort(c[iLast])} ({x(c)} vs {i5 >= 0 ? fy(ys[i5]) : ''}), {pct(d.share_of_dod_ot[iLast], 0)} of OT dollars.
        Without SpaceX and Palantir: {usdShort(n[iLast])} ({x(n)}). Five largest primes over the same years: {x(d.benchmark_total)}.</>}>
      <div className="space-y-4">
        {d.ot_coverage.months_missing > 0 && <p className="rounded-md border border-line bg-warn-bg px-3 py-2 text-[12px] text-ink">
          {d.ot_coverage.months_missing} months of Other Transaction history are not yet harvested; OT dollars in those months are missing.</p>}
        <div className="grid gap-4 lg:grid-cols-2">
          <Panel title="Obligations to neo-primes, by instrument" note={`Per fiscal year; ${fy(d.provisional_fy)} provisional`}>
            <ChartOrTable chart={<ColumnChart measure="announced_value" series={['Contracts', 'Other Transactions']} height={240}
              data={ys.map((y, i) => ({ x: fy(y), Contracts: d.cohort.contracts[i], 'Other Transactions': d.cohort.ot[i] }))} />}
              table={<YearTable ys={ys} rows={[['Contracts', d.cohort.contracts], ['Other Transactions', d.cohort.ot], ['Total', c]]} />} />
          </Panel>
          <Panel title="From prototype to production" note="Neo-prime OT obligations by agreement type (FPDS)">
            <ChartOrTable chart={<ColumnChart measure="announced_value" height={240} series={Object.keys(d.ot_by_type).map(titleCase)}
              data={ys.map((y, i) => ({ x: fy(y), ...Object.fromEntries(Object.entries(d.ot_by_type).map(([t, v]) => [titleCase(t), v[i]])) }))} />}
              table={<YearTable ys={ys} rows={Object.entries(d.ot_by_type).map(([t, v]) => [titleCase(t), v])} />} />
          </Panel>
        </div>
        <details className="rounded-lg border border-line"><summary className="cursor-pointer px-3 py-2 text-[12px] text-ink-2">Company by company (click a row for buyers, OT agreements and missions)</summary>
        <div className="overflow-x-auto"><table className="w-full text-[12px]"><thead><tr className="border-b border-line">
          <th className={th}>Company</th><th className={th}>Segment</th><th className={th}>First DoD $</th><th className={th}>{fy(ys[iLast - 2])}–{fy(ys[iLast])}</th>
          <th className={th}>{fy(d.provisional_fy)} (prov.)</th><th className={th}>OT share</th></tr></thead>
          <tbody>{d.companies.slice(0, 20).map((co) => (
            <tr key={co.key} onClick={() => setPicked(picked === co.key ? null : co.key)} className={`cursor-pointer border-b border-line last:border-0 hover:bg-surface-2 ${picked === co.key ? 'bg-surface-2' : ''}`}>
              <td className={`${td} text-ink`}>{co.name}{co.scaled && <span className="ml-1 text-[10px] text-muted">scaled</span>}</td>
              <td className={`${td} text-ink-2`}>{co.segment_name}</td><td className={`${td} tabular`}>{co.first_fy ? fy(co.first_fy) : '-'}</td>
              <td className={`${td} tabular`}>{usdShort(co.total_recent3)}</td><td className={`${td} tabular`}>{usdShort(co.total_provisional)}</td>
              <td className={`${td} tabular`}>{pct(co.ot_share_recent3, 0)}</td></tr>))}</tbody></table></div>
        {picked && <div className="p-3"><CompanyDetail k={picked} /></div>}
        <ul className="list-disc space-y-0.5 px-3 pb-3 pl-8 text-[11px] text-muted">{d.method.map((m) => <li key={m}>{m}</li>)}</ul></details>
      </div>
    </Section>
  )
}

function YearTable({ ys, rows }: { ys: number[]; rows: [string, number[]][] }) {
  return <table className="w-full text-[12px]"><thead><tr className="border-b border-line"><th className={th}>FY</th>{rows.map(([nm]) => <th key={nm} className={th}>{nm}</th>)}</tr></thead>
    <tbody>{ys.map((y, i) => <tr key={y} className="border-b border-line last:border-0"><td className={td}>{fy(y)}</td>{rows.map(([nm, v]) => <td key={nm} className={`${td} tabular`}>{usdShort(v[i])}</td>)}</tr>)}</tbody></table>
}

function CompanyDetail({ k }: { k: string }) {
  const cd = useAsync(() => neoApi.company(k), [k])
  if (!cd.data) return <Loading />
  const x = cd.data
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Panel title={`${x.company.name}: who buys`} note="Contracts and OTs, all years">
        <RankingBars measure="announced_value" rows={x.agencies.filter((a) => a.amount).map((a) => ({ label: a.agency, value: a.amount ?? 0, secondary: `${a.n} awards` }))} empty="No obligations recorded" />
      </Panel>
      <Panel title="Latest Other Transaction agreements" note="FPDS; obligated to date and ceiling">
        <ul className="space-y-1.5 text-[12px]">{x.ot_agreements.slice(0, 8).map((o) => <li key={o.piid}>
          <span className="text-ink">{(o.description ?? o.piid).slice(0, 90)}</span>
          <span className="text-muted"> ({o.signed}; {o.agency}; {usdShort(o.obligated)} of {usdShort(o.ceiling)}; {o.type_of_agreement?.toLowerCase()})</span></li>)}
          {!x.ot_agreements.length && <li className="text-muted">None in the harvested years</li>}</ul>
      </Panel>
      <div className="lg:col-span-2"><Panel title="Announced awards and the missions they serve" note="DoD daily announcements ($7.5M+)">
        <ul className="space-y-1.5 text-[12px]">{x.announced.slice(0, 8).map((a) => <li key={a.id}>
          <a href={`/awards/${a.id}`} className="text-accent-ink hover:underline">{a.what.slice(0, 130)}</a> <span className="text-muted">({a.date}; {usdShort(a.value)})</span>
          {(a.missions ?? []).map((m) => <span key={m} className="ml-1"><Badge tone="info">{x.mission_names[m] ?? m}</Badge></span>)}</li>)}
          {!x.announced.length && <li className="text-muted">No announced awards of $7.5M or more</li>}</ul>
      </Panel></div>
    </div>
  )
}
