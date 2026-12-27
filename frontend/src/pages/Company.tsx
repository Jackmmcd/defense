// A company: what it has won (contracts, OT agreements), what it has invented (patents), where it is active
// (technologies) and who it is connected to. Graph records carry technology tags; when the database is reachable its
// full award, OT and patent history is shown beneath them.
import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { Link, Navigate, useParams, useSearchParams } from 'react-router-dom'
import { RelationGroups, WithOntology, useOntology } from '../components/entity'
import { date, int, usd, usdShort } from '../components/format'
import { OtTable } from '../components/OtTable'
import {
  ActivityBars, Chip, Crumbs, DbAwardRow, Empty, Facts, Meta, RecordList, Section, Tabs, yearCounts,
} from '../components/results'
import { searchHref } from '../components/SearchBox'
import { Loading, Pagination } from '../components/ui'
import { useAsync } from '../hooks/useAsync'
import { agenciesOfRecords, peersOf } from '../services/graphops'
import { liveAwards, liveCompany } from '../services/live'
import { hrefOf, idFromRoute, rels, type Entity, type Ontology } from '../services/ontology'
import { lastSearch, orgStats, type Result } from '../services/search'
import type { CompanyDetail } from '../types/api'

type Tab = 'contracts' | 'ots' | 'patents' | 'technologies' | 'related'

export function searchCrumb(): [string, string] {
  const s = lastSearch()
  const q = new URLSearchParams(s).get('q')
  return [q ? `Search: “${q}”` : 'Search', s ? `/search${s}` : '/']
}

export default function CompanyRoute() {
  const { key = '' } = useParams()
  return (
    <WithOntology>{(o) => {
      const id = idFromRoute(o, 'org', key)
      if (!id) return <><Crumbs items={[searchCrumb(), [key]]} /><Empty>No company “{key}” in the index. <Link className="text-accent-ink hover:underline" to={searchHref(key.replace(/-/g, ' '))}>Search for it</Link>.</Empty></>
      return <GraphCompany o={o} e={o.byId.get(id)!} />
    }}</WithOntology>
  )
}

/** A contractor from the database directory only. Opens the graph profile instead when the graph knows it. */
export function DbCompanyRoute() {
  const { id = '' } = useParams()
  const o = useOntology()
  const res = useAsync(() => liveCompany(Number(id)), [id])
  const org = o.data?.entities.find((e) => e.type === 'org' && e.company_ids?.includes(Number(id)))
  if (org) return <Navigate to={hrefOf(org.id)} replace />
  if (res.loading || !o.data) return <Loading />
  if (!res.data) return <><Crumbs items={[searchCrumb(), [`Company #${id}`]]} /><Empty>This company record is not available: the database API is not connected.</Empty></>
  return <DbCompany d={res.data} />
}

function useTab(tabs: { k: Tab; n?: number }[]): [Tab, (t: Tab) => void] {
  const [params, setParams] = useSearchParams()
  const first = tabs.find((t) => t.n)?.k ?? tabs[0].k
  const raw = params.get('tab') as Tab | null
  const tab = raw && tabs.some((t) => t.k === raw) ? raw : first
  return [tab, (t) => setParams((p) => { const n = new URLSearchParams(p); n.set('tab', t); return n }, { replace: true })]
}

// ------------------------------------------------------------------------------------------- graph company
function GraphCompany({ o, e }: { o: Ontology; e: Entity }) {
  useEffect(() => { document.title = `${e.name} · Defense Index` }, [e.name])
  const s = orgStats(o, e.id)
  const recs = useMemo(() => rels(o, e.id, 'out', ['awarded', 'holds', 'ot_recipient']).map((r) => o.byId.get(r.o)!).filter(Boolean), [o, e.id])
  const byKind = (t: Entity['type']): Result[] => recs.filter((x) => x.type === t).map((x) => ({ e: x, score: 0 }))
  const contracts = byKind('contract'), otas = byKind('ota'), patents = byKind('patent')
  const db = useAsync(() => (e.company_ids?.length ? liveCompany(e.company_ids[0]) : Promise.resolve(null)), [e.id])
  const d = db.data ?? null
  const dbOts = d?.other_transactions?.agreements ?? []
  const peers = useMemo(() => peersOf(o, e.id), [o, e.id])
  const relCount = ['acquired_by', 'subcontractor_to', 'cited_by'].reduce((n, p) => n + rels(o, e.id, 'out', p).length + rels(o, e.id, 'in', p).length, 0)

  const tabs: { k: Tab; label: string; n?: number }[] = [
    { k: 'contracts', label: 'Contracts', n: Math.max(contracts.length, d?.metrics.award_count ?? 0) },
    { k: 'ots', label: 'OT agreements', n: Math.max(otas.length, dbOts.length) },
    { k: 'patents', label: 'Patents', n: Math.max(patents.length, d?.patents?.total ?? 0) },
    { k: 'technologies', label: 'Technologies', n: s.techs.length },
    { k: 'related', label: 'Related', n: relCount + peers.length },
  ]
  const [tab, setTab] = useTab(tabs)
  const aliases = (e.aliases ?? []).filter((a) => a.name.toLowerCase() !== e.name.toLowerCase())

  return (
    <div className="space-y-5">
      <div>
        <Crumbs items={[searchCrumb(), [e.name]]} />
        <div className="eyebrow">Company<Meta lead items={[o.cohort_labels[e.cohort ?? ''], e.neo?.segment, s.first && `Active ${s.first === s.last ? s.first : `${s.first}–${s.last}`}`]} /></div>
        <h1 className="mt-1 text-[26px] font-semibold leading-tight tracking-tight text-ink">{e.name}</h1>
        {aliases.length > 0 && <p className="mt-1 max-w-3xl text-[12.5px] text-muted">Also published as {aliases.slice(0, 3).map((a) => `“${a.name}”`).join(', ')}{aliases.length > 3 && <> and <button className="text-accent-ink hover:underline" onClick={() => setTab('related')}>{aliases.length - 3} more</button></>}</p>}
      </div>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_320px]">
        <Facts items={[
          d ? { label: 'Announced awards', value: int(d.metrics.award_count), note: `${usdShort(d.metrics.direct_announced_value)} won alone · full database`, onClick: () => setTab('contracts') }
            : { label: 'Contracts', value: int(s.contracts), note: s.contractValue ? `${usdShort(s.contractValue)} announced` : 'in the index', onClick: () => setTab('contracts') },
          { label: 'OT agreements', value: int(Math.max(s.otas, dbOts.length)), note: d?.other_transactions ? `${usdShort(d.other_transactions.metrics.ot_value)} total value` : s.otValue ? `${usdShort(s.otValue)} obligated` : 'FPDS', onClick: () => setTab('ots') },
          { label: 'Patents', value: int(Math.max(s.patents, d?.patents?.total ?? 0)), note: d?.patents ? `${int(d.patents.dod_funded)} DoD-funded` : 'defense-relevant', onClick: () => setTab('patents') },
          { label: 'Technologies', value: int(s.techs.length), note: s.techs[0] ? `Most: ${s.techs[0].e.name}` : 'none tagged', onClick: () => setTab('technologies') },
        ]} />
        <div className="border border-line bg-surface px-4 py-3">
          <ActivityBars height={30} series={d?.by_year.length
            ? [{ label: 'Announced value by year', color: 'var(--s1)', data: new Map(d.by_year.map((r) => [Number(r.label), Number(r.direct_value)])), fmt: usdShort },
               { label: 'Patents by filing year', color: 'var(--s3)', data: new Map((d.patents?.by_year ?? []).map((r) => [r.year, r.n])) }]
            : [{ label: 'Contracts by year', color: 'var(--s1)', data: yearCounts(recs.filter((x) => x.type !== 'patent')) },
               { label: 'Patents by filing year', color: 'var(--s3)', data: yearCounts(recs.filter((x) => x.type === 'patent')) }]} />
          {!recs.length && !d && <p className="text-[12px] text-muted">No dated records.</p>}
        </div>
      </div>

      <Tabs tabs={tabs} cur={tab} onChange={setTab} />

      {tab === 'contracts' && <div className="space-y-6">
        {contracts.length > 0 && <Section title="Contracts in the index" note="Tagged with technologies; announced values are often ceilings shared by several awardees.">
          <RecordList o={o} rows={contracts} defaultSort="newest" sorts={['newest', 'oldest', 'value']} /></Section>}
        {d && <DbAwards d={d} />}
        {!contracts.length && !d && <Empty>No contracts for {e.name} in the index.{e.company_ids?.length ? ' Connect the database API for the full award history.' : ''}</Empty>}
      </div>}

      {tab === 'ots' && <div className="space-y-6">
        {otas.length > 0 && <Section title="OT agreements in the index"><RecordList o={o} rows={otas} defaultSort="newest" sorts={['newest', 'oldest', 'value']} /></Section>}
        {dbOts.length > 0 && <Section title={`FPDS Other Transactions · ${int(dbOts.length)}`} note="Click a row for its modification history. OT value is never added to contract totals.">
          <div className="border border-line bg-surface"><OtTable rows={dbOts} showCompany={false} /></div></Section>}
        {!otas.length && !dbOts.length && <Empty>No Other Transaction agreements recorded for {e.name}.</Empty>}
      </div>}

      {tab === 'patents' && <div className="space-y-6">
        {patents.length > 0 && <Section title="Patents in the index" note="Owner as printed on the USPTO publication; technology by keyword rule.">
          <RecordList o={o} rows={patents} showParties={false} defaultSort="newest" sorts={['newest', 'oldest', 'name']} /></Section>}
        {d?.patents && d.patents.recent.length > 0 && <DbPatents d={d} />}
        {!patents.length && !d?.patents?.total && <Empty>No defense patents matched to {e.name}.</Empty>}
      </div>}

      {tab === 'technologies' && (s.techs.length ? <TechTable o={o} e={e} /> : <Empty>None of {e.name}'s records match a technology rule.</Empty>)}

      {tab === 'related' && <div className="grid gap-6 lg:grid-cols-2">
        <div className="space-y-6">
          <Section title="Corporate and contracting links" note="Acquisitions, reported subcontracts and patent citations, with their evidence level.">
            <RelationGroups o={o} id={e.id} preds={['acquired_by', 'subcontractor_to', 'cited_by']} empty={<p className="text-[12.5px] text-muted">None recorded.</p>} /></Section>
          <Section title="Government customers" note="Buying agencies of its contracts in the index.">
            <Ranked rows={agenciesOfRecords(o, [...contracts, ...otas].map((x) => x.e.id)).map((a) => ({ e: a.e, right: `${a.n} record${a.n === 1 ? '' : 's'}${a.value ? ` · ${usdShort(a.value)}` : ''}` }))}
              empty="No buying agency attached to its records." /></Section>
          {aliases.length > 0 && <Section title="Names published for this company" note="Each printed name grouped into this company, with the rule that grouped it.">
            <ul className="divide-y divide-line text-[12.5px]">{aliases.map((a) => <li key={a.name} className="flex justify-between gap-3 py-1"><span>{a.name}</span><span className="shrink-0 font-mono text-[10.5px] text-muted">{a.rule.replace(/_/g, ' ')}</span></li>)}</ul></Section>}
        </div>
        <Section title="Companies in the same technologies" note="Share two or more technologies with this company: a comparison set, not a business relationship.">
          {peers.length ? <ul className="divide-y divide-line">{peers.map((p) => (
            <li key={p.e.id} className="py-2"><Link to={hrefOf(p.e.id)} className="text-[13.5px] text-accent-ink hover:underline">{p.e.name}</Link>
              <div className="mt-0.5 flex flex-wrap gap-1">{p.shared.slice(0, 4).map((t) => <Chip key={t.id} to={hrefOf(t.id)}>{t.name}</Chip>)}</div></li>))}</ul>
            : <p className="text-[12.5px] text-muted">No company shares two or more technologies with this one.</p>}
        </Section>
      </div>}
    </div>
  )
}

function TechTable({ o, e }: { o: Ontology; e: Entity }) {
  const rows = rels(o, e.id, 'out', 'active_in').map((r) => ({ t: o.byId.get(r.o)!, a: r.a ?? {} })).filter((x) => x.t)
    .sort((x, y) => Number(y.a.value ?? 0) - Number(x.a.value ?? 0) || Number(y.a.patents ?? 0) - Number(x.a.patents ?? 0))
  const th = 'px-3 py-2 text-left font-mono text-[10.5px] font-medium uppercase tracking-[0.1em] text-muted whitespace-nowrap'
  return (
    <div className="overflow-x-auto border border-line bg-surface">
      <table className="w-full min-w-[640px] text-[13px]">
        <thead className="border-b border-line"><tr><th className={th}>Technology</th><th className={th}>Area</th><th className={`${th} text-right`}>Contracts</th><th className={`${th} text-right`}>Announced</th><th className={`${th} text-right`}>Patents</th><th className={`${th} text-right`}>First seen</th></tr></thead>
        <tbody>{rows.map(({ t, a }) => (
          <tr key={t.id} className="border-b border-line last:border-0 hover:bg-surface-2/60">
            <td className="px-3 py-2"><Link to={hrefOf(t.id)} className="text-accent-ink hover:underline">{t.name}</Link>
              {a.new ? <span className="ml-1.5 border border-accent/60 px-1 font-mono text-[9.5px] text-accent-ink" title="First seen in this technology recently">NEW</span> : null}</td>
            <td className="px-3 py-2 text-[12px] text-ink-2">{o.byId.get(`tech:area.${t.area}`)?.name}</td>
            <td className="px-3 py-2 text-right tabular">{int(a.awards as number)}</td>
            <td className="px-3 py-2 text-right tabular">{a.value ? usdShort(a.value as number) : '–'}</td>
            <td className="px-3 py-2 text-right tabular">{int(a.patents as number)}</td>
            <td className="px-3 py-2 text-right tabular text-ink-2">{String(a.first_seen ?? '–')}</td>
          </tr>))}</tbody>
      </table>
    </div>
  )
}

export function Ranked({ rows, empty, limit = 10 }: { rows: { e: Entity; right: ReactNode }[]; empty: ReactNode; limit?: number }) {
  const [all, setAll] = useState(false)
  if (!rows.length) return <p className="text-[12.5px] text-muted">{empty}</p>
  return (
    <ul className="divide-y divide-line text-[13px]">
      {(all ? rows : rows.slice(0, limit)).map((r) => (
        <li key={r.e.id} className="flex items-baseline justify-between gap-3 py-1.5">
          <Link to={hrefOf(r.e.id)} className="min-w-0 truncate text-ink hover:text-accent-ink hover:underline">{r.e.name}</Link>
          <span className="shrink-0 text-[12px] text-muted tabular">{r.right}</span></li>))}
      {rows.length > limit && !all && <li className="py-1.5"><button onClick={() => setAll(true)} className="text-[12px] text-accent-ink hover:underline">Show all {rows.length}</button></li>}
    </ul>
  )
}

// ------------------------------------------------------------------------------------------- database sections
function DbAwards({ d }: { d: CompanyDetail }) {
  const [page, setPage] = useState(1)
  const list = useAsync(() => liveAwards(d.company.id, page, 25), [d.company.id, page])
  const items = list.data?.items ?? null
  return (
    <Section title={`All announced awards · ${int(d.metrics.award_count)}`}
      note={`${usd(d.metrics.direct_announced_value)} in awards won alone${d.metrics.first_date ? `, ${date(d.metrics.first_date)} to ${date(d.metrics.last_date)}` : ''}. From the full database.`}>
      {items ? <>
        <div className="divide-y divide-line">{items.map((a) => <DbAwardRow key={a.id} a={a} />)}</div>
        {list.data && list.data.total > 25 && <div className="-mx-4"><Pagination page={page} pageSize={25} total={list.data.total} onPage={setPage} /></div>}
      </> : list.loading ? <Loading /> : <>
        <p className="mb-1 text-[11.5px] text-muted">Largest awards (the full list needs the live API).</p>
        <div className="divide-y divide-line">{d.largest_awards.map((a) => <DbAwardRow key={a.id} a={a} />)}</div></>}
    </Section>
  )
}

function DbPatents({ d }: { d: CompanyDetail }) {
  const p = d.patents!
  return (
    <Section title={`Defense patents · ${int(p.total)}`} note={`Most recent shown. ${p.definition}`}>
      <ul className="divide-y divide-line">{p.recent.map((x) => (
        <li key={x.doc_id} className="py-2.5">
          <div className="text-[11.5px] text-muted tabular"><span className="font-mono text-[10px] font-semibold uppercase tracking-[0.12em]">Patent</span><Meta lead items={[x.year && `Filed ${x.year}`, `US ${x.doc_id}`, x.dod_funded && 'DoD-funded research']} /></div>
          <a href={`https://patents.google.com/patent/US${x.doc_id}`} target="_blank" rel="noreferrer" className="text-[15px] text-accent-ink hover:underline">{x.title} ↗</a>
        </li>))}</ul>
    </Section>
  )
}

function DbCompany({ d }: { d: CompanyDetail }) {
  const c = d.company
  useEffect(() => { document.title = `${c.canonical_name} · Defense Index` }, [c.canonical_name])
  const ots = d.other_transactions?.agreements ?? []
  const tabs: { k: Tab; label: string; n?: number }[] = [
    { k: 'contracts', label: 'Contracts', n: d.metrics.award_count }, { k: 'ots', label: 'OT agreements', n: ots.length },
    { k: 'patents', label: 'Patents', n: d.patents?.total ?? 0 },
  ]
  const [tab, setTab] = useTab(tabs)
  return (
    <div className="space-y-5">
      <div>
        <Crumbs items={[searchCrumb(), [c.canonical_name]]} />
        <div className="eyebrow">Company<Meta lead items={['Contractor directory', [c.city, c.state].filter(Boolean).join(', ')]} /></div>
        <h1 className="mt-1 text-[26px] font-semibold leading-tight tracking-tight text-ink">{c.canonical_name}</h1>
        {c.parent_company && <p className="mt-1 text-[12.5px] text-muted">Part of <Link to={`/company/db/${c.parent_company.id}`} className="text-accent-ink hover:underline">{c.parent_company.name}</Link></p>}
        {c.divisions.length > 0 && <p className="mt-1 text-[12.5px] text-muted">Includes {c.divisions.slice(0, 4).map((x) => x.name).join(', ')}{c.divisions.length > 4 ? ` and ${c.divisions.length - 4} more` : ''}</p>}
      </div>
      <Facts items={[
        { label: 'Announced awards', value: int(d.metrics.award_count), note: `${usdShort(d.metrics.direct_announced_value)} won alone`, onClick: () => setTab('contracts') },
        { label: 'OT agreements', value: int(ots.length), note: d.other_transactions ? `${usdShort(d.other_transactions.metrics.ot_value)} total value` : 'none reported', onClick: () => setTab('ots') },
        { label: 'Patents', value: int(d.patents?.total ?? 0), note: d.patents ? `${int(d.patents.dod_funded)} DoD-funded` : 'none matched', onClick: () => setTab('patents') },
        { label: 'Agencies', value: int(d.metrics.agency_count), note: d.by_agency[0] ? `Most: ${d.by_agency[0].label}` : undefined },
      ]} />
      <Tabs tabs={tabs} cur={tab} onChange={setTab} />
      {tab === 'contracts' && (d.metrics.award_count ? <DbAwards d={d} /> : <Empty>No announced awards.</Empty>)}
      {tab === 'ots' && (ots.length ? <div className="border border-line bg-surface"><OtTable rows={ots} showCompany={false} /></div> : <Empty>No Other Transaction agreements reported.</Empty>)}
      {tab === 'patents' && (d.patents?.recent.length ? <DbPatents d={d} /> : <Empty>No defense patents matched.</Empty>)}
    </div>
  )
}
