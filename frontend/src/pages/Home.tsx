// The home page is the search box and nothing else of substance: a scope picker, a few starting points drawn from the
// data, and the size of the index.
import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { Brand, SearchBox, searchHref } from '../components/SearchBox'
import { useOntology } from '../components/entity'
import { int } from '../components/format'
import { hrefOf, type Entity } from '../services/ontology'
import { SCOPES, orgStats, type Scope } from '../services/search'

export default function Home() {
  const o = useOntology()
  const [scope, setScope] = useState<Scope>('all')

  const picks = useMemo(() => {
    if (!o.data) return null
    const orgs = (o.data.byType.get('org') ?? []).filter((e) => !['government', 'university'].includes(e.cohort ?? ''))
      .map((e) => ({ e, s: orgStats(o.data!, e.id) })).sort((a, b) => b.s.contracts + b.s.patents - (a.s.contracts + a.s.patents))
    // two established primes, two newer entrants: a fair spread of what the index can answer
    const trad = orgs.filter((x) => x.e.cohort === 'traditional').slice(0, 2)
    const neo = orgs.filter((x) => x.e.cohort !== 'traditional').slice(0, 3)
    const techs = (o.data.byType.get('technology') ?? []).filter((t) => t.level === 'specific')
      .sort((a, b) => (b.summary?.value_recent ?? 0) - (a.summary?.value_recent ?? 0)).slice(0, 4)
    return { companies: [...trad, ...neo].map((x) => x.e), techs }
  }, [o.data])

  const c = o.data?.counts.entities
  return (
    <div className="flex flex-1 flex-col">
      <div className="h-1 bg-bar" />
      <div className="mx-auto flex w-full max-w-[720px] flex-1 flex-col items-center justify-center px-4 pb-24 pt-16">
        <Brand size="lg" />
        <p className="mt-3 text-center text-[14px] text-ink-2">Search defense procurement: who wins the contracts, the OT agreements and the patents.</p>

        <div className="mt-8 w-full"><SearchBox variant="hero" scope={scope} autoFocus /></div>

        <div className="mt-4 flex flex-wrap justify-center gap-1" role="radiogroup" aria-label="Search in">
          {SCOPES.map((s) => (
            <button key={s.k} role="radio" aria-checked={scope === s.k} onClick={() => setScope(s.k)}
              className={`border px-3 py-1 font-mono text-[10.5px] uppercase tracking-[0.12em] transition-colors ${scope === s.k
                ? 'border-accent bg-info-bg text-accent-ink' : 'border-line bg-surface text-muted hover:border-ink/30 hover:text-ink'}`}>{s.label}</button>))}
        </div>

        {picks && (
          <div className="mt-12 grid w-full gap-6 sm:grid-cols-2">
            <Starters title="Try a company" items={picks.companies} />
            <Starters title="Or a technology" items={picks.techs} />
          </div>)}

        {c && (
          <p className="mt-12 text-center font-mono text-[10.5px] uppercase tracking-[0.14em] text-muted tabular">
            {int(c.org)} companies <span className="text-line">/</span> {int(c.contract)} contracts <span className="text-line">/</span> {int(c.ota)} OT agreements{' '}
            <span className="text-line">/</span> {int(c.patent)} patents <span className="text-line">/</span> {int(c.technology)} technologies
          </p>)}
        <p className="mt-2 text-center text-[11.5px] text-muted">When the database API is connected, searches also cover every announced award, FPDS Other Transaction and contractor.</p>
      </div>
    </div>
  )
}

function Starters({ title, items }: { title: string; items: Entity[] }) {
  return (
    <div>
      <div className="eyebrow mb-2">{title}</div>
      <ul className="divide-y divide-line border-y border-line">
        {items.map((e) => (
          <li key={e.id} className="flex items-baseline justify-between gap-3 py-1.5">
            <Link to={hrefOf(e.id)} className="truncate text-[13.5px] text-ink hover:text-accent-ink hover:underline">{e.name}</Link>
            <Link to={searchHref(e.name)} className="shrink-0 font-mono text-[10px] uppercase tracking-[0.1em] text-muted hover:text-accent-ink">search →</Link>
          </li>))}
      </ul>
    </div>
  )
}
