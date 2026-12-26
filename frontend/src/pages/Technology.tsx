// A technology: the companies working on it and the contracts, OT agreements and patents tagged to it.
import { useEffect, useMemo, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { WithOntology } from '../components/entity'
import { int, usdShort } from '../components/format'
import { ActivityBars, Chip, Crumbs, Empty, Facts, Meta, MoreButton, RecordList, Section, Tabs } from '../components/results'
import { searchHref } from '../components/SearchBox'
import { specificsOf } from '../services/graphops'
import { hrefOf, idFromRoute, rels, type Entity, type Ontology } from '../services/ontology'
import { techStats, type Result } from '../services/search'
import { Ranked, searchCrumb } from './Company'

type Tab = 'companies' | 'contracts' | 'ots' | 'patents' | 'specifics'

export default function TechnologyRoute() {
  const { key = '' } = useParams()
  return (
    <WithOntology>{(o) => {
      const id = idFromRoute(o, 'technology', key)
      if (!id) return <><Crumbs items={[searchCrumb(), [key]]} /><Empty>No technology “{key}”. <Link className="text-accent-ink hover:underline" to={searchHref(key.replace(/[_.]/g, ' '))}>Search for it</Link>.</Empty></>
      return <TechView o={o} e={o.byId.get(id)!} />
    }}</WithOntology>
  )
}

function TechView({ o, e }: { o: Ontology; e: Entity }) {
  useEffect(() => { document.title = `${e.name} · Defense Index` }, [e.name])
  const st = useMemo(() => techStats(o, e.id), [o, e.id])
  const area = e.level === 'specific' ? o.byId.get(`tech:area.${e.area}`) : null
  const specs = e.level === 'area' ? specificsOf(o, e.id) : []
  const siblings = area ? specificsOf(o, area.id).filter((t) => t.id !== e.id) : []
  const asRes = (t: Entity['type']): Result[] => st.recs.filter((r) => r.type === t).map((r) => ({ e: r, score: 0 }))
  const contracts = asRes('contract'), otas = asRes('ota'), patents = asRes('patent')
  const companies = useMemo(() => {
    const ids = [e.id, ...specs.map((s) => s.id)]
    const m = new Map<string, { org: Entity; v: number; aw: number; p: number; isNew: boolean; first?: unknown }>()
    ids.forEach((tid) => rels(o, tid, 'in', 'active_in').forEach((r) => {
      const org = o.byId.get(r.s); if (!org) return
      const x = m.get(org.id) ?? { org, v: 0, aw: 0, p: 0, isNew: false, first: r.a?.first_seen }
      x.v += Number(r.a?.value ?? 0); x.aw += Number(r.a?.awards ?? 0); x.p += Number(r.a?.patents ?? 0); x.isNew ||= !!r.a?.new
      m.set(org.id, x)
    }))
    return [...m.values()].sort((a, b) => b.v - a.v || b.p - a.p)
  }, [o, e.id, specs])

  const tabs: { k: Tab; label: string; n?: number }[] = [
    { k: 'companies', label: 'Companies', n: companies.length },
    { k: 'contracts', label: 'Contracts', n: contracts.length },
    { k: 'ots', label: 'OT agreements', n: otas.length },
    { k: 'patents', label: 'Patents', n: patents.length },
    ...(specs.length ? [{ k: 'specifics' as Tab, label: 'Technologies in this area', n: specs.length }] : []),
  ]
  const [params, setParams] = useSearchParams()
  const raw = params.get('tab') as Tab | null
  const tab: Tab = raw && tabs.some((t) => t.k === raw) ? raw : 'companies'
  const setTab = (t: Tab) => setParams((p) => { const n = new URLSearchParams(p); n.set('tab', t); return n }, { replace: true })
  const s = e.summary
  const w = o.windows.specifics
  const g = (v: number | null | undefined) => (v == null ? null : `${v > 0 ? '+' : ''}${Math.round(v)}%`)

  return (
    <div className="space-y-5">
      <div>
        <Crumbs items={[searchCrumb(), ...(area ? [[area.name, hrefOf(area.id)] as [string, string]] : []), [e.name]]} />
        <div className="eyebrow">{e.level === 'area' ? 'Technology area' : 'Technology'}{area && <Meta lead items={[area.name]} />}</div>
        <h1 className="mt-1 text-[26px] font-semibold leading-tight tracking-tight text-ink">{e.name}</h1>
        {e.syn && <p className="mt-1 text-[13px] text-ink-2">Also: {e.syn}</p>}
      </div>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_320px]">
        <Facts items={[
          { label: 'Companies', value: int(companies.length), note: s ? `${int(s.new_entrants)} new since ${o.windows.new_since}` : undefined, onClick: () => setTab('companies') },
          { label: 'Contracts', value: int(contracts.length), note: s && w ? `${usdShort(s.value_recent)} announced ${w.contract_recent[0]}–${String(w.contract_recent[1]).slice(2)}${g(s.value_growth) ? ` (${g(s.value_growth)})` : ''}` : 'in the index', onClick: () => setTab('contracts') },
          { label: 'OT agreements', value: int(otas.length), onClick: () => setTab('ots') },
          { label: 'Patents', value: int(patents.length), note: s && w ? `${int(s.patents_recent)} filed ${w.patent_recent[0]}–${String(w.patent_recent[1]).slice(2)}${g(s.patent_surge) ? ` (${g(s.patent_surge)})` : ''}` : undefined, onClick: () => setTab('patents') },
        ]} />
        <div className="border border-line bg-surface px-4 py-3">
          <ActivityBars height={30} series={[
            { label: 'Announced contract value', color: 'var(--s1)', data: new Map((e.years_contract ?? []).map((y) => [y.y, y.value])), fmt: usdShort },
            { label: 'Patent applications', color: 'var(--s3)', data: new Map((e.years_patent ?? []).map((y) => [y.y, y.n])) },
          ]} />
          {!e.years_contract?.length && !e.years_patent?.length && <p className="text-[12px] text-muted">Yearly figures are kept for specific technologies.</p>}
        </div>
      </div>

      {siblings.length > 0 && <div className="flex flex-wrap items-center gap-1"><span className="eyebrow mr-1">Related</span>{siblings.map((t) => <Chip key={t.id} to={hrefOf(t.id)}>{t.name}</Chip>)}</div>}

      <Tabs tabs={tabs} cur={tab} onChange={setTab} />

      {tab === 'companies' && <CompanyList o={o} rows={companies} />}
      {tab === 'contracts' && <RecordList o={o} rows={contracts} defaultSort="newest" sorts={['newest', 'oldest', 'value']} empty="No contracts tagged to this technology." />}
      {tab === 'ots' && <RecordList o={o} rows={otas} defaultSort="newest" sorts={['newest', 'oldest', 'value']} empty="No OT agreements tagged to this technology in the index." />}
      {tab === 'patents' && <RecordList o={o} rows={patents} defaultSort="newest" sorts={['newest', 'oldest', 'name']} empty="No patents tagged to this technology." />}
      {tab === 'specifics' && <Section title="Technologies in this area">
        <Ranked limit={50} rows={specs.map((t) => ({ t, st: techStats(o, t.id) })).sort((a, b) => b.st.recs.length - a.st.recs.length)
          .map(({ t, st: x }) => ({ e: t, right: `${int(x.orgs)} companies · ${int(x.contracts)} contracts · ${int(x.patents)} patents` }))} empty="None." /></Section>}
    </div>
  )
}

function CompanyList({ o, rows }: { o: Ontology; rows: { org: Entity; v: number; aw: number; p: number; isNew: boolean; first?: unknown }[] }) {
  const [n, setN] = useState(30)
  const [onlyNew, setOnlyNew] = useState(false)
  const xs = onlyNew ? rows.filter((r) => r.isNew) : rows
  if (!rows.length) return <Empty>No companies recorded in this technology.</Empty>
  return (
    <div>
      <div className="mb-1 flex items-center gap-3 border-b border-line pb-3 text-[12.5px]">
        <label className="flex items-center gap-1.5 text-ink-2"><input type="checkbox" checked={onlyNew} onChange={(e) => setOnlyNew(e.target.checked)} /> Only new entrants (first seen {o.windows.new_since}+)</label>
        <span className="ml-auto text-muted tabular">{int(xs.length)} companies · ranked by announced value, then patents</span>
      </div>
      <ol className="divide-y divide-line">
        {xs.slice(0, n).map((r, i) => (
          <li key={r.org.id} className="flex items-baseline gap-3 py-2.5">
            <span className="w-7 shrink-0 text-right font-mono text-[11px] text-muted tabular">{i + 1}</span>
            <div className="min-w-0 flex-1">
              <Link to={hrefOf(r.org.id)} className="text-[15px] text-accent-ink hover:underline">{r.org.name}</Link>
              {r.isNew && <span className="ml-1.5 border border-accent/60 px-1 font-mono text-[9.5px] text-accent-ink">NEW</span>}
              <div className="text-[12px] text-muted"><Meta items={[o.cohort_labels[r.org.cohort ?? ''], r.first ? `first seen ${r.first}` : null]} /></div>
            </div>
            <div className="shrink-0 text-right text-[12.5px] text-ink-2 tabular">
              <Meta items={[r.aw ? `${int(r.aw)} contracts` : null, r.v ? <b key="v" className="font-semibold text-ink">{usdShort(r.v)}</b> : null, r.p ? `${int(r.p)} patents` : null]} />
            </div>
          </li>))}
      </ol>
      {xs.length > n && <MoreButton onClick={() => setN(n + 50)} left={xs.length - n} />}
    </div>
  )
}
