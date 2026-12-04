import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { ChartOrTable, ColumnChart } from './charts'
import { SupplierShortlist } from './SupplierShortlist'
import { date, int, usdShort } from './format'
import { Badge, ErrorBox, Loading, inputCls, td, th } from './ui'
import { useAsync } from '../hooks/useAsync'
import { specificsApi, type TechCompany, type TechDetail, type TechIndex, type TechIndexRow, type Windows } from '../services/specifics'

const span = (w: [number, number]) => `${w[0]}–${String(w[1]).slice(2)}`
const chg = (v: number | null | undefined) => (v == null ? null : `${v > 0 ? '+' : ''}${Math.abs(v) >= 1000 ? `${Math.round(v / 100) / 10}k` : Math.round(v)}%`)
const COHORT_TONE: Record<string, 'good' | 'info' | 'warn' | 'neutral'> = { neo_prime: 'good', scaled_entrant: 'info', traditional: 'warn' }
const COHORT_SHORT: Record<string, string> = { neo_prime: 'Neo-prime', scaled_entrant: 'Scaled entrant', traditional: 'Prime', university: 'University', government: 'Government', other: '' }

function Delta({ v }: { v: number | null }) {
  const s = chg(v)
  if (!s) return <span className="text-muted">n/a</span>
  return <span className={v! > 0 ? 'text-[var(--good-ink)]' : v! < 0 ? 'text-[var(--critical)]' : 'text-muted'}>{s}</span>
}

function matches(t: TechIndexRow, q: string) {
  const hay = `${t.name} ${t.syn} ${t.area_name}`.toLowerCase()
  return q.toLowerCase().split(/\s+/).filter(Boolean).every((w) => hay.includes(w))
}

type SortKey = 'patent_surge' | 'value_growth' | 'new_entrants'
const SORTS: [SortKey, string][] = [['patent_surge', 'Patent surge'], ['value_growth', 'Contract value growth'], ['new_entrants', 'New entrants']]

/** Search a specific technology: changing contract values, the patent surge, and the new companies building it. */
export function TechSearch({ picked, onPick }: { picked: string | null; onPick: (key: string | null) => void }) {
  const idx = useAsync(() => specificsApi.index(), [])
  const [q, setQ] = useState('')
  const [focus, setFocus] = useState(false)
  const [sort, setSort] = useState<SortKey>('patent_surge')
  const hits = useMemo(() => (idx.data && q.trim() ? idx.data.technologies.filter((t) => matches(t, q)).slice(0, 8) : []), [idx.data, q])

  if (idx.error) return <ErrorBox error={idx.error} />
  if (!idx.data) return <Loading what="Loading technologies" />
  const d = idx.data, w = d.windows
  const pick = (k: string) => { onPick(k); setQ(''); setFocus(false) }

  return (
    <section className="rounded-lg border border-line bg-surface p-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-[15px] font-semibold text-ink">Search a technology</h2>
        <span className="text-[12px] text-ink-2">{d.technologies.length} technologies · contracts {span(w.contract_prior)} → {span(w.contract_recent)} · patents {span(w.patent_prior)} → {span(w.patent_recent)}</span>
      </div>
      <div className="relative mt-2 max-w-xl">
        <input className={inputCls} value={q} placeholder="e.g. counter-drone, hypersonic, quantum, lasers, UUV…"
          onChange={(e) => { setQ(e.target.value); setFocus(true) }} onFocus={() => setFocus(true)} onBlur={() => setTimeout(() => setFocus(false), 150)}
          onKeyDown={(e) => { if (e.key === 'Enter' && hits[0]) pick(hits[0].key) }} />
        {focus && q.trim() && (
          <ul className="absolute z-10 mt-1 w-full overflow-hidden rounded-md border border-line bg-surface shadow-lg">
            {hits.length === 0 ? <li className="px-3 py-2 text-[13px] text-muted">No technology matches "{q}"</li> : hits.map((t) => (
              <li key={t.key}><button type="button" onMouseDown={() => pick(t.key)} className="flex w-full items-baseline justify-between gap-3 px-3 py-2 text-left hover:bg-surface-2">
                <span><span className="text-[13px] text-ink">{t.name}</span> <span className="text-[11px] text-muted">{t.area_name}</span></span>
                <span className="shrink-0 text-[11px] tabular text-ink-2">patents <Delta v={t.summary.patent_surge} /></span>
              </button></li>))}
          </ul>)}
      </div>

      {picked ? <TechView k={picked} index={d} onClose={() => onPick(null)} /> : (
        <div className="mt-4">
          <div className="mb-2 flex flex-wrap items-center gap-1.5 text-[12px]">
            <span className="text-muted">Rank by</span>
            {SORTS.map(([k, l]) => <button key={k} onClick={() => setSort(k)} className={`rounded-md px-2.5 py-1 ${sort === k ? 'bg-surface-2 font-medium text-ink' : 'text-ink-2 hover:text-ink'}`}>{l}</button>)}
          </div>
          <TrendingTable rows={d.technologies} sort={sort} w={w} onPick={pick} />
        </div>)}
    </section>
  )
}

function TrendingTable({ rows, sort, w, onPick }: { rows: TechIndexRow[]; sort: SortKey; w: Windows; onPick: (k: string) => void }) {
  const [all, setAll] = useState(false)
  const val = (t: TechIndexRow) => (sort === 'new_entrants' ? t.summary.new_entrants : t.summary[sort] ?? -Infinity)
  const sorted = [...rows].filter((t) => sort !== 'patent_surge' || t.summary.patents_recent >= 15)
    .sort((a, b) => val(b) - val(a))
  const shown = all ? sorted : sorted.slice(0, 8)
  return (
    <>
      <div className="overflow-x-auto"><table className="w-full min-w-[640px] text-[13px]">
        <thead className="border-b border-line"><tr>
          <th className={th}>Technology</th><th className={`${th} text-right`}>Contract $ {span(w.contract_recent)}</th>
          <th className={`${th} text-right`}>Patents {span(w.patent_recent)}</th><th className={th}>New entrants</th></tr></thead>
        <tbody>{shown.map((t) => (
          <tr key={t.key} onClick={() => onPick(t.key)} className="cursor-pointer border-b border-line last:border-0 hover:bg-surface-2/60">
            <td className={td}><span className="font-medium text-ink">{t.name}</span><div className="text-[11px] text-muted">{t.area_name}</div></td>
            <td className={`${td} text-right tabular`}>{usdShort(t.summary.value_recent)} <span className="text-[12px]"><Delta v={t.summary.value_growth} /></span></td>
            <td className={`${td} text-right tabular`}>{int(t.summary.patents_recent)} <span className="text-[12px]"><Delta v={t.summary.patent_surge} /></span></td>
            <td className={`${td} text-ink-2`}><span className="tabular text-ink">{t.summary.new_entrants}</span>{t.summary.top_new.length > 0 && <span className="text-[12px]"> · {t.summary.top_new.slice(0, 2).join(', ')}</span>}</td>
          </tr>))}</tbody></table></div>
      <button onClick={() => setAll(!all)} className="mt-2 text-[12px] text-accent-ink hover:underline">{all ? 'Show fewer' : `Show all ${sorted.length}`}</button>
    </>
  )
}

function TechView({ k, index, onClose }: { k: string; index: TechIndex; onClose: () => void }) {
  const r = useAsync(() => specificsApi.detail(k), [k])
  const [shortlist, setShortlist] = useState(false)
  if (r.error) return <div className="mt-4"><ErrorBox error={r.error} /></div>
  if (!r.data) return <div className="mt-4"><Loading /></div>
  const t: TechDetail = r.data, s = t.summary, w = index.windows
  const lastFull = w.contract_last_full_year
  return (
    <div className="mt-4 space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2 border-t border-line pt-4">
        <div><h3 className="text-lg font-semibold tracking-tight text-ink">{t.name}</h3><p className="text-[12px] text-muted">{t.area_name}{t.syn ? ` · also: ${t.syn}` : ''}</p></div>
        <div className="flex items-baseline gap-3">
          <button onClick={() => setShortlist(!shortlist)} className="text-[12px] text-accent-ink hover:underline">{shortlist ? 'Hide supplier shortlist' : 'Build supplier shortlist'}</button>
          <button onClick={onClose} className="text-[12px] text-accent-ink hover:underline">← All technologies</button>
        </div>
      </div>
      {shortlist && <SupplierShortlist tech={t} newSince={index.new_since} />}

      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Tile label={`Contract value ${span(w.contract_recent)}`} value={usdShort(s.value_recent)} delta={s.value_growth} note={`vs ${usdShort(s.value_prior)} in ${span(w.contract_prior)}`} />
        <Tile label={`Awards ${span(w.contract_recent)}`} value={int(s.awards_recent)} delta={s.awards_growth} note={`vs ${s.awards_prior} in ${span(w.contract_prior)}`} />
        <Tile label={`Patent applications ${span(w.patent_recent)}`} value={int(s.patents_recent)} delta={s.patent_surge} note={`vs ${s.patents_prior} in ${span(w.patent_prior)}`} />
        <Tile label={`New entrants since ${index.new_since}`} value={int(s.new_entrants)}
          note={s.new_entrant_value_share != null ? `${s.new_entrant_value_share}% of recent contract value` : `of ${s.companies} companies`} />
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <div className="min-w-0 rounded-lg border border-line p-3">
          <h4 className="text-[13px] font-semibold text-ink">Contract value by year</h4>
          <p className="text-[11px] text-muted">Announced DoD awards ($7.5M+); {lastFull + 1} is partial</p>
          <ChartOrTable chart={<ColumnChart measure="announced_value" series={['Value']} height={200} data={t.years_contract.map((y) => ({ x: String(y.y), Value: y.value }))} />}
            table={<YearTable rows={t.years_contract.map((y) => [String(y.y), usdShort(y.value), `${y.awards} awards`])} />} />
        </div>
        <div className="min-w-0 rounded-lg border border-line p-3">
          <h4 className="text-[13px] font-semibold text-ink">Defense patent applications by filing year</h4>
          <p className="text-[11px] text-muted">After {w.patent_complete_through} incomplete (18-month publication lag)</p>
          <ChartOrTable chart={<ColumnChart measure="award_count" series={['Applications', 'Incomplete years']} height={200}
            data={t.years_patent.map((y) => ({ x: String(y.y), Applications: y.complete ? y.n : 0, 'Incomplete years': y.complete ? 0 : y.n }))} />}
            table={<YearTable rows={t.years_patent.map((y) => [String(y.y), int(y.n), y.complete ? '' : 'incomplete'])} />} />
        </div>
      </div>

      <div className="grid gap-4 lg:grid-cols-5">
        <div className="min-w-0 lg:col-span-3">
          <h4 className="mb-1 text-[13px] font-semibold text-ink">New entrants: companies building it since {index.new_since}</h4>
          <CompanyTable rows={t.new_entrants.slice(0, 12)} empty="No new companies in this technology" showFirst />
        </div>
        <div className="min-w-0 lg:col-span-2">
          <h4 className="mb-1 text-[13px] font-semibold text-ink">Biggest players now</h4>
          <CompanyTable rows={t.leaders.slice(0, 8)} empty="No companies" />
        </div>
      </div>

      {t.recent_awards.length > 0 && <div>
        <h4 className="mb-1 text-[13px] font-semibold text-ink">Latest contracts</h4>
        <ul className="divide-y divide-line rounded-lg border border-line text-[12px]">{t.recent_awards.map((a) => (
          <li key={a.id} className="flex flex-wrap items-baseline justify-between gap-x-3 px-3 py-2">
            <span className="min-w-0 flex-1"><Link to={`/awards/${a.id}`} className="text-accent-ink hover:underline">{a.companies.join(', ') || 'Award'}</Link>
              <span className="text-ink-2"> · {a.what}</span></span>
            <span className="shrink-0 tabular text-muted">{date(a.date)} · {usdShort(a.value)}</span></li>))}</ul>
      </div>}
      <details className="text-[11px] text-muted"><summary className="cursor-pointer">How this is measured</summary>
        <ul className="mt-1 list-disc space-y-0.5 pl-5">{index.method.map((m) => <li key={m}>{m}</li>)}</ul></details>
    </div>
  )
}

function Tile({ label, value, delta, note }: { label: string; value: string; delta?: number | null; note?: string }) {
  return (
    <div className="rounded-lg border border-line border-t-2 border-t-accent p-3">
      <div className="text-[11px] leading-snug text-ink-2">{label}</div>
      <div className="mt-1 flex items-baseline gap-2"><span className="text-[22px] font-semibold leading-none text-ink tabular">{value}</span>
        {delta !== undefined && <span className="text-[13px] font-medium tabular"><Delta v={delta} /></span>}</div>
      {note && <div className="mt-1 text-[11px] text-muted">{note}</div>}
    </div>
  )
}

function CompanyTable({ rows, empty, showFirst }: { rows: TechCompany[]; empty: string; showFirst?: boolean }) {
  if (!rows.length) return <p className="text-[12px] text-muted">{empty}</p>
  return (
    <div className="overflow-x-auto rounded-lg border border-line"><table className="w-full text-[12px]">
      <thead className="border-b border-line"><tr><th className={th}>Company</th>{showFirst && <th className={th}>First seen</th>}
        <th className={`${th} text-right`}>Recent $</th><th className={`${th} text-right`}>Patents</th></tr></thead>
      <tbody>{rows.map((c) => (
        <tr key={c.key} className="border-b border-line last:border-0">
          <td className={td}>{c.company_id ? <Link to={`/companies/${c.company_id}`} className="text-ink hover:text-accent-ink hover:underline">{c.name}</Link> : <span className="text-ink">{c.name}</span>}
            {COHORT_SHORT[c.cohort] && <span className="ml-1.5"><Badge tone={COHORT_TONE[c.cohort] ?? 'neutral'}>{COHORT_SHORT[c.cohort]}</Badge></span>}</td>
          {showFirst && <td className={`${td} tabular text-ink-2`}>{c.first_seen}<span className="text-muted">{c.first_award === c.first_seen ? ' · contract' : ' · patent'}</span></td>}
          <td className={`${td} text-right tabular`}>{c.value_recent ? usdShort(c.value_recent) : c.awards_recent ? `${c.awards_recent} shared` : '-'}</td>
          <td className={`${td} text-right tabular`}>{c.patents || '-'}</td>
        </tr>))}</tbody></table></div>
  )
}

function YearTable({ rows }: { rows: string[][] }) {
  return <table className="w-full text-[12px]"><tbody>{rows.map((r) => <tr key={r[0]} className="border-b border-line last:border-0">{r.map((c, i) => <td key={i} className={`${td} tabular`}>{c}</td>)}</tr>)}</tbody></table>
}
