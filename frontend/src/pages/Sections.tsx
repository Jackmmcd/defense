// Section environments: Technologies, Organizations, Procurement, Patents, Agencies, Priorities. Each is an entry
// into the same graph, with links into the explorer and entity pages rather than a separate dashboard.
import { HowDoDBuys } from '../components/Trends'
import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { ChartOrTable, TrendLine } from '../components/charts'
import { CohortTag, Crumbs, EntityLink, Figures, IdLink, NotObserved, Panel, Table, WithOntology, td } from '../components/entity'
import { int, usdShort } from '../components/format'
import { ErrorBox, Loading } from '../components/ui'
import { useAsync } from '../hooks/useAsync'
import { useQueryState } from '../hooks/useQueryState'
import { PILOT_LABEL, recordsOf, rels, search, type Entity, type Ontology } from '../services/ontology'
import { researchApi, type ResearchReport } from '../services/research'
import { GapFinding, ProcurementConcentration } from './Finding'
import { NeoMoneySection, PrioritiesSection } from './ResearchPriorities'

const pc = (v: number | null | undefined) => (v == null ? '–' : `${v > 0 ? '+' : ''}${Math.round(v)}%`)
const PATTERN: Record<string, string> = { A: 'Concentrated both', B: 'Distributed invention, concentrated buying', C: 'Concentrated invention, distributed buying', D: 'Distributed both' }

function Head({ title, sub, crumbs }: { title: string; sub: string; crumbs: [string, string?][] }) {
  return <div><Crumbs items={crumbs} /><h1 className="text-[20px] font-semibold tracking-tight text-ink">{title}</h1><p className="mt-0.5 max-w-3xl text-[12.5px] text-ink-2">{sub}</p></div>
}

// ------------------------------------------------------------------------------------------------ technologies
export function Technologies() {
  return <WithOntology>{(o) => <TechnologiesView o={o} />}</WithOntology>
}
function TechnologiesView({ o }: { o: Ontology }) {
  const { state, set } = useQueryState()
  const areas = (o.byType.get('technology') ?? []).filter((t) => t.level === 'area').sort((a, b) => (b.gap?.patents.inventions ?? 0) - (a.gap?.patents.inventions ?? 0))
  const w = o.windows.specifics
  const view = state.view ?? 'areas'
  const specifics = (o.byType.get('technology') ?? []).filter((t) => t.level === 'specific')
  const sortKey = state.sort ?? 'value_recent'
  const sorted = [...specifics].sort((a, b) => Number((b.summary as unknown as Record<string, number>)?.[sortKey] ?? -1e18) - Number((a.summary as unknown as Record<string, number>)?.[sortKey] ?? -1e18))
  return (
    <div className="space-y-4">
      <Head crumbs={[['Home', '/'], ['Technologies']]} title="Technologies"
        sub={`The 14 critical and emerging technology areas of the NSSTS (Aug 2026) and ${specifics.length} specific technologies inside them, read on both sides: defense-core patent applications (invention) and DoD contract announcements (procurement).`} />
      <div className="flex gap-1 text-[12px]">{[['areas', 'Technology areas'], ['specific', 'Specific technologies']].map(([k, l]) => (
        <button key={k} onClick={() => set({ view: k })} className={`border px-2.5 py-1 ${view === k ? 'border-accent bg-info-bg text-ink' : 'border-line bg-surface text-ink-2'}`}>{l}</button>))}</div>
      {view === 'areas' ? (
        <Panel title="Technology areas" note="Inventions and obligations from the gap analysis; momentum from the technology-mix comparison" pad={false}>
          <Table head={['Area', 'Group', 'Inventions', 'Invention HHI', 'Obligations', 'Obligation HHI', 'Primes: inventions → production $', 'Gap pattern', 'Mix momentum', 'Specifics']} minWidth={1100}>
            {areas.map((a) => (
              <tr key={a.id}><td className={td}><EntityLink e={a} chip={false} className="font-medium" /></td><td className={`${td} text-[11.5px] text-ink-2`}>{a.group}</td>
                <td className={`${td} tabular`}>{int(a.gap?.patents.inventions)}</td><td className={`${td} tabular`}>{a.gap ? Math.round(a.gap.patents.hhi) : '–'}</td>
                <td className={`${td} tabular`}>{usdShort(a.gap?.procurement.all?.dollars)}</td><td className={`${td} tabular`}>{a.gap ? Math.round(a.gap.procurement.all.hhi) : '–'}</td>
                <td className={`${td} tabular`}>{a.gap ? `${a.gap.patents.cohort_share.traditional}% → ${a.gap.procurement.production?.contracts ? `${a.gap.procurement.production.cohort_share.traditional}%` : '–'}` : '–'}</td>
                <td className={`${td} text-[11.5px]`}>{a.gap?.pattern ? <Link to={`/explore?type=technology&pattern=${a.gap.pattern}`} className="hover:underline">{a.gap.pattern} · {PATTERN[a.gap.pattern]}</Link> : <span className="text-muted">too few records</span>}</td>
                <td className={`${td} text-[11.5px]`}>{a.mix?.sufficient ? a.mix.kind : '–'}</td>
                <td className={`${td} tabular`}><Link className="text-accent-ink hover:underline" to={`/explore?type=technology&tech=${a.id}`}>{rels(o, a.id, 'in', 'part_of').length}</Link></td></tr>))}
          </Table></Panel>
      ) : (
        <Panel title="Specific technologies" note={w ? `Contracts ${w.contract_prior.join('–')} → ${w.contract_recent.join('–')}; patent applications ${w.patent_prior.join('–')} → ${w.patent_recent.join('–')}. Announced values are ceilings.` : ''} pad={false}
          actions={<select value={sortKey} onChange={(e) => set({ sort: e.target.value })} className="border border-line bg-surface px-1.5 py-0.5 text-[12px]">
            <option value="value_recent">Sort: announced $</option><option value="value_growth">Value growth</option><option value="patent_surge">Patent surge</option><option value="new_entrants">New entrants</option><option value="patents_recent">Patent applications</option></select>}>
          <Table head={['Technology', 'Area', 'Announced $', 'Growth', 'Awards', 'Patent apps', 'Surge', 'Organizations', 'New entrants', 'New entrants’ $ share']} minWidth={1050}>
            {sorted.map((t) => { const s = t.summary!
              return <tr key={t.id}><td className={td}><EntityLink e={t} chip={false} className="font-medium" /></td><td className={`${td} text-[11.5px] text-ink-2`}><IdLink o={o} id={`tech:area.${t.area}`} chip={false} /></td>
                <td className={`${td} tabular`}>{usdShort(s.value_recent)}</td><td className={`${td} tabular`}>{pc(s.value_growth)}</td><td className={`${td} tabular`}>{int(s.awards_recent)}</td>
                <td className={`${td} tabular`}>{int(s.patents_recent)}</td><td className={`${td} tabular`}>{pc(s.patent_surge)}</td><td className={`${td} tabular`}>{int(s.companies)}</td>
                <td className={`${td} tabular`}><Link className="text-accent-ink hover:underline" to={`/explore?type=org&tech=${t.id}&new=1`}>{int(s.new_entrants)}</Link></td>
                <td className={`${td} tabular`}>{s.new_entrant_value_share == null ? '–' : `${Math.round(s.new_entrant_value_share)}%`}</td></tr> })}
          </Table></Panel>)}
    </div>
  )
}

// ------------------------------------------------------------------------------------------------ organizations
export function Organizations() {
  return <WithOntology>{(o) => <OrganizationsView o={o} />}</WithOntology>
}
function OrganizationsView({ o }: { o: Ontology }) {
  const { state, set } = useQueryState()
  const cohort = state.cohort ?? ''
  const q = state.q ?? ''
  const [limit, setLimit] = useState(100)
  const rows = useMemo(() => {
    let pool = o.byType.get('org') ?? []
    if (q) { const ids = new Set(search(o, q, ['org'], 5000).map((h) => h.e.id)); pool = pool.filter((e) => ids.has(e.id)) }
    return pool.filter((e) => !cohort || e.cohort === cohort).map((e) => {
      const recs = recordsOf(o, e.id)
      return { e, techs: rels(o, e.id, 'out', 'active_in').length, con: recs.filter((x) => x.e.type !== 'patent').length, pat: recs.filter((x) => x.e.type === 'patent').length }
    }).sort((a, b) => b.e.degree - a.e.degree)
  }, [o, cohort, q])
  const counts = new Map<string, number>(); (o.byType.get('org') ?? []).forEach((e) => counts.set(e.cohort ?? 'other', (counts.get(e.cohort ?? 'other') ?? 0) + 1))
  return (
    <div className="space-y-4">
      <Head crumbs={[['Home', '/'], ['Organizations']]} title="Organizations"
        sub="Companies, universities, laboratories and government owners, resolved with the research's grouping rules. Each has a profile with technology exposure, patents, procurement, customers, related organizations and evidence." />
      <div className="flex flex-wrap items-center gap-1 text-[12px]">
        <input key={q} defaultValue={q} placeholder="Filter by name or alias" onKeyDown={(e) => { if (e.key === 'Enter') set({ q: (e.target as HTMLInputElement).value }) }}
          className="mr-2 w-64 border border-line bg-surface px-2 py-1" />
        {[['', 'All'], ...Object.entries(o.cohort_labels)].map(([k, l]) => (
          <button key={k} onClick={() => set({ cohort: k })} className={`border px-2 py-1 ${cohort === k ? 'border-accent bg-info-bg text-ink' : 'border-line bg-surface text-ink-2'}`}>{l} <span className="text-muted">{k ? counts.get(k) ?? 0 : (o.byType.get('org') ?? []).length}</span></button>))}
        <Link to={`/explore?type=org${cohort ? `&cohort=${cohort}` : ''}${q ? `&q=${encodeURIComponent(q)}` : ''}`} className="ml-auto text-accent-ink hover:underline">Filter further in the explorer →</Link>
      </div>
      <Panel title={`${int(rows.length)} organizations`} note="Ranked by number of relationships in the graph" pad={false}
        actions={<Link to="/companies" className="text-[12px] text-accent-ink hover:underline">Full contractor directory (all announced awards) →</Link>}>
        <Table head={['Organization', 'Classification', 'Technologies', 'Contracts + OTs', 'Patents', 'Pilot evidence', 'Relationships']} minWidth={860}>
          {rows.slice(0, limit).map((r) => (
            <tr key={r.e.id}><td className={td}><EntityLink e={r.e} chip={false} className="font-medium" /></td><td className={td}><CohortTag o={o} cohort={r.e.cohort} /></td>
              <td className={`${td} tabular`}>{int(r.techs)}</td><td className={`${td} tabular`}>{int(r.con)}</td><td className={`${td} tabular`}>{int(r.pat)}</td>
              <td className={`${td} text-[11.5px] text-ink-2`}>{r.e.pilot ? PILOT_LABEL[r.e.pilot.evidence] : ''}</td><td className={`${td} tabular`}>{int(r.e.degree)}</td></tr>))}
        </Table>
        {rows.length > limit && <button onClick={() => setLimit(limit + 200)} className="w-full border-t border-line py-1.5 text-[12px] text-accent-ink hover:bg-surface-2">Show more ({int(rows.length - limit)} remaining)</button>}
      </Panel>
    </div>
  )
}

// ------------------------------------------------------------------------------------------------ procurement
export function Procurement() {
  const rep = useAsync(() => researchApi.report(), [])
  return (
    <WithOntology>{(o) => (
      <div className="space-y-4">
        <Head crumbs={[['Home', '/'], ['Spending']]} title="Spending"
          sub="Who DoD pays, through which instruments, and how concentrated it is. Contract obligations come from USAspending (FPDS); Other Transactions from the FPDS feed; announced values from daily contract announcements. They are separate sources and are never added together." />
        <ProcFigures o={o} r={rep.data} />
        {o.trends && <HowDoDBuys t={o.trends} />}
        {rep.error ? <ErrorBox error={rep.error} /> : !rep.data ? <Loading what="Loading obligations" /> : <>
          <ProcurementConcentration o={o} r={rep.data} />
          <OtPanel r={rep.data} />
          <GapFinding o={o} r={rep.data} />
        </>}
        <Panel title="Buyers in the graph" note="Military branches and agencies with records or customers in this build">
          <Table head={['Buyer', 'Type', 'Records bought / owned', 'Organizations paid']} minWidth={520}>
            {[...(o.byType.get('branch') ?? []), ...(o.byType.get('agency') ?? [])].map((a) => ({ a, n: rels(o, a.id, 'in', ['buyer', 'owned_by']).length, c: rels(o, a.id, 'in', 'customer').length }))
              .sort((x, y) => y.n + y.c - x.n - x.c).slice(0, 15).map(({ a, n, c }) => (
                <tr key={a.id}><td className={td}><EntityLink e={a} /></td><td className={`${td} text-[11.5px] text-ink-2`}>{a.agency_type?.replace(/_/g, ' ')}</td><td className={`${td} tabular`}>{int(n)}</td><td className={`${td} tabular`}>{int(c)}</td></tr>))}
          </Table>
          {!o.sources.snapshot?.length && <p className="mt-2 text-[11.5px] text-muted">Buying agencies of contract records are attached when the graph is built from a static API export; patents owned by the military departments are shown now.</p>}
        </Panel>
        <NeoMoneySection letter="N" />
      </div>)}</WithOntology>
  )
}

function ProcFigures({ o, r }: { o: Ontology; r?: ResearchReport }) {
  const all = r?.procurement.scopes.all ?? []
  const last = all[all.length - 1]
  const proto = r?.procurement.ot.prototype ?? []
  const pl = proto[proto.length - 1]
  const f = (id: string) => o.findings.find((x) => x.id === id)
  return <Figures items={[
    { label: last ? `DoD contract obligations FY${String(last.fiscal_year).slice(2)}` : 'DoD obligations', value: last ? usdShort(last.total) : '…', note: 'provisional latest year' },
    { label: 'Traditional primes’ share', value: f('prime-contract-share')?.value?.late != null ? `${f('prime-contract-share')!.value!.late}%` : '–', note: f('prime-contract-share')?.period.replace(/ \(.*\)/, ''), to: '/findings/prime-contract-share' },
    { label: 'Top-10 share (latest FY)', value: last ? `${last.top10}%` : '–', note: last ? `HHI ${Math.round(last.hhi)}` : '' },
    { label: pl ? `Prototype OTs FY${String(pl.fiscal_year).slice(2)}` : 'Prototype OTs', value: pl ? usdShort(pl.total) : '–', note: pl ? `${pl.consortium_unresolved_share}% via consortia` : '' },
    { label: 'Newer firms’ prototype share', value: f('prototype-entrants')?.value?.late != null ? `${f('prototype-entrants')!.value!.late}%` : '–', to: '/findings/prototype-entrants' },
    { label: 'Contract records in graph', value: int(o.counts.entities.contract), to: '/explore?type=contract' },
  ]} />
}

function OtPanel({ r }: { r: ResearchReport }) {
  const kinds = Object.keys(r.procurement.ot)
  const years = [...new Set(kinds.flatMap((k) => r.procurement.ot[k].map((y) => y.fiscal_year)))].sort()
  const data = years.map((y) => ({ x: `FY${String(y).slice(2)}`, ...Object.fromEntries(kinds.map((k) => [k, r.procurement.ot[k].find((z) => z.fiscal_year === y)?.total ?? 0])) }))
  return (
    <Panel title="Other Transaction obligations by agreement type" note="FPDS; prototype vs production is the agreement type FPDS records">
      <ChartOrTable chart={<TrendLine measure="announced_value" height={200} series={kinds} data={data} />}
        table={<Table head={['FY', ...kinds]}>{data.map((d) => <tr key={d.x}><td className={td}>{d.x}</td>{kinds.map((k) => <td key={k} className={`${td} tabular`}>{usdShort((d as Record<string, number | string>)[k] as number)}</td>)}</tr>)}</Table>} />
      <Link to="/findings/prototype-entrants" className="mt-2 inline-block text-[12px] text-accent-ink hover:underline">Who receives prototype OT funding →</Link>
    </Panel>
  )
}

// ------------------------------------------------------------------------------------------------ patents
export function Patents() {
  const rep = useAsync(() => researchApi.report(), [])
  return <WithOntology>{(o) => <PatentsView o={o} r={rep.data} error={rep.error} />}</WithOntology>
}
function PatentsView({ o, r, error }: { o: Ontology; r?: ResearchReport; error?: string }) {
  const { state, set } = useQueryState()
  const [def, setDef] = useState('defense_core')
  const tech = state.tech ?? ''
  const pats = useMemo(() => {
    let ps = o.byType.get('patent') ?? []
    if (tech) ps = ps.filter((p) => o.facets.get(p.id)!.techs.has(tech))
    if (state.q) { const ids = new Set(search(o, state.q, ['patent'], 5000).map((h) => h.e.id)); ps = ps.filter((p) => ids.has(p.id)) }
    return [...ps].sort((a, b) => (b.year ?? 0) - (a.year ?? 0))
  }, [o, tech, state.q])
  const ys = r?.invention.definitions[def]?.years ?? []
  const areas = (o.byType.get('technology') ?? []).filter((t) => t.level === 'area')
  return (
    <div className="space-y-4">
      <Head crumbs={[['Home', '/'], ['Patents']]} title="Patents"
        sub="Defense invention from USPTO publications: distinct inventions (an application and its grant count once) by filing year, who owns them, and the patent records behind the technology views." />
      {error && <ErrorBox error={error} />}
      {r && <Panel title="Defense inventions by filing year and owner type" note="Recent filing years are incomplete (18-month publication delay); owners unknown for a quarter to a third of recent inventions"
        actions={<select value={def} onChange={(e) => setDef(e.target.value)} className="border border-line bg-surface px-1.5 py-0.5 text-[12px]">{Object.keys(r.invention.definitions).map((d) => <option key={d} value={d}>{d.replace(/_/g, ' ')} ({int(r.invention.definitions[d].total)})</option>)}</select>}>
        <ChartOrTable chart={<TrendLine measure="percent" height={200} series={['Traditional primes', 'Universities', 'Government', 'Other']}
          data={ys.map((y) => ({ x: String(y.year), 'Traditional primes': y.cohort_share.traditional, Universities: y.cohort_share.university, Government: y.cohort_share.government, Other: y.cohort_share.other }))} />}
          table={<Table head={['Year', 'Inventions', 'Owner unknown', 'Organizations', 'HHI', 'Top 10']}>{ys.map((y) => <tr key={y.year}><td className={td}>{y.year}</td><td className={`${td} tabular`}>{int(y.inventions_total)}</td><td className={`${td} tabular`}>{int(y.owner_unknown)}</td><td className={`${td} tabular`}>{int(y.organizations)}</td><td className={`${td} tabular`}>{Math.round(y.hhi)}</td><td className={`${td} tabular`}>{y.top10}%</td></tr>)}</Table>} />
        <Link to="/findings/inventor-concentration" className="mt-2 inline-block text-[12px] text-accent-ink hover:underline">Investigate inventor concentration →</Link>
      </Panel>}
      <Panel title={`Patent records (${int(pats.length)})`} note="The defense-core applications behind the specific-technology views (up to 10 per organization and technology). Owner as printed; technology by keyword rule." pad={false}
        actions={<div className="flex gap-1">
          <select value={tech} onChange={(e) => set({ tech: e.target.value })} className="border border-line bg-surface px-1.5 py-0.5 text-[12px]"><option value="">All areas</option>{areas.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</select>
          <input key={state.q} defaultValue={state.q ?? ''} placeholder="Title or owner" onKeyDown={(e) => { if (e.key === 'Enter') set({ q: (e.target as HTMLInputElement).value }) }} className="border border-line bg-surface px-2 py-0.5 text-[12px]" /></div>}>
        <Table head={['Year', 'Title', 'Owner', 'Technologies', 'Priorities']} minWidth={900}>
          {pats.slice(0, 150).map((p) => <PatentRow key={p.id} o={o} p={p} />)}
        </Table>
        {pats.length > 150 && <Link to={`/explore?type=patent${tech ? `&tech=${tech}` : ''}`} className="block border-t border-line py-1.5 text-center text-[12px] text-accent-ink hover:bg-surface-2">All {int(pats.length)} in the explorer →</Link>}
        {pats.length === 0 && <div className="p-3"><NotObserved>No patent records match.</NotObserved></div>}
      </Panel>
    </div>
  )
}
function PatentRow({ o, p }: { o: Ontology; p: Entity }) {
  return <tr><td className={`${td} tabular`}>{p.year}</td><td className={`${td} max-w-[420px]`}><EntityLink e={p} chip={false} /></td>
    <td className={`${td} text-[12px]`}>{rels(o, p.id, 'in', 'holds').map((r) => <div key={r.s}><IdLink o={o} id={r.s} chip={false} /></div>)}</td>
    <td className={`${td} text-[11.5px] text-ink-2`}>{rels(o, p.id, 'out', 'tagged').map((r) => o.byId.get(r.o)?.name).join(', ')}</td>
    <td className={`${td} text-[11.5px] text-ink-2`}>{rels(o, p.id, 'out', 'serves').map((r) => o.byId.get(r.o)?.name).join(', ')}</td></tr>
}

// ------------------------------------------------------------------------------------------------ agencies & priorities
export function Agencies() {
  return (
    <WithOntology>{(o) => (
      <div className="space-y-4">
        <Head crumbs={[['Home', '/'], ['Agencies']]} title="Agencies and military branches" sub="DoD components (config/agencies.yaml) as buyers, owners of government patents and customers of the organizations in the graph." />
        {(['branch', 'agency'] as const).map((t) => (
          <Panel key={t} title={t === 'branch' ? 'Military branches' : 'Defense agencies, field activities and commands'} pad={false}>
            <Table head={['Name', 'Abbr.', 'Type', 'Parent', 'Records', 'Organizations paid']}>
              {(o.byType.get(t) ?? []).map((a) => <tr key={a.id}><td className={td}><EntityLink e={a} chip={false} /></td><td className={td}>{a.abbreviation}</td>
                <td className={`${td} text-[11.5px] text-ink-2`}>{a.agency_type?.replace(/_/g, ' ')}</td><td className={`${td} text-[12px]`}>{a.parent ?? ''}</td>
                <td className={`${td} tabular`}>{int(rels(o, a.id, 'in', ['buyer', 'owned_by']).length)}</td><td className={`${td} tabular`}>{int(rels(o, a.id, 'in', 'customer').length)}</td></tr>)}
            </Table></Panel>))}
      </div>)}</WithOntology>
  )
}

export function Priorities() {
  return (
    <WithOntology>{(o) => (
      <div className="space-y-4">
        <Head crumbs={[['Home', '/'], ['Priorities']]} title="National security priorities" sub="Missions named by the 2025 National Security Strategy and the 2026 NSSTS, matched to records by the same rules used in the research." />
        <Panel title="Priorities" pad={false}>
          <Table head={['Priority', 'Group', 'Definition', 'Records matched in graph']}>
            {(o.byType.get('priority') ?? []).map((p) => { const d = rels(o, p.id, 'out', 'defined_by')[0]
              return <tr key={p.id}><td className={td}><EntityLink e={p} chip={false} /></td><td className={`${td} text-[11.5px] text-ink-2`}>{p.group?.replace(/_/g, ' ')}</td>
                <td className={`${td} text-[12px]`}>{d ? <>same as area <IdLink o={o} id={d.o} chip={false} /></> : 'mission phrase rule'}</td><td className={`${td} tabular`}>{int(rels(o, p.id, 'in', 'serves').length)}</td></tr> })}
          </Table></Panel>
        <PrioritiesSection letter="P" />
      </div>)}</WithOntology>
  )
}
