// One page per entity, every entity type, shareable by URL (/organizations/:key, /technologies/:key, ...).
// Sections are tabs kept in ?tab= so a deep view can be linked. Every list is a set of relations with evidence.
import { useMemo, type ReactNode } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { ChartOrTable, ColumnChart } from '../components/charts'
import {
  CohortTag, Crumbs, EntityLink, Figures, IdLink, LevelBadge, NotObserved, Panel, RelationGroups, Table, TypeChip,
  WithOntology, relDetail, td,
} from '../components/entity'
import { date, int, usdShort } from '../components/format'
import { agenciesOfRecords, orgsOfRecords, peersOf, prioritiesOfRecords, recordsOfTech, specificsOf, stageOf, techsOfRecords, type Agg } from '../services/graphops'
import {
  LEVEL_ORDER, MECHANISMS, PILOT_LABEL, TYPE, hrefOf, idFromRoute, mechanism, recordsOf, rels, techsOf, yearOf,
  type EType, type Entity, type Level, type Ontology,
} from '../services/ontology'

export default function EntityRoute({ type }: { type: EType }) {
  const { key = '' } = useParams()
  return (
    <WithOntology>{(o) => {
      const id = idFromRoute(o, type, key)
      if (!id) return (
        <div className="mx-auto max-w-3xl">
          <Crumbs items={[['Overview', '/'], [TYPE[type].plural, listHref(type)], [key]]} />
          <NotObserved>“{key}” is not in the entity graph. Records outside the graph (most DoD awards and patents) are reachable from
            the <Link className="text-accent-ink hover:underline" to="/companies">contractor directory</Link> and company profiles.</NotObserved>
        </div>)
      return <EntityView o={o} e={o.byId.get(id)!} />
    }}</WithOntology>
  )
}

const listHref = (t: EType) => ({ org: '/organizations', technology: '/technologies', patent: '/patents', contract: '/procurement', ota: '/procurement',
  agency: '/agencies', branch: '/agencies', priority: '/priorities' }[t])

function EntityView({ o, e }: { o: Ontology; e: Entity }) {
  const [params, setParams] = useSearchParams()
  const tabs = TABS[e.type]
  const tab = tabs.find((t) => t[0] === params.get('tab'))?.[0] ?? tabs[0][0]
  const area = e.type === 'technology' && e.level === 'specific' ? o.byId.get(`tech:area.${e.area}`) : null
  return (
    <div className="space-y-4">
      <div>
        <Crumbs items={[['Overview', '/'], [TYPE[e.type].plural, listHref(e.type)], ...(area ? [[area.name, hrefOf(area.id)] as [string, string]] : []), [e.name]]} />
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="flex items-center gap-2"><TypeChip type={e.type} /><span className="eyebrow">{subtitle(o, e)}</span></div>
            <h1 className="mt-1 text-[22px] font-semibold leading-tight tracking-tight text-ink">{e.name}</h1>
          </div>
          <div className="flex flex-wrap gap-2 text-[12px]">
            {exploreLinks(e).map(([label, to]) => <Link key={to} to={to} className="border border-line bg-surface px-2.5 py-1 text-ink-2 hover:border-accent hover:text-ink">{label} →</Link>)}
          </div>
        </div>
      </div>
      {tabs.length > 1 && (
        <div className="flex flex-wrap gap-0 border-b border-line">
          {tabs.map(([k, label]) => (
            <button key={k} onClick={() => setParams((p) => { const n = new URLSearchParams(p); n.set('tab', k); return n }, { replace: true })}
              className={`-mb-px border-b-2 px-3 py-1.5 font-mono text-[11px] uppercase tracking-[0.08em] ${tab === k ? 'border-accent text-ink' : 'border-transparent text-muted hover:text-ink'}`}>{label}</button>))}
        </div>)}
      {e.type === 'org' && <OrgView o={o} e={e} tab={tab} />}
      {e.type === 'technology' && (e.level === 'area' ? <AreaView o={o} e={e} tab={tab} /> : <TechView o={o} e={e} tab={tab} />)}
      {(e.type === 'contract' || e.type === 'ota' || e.type === 'patent') && <RecordView o={o} e={e} />}
      {(e.type === 'agency' || e.type === 'branch') && <AgencyView o={o} e={e} />}
      {e.type === 'priority' && <PriorityView o={o} e={e} />}
      {tab === 'relationships' || tabs.length === 1 ? <Panel title="All relationships" note="Grouped by kind. Each row shows its evidence level; hover for the basis.">
        <RelationGroups o={o} id={e.id} limit={10} /></Panel> : null}
    </div>
  )
}

const TABS: Record<EType, [string, string][]> = {
  org: [['overview', 'Overview'], ['technology', 'Technology exposure'], ['patents', 'Patents'], ['procurement', 'Procurement'],
    ['customers', 'Government customers'], ['related', 'Related organizations'], ['evidence', 'Evidence'], ['relationships', 'All relationships']],
  technology: [['overview', 'Overview'], ['organizations', 'Organizations'], ['records', 'Records'], ['relationships', 'All relationships']],
  patent: [['overview', 'Overview']], contract: [['overview', 'Overview']], ota: [['overview', 'Overview']],
  agency: [['overview', 'Overview']], branch: [['overview', 'Overview']], priority: [['overview', 'Overview']],
}

function subtitle(o: Ontology, e: Entity): string {
  if (e.type === 'org') return [TYPE.org.label, o.cohort_labels[e.cohort ?? ''], e.neo?.segment].filter(Boolean).join(' · ')
  if (e.type === 'technology') return e.level === 'area' ? `Technology area · NSSTS ${e.group}` : `Specific technology · ${o.byId.get(`tech:area.${e.area}`)?.name ?? ''}`
  if (e.type === 'patent') return `Patent application US ${e.doc_id}${e.year ? ` · filed ${e.year}` : ''}`
  if (e.type === 'contract') return e.source === 'usaspending' ? 'Prime award (USAspending)' : 'Announced DoD contract'
  if (e.type === 'ota') return `Other Transaction agreement${e.stage ? ` · ${e.stage}` : ''}`
  if (e.type === 'priority') return `Strategic priority · ${(e.group ?? '').replace(/_/g, ' ')}`
  return `${TYPE[e.type].label} · ${(e.agency_type ?? '').replace(/_/g, ' ')}`
}

function exploreLinks(e: Entity): [string, string][] {
  if (e.type === 'technology') return [['Organizations in this technology', `/explore?type=org&tech=${encodeURIComponent(e.id)}`], ['Records', `/explore?type=contract&tech=${encodeURIComponent(e.id)}`]]
  if (e.type === 'priority') return [['Organizations serving this priority', `/explore?type=org&priority=${encodeURIComponent(e.id)}`]]
  if (e.type === 'agency' || e.type === 'branch') return [['Explore by this buyer', `/explore?type=contract&agency=${encodeURIComponent(e.id)}`]]
  if (e.type === 'org') return [['Open in explorer', `/explore?type=org&sel=${encodeURIComponent(e.id)}${e.cohort ? `&cohort=${e.cohort}` : ''}`]]
  return []
}

// ------------------------------------------------------------------------------------------------ shared lists
function AggList({ rows, value = false, empty, limit = 12, noun = 'records' }: { rows: Agg[]; value?: boolean; empty: ReactNode; limit?: number; noun?: string }) {
  if (!rows.length) return <NotObserved>{empty}</NotObserved>
  return (
    <ul className="divide-y divide-line border-y border-line">
      {rows.slice(0, limit).map((a) => (
        <li key={a.e.id} className="flex items-baseline gap-2 py-1.5 text-[12.5px]">
          <span className="min-w-0 flex-1"><EntityLink e={a.e} /></span>
          <span className="tabular text-ink-2">{int(a.n)} {a.n === 1 ? noun.replace(/s$/, "") : noun}{value && a.value ? ` · ${usdShort(a.value)}` : ''}</span>
          <LevelBadge level={a.level} />
        </li>))}
      {rows.length > limit && <li className="py-1 text-[11.5px] text-muted">and {rows.length - limit} more</li>}
    </ul>
  )
}

function RecordsTable({ o, recs, showOwner = true, limit = 50 }: { o: Ontology; recs: Entity[]; showOwner?: boolean; limit?: number }) {
  const rows = [...recs].sort((a, b) => (yearOf(b) ?? 0) - (yearOf(a) ?? 0) || Number(b.value ?? b.obligated ?? 0) - Number(a.value ?? a.obligated ?? 0))
  if (!rows.length) return <NotObserved>No records in the graph.</NotObserved>
  return (
    <>
      <Table head={['Date', 'Record', 'Kind', 'Value', ...(showOwner ? ['Organizations'] : []), 'Technologies']} minWidth={760}>
        {rows.slice(0, limit).map((r) => (
          <tr key={r.id}>
            <td className={`${td} whitespace-nowrap tabular text-ink-2`}>{r.date ? date(r.date) : yearOf(r) ?? '–'}</td>
            <td className={`${td} max-w-[420px]`}><EntityLink e={r} /></td>
            <td className={`${td} whitespace-nowrap text-[11.5px] text-ink-2`}>{MECHANISMS[mechanism(r)]}{stageOf(r) ? ` · ${stageOf(r)}` : ''}</td>
            <td className={`${td} tabular whitespace-nowrap`}>{r.type === 'patent' ? '–' : usdShort(r.value ?? r.obligated)}</td>
            {showOwner && <td className={`${td} text-[12px]`}>{orgsOfRecords(o, [r.id]).slice(0, 3).map((a) => <div key={a.e.id}><EntityLink e={a.e} chip={false} /></div>)}</td>}
            <td className={`${td} text-[11.5px] text-ink-2`}>{techsOf(o, r.id).map((t) => t.name).join(', ')}</td>
          </tr>))}
      </Table>
      {rows.length > limit && <p className="mt-1 text-[11.5px] text-muted">Showing {limit} of {rows.length}.</p>}
    </>
  )
}

// ------------------------------------------------------------------------------------------------ organization
/** Whole patent portfolio of a covered company (all filings), next to the graph's defense-core sample. */
function PortfolioPanel({ p }: { p: NonNullable<Entity['portfolio']> }) {
  const [y0] = p.years
  return (
    <Panel title="Patent portfolio, all filings" note={`US inventions filed ${p.years[0]}–${p.years[1]} with this organization among the owners (any patent class; an application and its grant count once). ${p.source === 'research_report' ? 'Research report portfolio.' : 'USPTO PatentsView, disambiguated owner names.'} Recent filing years are incomplete (18-month publication delay).`}>
      <Figures items={[
        { label: 'Inventions', value: int(p.inventions), note: p.first_filing_year ? `first filed ${p.first_filing_year}` : undefined },
        { label: 'Granted', value: int(p.granted) },
        { label: 'Defense-core', value: int(p.defense_core), note: p.defense_core_share != null ? `${p.defense_core_share.toFixed(1)}% of filings` : undefined },
        { label: 'DoD-funded', value: int(p.dod_funded) },
      ]} />
      {p.inventions > 0 && <div className="mt-3"><ColumnChart measure="award_count" series={['Inventions']} height={160}
        data={p.by_year.map((n, i) => ({ x: String(y0 + i), Inventions: n }))} /></div>}
      {(p.recent?.length ?? 0) > 0 && <ul className="mt-3 divide-y divide-line text-[12.5px]">{p.recent!.map((r) => (
        <li key={`${r.kind}${r.doc_id}`} className="flex items-baseline justify-between gap-3 py-1.5">
          <a className="text-accent-ink hover:underline" href={`https://patents.google.com/patent/US${r.doc_id}${r.kind === 'p' ? 'A1' : ''}`} target="_blank" rel="noreferrer">{r.title || `US ${r.doc_id}`}</a>
          <span className="shrink-0 text-[11px] text-muted">{r.year}{r.defense_core ? ' · defense-core' : ''}</span></li>))}</ul>}
      {(p.matched_names?.length ?? 0) > 0 && <p className="mt-2 text-[11.5px] text-muted">Owner names matched: {p.matched_names!.join('; ')}</p>}
    </Panel>)
}

function OrgView({ o, e, tab }: { o: Ontology; e: Entity; tab: string }) {
  const recs = useMemo(() => recordsOf(o, e.id), [o, e.id])
  const contracts = recs.filter((x) => x.e.type === 'contract').map((x) => x.e)
  const otas = recs.filter((x) => x.e.type === 'ota').map((x) => x.e)
  const patents = recs.filter((x) => x.e.type === 'patent').map((x) => x.e)
  const active = rels(o, e.id, 'out', 'active_in')
  const recIds = recs.map((x) => x.e.id)
  const customers = rels(o, e.id, 'out', 'customer')
  const buyers = agenciesOfRecords(o, [...contracts, ...otas].map((x) => x.id))

  if (tab === 'overview') return (
    <div className="space-y-4">
      <Figures items={[
        { label: 'Cohort', value: <span className="text-[14px]">{o.cohort_labels[e.cohort ?? ''] ?? '–'}</span> },
        { label: 'Technologies', value: int(active.length), note: 'with matched records', to: '?tab=technology' },
        { label: 'Contract records', value: int(contracts.length), note: 'in this graph', to: '?tab=procurement' },
        { label: 'OT agreements', value: int(otas.length), to: '?tab=procurement' },
        e.portfolio
          ? { label: 'Patents (all filings)', value: int(e.portfolio.inventions), note: `filed ${e.portfolio.years[0]}–${e.portfolio.years[1]} · ${int(e.portfolio.defense_core)} defense-core`, to: '?tab=patents' }
          : { label: 'Patent records', value: int(patents.length), note: 'defense-core, tech-matched', to: '?tab=patents' },
        { label: 'Relationships', value: int(e.degree), to: '?tab=relationships' },
      ]} />
      <div className="grid gap-4 lg:grid-cols-[3fr_2fr]">
        <Panel title="Technology exposure" note="Specific technologies where this organization's awards or patents match the technology rule">
          {active.length ? <TechExposure o={o} e={e} compact /> : <NotObserved>No technology-matched records in this build.</NotObserved>}
        </Panel>
        <div className="space-y-4">
          {e.pilot && <Panel title="Directed-energy pilot classification">
            <div className="flex items-center justify-between text-[13px]"><span>{PILOT_LABEL[e.pilot.evidence]}</span><span className="tabular text-ink-2">{e.pilot.market_patents} market patents</span></div>
            <p className="mt-1 text-[11.5px] text-muted">The strongest public evidence linking this inventor to the market's procurement.</p>
            <Link to="/findings/unlinked-inventors" className="mt-1 inline-block text-[12px] text-accent-ink hover:underline">See all 70 inventors and the classification rules →</Link>
          </Panel>}
          <Panel title="Full records" note="Totals beyond this graph live on the company record pages">
            {e.company_ids?.length ? <ul className="space-y-1 text-[12.5px]">{e.company_ids.map((cid) => <li key={cid}><Link className="text-accent-ink hover:underline" to={`/companies/${cid}`}>Company record #{cid}</Link>
              <span className="text-muted"> · all announced awards, OTs and patents</span></li>)}</ul>
              : <p className="text-[12px] text-muted">No company record id is linked to this organization (it appears in patent or research data only).</p>}
          </Panel>
          {e.obligations && <Panel title="DoD obligations by fiscal year" note={`Contracts and Other Transactions, by UEI${e.obligations.provisional_fy ? `; FY${e.obligations.provisional_fy} provisional` : ''}`}>
            <ColumnChart measure="announced_value" height={180} series={['Contracts', 'Other Transactions']}
              data={e.obligations.fiscal_years.map((y, i) => ({ x: `FY${String(y).slice(2)}`, Contracts: e.obligations!.contracts[i], 'Other Transactions': e.obligations!.ot[i] }))} />
          </Panel>}
          <Panel title="Key relationships"><RelationGroups o={o} id={e.id} preds={['acquired_by', 'subcontractor_to', 'cited_by', 'no_observable_link', 'customer']} limit={5}
            empty={<p className="text-[12px] text-muted">No corporate, subcontract or citation relationships recorded.</p>} /></Panel>
        </div>
      </div>
    </div>)

  if (tab === 'technology') return (
    <div className="space-y-4">
      <Panel title="Specific technologies" note="Counts are records matched by each technology's keyword rule; an award can match several technologies, so rows do not add up.">
        {active.length ? <TechExposure o={o} e={e} /> : <NotObserved>No technology-matched records.</NotObserved>}</Panel>
      <Panel title="Area-level standing" note="Among the five largest organizations of an area's inventions or obligations (research gap analysis)">
        <RelationGroups o={o} id={e.id} preds={['invents_in', 'paid_in']} dir="out" empty={<NotObserved>Not among the five largest of any area.</NotObserved>} /></Panel>
      <Panel title="Technology areas, from this organization's records"><AggList rows={techsOfRecords(o, recIds, 'area')} value empty="No tagged records." /></Panel>
    </div>)

  if (tab === 'patents') return (
    <div className="space-y-4">
      {e.portfolio && <PortfolioPanel p={e.portfolio} />}
      {!e.portfolio && (e.neo || e.cohort === 'traditional') && <NotObserved>This organization's whole patent portfolio is not in this build
        of the graph (the research report predates it). The records below are only its defense-core applications that match a technology
        rule, so few or none does not mean it holds few patents.{e.company_ids?.length ? ' The company record lists every granted patent it owns.' : ''}</NotObserved>}
      {patents.length > 0 && <Panel title="Patent records by filing year" note="Source records in this graph; not the full portfolio">
        <ColumnChart measure="award_count" series={['Patents']} height={160} data={byYear(patents).map(([y, n]) => ({ x: String(y), Patents: n }))} /></Panel>}
      <Panel title="Patent records" note="Defense-core applications matching a technology rule. Owner as printed on the USPTO publication (confirmed); technology by keyword rule (inferred)"><RecordsTable o={o} recs={patents} showOwner={false} /></Panel>
    </div>)

  if (tab === 'procurement') {
    const st = (x: Entity) => stageOf(x) ?? (x.type === 'contract' ? 'unspecified' : 'unknown')
    const stages = new Map<string, number>(); [...contracts, ...otas].forEach((x) => stages.set(st(x), (stages.get(st(x)) ?? 0) + 1))
    return (
      <div className="space-y-4">
        <Panel title="Prototype and production activity" note="Distinguishable only for OTs (FPDS agreement type) and USAspending research awards; announced contracts carry no stage">
          {stages.size ? <div className="flex flex-wrap gap-4 text-[13px]">{[...stages.entries()].map(([k, n]) => <span key={k}><span className="font-semibold tabular">{n}</span> <span className="text-ink-2">{k}</span></span>)}</div>
            : <NotObserved>No procurement records in this graph. Absence here is not absence of government business: the graph holds source records behind the research views only{e.company_ids?.length ? '; see the company record for all announced awards' : ''}.</NotObserved>}
        </Panel>
        <Panel title="Contracts and Other Transactions"><RecordsTable o={o} recs={[...contracts, ...otas]} showOwner={false} /></Panel>
      </div>)
  }

  if (tab === 'customers') return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Panel title="DoD customers (obligations)" note="USAspending + FPDS by UEI; available for the neo-prime cohort in an export-built graph">
        {customers.length ? <RelationGroups o={o} id={e.id} preds={['customer']} dir="out" /> : <NotObserved>Not in this build of the graph.</NotObserved>}</Panel>
      <Panel title="Buyers of its contract records" note="Agency heading of each announcement">
        <AggList rows={buyers} value empty="Buying agencies are attached when the graph is built from a static export (ontology-build --snapshot)." /></Panel>
    </div>)

  if (tab === 'related') {
    const peers = peersOf(o, e.id)
    return (
      <div className="grid gap-4 lg:grid-cols-2">
        <Panel title="Observed relationships" note="Acquisitions, reported subcontracts and citation signals, with their evidence level">
          <RelationGroups o={o} id={e.id} preds={['acquired_by', 'subcontractor_to', 'cited_by']} empty={<NotObserved>No acquisition, subcontract or citation relationships recorded.</NotObserved>} /></Panel>
        <Panel title="Active in the same technologies" note="Derived: organizations sharing two or more specific technologies. A comparison set, not a relationship.">
          {peers.length ? <ul className="divide-y divide-line border-y border-line">{peers.map((p) => <li key={p.e.id} className="py-1.5 text-[12.5px]">
            <EntityLink e={p.e} /> <CohortTag o={o} cohort={p.e.cohort} /><div className="text-[11.5px] text-muted">{p.shared.map((t) => t.name).join(', ')}</div></li>)}</ul>
            : <NotObserved>No organization shares two or more technologies with this one.</NotObserved>}</Panel>
      </div>)
  }

  if (tab === 'evidence') {
    const counts = new Map<Level, number>()
    ;[...(o.out.get(e.id) ?? []), ...(o.inn.get(e.id) ?? [])].forEach((r) => counts.set(r.l, (counts.get(r.l) ?? 0) + 1))
    const bases = new Set([...(o.out.get(e.id) ?? []), ...(o.inn.get(e.id) ?? [])].map((r) => r.b))
    return (
      <div className="grid gap-4 lg:grid-cols-2">
        <Panel title="Names resolved to this organization" note="Each printed name and the rule that grouped it. Nothing is merged on similarity.">
          <Table head={['Printed name', 'Rule', 'Seen in']} minWidth={420}>{(e.aliases ?? []).map((a) => (
            <tr key={a.name}><td className={td}>{a.name}</td><td className={`${td} font-mono text-[11px] text-ink-2`}>{a.rule}</td><td className={`${td} text-[11.5px] text-muted`}>{a.source}</td></tr>))}</Table>
          {e.neo && <p className="mt-2 text-[11.5px] text-muted">UEIs (config/neo_primes.yaml): {e.neo.ueis.join(', ')}</p>}
        </Panel>
        <div className="space-y-4">
          <Panel title="Evidence levels on this organization's relationships">
            <ul className="space-y-1 text-[12.5px]">{LEVEL_ORDER.filter((l) => counts.get(l)).map((l) => <li key={l} className="flex items-center justify-between"><LevelBadge level={l} o={o} /><span className="tabular">{counts.get(l)}</span></li>)}</ul></Panel>
          <Panel title="Evidence sources used"><ul className="space-y-1.5 text-[12px]">{[...bases].map((b) => <li key={b}><span className="font-medium text-ink">{o.basis[b]?.source}</span><span className="text-ink-2"> · {o.basis[b]?.text}</span></li>)}</ul></Panel>
        </div>
      </div>)
  }
  return null
}

/** Patents on a technology link: defense-core applications matched by the rule, then all filings matched by title. */
function PatentCell({ a }: { a: Record<string, unknown> }) {
  const all = a.patents_all as number | undefined
  return <>{int(a.patents as number)}{all != null && <span className="text-muted" title="All filings of the organization whose title matches the technology rule, any patent class"> / {int(all)}</span>}</>
}
const PATENT_HEAD = 'Patents (defense / all)'
const patentRank = (a: Record<string, unknown>) => Number(a.patents ?? 0) * 1e6 + Number(a.patents_all ?? 0)

function TechExposure({ o, e, compact = false }: { o: Ontology; e: Entity; compact?: boolean }) {
  const rows = rels(o, e.id, 'out', 'active_in').map((r) => ({ r, t: o.byId.get(r.o)!, a: r.a ?? {} }))
    .sort((x, y) => Number(y.a.value ?? 0) - Number(x.a.value ?? 0) || patentRank(y.a) - patentRank(x.a))
  return (
    <Table head={['Technology', 'Area', 'Awards', 'Announced $', PATENT_HEAD, 'First seen', ...(compact ? [] : ['Role'])]} minWidth={compact ? 560 : 760}>
      {rows.slice(0, compact ? 8 : undefined).map(({ r, t, a }) => (
        <tr key={t.id}>
          <td className={td}><EntityLink e={t} chip={false} />{a.new ? <span className="ml-1.5 border border-accent/60 px-1 font-mono text-[9.5px] text-accent-ink">NEW</span> : null}</td>
          <td className={`${td} text-[11.5px] text-ink-2`}>{o.byId.get(`tech:area.${t.area}`)?.name}</td>
          <td className={`${td} tabular`}>{int(a.awards as number)}</td>
          <td className={`${td} tabular`}>{a.value ? usdShort(a.value as number) : '–'}</td>
          <td className={`${td} tabular whitespace-nowrap`}><PatentCell a={a} /></td>
          <td className={`${td} tabular`}>{String(a.first_seen ?? '–')}</td>
          {!compact && <td className={`${td} text-[11px] text-muted`}>{((a.roles as string[]) ?? []).join(', ').replace(/_/g, ' ')} <span title={relDetail(r)} /></td>}
        </tr>))}
    </Table>
  )
}

function byYear(recs: Entity[]): [number, number][] {
  const m = new Map<number, number>(); recs.forEach((r) => { const y = yearOf(r); if (y) m.set(y, (m.get(y) ?? 0) + 1) })
  return [...m.entries()].sort((a, b) => a[0] - b[0])
}

// ------------------------------------------------------------------------------------------------ technology
function TechView({ o, e, tab }: { o: Ontology; e: Entity; tab: string }) {
  const s = e.summary
  const w = o.windows.specifics
  const recs = useMemo(() => recordsOfTech(o, e.id), [o, e.id])
  const actors = rels(o, e.id, 'in', 'active_in').map((r) => ({ r, org: o.byId.get(r.s)!, a: r.a ?? {} }))
  const span = (x?: [number, number]) => (x ? `${x[0]}–${String(x[1]).slice(2)}` : '')
  const g = (v: number | null | undefined) => (v == null ? 'n/a' : `${v > 0 ? '+' : ''}${Math.round(v)}%`)

  if (tab === 'overview') return (
    <div className="space-y-4">
      {e.syn && <p className="text-[12.5px] text-ink-2">Also: {e.syn}</p>}
      {s && <Figures items={[
        { label: `Announced $ ${span(w?.contract_recent)}`, value: usdShort(s.value_recent), note: `${g(s.value_growth)} vs ${span(w?.contract_prior)}` },
        { label: `Awards ${span(w?.contract_recent)}`, value: int(s.awards_recent), note: `${g(s.awards_growth)}` },
        { label: `Patent apps ${span(w?.patent_recent)}`, value: int(s.patents_recent), note: `${g(s.patent_surge)} vs ${span(w?.patent_prior)}` },
        { label: 'Organizations', value: int(s.companies), to: '?tab=organizations' },
        { label: `New since ${o.windows.new_since}`, value: int(s.new_entrants), note: 'organizations' },
        { label: 'New entrants’ $ share', value: s.new_entrant_value_share == null ? '–' : `${Math.round(s.new_entrant_value_share)}%` },
      ]} />}
      <div className="grid gap-4 lg:grid-cols-2">
        <Panel title="Procurement: announced value by year" note="Awards matched by the technology rule; announced values are ceilings, not spending">
          <ChartOrTable chart={<ColumnChart measure="announced_value" series={['Value']} height={200} data={(e.years_contract ?? []).map((r) => ({ x: String(r.y), Value: r.value }))} />}
            table={<YearRows rows={(e.years_contract ?? []).map((r) => [r.y, `${r.awards} award${r.awards === 1 ? "" : "s"}`, usdShort(r.value)])} />} /></Panel>
        <Panel title="Invention: defense-core patent applications by filing year" note={`Years after ${w?.patent_complete_through ?? ''} are incomplete (18-month publication delay)`}>
          <ChartOrTable chart={<ColumnChart measure="award_count" series={['Applications']} height={200} data={(e.years_patent ?? []).map((r) => ({ x: `${r.y}${r.complete ? '' : '*'}`, Applications: r.n }))} />}
            table={<YearRows rows={(e.years_patent ?? []).map((r) => [r.y, `${r.n}`, r.complete ? '' : 'incomplete'])} />} /></Panel>
      </div>
      <div className="grid gap-4 lg:grid-cols-3">
        <Panel title="Leading contract recipients" note="By announced value of matched awards"><ActorList o={o} rows={actors.filter((x) => x.a.awards).sort((a, b) => Number(b.a.value) - Number(a.a.value))} metric={(a) => `${usdShort(a.value as number)} · ${a.awards} award${Number(a.awards) === 1 ? "" : "s"}`} /></Panel>
        <Panel title="Leading inventors" note="By matched defense-core applications, then all filings whose title matches"><ActorList o={o} rows={actors.filter((x) => x.a.patents || x.a.patents_all).sort((a, b) => patentRank(b.a) - patentRank(a.a))} metric={(a) => `${a.patents} defense-core${a.patents_all != null ? ` · ${a.patents_all} all` : ''}`} /></Panel>
        <Panel title={`Emerging organizations (first seen ${o.windows.new_since}+)`} note="Not a traditional prime, government or university"><ActorList o={o} rows={actors.filter((x) => x.a.new)} metric={(a) => `first ${a.first_seen}`} /></Panel>
      </div>
      <div className="grid gap-4 lg:grid-cols-3">
        {s && <Panel title="Concentration: share of matched award value by cohort">
          <ul className="space-y-1 text-[12.5px]">{Object.entries(s.cohort_value_share).sort((a, b) => b[1] - a[1]).map(([c, v]) => <li key={c} className="flex items-center gap-2">
            <span className="w-40 truncate text-ink-2">{o.cohort_labels[c] ?? c}</span><span className="h-2 flex-1 bg-surface-2"><span className="block h-2 bg-[var(--s1)]" style={{ width: `${v}%` }} /></span><span className="w-12 text-right tabular">{v}%</span></li>)}</ul></Panel>}
        <Panel title="Government customers" note="Buying agencies of matched awards"><AggList rows={agenciesOfRecords(o, recs.map((r) => r.id))} value empty="Buying agencies are attached when the graph is built from a static export." /></Panel>
        <Panel title="Strategic priorities served" note="Mission rules on matched records, plus the area's defined priority"><PriorityAgg o={o} e={e} recIds={recs.map((r) => r.id)} /></Panel>
      </div>
    </div>)
  if (tab === 'organizations') return (
    <Panel title="Organizations active in this technology" note="From the technology's leaders, new entrants and inventors lists">
      <Table head={['Organization', 'Cohort', 'Awards', 'Announced $', PATENT_HEAD, 'First seen', 'Evidence']} minWidth={800}>
        {actors.sort((a, b) => Number(b.a.value ?? 0) - Number(a.a.value ?? 0) || patentRank(b.a) - patentRank(a.a)).map(({ r, org, a }) => (
          <tr key={org.id}><td className={td}><EntityLink e={org} chip={false} />{a.new ? <span className="ml-1.5 border border-accent/60 px-1 font-mono text-[9.5px] text-accent-ink">NEW</span> : null}</td>
            <td className={td}><CohortTag o={o} cohort={org.cohort} /></td><td className={`${td} tabular`}>{int(a.awards as number)}</td>
            <td className={`${td} tabular`}>{a.value ? usdShort(a.value as number) : '–'}</td><td className={`${td} tabular whitespace-nowrap`}><PatentCell a={a} /></td>
            <td className={`${td} tabular`}>{String(a.first_seen ?? '–')}</td><td className={td}><LevelBadge level={r.l} o={o} /></td></tr>))}
      </Table></Panel>)
  if (tab === 'records') return <Panel title="Matched records" note="Contract announcements and patent applications matched by the technology rule (source records; up to 10 per organization)"><RecordsTable o={o} recs={recs} limit={200} /></Panel>
  return null
}

function YearRows({ rows }: { rows: (string | number)[][] }) {
  return <table className="w-full text-[12px]"><tbody>{rows.map((r) => <tr key={String(r[0])} className="border-b border-line">{r.map((c, i) => <td key={i} className="px-2 py-1 tabular">{c}</td>)}</tr>)}</tbody></table>
}

function ActorList({ o, rows, metric }: { o: Ontology; rows: { org: Entity; a: Record<string, unknown> }[]; metric: (a: Record<string, unknown>) => string }) {
  if (!rows.length) return <NotObserved>None in this technology's lists.</NotObserved>
  return <ul className="divide-y divide-line border-y border-line">{rows.slice(0, 8).map(({ org, a }) => (
    <li key={org.id} className="flex items-baseline gap-2 py-1.5 text-[12.5px]"><span className="min-w-0 flex-1 truncate"><EntityLink e={org} chip={false} /> <CohortTag o={o} cohort={org.cohort} /></span>
      <span className="shrink-0 tabular text-[11.5px] text-ink-2">{metric(a)}</span></li>))}</ul>
}

function PriorityAgg({ o, e, recIds }: { o: Ontology; e: Entity; recIds: string[] }) {
  const defined = rels(o, `tech:area.${e.area}`, 'in', 'defined_by').map((r) => o.byId.get(r.s)!)
  const agg = prioritiesOfRecords(o, recIds)
  return (
    <div className="space-y-2">
      {defined.length > 0 && <div className="text-[12.5px]">{defined.map((p) => <div key={p.id}><EntityLink e={p} /> <span className="text-[11px] text-muted">defined as this area</span></div>)}</div>}
      <AggList rows={agg} empty="No matched record names a mission phrase." />
    </div>
  )
}

// ------------------------------------------------------------------------------------------------ area
const PATTERN: Record<string, string> = { A: 'Concentrated on both sides', B: 'Distributed invention, concentrated buying', C: 'Concentrated invention, distributed buying', D: 'Distributed on both sides' }

function AreaView({ o, e, tab }: { o: Ontology; e: Entity; tab: string }) {
  const specs = specificsOf(o, e.id)
  const recs = useMemo(() => recordsOfTech(o, e.id), [o, e.id])
  const gp = e.gap
  if (tab === 'overview') return (
    <div className="space-y-4">
      {gp && <Figures items={[
        { label: 'Defense-core inventions', value: int(gp.patents.inventions), note: `${int(gp.patents.owner_unknown)} owner unknown` },
        { label: 'Inventing organizations', value: int(gp.patents.organizations) },
        { label: 'Contract obligations', value: usdShort(gp.procurement.all?.dollars), note: `${int(gp.procurement.all?.contracts)} announced contracts` },
        { label: 'Paid organizations', value: int(gp.procurement.all?.organizations) },
        { label: 'Gap pattern', value: <span className="text-[13px]">{gp.pattern ? PATTERN[gp.pattern] : 'too few records'}</span>, to: '/findings/innovation-procurement-gap' },
        { label: 'Mix trend', value: <span className="text-[13px]">{e.mix?.kind ?? '–'}</span>, to: '/findings/decentralization-by-technology' },
      ]} />}
      {gp && <Panel title="Invention vs procurement in this area" note="Same technology rules on both sides. Share of each stage by cohort; HHI 0–10,000 (higher = more concentrated)">
        <Table head={['Stage', 'Organizations', 'HHI', 'Top 4', 'Traditional primes', 'Neo-primes + scaled', 'Universities', 'Government', 'Other', 'Largest']} minWidth={980}>
          {([['Inventions', gp.patents], ['All obligations', gp.procurement.all], ['R&D obligations', gp.procurement.rd], ['Production obligations', gp.procurement.production]] as const).filter(([, d]) => d).map(([label, d]) => (
            <tr key={label}><td className={`${td} font-medium`}>{label}</td><td className={`${td} tabular`}>{int(d.organizations)}</td><td className={`${td} tabular`}>{Math.round(d.hhi)}</td>
              <td className={`${td} tabular`}>{d.top4}%</td><td className={`${td} tabular`}>{d.cohort_share.traditional}%</td>
              <td className={`${td} tabular`}>{Math.round(((d.cohort_share.neo_prime ?? 0) + (d.cohort_share.scaled_entrant ?? 0)) * 10) / 10}%</td>
              <td className={`${td} tabular`}>{d.cohort_share.university}%</td><td className={`${td} tabular`}>{d.cohort_share.government}%</td><td className={`${td} tabular`}>{d.cohort_share.other}%</td>
              <td className={`${td} text-[11.5px]`}>{d.top.slice(0, 3).map((t) => { const id = `org:${t.group.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')}`; return <div key={t.group}>{o.byId.has(id) ? <IdLink o={o} id={id} chip={false} /> : t.group} <span className="text-muted">{t.share}%</span></div> })}</td></tr>))}
        </Table></Panel>}
      {e.mix && <Panel title="Share of the technology mix" note="This area's share of all area-tagged defense-core inventions and of contract dollars, early vs late period">
        <div className="flex flex-wrap gap-8 text-[13px]"><span>Inventions: <b className="tabular">{e.mix.patents.share.early.toFixed(1)}% → {e.mix.patents.share.late.toFixed(1)}%</b></span>
          <span>Contract dollars: <b className="tabular">{e.mix.dollars.share.early.toFixed(1)}% → {e.mix.dollars.share.late.toFixed(1)}%</b></span>
          <span className="text-ink-2">Decentralizing signals: {e.mix.decentralizing.join(', ') || 'none'}</span></div></Panel>}
      <Panel title="Specific technologies in this area">
        <Table head={['Technology', 'Announced $ (recent)', 'Value growth', 'Patent apps (recent)', 'Patent surge', 'New entrants']} minWidth={700}>
          {specs.sort((a, b) => (b.summary?.value_recent ?? 0) - (a.summary?.value_recent ?? 0)).map((t) => (
            <tr key={t.id}><td className={td}><EntityLink e={t} chip={false} /></td><td className={`${td} tabular`}>{usdShort(t.summary?.value_recent)}</td>
              <td className={`${td} tabular`}>{pctChg(t.summary?.value_growth)}</td><td className={`${td} tabular`}>{int(t.summary?.patents_recent)}</td>
              <td className={`${td} tabular`}>{pctChg(t.summary?.patent_surge)}</td><td className={`${td} tabular`}>{int(t.summary?.new_entrants)}</td></tr>))}
        </Table></Panel>
      <div className="grid gap-4 lg:grid-cols-2">
        <Panel title="Leading inventors and recipients" note="Five largest per stage (gap analysis)"><RelationGroups o={o} id={e.id} preds={['invents_in', 'paid_in']} dir="in" limit={6} /></Panel>
        <Panel title="Priorities and pilot evidence"><RelationGroups o={o} id={e.id} preds={['defined_by', 'no_observable_link']} dir="in" limit={6}
          empty={<p className="text-[12px] text-muted">No priority is defined by this area.</p>} />
          {e.area === 'directed_energy' && <Link to="/findings/unlinked-inventors" className="mt-2 inline-block text-[12px] text-accent-ink hover:underline">Investigate the directed-energy pilot →</Link>}</Panel>
      </div>
    </div>)
  if (tab === 'organizations') return (
    <Panel title="Organizations behind this area's records" note="Awardees and owners of matched records across the area's specific technologies">
      <AggList rows={orgsOfRecords(o, recs.map((r) => r.id))} value limit={60} empty="No records." /></Panel>)
  if (tab === 'records') return <Panel title="Matched records across the area"><RecordsTable o={o} recs={recs} limit={200} /></Panel>
  return null
}
const pctChg = (v: number | null | undefined) => (v == null ? '–' : `${v > 0 ? '+' : ''}${Math.round(v)}%`)

// ------------------------------------------------------------------------------------------------ records
function RecordView({ o, e }: { o: Ontology; e: Entity }) {
  const owners = orgsOfRecords(o, [e.id])
  const ext: [string, string][] = []
  if (e.type === 'patent') ext.push(['Google Patents', `https://patents.google.com/patent/US${e.doc_id}A1`])
  if (e.type === 'contract' && e.source === 'usaspending') ext.push(['USAspending.gov', `https://www.usaspending.gov/award/${e.record_id}`])
  if (e.type === 'ota' && e.fpds_url) ext.push(['FPDS', e.fpds_url])
  return (
    <div className="grid gap-4 lg:grid-cols-[3fr_2fr]">
      <Panel title="Record">
        <dl className="grid grid-cols-[130px_1fr] gap-x-3 gap-y-1.5 text-[13px]">
          {e.what && <><dt className="text-muted">Description</dt><dd>{e.what}</dd></>}
          {e.type === 'patent' && <><dt className="text-muted">Title</dt><dd>{e.name}</dd><dt className="text-muted">Publication</dt><dd className="tabular">US {e.doc_id}</dd></>}
          <dt className="text-muted">{e.type === 'patent' ? 'Filing year' : 'Date'}</dt><dd className="tabular">{e.date ? date(e.date) : e.year ?? '–'}</dd>
          {e.type !== 'patent' && <><dt className="text-muted">{e.type === 'ota' ? 'Obligated' : e.source === 'usaspending' ? 'Obligated' : 'Announced value'}</dt>
            <dd className="tabular">{usdShort(e.value ?? e.obligated)}{e.ceiling ? ` of ${usdShort(e.ceiling)} ceiling` : ''}
              {e.source === 'announcement' && <span className="ml-1 text-[11.5px] text-muted">(often a ceiling, not spending)</span>}</dd></>}
          {stageOf(e) && <><dt className="text-muted">Stage</dt><dd>{stageOf(e)}</dd></>}
          <dt className="text-muted">Mechanism</dt><dd>{MECHANISMS[mechanism(e)]}</dd>
          <dt className="text-muted">{e.type === 'patent' ? 'Owner' : 'Recipient'}</dt><dd>{owners.length ? owners.map((a) => <div key={a.e.id}><EntityLink e={a.e} /> <LevelBadge level={a.level} o={o} /></div>) : '–'}</dd>
        </dl>
        <div className="mt-3 flex flex-wrap gap-3 text-[12px]">
          {e.type === 'contract' && e.source === 'announcement' && <Link to={`/awards/${e.record_id}`} className="text-accent-ink hover:underline">Full record: extracted fields beside the original announcement →</Link>}
          {ext.map(([l, u]) => <a key={u} href={u} target="_blank" rel="noreferrer" className="text-accent-ink hover:underline">{l} ↗</a>)}
        </div>
      </Panel>
      <Panel title="Classification"><RelationGroups o={o} id={e.id} preds={['tagged', 'serves', 'buyer', 'owned_by']} dir="out" limit={10} /></Panel>
    </div>
  )
}

// ------------------------------------------------------------------------------------------------ agency / branch
function AgencyView({ o, e }: { o: Ontology; e: Entity }) {
  const bought = [...rels(o, e.id, 'in', ['buyer', 'owned_by'])].map((r) => o.byId.get(r.s)!).filter(Boolean)
  const customersOf = rels(o, e.id, 'in', 'customer')
  return (
    <div className="space-y-4">
      <Figures items={[
        { label: 'Type', value: <span className="text-[13px]">{(e.agency_type ?? '').replace(/_/g, ' ')}</span> },
        { label: 'Abbreviation', value: e.abbreviation ?? '–' },
        { label: 'Records', value: int(bought.length), note: 'bought or owned' },
        { label: 'Organizations', value: int(customersOf.length), note: 'with obligations recorded' },
      ]} />
      <div className="grid gap-4 lg:grid-cols-2">
        <Panel title="Organization" ><RelationGroups o={o} id={e.id} preds={['part_of']} empty={<p className="text-[12px] text-muted">Top-level component.</p>} /></Panel>
        <Panel title="Organizations it pays" note="Neo-prime obligations by awarding agency"><RelationGroups o={o} id={e.id} preds={['customer']} dir="in" empty={<NotObserved>Not in this build of the graph.</NotObserved>} /></Panel>
        <Panel title="Technologies of its records"><AggList rows={techsOfRecords(o, bought.map((b) => b.id), 'specific')} value empty={e.type === 'branch' ? 'No tagged records yet.' : 'Buying agencies are attached when the graph is built from a static export.'} /></Panel>
        <Panel title="Organizations behind its records"><AggList rows={orgsOfRecords(o, bought.map((b) => b.id))} value empty="No records in this build." /></Panel>
      </div>
      {bought.length > 0 && <Panel title={e.type === 'branch' ? 'Contracts bought and patents owned (as printed)' : 'Contracts bought'}><RecordsTable o={o} recs={bought} /></Panel>}
    </div>
  )
}

// ------------------------------------------------------------------------------------------------ priority
function PriorityView({ o, e }: { o: Ontology; e: Entity }) {
  const area = rels(o, e.id, 'out', 'defined_by')[0]
  const recs = area ? recordsOfTech(o, area.o) : rels(o, e.id, 'in', 'serves').map((r) => o.byId.get(r.s)!).filter(Boolean)
  return (
    <div className="space-y-4">
      <p className="max-w-3xl text-[12.5px] text-ink-2">{area ? <>Defined as the same documents as the technology area <IdLink o={o} id={area.o} />.</>
        : <>Records are matched by the mission's phrase rule (config/tech_areas.yaml). In this graph the rule runs on contract descriptions and patent titles only, so counts are a floor.</>}
        {' '}Framework: {e.framework}.</p>
      <div className="grid gap-4 lg:grid-cols-3">
        <Panel title="Organizations"><AggList rows={orgsOfRecords(o, recs.map((r) => r.id))} value empty="No records matched." /></Panel>
        <Panel title="Technologies"><AggList rows={techsOfRecords(o, recs.map((r) => r.id), 'specific')} value empty="No records matched." /></Panel>
        <Panel title="Buyers and owners"><AggList rows={agenciesOfRecords(o, recs.map((r) => r.id))} value empty="Buying agencies are attached when the graph is built from a static export." /></Panel>
      </div>
      <Panel title="Records serving this priority"><RecordsTable o={o} recs={recs} limit={100} /></Panel>
    </div>
  )
}
