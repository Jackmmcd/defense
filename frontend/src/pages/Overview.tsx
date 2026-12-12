// Homepage: a question, a search box, entry points into the intelligence, and the research as a compact briefing.
import { Link } from 'react-router-dom'
import { FindingValue, LevelBadge, WithOntology } from '../components/entity'
import { int } from '../components/format'
import { UniversalSearch } from '../components/Search'
import { LEVEL_ORDER, TYPE, TYPE_ORDER, type Ontology } from '../services/ontology'

export default function Overview() {
  return <WithOntology>{(o) => <OverviewView o={o} />}</WithOntology>
}

const EXAMPLES: [string, string][] = [
  ['Counter-drone', '/technologies/counter_uas'], ['Anduril', '/organizations/anduril'], ['Directed energy', '/technologies/area.directed_energy'],
  ['Hypersonics', '/technologies/area.hypersonics'], ['Missile defense (Golden Dome)', '/priorities/missile_defense'], ['Navy', '/agencies/usn'],
]

function OverviewView({ o }: { o: Ontology }) {
  const c = o.counts.entities
  const orgs = o.byType.get('org') ?? []
  const entrants = orgs.filter((e) => e.cohort === 'neo_prime' || e.cohort === 'scaled_entrant').length
  const newOrgs = new Set(o.relations.filter((r) => r.p === 'active_in' && r.a?.new).map((r) => r.s)).size
  const areas = (o.byType.get('technology') ?? []).filter((t) => t.level === 'area')
  const patB = areas.filter((a) => a.gap?.pattern === 'B').length
  const prime = o.findings.find((f) => f.id === 'prime-contract-share')
  const entries: { code: string; title: string; what: string; stat: string; to: string }[] = [
    { code: 'TEC', title: 'Explore technologies', what: '14 national critical-technology areas and the specific technologies inside them: invention vs buying, leaders, newcomers.', stat: `${int(c.technology)} technologies`, to: '/technologies' },
    { code: 'ORG', title: 'Discover companies', what: 'Every organization in the graph with its technology exposure, patents, procurement and evidence.', stat: `${int(c.org)} organizations`, to: '/organizations' },
    { code: 'PRC', title: 'Track government spending', what: 'DoD obligations by recipient type, concentration, Other Transactions, and buyers.', stat: prime ? prime.period.replace(/ \(.*\)/, '') : 'DoD obligations', to: '/procurement' },
    { code: 'GAP', title: 'The innovation-to-procurement gap', what: 'Where invention is distributed but procurement stays concentrated, area by area.', stat: `${patB} areas with pattern B`, to: '/findings/innovation-procurement-gap' },
    { code: 'NEW', title: 'Emerging market participants', what: 'Neo-primes, scaled entrants and organizations new to a technology since ' + o.windows.new_since + '.', stat: `${entrants} listed · ${newOrgs} new to a technology`, to: '/explore?type=org&new=1&sort=techs' },
    { code: 'CON', title: 'Industrial concentration', what: 'Who holds inventions and who receives dollars: HHI, top-N shares and the named leaders.', stat: prime?.value?.late != null ? `${prime.value.late.toFixed(0)}% of contract dollars to traditional primes` : 'HHI and top-N shares', to: '/findings/prime-contract-share' },
  ]
  return (
    <div className="space-y-6">
      <section className="border border-line bg-surface px-5 py-6 sm:px-8">
        <p className="eyebrow eyebrow-accent">Defense industrial base · inventions, contracts, Other Transactions, organizations</p>
        <h1 className="mt-1.5 max-w-3xl text-[24px] font-semibold leading-snug tracking-tight text-ink">What would you like to understand about the defense industrial base?</h1>
        <div className="mt-4 max-w-3xl"><UniversalSearch variant="hero" /></div>
        <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-[12px] text-ink-2"><span className="text-muted">Try:</span>
          {EXAMPLES.map(([l, to]) => <Link key={to} to={to} className="text-accent-ink hover:underline">{l}</Link>)}</div>
      </section>

      <section>
        <div className="mb-2 flex items-baseline justify-between"><h2 className="eyebrow">Start an investigation</h2><Link to="/explore" className="text-[12px] text-accent-ink hover:underline">Open the explorer →</Link></div>
        <div className="grid border-l border-t border-line bg-surface sm:grid-cols-2 lg:grid-cols-3">
          {entries.map((x) => (
            <Link key={x.code} to={x.to} className="group flex gap-3 border-b border-r border-line px-4 py-3 hover:bg-surface-2">
              <span className="mt-0.5 h-fit border border-accent/60 bg-accent/10 px-1 font-mono text-[10px] font-semibold text-accent-ink">{x.code}</span>
              <span className="min-w-0"><span className="block text-[14px] font-semibold text-ink group-hover:text-accent-ink">{x.title} →</span>
                <span className="block text-[12px] text-ink-2">{x.what}</span><span className="mt-1 block font-mono text-[10.5px] text-muted">{x.stat}</span></span>
            </Link>))}
        </div>
      </section>

      <section className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_340px]">
        <div>
          <div className="mb-2 flex items-baseline justify-between"><h2 className="eyebrow">Intelligence briefing</h2><Link to="/research" className="text-[12px] text-accent-ink hover:underline">Full research, methods and conclusions →</Link></div>
          <div className="border border-line bg-surface">
            <table className="w-full text-[12.5px]"><tbody>{o.findings.map((f) => (
              <tr key={f.id} className="border-b border-line last:border-0 hover:bg-surface-2/60">
                <td className="px-3 py-2 align-top"><Link to={`/findings/${f.id}`} className="font-medium text-ink hover:text-accent-ink hover:underline">{f.title}</Link>
                  <div className="text-[11.5px] text-ink-2">{f.statement}</div></td>
                <td className="w-[150px] px-3 py-2 text-right align-top"><FindingValue f={f} /><div className="text-[10.5px] text-muted">{f.period.replace(/\(.*\)/, '')}</div></td>
                <td className="w-[90px] px-3 py-2 align-top"><Link to={`/findings/${f.id}`} className="whitespace-nowrap text-[12px] text-accent-ink">Investigate →</Link></td>
              </tr>))}</tbody></table>
          </div>
        </div>
        <aside className="space-y-4">
          <div className="border border-line bg-surface">
            <div className="border-b border-line px-3 py-2 eyebrow">What is in the graph</div>
            <ul className="text-[12.5px]">{TYPE_ORDER.map((t) => (
              <li key={t} className="flex items-baseline justify-between border-b border-line px-3 py-1 last:border-0">
                <Link to={`/explore?type=${t}`} className="text-ink-2 hover:text-accent-ink">{TYPE[t].plural}</Link><span className="tabular">{int(c[t] ?? 0)}</span></li>))}</ul>
          </div>
          <div className="border border-line bg-surface">
            <div className="border-b border-line px-3 py-2 eyebrow">{int(o.counts.relations)} relationships by evidence</div>
            <ul className="space-y-1 px-3 py-2 text-[12px]">{LEVEL_ORDER.map((l) => (
              <li key={l} className="flex items-center justify-between"><Link to={`/explore?type=org&level=${l}`}><LevelBadge level={l} o={o} /></Link><span className="tabular">{int(o.counts.by_level[l] ?? 0)}</span></li>))}</ul>
          </div>
          <details className="border border-line bg-surface text-[12px]"><summary className="cursor-pointer px-3 py-2 eyebrow">Coverage and limits</summary>
            <ul className="list-disc space-y-1 px-3 pb-3 pl-7 text-ink-2">{o.coverage.map((x) => <li key={x}>{x}</li>)}</ul>
            <p className="px-3 pb-3 text-[11px] text-muted">Research report {o.sources.research_report?.slice(0, 10)} · technologies {o.sources.tech_specifics?.slice(0, 10)} · graph {o.built_at.slice(0, 10)}</p>
          </details>
        </aside>
      </section>
    </div>
  )
}
