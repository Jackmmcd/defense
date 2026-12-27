// Search results. Tabs narrow the query to one kind (companies, technologies, contracts, OTs, patents); "All" shows the
// best of each. The panel on the right summarizes the company or technology the query most likely means.
import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { Link, useLocation, useSearchParams } from 'react-router-dom'
import { WithOntology } from '../components/entity'
import { int, usdShort } from '../components/format'
import {
  ActivityBars, DbAwardRow, DbCompanyRow, DbOtRow, Empty, Meta, MoreButton, RecordList, ResultRow, yearCounts,
} from '../components/results'
import { searchHref } from '../components/SearchBox'
import { useAsync } from '../hooks/useAsync'
import { liveSearch, type LiveResults } from '../services/live'
import { hrefOf, rels, type Entity, type Ontology } from '../services/ontology'
import {
  SCOPES, isScope, orgStats, rememberSearch, runSearch, techStats, type ListScope, type Result, type Results, type Scope,
} from '../services/search'

export default function SearchPage() {
  const [params] = useSearchParams()
  const loc = useLocation()
  const q = (params.get('q') ?? '').trim()
  const raw = params.get('in')
  const scope: Scope = isScope(raw) ? raw : 'all'
  useEffect(() => { rememberSearch(loc.search) }, [loc.search])
  useEffect(() => { document.title = q ? `${q} · Defense Index` : 'Defense Index' }, [q])
  if (!q) return <Empty>Type a company, technology, contract number or patent title in the search box above.</Empty>
  return <WithOntology>{(o) => <Results o={o} q={q} scope={scope} />}</WithOntology>
}

function Results({ o, q, scope }: { o: Ontology; q: string; scope: Scope }) {
  const r = useMemo(() => runSearch(o, q), [o, q])
  const live = useAsync(() => liveSearch(q), [q])
  const L = live.data
  // database companies already in the graph open the graph profile, which holds more
  const graphOrgOf = useMemo(() => {
    const m = new Map<number, string>()
    ;(o.byType.get('org') ?? []).forEach((e) => e.company_ids?.forEach((id) => m.set(id, e.id)))
    return m
  }, [o])

  const counts: Record<Scope, number> = {
    all: r.total, company: r.lists.company.length, technology: r.lists.technology.length,
    contract: r.lists.contract.length, ota: r.lists.ota.length, patent: r.lists.patent.length,
  }
  const panel = pickPanel(r)

  return (
    <div>
      <nav className="-mx-4 mb-4 flex gap-1 overflow-x-auto border-b border-line px-4" aria-label="Result types">
        {SCOPES.map((s) => (
          <Link key={s.k} to={searchHref(q, s.k)} replace aria-current={scope === s.k}
            className={`-mb-px whitespace-nowrap border-b-2 px-3 py-2 text-[13px] ${scope === s.k ? 'border-accent font-medium text-ink' : 'border-transparent text-muted hover:text-ink'}`}>
            {s.label}<span className="ml-1.5 font-mono text-[11px] text-muted tabular">{int(counts[s.k])}</span>
          </Link>))}
      </nav>

      <div className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_340px]">
        <div className="min-w-0 max-w-[760px]">
          <p className="mb-4 text-[12.5px] text-muted tabular">
            {int(scope === 'all' ? r.total : counts[scope])} result{(scope === 'all' ? r.total : counts[scope]) === 1 ? '' : 's'} in the index
            {r.ms > 0 && ` (${(r.ms / 1000).toFixed(3)} s)`}
            {L && (L.awardsTotal + L.otsTotal + L.companiesTotal) > 0 && <> · more in the full database below</>}
          </p>
          {scope === 'all' ? <AllResults o={o} r={r} live={L} graphOrgOf={graphOrgOf} />
            : <ScopeResults o={o} r={r} scope={scope} live={L} graphOrgOf={graphOrgOf} />}
        </div>
        <aside className="hidden lg:block">{panel && <div className="sticky top-[60px]"><KnowledgePanel o={o} e={panel} /></div>}</aside>
      </div>
    </div>
  )
}

/** The entity the query most likely names: a strong company or technology match. */
function pickPanel(r: Results): Entity | null {
  const c = r.lists.company[0], t = r.lists.technology[0]
  const best = [c, t].filter((x): x is Result => !!x && !x.expanded && x.score >= 50).sort((a, b) => b.score - a.score)[0]
  return best?.e ?? null
}

// ------------------------------------------------------------------------------------------- All
function AllResults({ o, r, live, graphOrgOf }: { o: Ontology; r: Results; live?: LiveResults; graphOrgOf: Map<number, string> }) {
  const records = useMemo(() => [...r.lists.contract, ...r.lists.ota, ...r.lists.patent].sort((a, b) => b.score - a.score), [r])
  const [n, setN] = useState(12)
  if (!r.total && !live?.companies.length && !live?.awards.length && !live?.ots.length) return <NoResults q={r.q} />
  return (
    <div className="space-y-6">
      {r.agencies.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 border border-line bg-surface px-3 py-2 text-[12.5px]">
          <span className="eyebrow">Agencies</span>
          {r.agencies.slice(0, 4).map((a) => <Link key={a.e.id} to={hrefOf(a.e.id)} className="text-accent-ink hover:underline">{a.e.name}</Link>)}
        </div>)}
      {r.lists.company.length > 0 && <Group title="Companies" more={r.lists.company.length > 4 ? [r.lists.company.length, searchHref(r.q, 'company')] : undefined}>
        {r.lists.company.slice(0, 4).map((x) => <ResultRow key={x.e.id} o={o} r={x} words={r.words} />)}</Group>}
      {r.lists.technology.length > 0 && <Group title="Technologies" more={r.lists.technology.length > 3 ? [r.lists.technology.length, searchHref(r.q, 'technology')] : undefined}>
        {r.lists.technology.slice(0, 3).map((x) => <ResultRow key={x.e.id} o={o} r={x} words={r.words} />)}</Group>}
      {records.length > 0 && (
        <Group title="Contracts, OT agreements and patents" right={<span className="flex gap-3">
          {(['contract', 'ota', 'patent'] as const).filter((k) => r.lists[k].length).map((k) => (
            <Link key={k} to={searchHref(r.q, k)} className="font-mono text-[10.5px] uppercase tracking-[0.1em] text-accent-ink hover:underline">
              {int(r.lists[k].length)} {SCOPES.find((s) => s.k === k)!.short}</Link>))}</span>}>
          {records.slice(0, n).map((x) => <ResultRow key={x.e.id} o={o} r={x} words={r.words} />)}
          {records.length > n && <MoreButton onClick={() => setN(n + 20)} left={records.length - n} />}
        </Group>)}
      {live && <LiveSection o={o} live={live} words={r.words} graphOrgOf={graphOrgOf} scope="all" q={r.q} />}
    </div>
  )
}

function Group({ title, children, more, right }: { title: string; children: ReactNode; more?: [number, string]; right?: ReactNode }) {
  return (
    <section>
      <div className="flex items-baseline justify-between border-b border-line pb-1.5"><h2 className="eyebrow !text-ink">{title}</h2>{right}</div>
      <div className="divide-y divide-line">{children}</div>
      {more && <Link to={more[1]} className="mt-1 inline-block text-[12.5px] text-accent-ink hover:underline">See all {int(more[0])} {title.toLowerCase()} →</Link>}
    </section>
  )
}

// ------------------------------------------------------------------------------------------- one kind
function ScopeResults({ o, r, scope, live, graphOrgOf }: { o: Ontology; r: Results; scope: ListScope; live?: LiveResults; graphOrgOf: Map<number, string> }) {
  const rows = r.lists[scope]
  const [n, setN] = useState(15)
  const liveCount = !live ? 0 : scope === 'company' ? live.companies.length : scope === 'contract' ? live.awards.length : scope === 'ota' ? live.ots.length : 0
  if (!rows.length && !liveCount) return <NoResults q={r.q} scope={scope} />
  return (
    <div className="space-y-6">
      {rows.length > 0 && (scope === 'company' || scope === 'technology'
        ? <div className="divide-y divide-line">{rows.slice(0, n).map((x) => <ResultRow key={x.e.id} o={o} r={x} words={r.words} />)}
          {rows.length > n && <MoreButton onClick={() => setN(n + 25)} left={rows.length - n} />}</div>
        : <RecordList o={o} rows={rows} words={r.words} defaultSort="relevance" />)}
      {live && <LiveSection o={o} live={live} words={r.words} graphOrgOf={graphOrgOf} scope={scope} q={r.q} />}
    </div>
  )
}

function LiveSection({ live, words, graphOrgOf, scope }: { o: Ontology; live: LiveResults; words: string[]; graphOrgOf: Map<number, string>; scope: Scope; q: string }) {
  const all = scope === 'all'
  const cos = live.companies.filter((c) => !graphOrgOf.has(c.company_id) || !all)
  const blocks: ReactNode[] = []
  if ((all || scope === 'company') && cos.length) blocks.push(
    <Group key="c" title={`Contractor directory · ${int(live.companiesTotal)} matches`}>
      {cos.slice(0, all ? 4 : 10).map((c) => <DbCompanyRow key={c.company_id} c={c} graphHref={graphOrgOf.has(c.company_id) ? hrefOf(graphOrgOf.get(c.company_id)!) : undefined} />)}</Group>)
  if ((all || scope === 'contract') && live.awards.length) blocks.push(
    <Group key="a" title={`All announced awards · ${int(live.awardsTotal)} matches`}>
      {live.awards.slice(0, all ? 4 : 10).map((a) => <DbAwardRow key={a.id} a={a} words={words} />)}</Group>)
  if ((all || scope === 'ota') && live.ots.length) blocks.push(
    <Group key="o" title={`FPDS Other Transactions · ${int(live.otsTotal)} matches`}>
      {live.ots.slice(0, all ? 4 : 10).map((t) => <DbOtRow key={t.agreement_key} t={t} words={words} />)}</Group>)
  if (!blocks.length) return null
  return (
    <div className="space-y-6 border-t-2 border-bar pt-4">
      <p className="eyebrow eyebrow-accent">From the full database</p>
      {blocks}
    </div>
  )
}

function NoResults({ q, scope }: { q: string; scope?: ListScope }) {
  return (
    <div className="py-6 text-[13.5px] text-ink-2">
      <p>No {scope ? SCOPES.find((s) => s.k === scope)!.label.toLowerCase() : 'results'} match <b className="text-ink">“{q}”</b>.</p>
      <ul className="mt-3 list-disc space-y-1 pl-5 text-[13px]">
        <li>Check the spelling, or use fewer words (every word must match).</li>
        <li>Try the company's short name (“Anduril”, not “Anduril Industries Inc”).</li>
        <li>Search a technology (“counter-drone”, “hypersonic”) to find the companies working on it.</li>
        {scope && <li><Link to={searchHref(q)} className="text-accent-ink hover:underline">Search all result types</Link></li>}
      </ul>
    </div>
  )
}

// ------------------------------------------------------------------------------------------- knowledge panel
function KnowledgePanel({ o, e }: { o: Ontology; e: Entity }) {
  return (
    <div className="border border-line bg-surface">
      <div className="border-b border-line px-4 py-3">
        <div className="eyebrow">{e.type === 'org' ? ['Company', o.cohort_labels[e.cohort ?? '']].filter(Boolean).join(' · ') : e.level === 'area' ? 'Technology area' : 'Technology'}</div>
        <h2 className="mt-1 text-[20px] font-semibold leading-tight text-ink">{e.name}</h2>
        {e.syn && <p className="mt-1 text-[12px] text-ink-2">{e.syn}</p>}
      </div>
      {e.type === 'org' ? <OrgPanel o={o} e={e} /> : <TechPanel o={o} e={e} />}
      <Link to={hrefOf(e.id)} className="block border-t border-line px-4 py-2.5 font-mono text-[11px] font-semibold uppercase tracking-[0.12em] text-accent-ink hover:bg-info-bg">
        Open {e.type === 'org' ? 'company profile' : 'technology'} →</Link>
    </div>
  )
}

function PanelStats({ items }: { items: [string, ReactNode][] }) {
  return <dl className="grid grid-cols-2 gap-px bg-line">{items.map(([k, v]) => (
    <div key={k} className="bg-surface px-4 py-2.5"><dt className="eyebrow">{k}</dt><dd className="mt-0.5 text-[17px] font-semibold text-ink tabular">{v}</dd></div>))}</dl>
}

function OrgPanel({ o, e }: { o: Ontology; e: Entity }) {
  const s = orgStats(o, e.id)
  const recs = rels(o, e.id, 'out', ['awarded', 'holds', 'ot_recipient']).map((r) => o.byId.get(r.o)!).filter(Boolean)
  const aliases = (e.aliases ?? []).filter((a) => a.name.toLowerCase() !== e.name.toLowerCase())
  return (
    <>
      <PanelStats items={[['Contracts', int(s.contracts)], ['Announced', s.contractValue ? usdShort(s.contractValue) : '–'], ['OT agreements', int(s.otas)], ['Patents', int(s.patents)]]} />
      <div className="space-y-4 border-t border-line px-4 py-3">
        <ActivityBars series={[
          { label: 'Contracts by year', color: 'var(--s1)', data: yearCounts(recs.filter((x) => x.type !== 'patent')) },
          { label: 'Patents by filing year', color: 'var(--s3)', data: yearCounts(recs.filter((x) => x.type === 'patent')) },
        ]} />
        {s.techs.length > 0 && <div>
          <div className="eyebrow mb-1">Top technologies</div>
          <ul className="space-y-0.5 text-[12.5px]">{s.techs.slice(0, 5).map((t) => (
            <li key={t.e.id} className="flex justify-between gap-2"><Link to={hrefOf(t.e.id)} className="truncate text-ink hover:text-accent-ink hover:underline">{t.e.name}</Link>
              <span className="shrink-0 text-muted tabular"><Meta items={[t.awards ? `${t.awards} aw.` : null, t.patents ? `${t.patents} pat.` : null]} /></span></li>))}</ul>
        </div>}
        {aliases.length > 0 && <p className="text-[11.5px] text-muted">Also published as {aliases.slice(0, 2).map((a) => `“${a.name}”`).join(', ')}{aliases.length > 2 ? ` and ${aliases.length - 2} more` : ''}.</p>}
      </div>
    </>
  )
}

function TechPanel({ o, e }: { o: Ontology; e: Entity }) {
  const s = techStats(o, e.id)
  const actors = rels(o, e.id, 'in', 'active_in').map((r) => ({ org: o.byId.get(r.s)!, v: Number(r.a?.value ?? 0), p: Number(r.a?.patents ?? 0) }))
    .filter((x) => x.org).sort((a, b) => b.v - a.v || b.p - a.p)
  return (
    <>
      <PanelStats items={[['Companies', int(s.orgs)], ['Contracts', int(s.contracts)], ['Patents', int(s.patents)], ['Recent $', e.summary ? usdShort(e.summary.value_recent) : '–']]} />
      <div className="space-y-4 border-t border-line px-4 py-3">
        <ActivityBars series={[
          { label: 'Announced contract value', color: 'var(--s1)', data: new Map((e.years_contract ?? []).map((y) => [y.y, y.value])), fmt: usdShort },
          { label: 'Patent applications', color: 'var(--s3)', data: new Map((e.years_patent ?? []).map((y) => [y.y, y.n])) },
        ]} />
        {actors.length > 0 && <div>
          <div className="eyebrow mb-1">Leading companies</div>
          <ul className="space-y-0.5 text-[12.5px]">{actors.slice(0, 6).map((a) => (
            <li key={a.org.id} className="flex justify-between gap-2"><Link to={hrefOf(a.org.id)} className="truncate text-ink hover:text-accent-ink hover:underline">{a.org.name}</Link>
              <span className="shrink-0 text-muted tabular">{a.v ? usdShort(a.v) : a.p ? `${a.p} pat.` : ''}</span></li>))}</ul>
        </div>}
      </div>
    </>
  )
}
