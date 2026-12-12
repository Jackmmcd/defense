// One page per research finding: the claim, where the number comes from, and the records and organizations
// behind it. Data: the research report (/api/research/report) and the entity graph. Nothing is recomputed except
// filters and sorts over rows the report already holds.
import { OtTrend, PricingTrend } from '../components/Trends'
import { useMemo, useState, type ReactNode } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ChartOrTable, TrendLine } from '../components/charts'
import {
  CohortTag, Crumbs, EntityLink, FindingValue, IdLink, LevelBadge, NotObserved, Panel, Provenance, Table, WithOntology, td,
} from '../components/entity'
import { int, usdShort } from '../components/format'
import { ErrorBox, Loading } from '../components/ui'
import { useAsync } from '../hooks/useAsync'
import { PILOT_LABEL, rels, type Ontology } from '../services/ontology'
import { researchApi, type Cohort, type ResearchReport } from '../services/research'

const fy = (y: number) => `FY${String(y).slice(2)}`
const orgId = (name: string) => `org:${name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')}`

export function OrgName({ o, name }: { o: Ontology; name: string }) {
  return o.byId.has(orgId(name)) ? <IdLink o={o} id={orgId(name)} chip={false} /> : <span>{name}</span>
}

export default function FindingPage() {
  const { id = '' } = useParams()
  const rep = useAsync(() => researchApi.report(), [])
  return (
    <WithOntology>{(o) => {
      const f = o.findings.find((x) => x.id === id)
      if (!f) return <div className="mx-auto max-w-3xl"><Crumbs items={[['Home', '/'], ['Research', '/research'], [id]]} /><NotObserved>No finding “{id}”. <Link className="text-accent-ink" to="/findings">All findings</Link></NotObserved></div>
      return (
        <div className="space-y-4">
          <Crumbs items={[['Home', '/'], ['Research', '/research'], ['Findings', '/findings'], [f.title]]} />
          <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_420px]">
            <div>
              <p className="eyebrow eyebrow-accent">{f.question}</p>
              <h1 className="mt-1 text-[22px] font-semibold tracking-tight text-ink">{f.title}</h1>
              <p className="mt-2 max-w-3xl text-[14px] text-ink">{f.statement}</p>
              <div className="mt-3"><FindingValue f={f} big /></div>
            </div>
            <Provenance f={f} />
          </div>
          {rep.error ? <ErrorBox error={rep.error} /> : !rep.data ? <Loading what="Loading the research report" /> : <Body id={id} o={o} r={rep.data} />}
          <Related o={o} current={id} />
        </div>)
    }}</WithOntology>
  )
}

function Related({ o, current }: { o: Ontology; current: string }) {
  return (
    <Panel title="Other findings" pad={false}>
      <ul className="grid divide-line sm:grid-cols-2 lg:grid-cols-4">{o.findings.filter((f) => f.id !== current).map((f) => (
        <li key={f.id} className="border-b border-r border-line"><Link to={`/findings/${f.id}`} className="block px-3 py-2 hover:bg-surface-2">
          <div className="text-[12.5px] font-medium text-ink">{f.title}</div><div className="line-clamp-2 text-[11.5px] text-ink-2">{f.statement}</div></Link></li>))}</ul>
    </Panel>
  )
}

function Body({ id, o, r }: { id: string; o: Ontology; r: ResearchReport }) {
  switch (id) {
    case 'inventor-concentration': return <InventorConcentration o={o} r={r} />
    case 'prime-contract-share': return <ProcurementConcentration o={o} r={r} />
    case 'prototype-entrants': return <PrototypeEntrants o={o} r={r} />
    case 'unlinked-inventors': return <UnlinkedInventors o={o} r={r} />
    case 'decentralization-by-technology': return <TechMixFinding o={o} r={r} />
    case 'innovation-procurement-gap': return <GapFinding o={o} r={r} />
    case 'citation-validation': return <CitationValidation o={o} r={r} />
    case 'patents-predict-contracts': return <Association r={r} />
    case 'ot-use': return o.trends ? <Panel title="Other Transactions over time"><OtTrend t={o.trends} /></Panel> : null
    case 'fixed-price-use': return o.trends ? <Panel title="Contract pricing type over time"><PricingTrend t={o.trends} /></Panel> : null
  }
  return null
}

// --------------------------------------------------------------------------------------------- inventor concentration
type Leader = { group: string; cohort?: string; share: number; inventions?: number; dollars?: number }

function InventorConcentration({ o, r }: { o: Ontology; r: ResearchReport }) {
  const defs = Object.keys(r.invention.definitions)
  const [def, setDef] = useState('defense_core')
  const ys = r.invention.definitions[def]?.years ?? []
  const leaders = ys.map((y) => [y.year, (y.companies as unknown as { leaders?: Leader[] }).leaders] as const).filter(([, l]) => l?.length)
  const holders = o.relations.filter((x) => x.p === 'invents_in' && x.b === 'area_share')
  return (
    <div className="space-y-4">
      <Panel title="Concentration of company-owned inventions, by filing year" note="Organizations = distinct company groups; top-N = share of the N largest; HHI 0–10,000"
        actions={<select value={def} onChange={(e) => setDef(e.target.value)} className="border border-line bg-surface px-1.5 py-0.5 text-[12px]">{defs.map((d) => <option key={d} value={d}>{d.replace(/_/g, ' ')}</option>)}</select>}>
        <ChartOrTable chart={<TrendLine measure="percent" height={220} series={['Top 5', 'Top 10', 'Top 20']}
          data={ys.map((y) => ({ x: String(y.year), 'Top 5': y.companies.top5, 'Top 10': y.companies.top10, 'Top 20': y.companies.top20 }))} />}
          table={<YearlyInvention ys={ys} />} />
        <div className="mt-3"><YearlyInvention ys={ys} /></div>
      </Panel>
      <Panel title="The companies behind the top-10 share" note="Named leaders per filing year">
        {leaders.length ? <Table head={['Year', 'Ten largest company groups (share of company-owned inventions)']}>{leaders.map(([y, l]) => (
          <tr key={y}><td className={`${td} tabular`}>{y}</td><td className={`${td} text-[12px]`}>{l!.map((x) => <span key={x.group} className="mr-3 inline-block"><OrgName o={o} name={x.group} /> <span className="text-muted">{x.share}%</span></span>)}</td></tr>))}</Table>
          : <NotObserved>This report snapshot ({r.computed_at?.slice(0, 10)}) predates the named leader lists. They are written by the next
            <code className="mx-1">python -m backend.cli ib-report</code> run. Until then, the largest inventors per technology area below are the closest named view.</NotObserved>}
      </Panel>
      <Panel title="Largest inventors by technology area" note="Five largest organizations of each area's defense-core inventions (gap analysis)">
        <Table head={['Area', 'Organization', 'Share of area inventions', 'Evidence']}>
          {holders.sort((a, b) => a.o.localeCompare(b.o) || Number(b.a?.share) - Number(a.a?.share)).map((x, i) => (
            <tr key={i}><td className={td}><IdLink o={o} id={x.o} chip={false} /></td><td className={td}><IdLink o={o} id={x.s} chip={false} /> <CohortTag o={o} cohort={o.byId.get(x.s)?.cohort} /></td>
              <td className={`${td} tabular`}>{String(x.a?.share)}%</td><td className={td}><LevelBadge level={x.l} o={o} /></td></tr>))}
        </Table>
        <p className="mt-2 text-[12px]"><Link className="text-accent-ink hover:underline" to="/patents">Patent records behind the technology views →</Link></p>
      </Panel>
    </div>
  )
}

function YearlyInvention({ ys }: { ys: ResearchReport['invention']['definitions'][string]['years'] }) {
  return (
    <Table head={['Filing year', 'Inventions', 'Owner unknown', 'Company-owned', 'Companies', 'Company HHI', 'Top 5', 'Top 10', 'Top 20', 'Primes (all owners)', 'Universities', 'Government']} minWidth={900}>
      {ys.map((y) => (
        <tr key={y.year}><td className={`${td} tabular`}>{y.year}</td><td className={`${td} tabular`}>{int(y.inventions_total)}</td><td className={`${td} tabular`}>{int(y.owner_unknown)}</td>
          <td className={`${td} tabular`}>{int((y.companies as unknown as { inventions: number }).inventions)}</td><td className={`${td} tabular`}>{int(y.companies.organizations)}</td>
          <td className={`${td} tabular`}>{Math.round(y.companies.hhi)}</td><td className={`${td} tabular`}>{y.companies.top5}%</td><td className={`${td} tabular font-semibold`}>{y.companies.top10}%</td>
          <td className={`${td} tabular`}>{y.companies.top20}%</td><td className={`${td} tabular`}>{y.cohort_share.traditional}%</td><td className={`${td} tabular`}>{y.cohort_share.university}%</td><td className={`${td} tabular`}>{y.cohort_share.government}%</td></tr>))}
    </Table>
  )
}

// --------------------------------------------------------------------------------------------- procurement concentration
export function ProcurementConcentration({ o, r, scopeDefault = 'all' }: { o: Ontology; r: ResearchReport; scopeDefault?: string }) {
  const scopes = Object.keys(r.procurement.scopes)
  const [scope, setScope] = useState(scopeDefault)
  const ys = r.procurement.scopes[scope] ?? []
  const leaders = ys.map((y) => [y.fiscal_year, (y as unknown as { leaders?: Leader[] }).leaders] as const).filter(([, l]) => l?.length)
  const primes = (o.byType.get('org') ?? []).filter((e) => e.cohort === 'traditional')
  const paid = o.relations.filter((x) => x.p === 'paid_in')
  return (
    <div className="space-y-4">
      <Panel title="DoD contract obligations by recipient type and concentration" note="Shares of the full DoD total of the scope; top-N and HHI over corporate groups among the top 1,000 recipients"
        actions={<div className="flex gap-1">{scopes.map((s) => <button key={s} onClick={() => setScope(s)} className={`border px-2 py-0.5 text-[11.5px] ${s === scope ? 'border-accent text-accent-ink' : 'border-line text-ink-2'}`}>{s === 'rd' ? 'R&D' : s}</button>)}</div>}>
        <ChartOrTable chart={<TrendLine measure="percent" height={220} series={['Traditional primes', 'Neo-primes + scaled', 'Universities', 'Other']}
          data={ys.map((y) => ({ x: fy(y.fiscal_year), 'Traditional primes': y.cohort_share.traditional, 'Neo-primes + scaled': +(y.cohort_share.neo_prime + y.cohort_share.scaled_entrant).toFixed(2), Universities: y.cohort_share.university, Other: y.cohort_share.other }))} />}
          table={<span />} />
        <div className="mt-3"><Table head={['FY', 'DoD total', 'Primes', 'Neo + scaled', 'Pandemic share', 'Primes ex-pandemic', 'HHI', 'Top 5', 'Top 10', 'Top 20', 'Groups']} minWidth={880}>
          {ys.map((y) => { const x = y as typeof y & { pandemic_response_share?: number; cohort_share_ex_pandemic?: Record<string, number> }
            return <tr key={y.fiscal_year}><td className={`${td} tabular`}>{fy(y.fiscal_year)}</td><td className={`${td} tabular`}>{usdShort(y.total)}</td>
              <td className={`${td} tabular font-semibold`}>{y.cohort_share.traditional}%</td><td className={`${td} tabular`}>{(y.cohort_share.neo_prime + y.cohort_share.scaled_entrant).toFixed(2)}%</td>
              <td className={`${td} tabular`}>{x.pandemic_response_share ?? '–'}%</td><td className={`${td} tabular`}>{x.cohort_share_ex_pandemic?.traditional ?? '–'}%</td>
              <td className={`${td} tabular`}>{Math.round(y.hhi)}</td><td className={`${td} tabular`}>{y.top5}%</td><td className={`${td} tabular`}>{y.top10}%</td><td className={`${td} tabular`}>{y.top20}%</td><td className={`${td} tabular`}>{int(y.groups_in_top_n)}</td></tr> })}
        </Table></div>
      </Panel>
      <Panel title="Largest recipients by fiscal year">
        {leaders.length ? <Table head={['FY', 'Ten largest recipient groups (share of DoD total)']}>{leaders.map(([y, l]) => (
          <tr key={y}><td className={`${td} tabular`}>{fy(y)}</td><td className={`${td} text-[12px]`}>{l!.map((x) => <span key={x.group} className="mr-3 inline-block"><OrgName o={o} name={x.group} /> <span className="text-muted">{x.share}%</span></span>)}</td></tr>))}</Table>
          : <NotObserved>Named yearly leaders are added to the report by the next <code>ib-report</code> run. The traditional-prime list and their area shares below are available now.</NotObserved>}
      </Panel>
      <div className="grid gap-4 lg:grid-cols-2">
        <Panel title={`Traditional primes (${primes.length})`} note="Defined by name patterns in config/company_cohorts.yaml">
          <ul className="columns-2 text-[12.5px]">{primes.sort((a, b) => b.degree - a.degree).map((e) => <li key={e.id} className="py-0.5"><EntityLink e={e} chip={false} /> <span className="text-[11px] text-muted">{e.degree}</span></li>)}</ul></Panel>
        <Panel title="Largest recipients by technology area" note="Obligations on announced contracts tagged to each area (gap analysis)">
          <Table head={['Area', 'Stage', 'Organization', 'Share']} minWidth={480}>{paid.filter((x) => x.a?.stage === 'all').sort((a, b) => a.o.localeCompare(b.o) || Number(b.a?.share) - Number(a.a?.share)).map((x, i) => (
            <tr key={i}><td className={`${td} text-[12px]`}><IdLink o={o} id={x.o} chip={false} /></td><td className={`${td} text-[11.5px] text-muted`}>{String(x.a?.stage)}</td>
              <td className={td}><IdLink o={o} id={x.s} chip={false} /></td><td className={`${td} tabular`}>{String(x.a?.share)}%</td></tr>))}</Table></Panel>
      </div>
    </div>
  )
}

// --------------------------------------------------------------------------------------------- prototype entrants
function PrototypeEntrants({ o, r }: { o: Ontology; r: ResearchReport }) {
  const ot = r.procurement.ot
  const kinds = Object.keys(ot)
  const entrants = (o.byType.get('org') ?? []).filter((e) => e.cohort === 'neo_prime' || e.cohort === 'scaled_entrant')
  return (
    <div className="space-y-4">
      <Panel title="Other Transaction obligations by fiscal year" note="Share of each year's total; consortium dollars are in the total but attributed to no cohort (performer not visible)">
        <Table head={['Type', 'FY', 'Total', 'Consortium (unresolved)', 'Primes', 'Neo-primes', 'Scaled entrants', 'Other', 'HHI (resolved)']} minWidth={860}>
          {kinds.flatMap((k) => ot[k].map((y) => (
            <tr key={`${k}${y.fiscal_year}`}><td className={`${td} text-ink-2`}>{k}</td><td className={`${td} tabular`}>{fy(y.fiscal_year)}</td><td className={`${td} tabular`}>{usdShort(y.total)}</td>
              <td className={`${td} tabular`}>{y.consortium_unresolved_share}%</td><td className={`${td} tabular`}>{y.cohort_share.traditional}%</td>
              <td className={`${td} tabular font-semibold`}>{y.cohort_share.neo_prime}%</td><td className={`${td} tabular font-semibold`}>{y.cohort_share.scaled_entrant}%</td>
              <td className={`${td} tabular`}>{y.cohort_share.other}%</td><td className={`${td} tabular`}>{Math.round(y.hhi_resolved)}</td></tr>)))}
        </Table>
      </Panel>
      <Panel title={`Neo-primes and scaled entrants (${entrants.length})`} note="The working list in config/neo_primes.yaml, with what the graph observes for each. Obligation histories appear when the graph is built from a static export.">
        <Table head={['Organization', 'Segment', 'Technologies', 'Contract records', 'OT agreements', 'Patents', 'Obligations (all FY)']} minWidth={820}>
          {entrants.sort((a, b) => b.degree - a.degree).map((e) => {
            const recs = rels(o, e.id, 'out', ['awarded', 'ot_recipient', 'holds']).map((x) => o.byId.get(x.o)!)
            return <tr key={e.id}><td className={td}><EntityLink e={e} chip={false} /> {e.neo?.scaled && <span className="text-[10px] text-muted">scaled</span>}</td>
              <td className={`${td} text-[11.5px] text-ink-2`}>{e.neo?.segment}</td><td className={`${td} tabular`}>{rels(o, e.id, 'out', 'active_in').length}</td>
              <td className={`${td} tabular`}>{recs.filter((x) => x.type === 'contract').length}</td><td className={`${td} tabular`}>{recs.filter((x) => x.type === 'ota').length}</td>
              <td className={`${td} tabular`}>{recs.filter((x) => x.type === 'patent').length}</td>
              <td className={`${td} tabular`}>{e.obligations ? usdShort(e.obligations.total.reduce((s, v) => s + v, 0)) : <span className="text-muted">not in build</span>}</td></tr>
          })}
        </Table>
        <p className="mt-2 text-[12px]"><Link className="text-accent-ink hover:underline" to="/explore?type=org&cohort=neo_prime,scaled_entrant&sort=techs">Investigate these organizations in the explorer →</Link></p>
      </Panel>
    </div>
  )
}

// --------------------------------------------------------------------------------------------- unlinked inventors
function UnlinkedInventors({ o, r }: { o: Ontology; r: ResearchReport }) {
  const [ev, setEv] = useState<string>('unresolved')
  const [q, setQ] = useState('')
  const inv = r.pilot.pathways.inventors
  const counts = useMemo(() => { const m: Record<string, number> = {}; inv.forEach((x) => { m[x.evidence] = (m[x.evidence] ?? 0) + 1 }); return m }, [inv])
  const rows = inv.filter((x) => (!ev || x.evidence === ev) && (!q || x.inventor.toLowerCase().includes(q.toLowerCase())))
  const patentsOf = (name: string) => rels(o, orgId(name), 'out', 'holds').map((x) => o.byId.get(x.o)!).filter((p) => p && rels(o, p.id, 'out', 'tagged').some((t) => o.byId.get(t.o)?.area === 'directed_energy'))
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 border-l border-t border-line md:grid-cols-4">{(['direct_confirmed', 'indirect_confirmed', 'knowledge_signal', 'unresolved'] as const).map((k) => (
        <button key={k} onClick={() => setEv(ev === k ? '' : k)} className={`border-b border-r border-line px-3 py-2 text-left ${ev === k ? 'bg-info-bg' : 'bg-surface hover:bg-surface-2'}`}>
          <div className="eyebrow">{PILOT_LABEL[k]}</div><div className="text-[22px] font-semibold tabular text-ink">{counts[k] ?? 0}</div><div className="text-[11px] text-ink-2">smaller inventors · click to filter</div></button>))}</div>
      <Panel title={`Inventors${ev ? `: ${PILOT_LABEL[ev].toLowerCase()}` : ''} (${rows.length})`} note={`Pilot market: ${r.pilot.patents.name}. Definition: ${r.pilot.patents.definition}.`}
        actions={<input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filter by name" className="border border-line bg-surface px-2 py-0.5 text-[12px]" />}>
        <Table head={['Inventor', 'Cohort', 'Market patents', 'Classification', 'Evidence examined', 'Patent records']} minWidth={980}>
          {rows.map((x) => {
            const pats = patentsOf(x.inventor)
            return (
              <tr key={x.inventor}><td className={td}><OrgName o={o} name={x.inventor} /></td><td className={`${td} text-[11.5px] text-ink-2`}>{r.cohort_labels[x.cohort as Cohort] ?? x.cohort}</td>
                <td className={`${td} tabular`}>{x.market_patents}</td>
                <td className={td}><LevelBadge o={o} level={x.evidence.endsWith('confirmed') ? 'confirmed' : x.evidence === 'knowledge_signal' ? 'potential' : 'unobservable'} /></td>
                <td className={`${td} text-[11.5px] text-ink-2`}>{[
                  x.direct_awards.length ? `${x.direct_awards.length} market award(s)/OT(s) as prime (${[...new Set(x.direct_awards.map((d) => d.stage))].join(', ')})` : 'no prime award or OT in the market',
                  x.acquired_by ? `acquired by ${x.acquired_by.acquirer} (${x.acquired_by.effective})${x.acquired_by.acquirer_market_awards ? '' : '; acquirer holds no market award'}` : null,
                  x.subcontracts.length ? `reported subcontractor to ${[...new Set(x.subcontracts.map((s) => s.prime))].join(', ')}` : 'no reported subaward',
                  x.cited_by_producers.length ? `patents cited by ${x.cited_by_producers.map((c) => c.citing).join(', ')}` : null,
                ].filter(Boolean).join(' · ')}</td>
                <td className={`${td} text-[11.5px]`}>{pats.length ? pats.slice(0, 2).map((p) => <div key={p.id}><EntityLink e={p} chip={false} /></div>) : <span className="text-muted">not in graph</span>}</td>
              </tr>)
          })}
        </Table>
      </Panel>
      <Panel title="How to read “no observable link”">
        <ul className="list-disc space-y-1 pl-5 text-[12.5px] text-ink-2">
          <li>Checked: prime awards and OTs in the market (USAspending, FPDS), subawards reported by the market's primes (FSRS), sourced acquisitions, citations by market awardees.</li>
          <li>Not observable: licensing, unreported subcontracts, work performed under consortium-managed OTs, classified programs, awards outside the market definition.</li>
          <li>So the 43 are organizations without a <em>public</em> route to this market's buyers, not organizations without government business.</li>
        </ul>
      </Panel>
    </div>
  )
}

// --------------------------------------------------------------------------------------------- technology mix
function TechMixFinding({ o, r }: { o: Ontology; r: ResearchReport }) {
  const m = r.tech_mix
  if (!m) return <NotObserved>Not in this report snapshot.</NotObserved>
  return (
    <Panel title="Area by area" note={m.method}>
      <Table head={['Technology area', 'Share of inventions', 'Share of contract $', 'Momentum', 'Invention HHI', 'Contract HHI', 'Non-prime share of $', 'Decentralizing signals']} minWidth={1000}>
        {m.areas.map((a) => { const c = a.concentration
          return <tr key={a.area} className={a.sufficient ? '' : 'opacity-60'}><td className={td}><IdLink o={o} id={`tech:area.${a.area}`} chip={false} /></td>
            <td className={`${td} tabular`}>{a.patents.share.early.toFixed(1)} → {a.patents.share.late.toFixed(1)}%</td><td className={`${td} tabular`}>{a.dollars.share.early.toFixed(1)} → {a.dollars.share.late.toFixed(1)}%</td>
            <td className={`${td} text-[11.5px]`}>{a.sufficient ? a.kind : 'too few records'}</td>
            <td className={`${td} tabular`}>{Math.round(c.early.patent_hhi)} → {Math.round(c.late.patent_hhi)}</td><td className={`${td} tabular`}>{Math.round(c.early.contract_hhi)} → {Math.round(c.late.contract_hhi)}</td>
            <td className={`${td} tabular`}>{c.early.non_prime_dollar_share ?? '–'} → {c.late.non_prime_dollar_share ?? '–'}%</td><td className={`${td} text-[11.5px] text-ink-2`}>{a.decentralizing.join(', ') || '–'}</td></tr> })}
      </Table>
    </Panel>
  )
}

// --------------------------------------------------------------------------------------------- gap
const PATTERN: Record<string, string> = { A: 'Concentrated on both sides', B: 'Distributed invention, concentrated buying', C: 'Concentrated invention, distributed buying', D: 'Distributed on both sides' }
export function GapFinding({ o, r }: { o: Ontology; r: ResearchReport }) {
  const [pat, setPat] = useState('')
  const basis = (a: ResearchReport['gap']['areas'][number]) => (a.procurement_basis === 'production' ? a.procurement.production : a.procurement.all)
  const areas = r.gap.areas.filter((a) => !pat || a.pattern === pat).sort((a, b) => basis(b).dollars - basis(a).dollars)
  return (
    <Panel title="Invention vs procurement participation, by technology area" note={r.gap.coverage.note}
      actions={<select value={pat} onChange={(e) => setPat(e.target.value)} className="border border-line bg-surface px-1.5 py-0.5 text-[12px]"><option value="">All patterns</option>{Object.entries(PATTERN).map(([k, v]) => <option key={k} value={k}>{k} · {v}</option>)}</select>}>
      <Table head={['Area', 'Inventions', 'Invention HHI', 'Primes: inventions', 'Obligations', 'Obligation HHI', 'Primes: R&D $', 'Primes: production $', 'Pattern', 'Largest recipients']} minWidth={1100}>
        {areas.map((a) => (
          <tr key={a.area} className={a.sufficient ? '' : 'opacity-60'}><td className={td}><IdLink o={o} id={`tech:area.${a.area}`} chip={false} /></td>
            <td className={`${td} tabular`}>{int(a.patents.inventions)}</td><td className={`${td} tabular`}>{Math.round(a.patents.hhi)}</td><td className={`${td} tabular`}>{a.patents.cohort_share.traditional}%</td>
            <td className={`${td} tabular`}>{usdShort(basis(a).dollars)}</td><td className={`${td} tabular`}>{Math.round(basis(a).hhi)}</td>
            <td className={`${td} tabular`}>{a.procurement.rd.contracts ? `${a.procurement.rd.cohort_share.traditional}%` : '–'}</td>
            <td className={`${td} tabular font-semibold`}>{a.procurement.production.contracts ? `${a.procurement.production.cohort_share.traditional}%` : '–'}</td>
            <td className={`${td} text-[11.5px]`}>{a.pattern ? `${a.pattern} · ${PATTERN[a.pattern]}` : 'too few records'}</td>
            <td className={`${td} text-[11.5px]`}>{basis(a).top.slice(0, 2).map((t) => <div key={t.group}><OrgName o={o} name={t.group} /> {t.share}%</div>)}</td></tr>))}
      </Table>
    </Panel>
  )
}

// --------------------------------------------------------------------------------------------- citations
function CitationValidation({ o, r }: { o: Ontology; r: ResearchReport }) {
  const cites = o.relations.filter((x) => x.p === 'cited_by')
  const flows = (r as unknown as { citation_flows?: { years: { year: number; citations: number; prime_share: number; prime_share_applicant: number | null; prime_share_examiner: number | null }[]; note: string } }).citation_flows
  const v = r.pilot.validation
  return (
    <div className="space-y-4">
      {v && <Panel title="Validation test"><p className="text-[13px]">{v.verified_by_independent_link} of {v.candidate_relationships} citation-based candidates corroborated.
        {' '}{v.caci_sa_photonics_test.reading}</p></Panel>}
      <Panel title="Citation signals in the graph" note="Shown as potential relationships only">
        <Table head={['Cited inventor', 'Citing awardee', 'Citations', 'Evidence']}>{cites.map((x, i) => (
          <tr key={i}><td className={td}><IdLink o={o} id={x.s} chip={false} /></td><td className={td}><IdLink o={o} id={x.o} chip={false} /></td><td className={`${td} tabular`}>{String(x.a?.citations ?? '')}</td><td className={td}><LevelBadge level={x.l} o={o} /></td></tr>))}</Table>
      </Panel>
      {flows && <Panel title="Primes' share of citations to smaller firms' defense patents, by year" note={flows.note}>
        <Table head={['Year', 'Citations', 'Primes share', 'Applicant-added', 'Examiner-added']}>{flows.years.map((y) => (
          <tr key={y.year}><td className={`${td} tabular`}>{y.year}</td><td className={`${td} tabular`}>{int(y.citations)}</td><td className={`${td} tabular`}>{y.prime_share}%</td>
            <td className={`${td} tabular`}>{y.prime_share_applicant ?? '–'}%</td><td className={`${td} tabular`}>{y.prime_share_examiner ?? '–'}%</td></tr>))}</Table></Panel>}
    </div>
  )
}

// --------------------------------------------------------------------------------------------- association
function Association({ r }: { r: ResearchReport }) {
  const a = r.association
  if (!a) return <NotObserved>Not in this report snapshot.</NotObserved>
  const block = (k: 'all' | 'rd', title: ReactNode) => (
    <Panel title={title} note={`Inventions ${a[k].early_window.join('-')}; obligations FY${a[k].later_fiscal_years.join('-')}; Spearman ${a[k].spearman_patents_vs_later_obligations_excluding_primes} (non-primes)`}>
      <Table head={['Defense-core inventions held', 'Organizations', 'Share later among top 1,000 recipients']} minWidth={420}>
        {a[k].by_portfolio_size_excluding_primes.map((b) => <tr key={b.patents}><td className={td}>{b.patents}</td><td className={`${td} tabular`}>{int(b.organizations)}</td><td className={`${td} tabular`}>{b.share_with_obligations}%</td></tr>)}
      </Table></Panel>)
  return <div className="grid gap-4 lg:grid-cols-2">{block('all', 'All contract obligations')}{block('rd', 'R&D obligations')}
    <div className="lg:col-span-2"><Link className="text-[12px] text-accent-ink hover:underline" to="/explore?type=org&has=ip_only&sort=patents">Organizations with patent records but no procurement records in the graph →</Link></div></div>
}

export function FindingsIndex() {
  return (
    <WithOntology>{(o) => (
      <div className="space-y-3">
        <Crumbs items={[['Home', '/'], ['Research', '/research'], ['Findings']]} />
        <h1 className="text-[20px] font-semibold tracking-tight">Research findings</h1>
        <Table head={['Finding', 'Value', 'Period', 'Denominator', '']} minWidth={900}>
          {o.findings.map((f) => <tr key={f.id}><td className={td}><Link to={`/findings/${f.id}`} className="font-medium text-ink hover:text-accent-ink hover:underline">{f.title}</Link><div className="text-[11.5px] text-ink-2">{f.statement}</div></td>
            <td className={`${td} whitespace-nowrap`}><FindingValue f={f} /></td><td className={`${td} text-[11.5px] text-ink-2`}>{f.period}</td><td className={`${td} text-[11.5px] text-ink-2`}>{f.denominator}</td>
            <td className={td}><Link to={`/findings/${f.id}`} className="whitespace-nowrap text-[12px] text-accent-ink">Investigate →</Link></td></tr>)}
        </Table>
      </div>)}</WithOntology>
  )
}
