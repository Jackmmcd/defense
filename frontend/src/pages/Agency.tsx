// A buying agency or military branch: the records it bought (or, for patents, that are assigned to it) and the
// companies behind them.
import { useEffect, useMemo } from 'react'
import { Link, useParams } from 'react-router-dom'
import { WithOntology } from '../components/entity'
import { int, usdShort } from '../components/format'
import { Crumbs, Empty, Facts, Meta, RecordList, Section } from '../components/results'
import { searchHref } from '../components/SearchBox'
import { orgsOfRecords, techsOfRecords } from '../services/graphops'
import { hrefOf, idFromRoute, rels, type Entity, type Ontology } from '../services/ontology'
import { Ranked, searchCrumb } from './Company'

export default function AgencyRoute() {
  const { key = '' } = useParams()
  return (
    <WithOntology>{(o) => {
      const id = idFromRoute(o, 'agency', key)
      if (!id) return <><Crumbs items={[searchCrumb(), [key]]} /><Empty>No agency “{key}”. <Link className="text-accent-ink hover:underline" to={searchHref(key)}>Search for it</Link>.</Empty></>
      return <AgencyView o={o} e={o.byId.get(id)!} />
    }}</WithOntology>
  )
}

function AgencyView({ o, e }: { o: Ontology; e: Entity }) {
  useEffect(() => { document.title = `${e.name} · Defense Index` }, [e.name])
  const recs = useMemo(() => rels(o, e.id, 'in', ['buyer', 'owned_by']).map((r) => o.byId.get(r.s)!).filter(Boolean), [o, e.id])
  const orgs = useMemo(() => orgsOfRecords(o, recs.map((r) => r.id)), [o, recs])
  const techs = useMemo(() => techsOfRecords(o, recs.map((r) => r.id), 'specific'), [o, recs])
  const parent = rels(o, e.id, 'out', 'part_of').map((r) => o.byId.get(r.o)).find(Boolean)
  const value = recs.reduce((n, r) => n + (Number(r.value ?? r.obligated ?? 0) || 0), 0)
  return (
    <div className="space-y-5">
      <div>
        <Crumbs items={[searchCrumb(), [e.name]]} />
        <div className="eyebrow">{e.type === 'branch' ? 'Military branch' : 'Agency'}<Meta lead items={[e.abbreviation, parent && <Link key="p" to={hrefOf(parent.id)} className="hover:underline">{parent.name}</Link>]} /></div>
        <h1 className="mt-1 text-[26px] font-semibold leading-tight tracking-tight text-ink">{e.name}</h1>
      </div>
      <Facts items={[
        { label: 'Contracts', value: int(recs.filter((r) => r.type === 'contract').length) },
        { label: 'OT agreements', value: int(recs.filter((r) => r.type === 'ota').length) },
        { label: 'Patents assigned', value: int(recs.filter((r) => r.type === 'patent').length) },
        { label: 'Announced value', value: value ? usdShort(value) : '–' },
      ]} />
      {recs.length ? (
        <div className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_320px]">
          <Section title="Records"><RecordList o={o} rows={recs.map((r) => ({ e: r, score: 0 }))} defaultSort="newest" sorts={['newest', 'oldest', 'value']} /></Section>
          <div className="space-y-6">
            <Section title="Top companies"><Ranked rows={orgs.map((a) => ({ e: a.e, right: `${a.n}${a.value ? ` · ${usdShort(a.value)}` : ''}` }))} empty="None." /></Section>
            <Section title="Technologies"><Ranked rows={techs.map((a) => ({ e: a.e, right: int(a.n) }))} empty="None tagged." /></Section>
          </div>
        </div>
      ) : <Empty>No records in the index name {e.name} as the buyer. <Link to={searchHref(e.abbreviation ?? e.name)} className="text-accent-ink hover:underline">Search for “{e.abbreviation ?? e.name}”</Link>.</Empty>}
    </div>
  )
}
