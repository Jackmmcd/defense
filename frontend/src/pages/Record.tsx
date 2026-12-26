// One contract, OT agreement or patent: the facts, who it went to, what it is about, and where to go next (the
// company's other records, records in the same technology, the original source).
import { useEffect, useMemo } from 'react'
import { Link, useParams } from 'react-router-dom'
import { WithOntology } from '../components/entity'
import { date, int, usd } from '../components/format'
import { Chip, Crumbs, Empty, Meta, RecordResult, Section, cap, mechanismLabel } from '../components/results'
import { searchHref } from '../components/SearchBox'
import { recordsOfTech } from '../services/graphops'
import { TYPE, hrefOf, idFromRoute, rels, type EType, type Entity, type Ontology } from '../services/ontology'
import { buyersOf, orgStats, partiesOf, recValue, stageOf, techsOf, yearOf } from '../services/search'
import { searchCrumb } from './Company'

export default function RecordRoute({ type }: { type: Extract<EType, 'contract' | 'ota' | 'patent'> }) {
  const { key = '' } = useParams()
  return (
    <WithOntology>{(o) => {
      const id = idFromRoute(o, type, key)
      if (!id) return <><Crumbs items={[searchCrumb(), [key]]} /><Empty>No {TYPE[type].label.toLowerCase()} “{key}” in the index. <Link className="text-accent-ink hover:underline" to={searchHref(key)}>Search for it</Link>.</Empty></>
      return <RecordView o={o} e={o.byId.get(id)!} />
    }}</WithOntology>
  )
}

function RecordView({ o, e }: { o: Ontology; e: Entity }) {
  useEffect(() => { document.title = `${cap(e.name).slice(0, 60)} · Defense Index` }, [e.name])
  const parties = partiesOf(o, e.id)
  const buyers = buyersOf(o, e.id)
  const techs = techsOf(o, e.id)
  const shared = rels(o, e.id, 'in', 'awarded').some((r) => r.a?.shared)
  const v = recValue(e)

  // where to go next: the main party's other records, then records sharing a technology
  const more = useMemo(() => {
    const p = parties[0]
    if (!p) return []
    return rels(o, p.id, 'out', ['awarded', 'holds', 'ot_recipient']).map((r) => o.byId.get(r.o)!).filter((x) => x && x.id !== e.id)
      .sort((a, b) => (b.date ?? String(yearOf(b) ?? '')).localeCompare(a.date ?? String(yearOf(a) ?? ''))).slice(0, 5)
  }, [o, e.id, parties])
  const similar = useMemo(() => {
    const seen = new Set([e.id, ...more.map((m) => m.id)])
    const t = techs.find((x) => x.level === 'specific') ?? techs[0]
    if (!t) return []
    return recordsOfTech(o, t.id).filter((x) => !seen.has(x.id) && x.type === e.type)
      .sort((a, b) => (b.date ?? String(yearOf(b) ?? '')).localeCompare(a.date ?? String(yearOf(a) ?? ''))).slice(0, 5)
  }, [o, e.id, e.type, techs, more])

  const ext: [string, string][] = []
  if (e.type === 'patent') ext.push(['Google Patents', `https://patents.google.com/patent/US${e.doc_id}A1`])
  if (e.type === 'contract' && e.source === 'usaspending') ext.push(['USAspending.gov', `https://www.usaspending.gov/award/${e.record_id}`])
  if (e.type === 'ota' && e.fpds_url) ext.push(['FPDS', e.fpds_url])

  const facts: [string, React.ReactNode][] = [
    [e.type === 'patent' ? 'Filed' : 'Date', e.date ? date(e.date) : yearOf(e) ?? '–'],
    ...(e.type !== 'patent' ? [[e.type === 'ota' || e.source === 'usaspending' ? 'Obligated' : 'Announced value',
      <span key="v">{v ? usd(v) : '–'}{e.ceiling ? <span className="text-muted"> of {usd(e.ceiling)} ceiling</span> : null}
        {e.source === 'announcement' && <span className="block text-[11.5px] text-muted">As announced; often a ceiling{shared ? ' shared by several awardees' : ''}, not spending.</span>}</span>] as [string, React.ReactNode]] : []),
    ...(e.type === 'patent' ? [['Publication', `US ${e.doc_id}`] as [string, React.ReactNode]] : []),
    ...(e.piid ? [['Agreement number', <span key="p" className="font-mono text-[12.5px]">{e.piid}</span>] as [string, React.ReactNode]] : []),
    ...(stageOf(e) ? [['Stage', cap(stageOf(e)!)] as [string, React.ReactNode]] : []),
    ['Type', mechanismLabel(e)],
    ...(buyers.length ? [[e.type === 'patent' ? 'Assigned to' : 'Buying agency', <span key="b">{buyers.map((b, i) => <span key={b.id}>{i > 0 && ', '}<Link to={hrefOf(b.id)} className="text-accent-ink hover:underline">{b.name}</Link></span>)}</span>] as [string, React.ReactNode]] : []),
  ]

  return (
    <div className="space-y-6">
      <div>
        <Crumbs items={[searchCrumb(), ...(parties[0] ? [[parties[0].name, hrefOf(parties[0].id)] as [string, string]] : []), [TYPE[e.type].label]]} />
        <div className="eyebrow">{TYPE[e.type].label}<Meta lead items={[e.type === 'contract' ? (e.source === 'usaspending' ? 'USAspending prime award' : 'DoD contract announcement') : null]} /></div>
        <h1 className="mt-1 max-w-4xl text-[22px] font-semibold leading-snug tracking-tight text-ink">{cap(e.name)}</h1>
      </div>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_340px]">
        <div className="space-y-6">
          <dl className="grid grid-cols-[minmax(120px,max-content)_1fr] border-t border-line text-[13.5px]">
            {facts.map(([k, val]) => <div key={k} className="contents"><dt className="border-b border-line py-2 pr-4 text-muted">{k}</dt><dd className="border-b border-line py-2 tabular text-ink">{val}</dd></div>)}
          </dl>
          {techs.length > 0 && <div><div className="eyebrow mb-1.5">Technologies</div><div className="flex flex-wrap gap-1">{techs.map((t) => <Chip key={t.id} to={hrefOf(t.id)}>{t.name}</Chip>)}</div></div>}
          <div className="flex flex-wrap gap-2">
            {e.type === 'contract' && e.source === 'announcement' && e.record_id != null && <Link to={`/award/${e.record_id}`} className="border border-accent px-3 py-1.5 text-[12.5px] text-accent-ink hover:bg-info-bg">Original announcement and extracted fields →</Link>}
            {ext.map(([l, u]) => <a key={u} href={u} target="_blank" rel="noreferrer" className="border border-line bg-surface px-3 py-1.5 text-[12.5px] text-ink-2 hover:border-accent hover:text-accent-ink">{l} ↗</a>)}
          </div>
          {more.length > 0 && <Section title={`More from ${parties[0].name}`} action={<Link to={hrefOf(parties[0].id)} className="text-[12px] text-accent-ink hover:underline">All records →</Link>}>
            <div className="divide-y divide-line">{more.map((m) => <RecordResult key={m.id} o={o} e={m} words={[]} showParties={false} />)}</div></Section>}
          {similar.length > 0 && <Section title="Similar records" note={`Same technology: ${(techs.find((x) => x.level === 'specific') ?? techs[0]).name}`}>
            <div className="divide-y divide-line">{similar.map((m) => <RecordResult key={m.id} o={o} e={m} words={[]} />)}</div></Section>}
        </div>

        <aside className="space-y-3">
          <div className="eyebrow">{e.type === 'patent' ? 'Owner' : parties.length > 1 ? `Awardees (${parties.length})` : 'Awardee'}</div>
          {parties.length ? parties.map((p) => {
            const s = orgStats(o, p.id)
            return (
              <Link key={p.id} to={hrefOf(p.id)} className="block border border-line bg-surface px-4 py-3 hover:border-accent">
                <div className="text-[15px] font-medium text-accent-ink">{p.name}</div>
                <div className="mt-0.5 text-[12px] text-muted">{o.cohort_labels[p.cohort ?? '']}</div>
                <div className="mt-1.5 text-[12px] text-ink-2 tabular"><Meta items={[s.contracts && `${int(s.contracts)} contracts`, s.otas && `${int(s.otas)} OTs`, s.patents && `${int(s.patents)} patents`]} /></div>
              </Link>)
          }) : <p className="text-[12.5px] text-muted">No company resolved for this record.</p>}
        </aside>
      </div>
    </div>
  )
}
