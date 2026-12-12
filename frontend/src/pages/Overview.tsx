// Homepage, kept simple: one question and a search box, the two trends in how DoD buys, four plain-language ways in,
// and what the research found. Graph statistics and coverage notes sit in a collapsed "About this data".
import { Link } from 'react-router-dom'
import { FindingValue, LevelBadge, WithOntology } from '../components/entity'
import { int } from '../components/format'
import { UniversalSearch } from '../components/Search'
import { HowDoDBuys } from '../components/Trends'
import { LEVEL_ORDER, TYPE, TYPE_ORDER, type Ontology } from '../services/ontology'

export default function Overview() {
  return <WithOntology>{(o) => <OverviewView o={o} />}</WithOntology>
}

const EXAMPLES: [string, string][] = [
  ['Counter-drone', '/technologies/counter_uas'], ['Anduril', '/organizations/anduril'], ['Directed energy', '/technologies/area.directed_energy'],
  ['Hypersonics', '/technologies/area.hypersonics'], ['Missile defense', '/priorities/missile_defense'], ['Navy', '/agencies/usn'],
]

// The order findings are listed in: how DoD buys, who gets paid, who invents, then the deeper analyses.
const ORDER = ['ot-use', 'fixed-price-use', 'prime-contract-share', 'prototype-entrants', 'inventor-concentration',
  'innovation-procurement-gap', 'decentralization-by-technology', 'unlinked-inventors', 'patents-predict-contracts', 'citation-validation']

function OverviewView({ o }: { o: Ontology }) {
  const c = o.counts.entities
  const ways: { q: string; what: string; to: string }[] = [
    { q: 'Which technologies are growing?', what: 'Contract value, patents and newcomers for 14 technology areas and the specific technologies inside them.', to: '/technologies' },
    { q: 'Who are the companies?', what: 'Every organization: what it works on, its patents, its contracts and who buys from it.', to: '/organizations' },
    { q: 'Where does DoD’s money go?', what: 'Obligations by type of company, how concentrated they are, and Other Transactions.', to: '/procurement' },
    { q: 'Who are the new players?', what: `Venture-backed and newly scaled firms, and organizations new to a technology since ${o.windows.new_since}.`, to: '/explore?type=org&cohort=neo_prime,scaled_entrant&sort=contracts' },
  ]
  const fs = [...o.findings].sort((a, b) => (ORDER.indexOf(a.id) + 99) % 99 - (ORDER.indexOf(b.id) + 99) % 99)
  return (
    <div className="space-y-8">
      <section className="pt-2">
        <h1 className="max-w-3xl text-[26px] font-semibold leading-snug tracking-tight text-ink">What would you like to understand about the defense industrial base?</h1>
        <div className="mt-4 max-w-3xl"><UniversalSearch variant="hero" /></div>
        <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-[12.5px]"><span className="text-muted">For example:</span>
          {EXAMPLES.map(([l, to]) => <Link key={to} to={to} className="text-accent-ink hover:underline">{l}</Link>)}</div>
      </section>

      {o.trends && <section>
        <h2 className="mb-2 text-[15px] font-semibold text-ink">How DoD is buying</h2>
        <HowDoDBuys t={o.trends} compact />
      </section>}

      <section>
        <h2 className="mb-2 text-[15px] font-semibold text-ink">Start exploring</h2>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {ways.map((x) => (
            <Link key={x.q} to={x.to} className="group border border-line bg-surface px-4 py-3 hover:border-accent">
              <span className="block text-[14px] font-semibold text-ink group-hover:text-accent-ink">{x.q}</span>
              <span className="mt-1 block text-[12.5px] text-ink-2">{x.what}</span>
            </Link>))}
        </div>
      </section>

      <section>
        <div className="mb-2 flex items-baseline justify-between"><h2 className="text-[15px] font-semibold text-ink">What the research found</h2>
          <Link to="/research" className="text-[12.5px] text-accent-ink hover:underline">Full research and methods →</Link></div>
        <ul className="divide-y divide-line border border-line bg-surface">
          {fs.map((f) => (
            <li key={f.id}><Link to={`/findings/${f.id}`} className="flex items-center gap-4 px-4 py-2.5 hover:bg-surface-2/60">
              <span className="min-w-0 flex-1"><span className="block text-[13.5px] font-medium text-ink">{f.title}</span>
                <span className="block text-[12.5px] text-ink-2">{f.statement}</span></span>
              <span className="shrink-0 text-right"><FindingValue f={f} /></span>
              <span className="shrink-0 text-accent-ink" aria-hidden>›</span>
            </Link></li>))}
        </ul>
      </section>

      <details className="border border-line bg-surface text-[12.5px]">
        <summary className="cursor-pointer px-4 py-2.5 font-medium text-ink-2">About this data: what is in it, how reliable each link is, and its limits</summary>
        <div className="grid gap-6 px-4 pb-4 md:grid-cols-3">
          <div><h3 className="mb-1 font-semibold text-ink">What is in it</h3>
            <ul>{TYPE_ORDER.map((t) => <li key={t} className="flex justify-between border-b border-line py-0.5 last:border-0">
              <Link to={`/explore?type=${t}`} className="text-ink-2 hover:text-accent-ink">{TYPE[t].plural}</Link><span className="tabular">{int(c[t] ?? 0)}</span></li>)}</ul></div>
          <div><h3 className="mb-1 font-semibold text-ink">How each relationship is backed</h3>
            <ul className="space-y-1">{LEVEL_ORDER.map((l) => <li key={l} className="flex items-start justify-between gap-2"><span><LevelBadge level={l} o={o} /> <span className="text-[11.5px] text-ink-2">{o.levels[l]}</span></span>
              <span className="tabular">{int(o.counts.by_level[l] ?? 0)}</span></li>)}</ul></div>
          <div><h3 className="mb-1 font-semibold text-ink">Limits</h3>
            <ul className="list-disc space-y-1 pl-4 text-ink-2">{o.coverage.map((x) => <li key={x}>{x}</li>)}</ul>
            <p className="mt-2 text-[11px] text-muted">Research report {o.sources.research_report?.slice(0, 10)} · graph built {o.built_at.slice(0, 10)}</p></div>
        </div>
      </details>
    </div>
  )
}
