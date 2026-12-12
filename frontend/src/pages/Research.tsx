import { useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { useOntology } from '../components/entity'
import { ChartOrTable, TrendLine } from '../components/charts'
import { Badge, ErrorBox, Loading, td, th } from '../components/ui'
import { useAsync } from '../hooks/useAsync'
import { researchApi, type Cohort, type GapArea, type KeyStat, type Pathway, type Portfolio, type PortfolioCohortKey, type PortfolioCompany, type ResearchReport, type TechMix } from '../services/research'
import { NeoMoneySection, PrioritiesSection } from './ResearchPriorities'

const COHORT_ORDER: Cohort[] = ['traditional', 'scaled_entrant', 'neo_prime', 'university', 'government', 'other']
const COLOR: Record<string, number> = Object.fromEntries(COHORT_ORDER.map((c, i) => [c, i]))
const usd = (v: number) => (v >= 1e12 ? `$${(v / 1e12).toFixed(1)}T` : v >= 1e9 ? `$${(v / 1e9).toFixed(1)}B` : `$${Math.round(v / 1e6)}M`)

/** Who invents defense technology, who gets paid to build it, and how innovation moves between them. */
export default function Research() {
  const r = useAsync(() => researchApi.report(), [])
  if (r.error) return <ErrorBox error={r.error} />
  if (!r.data) return <Loading what="Computing the research answer (inventions, obligations, relationships)" />
  const d = r.data
  return (
    <div className="mx-auto max-w-[1100px] space-y-10">
      <header className="pt-2">
        <p className="eyebrow eyebrow-accent">The research question</p>
        <h1 className="mt-1 max-w-3xl text-2xl font-semibold leading-snug tracking-tight text-ink sm:text-[28px]">{d.question}</h1>
        <nav className="mt-3 flex flex-wrap gap-x-3 gap-y-1 text-[12px]"><span className="text-muted">Sections:</span>
          {[['invent', 'A · Who invents'], ['output', 'B · Research output'], ['paid', 'C · Who gets paid'], ['gap', 'D · The gap'], ['move', 'E · How innovation moves'], ['priorities', 'F · Priorities'], ['money', 'G · New entrants'], ['statements', 'All statements']].map(([k, l]) =>
            <a key={k} href={`#${k}`} className="text-accent-ink hover:underline">{l}</a>)}
          <Link to="/findings" className="ml-auto text-accent-ink hover:underline">Every finding with its evidence →</Link></nav>
        <Narrative d={d} />
      </header>
      <Section id="invent" letter="A" q="Who invents?" note="Defense-core inventions by first-listed owner type, by filing year.">
        <WhoInvents d={d} />
      </Section>
      {d.portfolio && (
        <Section id="output" letter="B" q="Who out-researches whom? Neo-primes vs traditional primes"
          note={`Every US patent filing (granted or applied for) by the companies this research covers, filed ${d.portfolio.years[0]}-${d.portfolio.years[1]}; defense-relevant filings shown alongside.`}>
          <ResearchOutput p={d.portfolio} />
        </Section>)}
      <Section id="paid" letter="C" q="Who gets paid to develop and deliver?" note="DoD R&D and product (production) contract obligations by recipient type, by fiscal year.">
        <WhoGetsPaid d={d} />
      </Section>
      <Section id="gap" letter="D" q="Where is the gap?" note="The same technology definitions on both sides: defense-core inventions vs obligations on announced DoD contracts.">
        <Gap d={d} />
      </Section>
      <Section id="move" letter="E" q="How does innovation move?" note={`Pilot market: ${d.pilot.patents.name}. Citations are signals, not proof of transfer.`}>
        <Moves d={d} />
      </Section>
      <PrioritiesSection letter="F" />
      <NeoMoneySection letter="G" />
      <Statements d={d} />
    </div>
  )
}

function Narrative({ d }: { d: ResearchReport }) {
  const n = d.narrative
  return (
    <div className="mt-5 space-y-6">
      {n.headline && <p className="max-w-3xl border-l-2 border-accent bg-surface py-3 pr-4 pl-4 text-[16px] font-medium leading-relaxed text-ink">{n.headline}</p>}
      {n.key && n.key.length > 0 && (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">{n.key.map((k) => <Link key={k.label} to={`/findings/${findingFor(k.label)}`} className="block hover:[&>div]:border-accent" title="Investigate this figure"><KeyCard k={k} /></Link>)}</div>)}
      {d.tech_mix && <TechMixTable m={d.tech_mix} />}
    </div>
  )
}

const KIND: Record<string, [string, 'good' | 'info' | 'warn' | 'crit' | 'neutral']> = {
  'rising on both': ['Rising on both', 'good'], 'money-led': ['Money-led', 'info'], 'invention-led': ['Invention-led', 'warn'],
  'falling on both': ['Falling on both', 'crit'], steady: ['Steady', 'neutral'],
}

function Shift({ e, l, move }: { e: number; l: number; move: string }) {
  const f = (v: number) => `${v < 1 ? v.toFixed(1) : v.toFixed(0)}%`
  const arrow = move === 'rising' || move === 'new' ? <span className="text-[var(--good-ink)]">▲</span>
    : move === 'falling' ? <span className="text-[var(--critical)]">▼</span> : <span className="text-muted">–</span>
  return <span className="whitespace-nowrap tabular"><span className="text-muted">{f(e)} → </span><span className="font-semibold text-ink">{f(l)}</span> {arrow}</span>
}

function TechMixTable({ m }: { m: TechMix }) {
  const [all, setAll] = useState(false)
  const thin = m.areas.filter((a) => !a.sufficient).length
  const rows = m.areas.filter((a) => all || a.sufficient)
  return (
    <div className="rounded-lg border border-line bg-surface p-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-[15px] font-semibold text-ink">How the technology mix changed</h3>
        <span className="text-[12px] text-ink-2">
          Inventions {m.periods.early.patents} → {m.periods.late.patents} · Contract dollars {m.periods.early.contracts} → {m.periods.late.contracts}
        </span>
      </div>
      <p className="mt-1 max-w-3xl text-[12px] text-ink-2">
        Each area's share of defense-core inventions and of contract dollars; areas gaining on <em>both</em> sides rank first.
      </p>
      <div className="mt-3 overflow-x-auto"><table className="w-full min-w-[720px] text-[13px]">
        <thead className="border-b border-line"><tr>
          <th className={th}>Technology</th><th className={th}>Share of inventions</th><th className={th}>Share of contract $</th>
          <th className={th}>Momentum</th><th className={th} title="Invention less concentrated · contract dollars less concentrated · non-prime share of dollars up">Decentralizing</th>
        </tr></thead>
        <tbody>{rows.map((a) => {
          const c = a.concentration
          return (
            <tr key={a.area} className={`border-b border-line last:border-0 ${a.sufficient ? '' : 'text-muted opacity-70'}`}>
              <td className={`${td} font-medium`}><Link to={`/technologies/area.${a.area}`} className="hover:text-accent-ink hover:underline">{a.name}</Link></td>
              <td className={td}><Shift e={a.patents.share.early} l={a.patents.share.late} move={a.patent_move} /></td>
              <td className={td}><Shift e={a.dollars.share.early} l={a.dollars.share.late} move={a.dollar_move} /></td>
              <td className={td}>{a.sufficient ? <Badge tone={KIND[a.kind]?.[1] ?? 'neutral'}>{KIND[a.kind]?.[0] ?? a.kind}</Badge> : <span className="text-xs">too few records</span>}</td>
              <td className={td} title={[`Invention HHI ${c.early.patent_hhi.toFixed(0)} → ${c.late.patent_hhi.toFixed(0)}`,
                `Contract HHI ${c.early.contract_hhi.toFixed(0)} → ${c.late.contract_hhi.toFixed(0)}`,
                `Non-prime share of $ ${c.early.non_prime_dollar_share ?? '-'}% → ${c.late.non_prime_dollar_share ?? '-'}%`].join('\n')}>
                <span className="tracking-widest text-accent">{'●'.repeat(a.decentralizing.length)}<span className="text-line">{'●'.repeat(3 - a.decentralizing.length)}</span></span>
                <span className="ml-1.5 text-[11px] text-ink-2">{a.decentralizing.length === 3 ? 'all signals' : a.decentralizing.join(', ')}</span>
              </td>
            </tr>)
        })}</tbody>
      </table></div>
      <div className="mt-2 flex flex-wrap items-center justify-end gap-2 text-[11px] text-muted">
        {thin > 0 && <button onClick={() => setAll(!all)} className="text-accent-ink hover:underline">{all ? 'Hide' : 'Show'} {thin} areas with too few records</button>}
      </div>
    </div>
  )
}

function KeyCard({ k }: { k: KeyStat }) {
  const fmt = (v: number) => `${v < 10 ? v.toFixed(1) : v.toFixed(0)}${k.unit ?? ''}`
  return (
    <div className="flex flex-col rounded-lg border border-line border-t-2 border-t-accent bg-surface p-4">
      <div className="text-[12px] leading-snug text-ink-2">{k.label}</div>
      {k.count != null ? (
        <div className="mt-2 text-[28px] font-semibold leading-none tracking-tight text-ink tabular">{k.count}<span className="text-[16px] font-normal text-muted"> of {k.of}</span></div>
      ) : k.early != null && k.late != null && (
        <div className="mt-2 flex items-baseline gap-2 tabular">
          <span className="text-[16px] text-muted">{fmt(k.early)}</span><span className="text-muted">→</span>
          <span className="text-[28px] font-semibold leading-none tracking-tight text-ink">{fmt(k.late)}</span>
        </div>)}
      {k.from && <div className="mt-1 text-[11px] text-muted">{k.from} → {k.to}</div>}
      <div className="mt-auto pt-2 text-[12px] font-medium leading-snug text-ink">{k.note}</div>
      <div className="mt-2 font-mono text-[10.5px] uppercase tracking-wider text-accent-ink">Investigate →</div>
    </div>
  )
}

const SECTION_FINDING: Record<string, string> = { invent: 'inventor-concentration', paid: 'prime-contract-share', gap: 'innovation-procurement-gap', move: 'unlinked-inventors' }
const KEY_FINDING: [RegExp, string][] = [[/top 10 companies/i, 'inventor-concentration'], [/primes' share of dod contract/i, 'prime-contract-share'],
  [/prototype/i, 'prototype-entrants'], [/directed-energy inventors/i, 'unlinked-inventors']]
const STATEMENT_FINDING: [RegExp, string][] = [[/spreading|concentrating|primes own/i, 'inventor-concentration'], [/get the money/i, 'prime-contract-share'],
  [/prototype/i, 'prototype-entrants'], [/mix|decentraliz/i, 'decentralization-by-technology'], [/small inventors|route to a contract/i, 'unlinked-inventors'],
  [/citations/i, 'citation-validation'], [/gap|paid builders/i, 'innovation-procurement-gap'], [/predict/i, 'patents-predict-contracts']]
const findingFor = (label: string) => KEY_FINDING.find(([rx]) => rx.test(label))?.[1] ?? ''

/** Every narrative sentence, each with a route to the evidence behind it. */
function Statements({ d }: { d: ResearchReport }) {
  const groups: [string, typeof d.narrative.facts][] = [['Facts', d.narrative.facts], ['Associations', d.narrative.associations], ['Interpretations', d.narrative.interpretations]]
  return (
    <section id="statements" className="scroll-mt-20 border-t border-line pt-8">
      <p className="eyebrow mb-3">All statements <span className="text-[var(--axis)]">//</span> traceable</p>
      <div className="space-y-4">{groups.filter(([, xs]) => xs?.length).map(([g, xs]) => (
        <div key={g}><h3 className="mb-1 text-[13px] font-semibold text-ink">{g}</h3>
          <ul className="divide-y divide-line border-y border-line">{xs.map((x, i) => {
            const lead = typeof x === 'string' ? '' : x.lead, text = typeof x === 'string' ? x : x.text
            const f = STATEMENT_FINDING.find(([rx]) => rx.test(lead || text))?.[1]
            return <li key={i} className="flex gap-3 py-2 text-[13px]"><span className="flex-1"><strong className="font-semibold text-ink">{lead}</strong> <span className="text-ink-2">{text}</span></span>
              {f && <Link to={`/findings/${f}`} className="shrink-0 whitespace-nowrap text-[12px] text-accent-ink hover:underline">Evidence →</Link>}</li>
          })}</ul></div>))}</div>
    </section>
  )
}

function OrgRef({ name }: { name: string }) {
  const o = useOntology()
  const id = `org:${name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')}`
  return o.data?.byId.has(id) ? <Link to={`/organizations/${id.slice(4)}`} className="hover:text-accent-ink hover:underline">{name}</Link> : <>{name}</>
}

function Section({ id, letter, q, note, children }: { id: string; letter: string; q: string; note: string; children: ReactNode }) {
  return (
    <section id={id} className="scroll-mt-20 border-t border-line pt-8">
      <p className="eyebrow mb-3">Section {letter} <span className="text-[var(--axis)]">//</span> {id}</p>
      <div className="flex items-start gap-3">
        <span className="mt-0.5 grid h-7 min-w-7 shrink-0 place-items-center border border-accent/60 bg-accent/10 px-1 font-mono text-[11px] font-semibold text-accent-ink">{letter}</span>
        <div className="min-w-0 flex-1"><h2 className="text-lg font-semibold tracking-tight text-ink">{q}</h2><p className="mt-1 max-w-3xl text-[13px] text-ink-2">{note}</p></div>
        {SECTION_FINDING[id] && <Link to={`/findings/${SECTION_FINDING[id]}`} className="shrink-0 border border-line bg-surface px-2.5 py-1 text-[12px] text-accent-ink hover:border-accent">Investigate the data →</Link>}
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

function CohortTrend({ rows, labels, x, height = 240 }: { rows: { x: string; share: Record<Cohort, number> }[]; labels: Record<Cohort, string>; x: string; height?: number }) {
  const series = COHORT_ORDER.map((c) => labels[c])
  const data = rows.map((r) => ({ x: r.x, ...Object.fromEntries(COHORT_ORDER.map((c) => [labels[c], r.share[c]])) }))
  return <ChartOrTable chart={<TrendLine measure="percent" series={series} height={height} colorIndex={Object.fromEntries(COHORT_ORDER.map((c) => [labels[c], COLOR[c]]))} data={data} />}
    table={<table className="w-full text-[12px]"><thead><tr className="border-b border-line"><th className={th}>{x}</th>{series.map((s) => <th key={s} className={th}>{s}</th>)}</tr></thead>
      <tbody>{data.map((r) => <tr key={r.x} className="border-b border-line last:border-0"><td className={td}>{r.x}</td>{series.map((s) => <td key={s} className={`${td} tabular`}>{(r as Record<string, number | string>)[s]}%</td>)}</tr>)}</tbody></table>} />
}

// ------------------------------------------------------------------- A ---
function WhoInvents({ d }: { d: ResearchReport }) {
  const ys = d.invention.definitions.defense_core?.years ?? []
  return (
    <Panel title="Share of inventions by owner type" note="Inventions with a known owner">
      <CohortTrend x="Year" labels={d.cohort_labels} rows={ys.map((y) => ({ x: String(y.year), share: y.cohort_share }))} />
    </Panel>
  )
}

// ------------------------------------------------- B: research output ---
const PF_ORDER: PortfolioCohortKey[] = ['traditional', 'neo_prime', 'scaled_entrant']
const PF_SHORT: Record<PortfolioCohortKey, string> = { traditional: 'Traditional primes', neo_prime: 'Neo-primes', scaled_entrant: 'Scaled entrants' }
const PF_TONE: Record<PortfolioCohortKey, 'neutral' | 'info' | 'warn'> = { traditional: 'neutral', neo_prime: 'info', scaled_entrant: 'warn' }
const n0 = (v: number | null | undefined, unit = '', digits = 0) => (v == null ? '–' : `${v.toLocaleString(undefined, { maximumFractionDigits: digits, minimumFractionDigits: digits })}${unit}`)
const signed = (v: number | null | undefined) => (v == null ? '–' : `${v > 0 ? '+' : ''}${v.toFixed(0)}%`)

function ResearchOutput({ p }: { p: Portfolio }) {
  const c = p.cohorts
  const [y0, y1] = p.years, [, g1] = p.grant_rate_years
  const fy = p.obligation_fiscal_years ?? p.years
  type Row = [string, (k: PortfolioCohortKey) => string, string?]
  const rows: Row[] = [
    ['Companies covered (filing at least one)', (k) => `${c[k].companies} (${c[k].companies_patenting})`],
    [`Inventions filed ${y0}-${y1}`, (k) => n0(c[k].inventions), 'Distinct applications; a publication and its grant count once'],
    ['Median per company', (k) => n0(c[k].median_inventions_per_company, '', 1)],
    ['Median per active year (filing firms)', (k) => n0(c[k].median_per_active_year_patenting, '', 1), 'Inventions ÷ years since the firm’s first filing in the window: fairer to young firms'],
    ['Filings per year, first → last 3 years', (k) => `${n0(c[k].per_year_early, '', 1)} → ${n0(c[k].per_year_late, '', 1)} (${signed(c[k].growth_pct)})`],
    [`Grant rate (filed ${y0}-${g1})`, (k) => n0(c[k].grant_rate_mature, '%'), 'Only filing years whose examination is mostly complete'],
    ['Defense-core share of filings', (k) => n0(c[k].defense_core_share, '%', 1), 'DoD-funded, DoD-owned or an inherently military CPC class'],
    ['DoD-funded share of filings', (k) => n0(c[k].dod_funded_share, '%', 1), 'Federal-interest statement names a DoD component'],
    ['Technology breadth (median CPC subclasses)', (k) => n0(c[k].median_cpc_subclasses_patenting, '', 1)],
    ['Critical-technology areas touched', (k) => n0(c[k].tech_areas), 'NSSTS areas with at least one defense-relevant invention'],
    ['External citations per defense grant', (k) => n0(c[k].citations_per_defense_grant, '', 2), 'Citations by other organizations, granted patents through 2024'],
    [`Defense-core inventions per $1B DoD obligations (FY${fy[0]}-${String(fy[1]).slice(2)})`, (k) => n0(c[k].defense_inventions_per_billion, '', 1), 'Contracts + Other Transactions'],
    ['All inventions per $1B DoD obligations', (k) => n0(c[k].inventions_per_billion, '', 1), 'Overstates primes with large commercial businesses'],
  ]
  const shareSeries = PF_ORDER.map((k) => PF_SHORT[k])
  const shareData = p.share_by_year.map((r) => ({ x: String(r.year), ...Object.fromEntries(PF_ORDER.map((k) => [PF_SHORT[k], r.cohort_share[k]])) }))
  return (
    <div className="space-y-4">
      <div className="grid gap-4 lg:grid-cols-[3fr_2fr]">
        <Panel title="Research output by cohort" note="Pooled totals plus per-company medians, since a few large primes dominate totals">
          <div className="overflow-x-auto"><table className="w-full min-w-[560px] text-[13px]">
            <thead className="border-b border-line"><tr><th className={th}>Measure</th>
              {PF_ORDER.map((k) => <th key={k} className={`${th} text-right`}>{PF_SHORT[k]}</th>)}</tr></thead>
            <tbody>{rows.map(([label, f, tip]) => (
              <tr key={label} className="border-b border-line last:border-0">
                <td className={`${td} text-ink-2`} title={tip}>{label}{tip && <span className="ml-1 text-muted">ⓘ</span>}</td>
                {PF_ORDER.map((k) => <td key={k} className={`${td} text-right tabular ${k === 'neo_prime' ? 'font-semibold text-ink' : ''}`}>{f(k)}</td>)}
              </tr>))}</tbody>
          </table></div>
        </Panel>
        <Panel title="Share of the covered companies’ filings" note="By filing year; a jointly owned invention counts for each cohort">
          <ChartOrTable chart={<TrendLine measure="percent" series={shareSeries} height={260}
              colorIndex={{ [PF_SHORT.traditional]: COLOR.traditional, [PF_SHORT.scaled_entrant]: COLOR.scaled_entrant, [PF_SHORT.neo_prime]: COLOR.neo_prime }} data={shareData} />}
            table={<table className="w-full text-[12px]"><thead><tr className="border-b border-line"><th className={th}>Year</th>{shareSeries.map((s) => <th key={s} className={th}>{s}</th>)}<th className={th}>Filings</th></tr></thead>
              <tbody>{p.share_by_year.map((r) => <tr key={r.year} className="border-b border-line last:border-0"><td className={td}>{r.year}</td>
                {PF_ORDER.map((k) => <td key={k} className={`${td} tabular`}>{r.cohort_share[k]}%</td>)}<td className={`${td} tabular`}>{r.inventions.toLocaleString()}</td></tr>)}</tbody></table>} />
        </Panel>
      </div>
      <CompanyPortfolios p={p} />
      <details className="rounded-lg border border-line"><summary className="cursor-pointer px-3 py-2 text-[12px] text-ink-2">How this is measured, and what it cannot show</summary>
        <ul className="list-disc space-y-1 px-8 pb-3 text-[12px] text-ink-2">{p.method.map((m) => <li key={m}>{m}</li>)}</ul>
      </details>
    </div>
  )
}

type SortKey = 'inventions' | 'per_active_year' | 'growth_pct' | 'defense_core_share' | 'citations_per_defense_grant' | 'defense_inventions_per_billion'
const SORTS: [SortKey, string, string][] = [
  ['inventions', 'Inventions', 'Distinct applications filed in the window'],
  ['per_active_year', 'Per active yr', 'Inventions per year since the first filing in the window'],
  ['growth_pct', 'Growth', 'Yearly filings, last 3 vs first 3 years'],
  ['defense_core_share', 'Defense-core', 'Share of filings that are defense-core'],
  ['citations_per_defense_grant', 'Cites / grant', 'External citations per defense-relevant grant'],
  ['defense_inventions_per_billion', 'Def. per $1B', 'Defense-core inventions per $1B of DoD obligations'],
]

function CompanyPortfolios({ p }: { p: Portfolio }) {
  const [cohort, setCohort] = useState<PortfolioCohortKey | 'all'>('all')
  const [sort, setSort] = useState<SortKey>('inventions')
  const [showZero, setShowZero] = useState(false)
  const [full, setFull] = useState(false)
  const an = p.area_names ?? {}
  const all = p.companies.filter((r) => cohort === 'all' || r.cohort === cohort)
  const zero = all.filter((r) => r.inventions === 0)
  const rows = all.filter((r) => showZero || r.inventions > 0)
    .sort((a, b) => (b[sort] ?? -Infinity) - (a[sort] ?? -Infinity) || b.inventions - a.inventions)
  const fmt = (r: PortfolioCompany, k: SortKey) => k === 'growth_pct' ? signed(r[k]) : k === 'defense_core_share' ? n0(r[k], '%') :
    k === 'citations_per_defense_grant' ? n0(r[k], '', 2) : k === 'inventions' ? n0(r[k]) : n0(r[k], '', 1)
  return (
    <Panel title="Company by company" note="Hover a name to see the assignee names matched to it">
      <div className="mb-3 flex flex-wrap items-center gap-2 text-[12px]">
        {(['all', ...PF_ORDER] as const).map((k) => (
          <button key={k} onClick={() => setCohort(k)}
            className={`rounded-md border px-2.5 py-1 ${cohort === k ? 'border-accent bg-accent/10 text-accent-ink' : 'border-line text-ink-2 hover:text-ink'}`}>
            {k === 'all' ? 'All covered companies' : PF_SHORT[k]}</button>))}
      </div>
      <div className="overflow-x-auto"><table className="w-full min-w-[860px] text-[13px]">
        <thead className="border-b border-line"><tr>
          <th className={th}>Company</th><th className={th}>Cohort</th>
          {SORTS.map(([k, label, tip]) => (
            <th key={k} className={`${th} text-right`} title={tip}>
              <button onClick={() => setSort(k)} className={sort === k ? 'text-accent-ink' : 'hover:text-ink'}>{label}{sort === k ? ' ▼' : ''}</button></th>))}
          <th className={th}>Top technology areas</th>
        </tr></thead>
        <tbody>{rows.slice(0, full ? undefined : 20).map((r) => (
          <tr key={r.key} className="border-b border-line last:border-0">
            <td className={`${td} font-medium`} title={r.matched_names.length ? `Matched: ${r.matched_names.join('; ')}` : 'No assignee names matched'}>{r.name}</td>
            <td className={td}><Badge tone={PF_TONE[r.cohort]}>{PF_SHORT[r.cohort]}</Badge></td>
            {SORTS.map(([k]) => <td key={k} className={`${td} text-right tabular ${sort === k ? 'font-semibold text-ink' : ''}`}>{fmt(r, k)}</td>)}
            <td className={`${td} text-[12px] text-ink-2`}>{r.top_areas.map((a) => an[a] ?? a).join(', ') || '–'}</td>
          </tr>))}</tbody>
      </table></div>
      {rows.length > 20 && (
        <button onClick={() => setFull(!full)} className="mt-2 text-[12px] text-accent-ink hover:underline">
          {full ? 'Show the top 20' : `Show all ${rows.length} companies`}</button>)}
      {zero.length > 0 && (
        <div className="mt-2 text-[12px] text-ink-2">
          {zero.length} {cohort === 'all' ? 'covered companies' : PF_SHORT[cohort as PortfolioCohortKey].toLowerCase()} filed no US patents under their own name in {p.years[0]}-{p.years[1]}
          {showZero ? '' : `: ${zero.slice(0, 8).map((r) => r.name).join(', ')}${zero.length > 8 ? ', …' : ''}`}.{' '}
          <button onClick={() => setShowZero(!showZero)} className="text-accent-ink hover:underline">{showZero ? 'Hide them' : 'Show in table'}</button>
        </div>)}
    </Panel>
  )
}

// ------------------------------------------------------------------- C ---
function WhoGetsPaid({ d }: { d: ResearchReport }) {
  const rd = d.procurement.scopes.rd ?? [], prod = d.procurement.scopes.product ?? []
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Panel title="R&D obligations by recipient type" note={rd.length ? `DoD total ${usd(rd[rd.length - 1].total)} in FY${rd[rd.length - 1].fiscal_year}` : 'Not loaded yet'}>
        <CohortTrend x="FY" labels={d.cohort_labels} rows={rd.map((y) => ({ x: `FY${String(y.fiscal_year).slice(2)}`, share: y.cohort_share }))} />
      </Panel>
      <Panel title="Production obligations by recipient type" note={prod.length ? `DoD total ${usd(prod[prod.length - 1].total)} in FY${prod[prod.length - 1].fiscal_year}` : 'Not loaded yet'}>
        <CohortTrend x="FY" labels={d.cohort_labels} rows={prod.map((y) => ({ x: `FY${String(y.fiscal_year).slice(2)}`, share: y.cohort_share }))} />
      </Panel>
    </div>
  )
}

// ------------------------------------------------------------------- D ---
function Gap({ d }: { d: ResearchReport }) {
  const areas = [...d.gap.areas].filter((a) => a.sufficient).sort((a, b) => basis(b).dollars - basis(a).dollars)
  return (
    <Panel title="Traditional primes' share at each stage, by technology"
      note={`Inventions ${d.gap.years.patents[0]}-${d.gap.years.patents[1]} (defense core); obligations FY2016+.`}>
      <div className="overflow-x-auto"><table className="w-full min-w-[640px] text-[13px]">
        <thead className="border-b border-line"><tr><th className={th}>Technology</th><th className={`${th} text-right`}>Primes: inventions</th>
          <th className={`${th} text-right`}>Primes: R&D $</th><th className={`${th} text-right`}>Primes: production $</th><th className={th}>Pattern</th></tr></thead>
        <tbody>{areas.map((a) => (
          <tr key={a.area} className="border-b border-line last:border-0">
            <td className={td}><Link to={`/technologies/area.${a.area}`} className="hover:text-accent-ink hover:underline">{a.name}</Link></td>
            <td className={`${td} text-right tabular`}>{a.patents.cohort_share.traditional.toFixed(0)}%</td>
            <td className={`${td} text-right tabular`}>{a.procurement.rd.contracts ? `${a.procurement.rd.cohort_share.traditional.toFixed(0)}%` : '-'}</td>
            <td className={`${td} text-right tabular font-semibold`}>{basis(a).contracts ? `${basis(a).cohort_share.traditional.toFixed(0)}%` : '-'}</td>
            <td className={td}>{a.pattern ? <Badge tone={a.pattern === 'B' ? 'warn' : 'neutral'}>{PATTERN[a.pattern] ?? a.pattern}</Badge> : '-'}</td>
          </tr>))}</tbody></table></div>
    </Panel>
  )
}

const PATTERN: Record<string, string> = { A: 'Concentrated on both sides', B: 'Distributed invention, concentrated buying', C: 'Concentrated invention, distributed buying', D: 'Distributed on both sides' }
const basis = (a: GapArea) => (a.procurement_basis === 'production' ? a.procurement.production : a.procurement.all)

// ------------------------------------------------------------------- E ---
const EVIDENCE: Record<Pathway['evidence'], [string, 'good' | 'info' | 'warn' | 'neutral']> = {
  direct_confirmed: ['Direct award (confirmed)', 'good'], indirect_confirmed: ['Indirect link (confirmed)', 'info'],
  knowledge_signal: ['Cited by awardees (signal)', 'warn'], unresolved: ['No observable link', 'neutral'],
}

function Moves({ d }: { d: ResearchReport }) {
  const p = d.pilot, inv = p.pathways.inventors
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">{(Object.keys(EVIDENCE) as Pathway['evidence'][]).map((k) => (
        <Link key={k} to="/findings/unlinked-inventors" className="rounded-lg border border-line bg-surface p-3 hover:border-accent"><div className="text-xs text-muted">{EVIDENCE[k][0]}</div>
          <div className="mt-1 text-2xl font-semibold text-ink">{p.pathways.summary[k] ?? 0}</div><div className="text-xs text-ink-2">smaller inventors · investigate →</div></Link>))}</div>
      <details className="rounded-lg border border-line"><summary className="cursor-pointer px-3 py-2 text-[12px] text-ink-2">Inventor by inventor: what links each to procurement</summary>
        <div className="overflow-x-auto"><table className="w-full min-w-[640px] text-[12px]">
          <thead className="border-b border-line"><tr><th className={th}>Inventor</th><th className={`${th} text-right`}>Patents</th><th className={th}>Evidence</th><th className={th}>What the records show</th></tr></thead>
          <tbody>{inv.map((r) => (
            <tr key={r.inventor} className="border-b border-line last:border-0 align-top">
              <td className={td}><OrgRef name={r.inventor} /></td><td className={`${td} text-right tabular`}>{r.market_patents}</td>
              <td className={td}><Badge tone={EVIDENCE[r.evidence][1]}>{EVIDENCE[r.evidence][0]}</Badge></td>
              <td className={`${td} text-ink-2`}>{[
                r.direct_awards.length ? `${r.direct_awards.length} market award(s)/OT(s) as prime` : '',
                r.acquired_by ? `acquired by ${r.acquired_by.acquirer} (${r.acquired_by.effective})` : '',
                r.subcontracts.length ? `reported subcontractor to ${[...new Set(r.subcontracts.map((s) => s.prime))].join(', ')}` : '',
                r.cited_by_producers.length ? `patents cited by ${r.cited_by_producers.map((c) => c.citing).slice(0, 3).join(', ')}` : '',
              ].filter(Boolean).join(' · ') || 'nothing in public records yet'}</td>
            </tr>))}</tbody></table></div>
      </details>
    </div>
  )
}