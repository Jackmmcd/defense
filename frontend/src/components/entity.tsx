// Consistent entity representations used on every page: links, type chips, evidence badges, relationship tables,
// metric provenance and breadcrumbs.
import { useMemo, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { useAsync } from '../hooks/useAsync'
import {
  LEVEL_LABEL, LEVEL_ORDER, PRED, TYPE, hrefOf, loadOntology, other, type EType, type Entity, type Finding, type Level,
  type Ontology, type Rel,
} from '../services/ontology'
import { int, usdShort } from './format'
import { ErrorBox, Loading, td, th } from './ui'

export function useOntology() {
  return useAsync(() => loadOntology(), [])
}

/** Render children once the graph is loaded. */
export function WithOntology({ children }: { children: (o: Ontology) => ReactNode }) {
  const o = useOntology()
  if (o.error) return <ErrorBox error={o.error} />
  if (!o.data) return <Loading what="Loading the entity graph" />
  return <>{children(o.data)}</>
}

export function TypeChip({ type, className = '' }: { type: EType; className?: string }) {
  return <span title={TYPE[type].label}
    className={`inline-block min-w-[30px] shrink-0 border border-line bg-surface-2 px-1 text-center font-mono text-[9.5px] font-semibold tracking-wider text-muted ${className}`}>{TYPE[type].code}</span>
}

export function EntityLink({ e, chip = true, onSelect, className = '' }: { e: Entity; chip?: boolean; onSelect?: (id: string) => void; className?: string }) {
  const body = <>{chip && <TypeChip type={e.type} className="mr-1.5 align-[1px]" />}<span className="hover:underline">{e.name}</span></>
  if (onSelect) {
    return <a href={hrefOf(e.id)} className={`text-left text-ink hover:text-accent-ink ${className}`}
      onClick={(ev) => { if (ev.metaKey || ev.ctrlKey || ev.shiftKey) return; ev.preventDefault(); onSelect(e.id) }}>{body}</a>
  }
  return <Link to={hrefOf(e.id)} className={`text-ink hover:text-accent-ink ${className}`}>{body}</Link>
}

export function IdLink({ o, id, chip, onSelect }: { o: Ontology; id: string; chip?: boolean; onSelect?: (id: string) => void }) {
  const e = o.byId.get(id)
  return e ? <EntityLink e={e} chip={chip} onSelect={onSelect} /> : <span className="text-muted">{id}</span>
}

const LEVEL_STYLE: Record<Level, string> = {
  confirmed: 'border-[var(--good)] text-[var(--good-ink)]',
  inferred: 'border-accent/70 text-accent-ink',
  potential: 'border-[var(--warning)] text-ink',
  unobservable: 'border-dashed border-muted text-muted',
  definitional: 'border-line text-muted',
}
const LEVEL_MARK: Record<Level, string> = { confirmed: '■', inferred: '◆', potential: '◇', unobservable: '○', definitional: '·' }

export function LevelBadge({ level, o }: { level: Level; o?: Ontology }) {
  return <span title={o?.levels[level] ?? LEVEL_LABEL[level]}
    className={`inline-flex items-center gap-1 whitespace-nowrap border px-1.5 py-px font-mono text-[10px] uppercase tracking-wide ${LEVEL_STYLE[level]}`}>
    <span aria-hidden>{LEVEL_MARK[level]}</span>{LEVEL_LABEL[level]}</span>
}

export function LevelLegend({ o }: { o: Ontology }) {
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-ink-2">
      {LEVEL_ORDER.map((l) => <span key={l} className="flex items-center gap-1.5"><LevelBadge level={l} o={o} /><span className="max-w-[260px] text-muted">{o.levels[l]}</span></span>)}
    </div>
  )
}

/** Short human summary of a relation's attributes. */
export function relDetail(r: Rel): string {
  const a = r.a ?? {}
  const bits: string[] = []
  const n = (k: string) => (typeof a[k] === 'number' ? (a[k] as number) : null)
  if (r.p === 'active_in') {
    if (n('awards')) bits.push(`${int(n('awards'))} award${n('awards') === 1 ? '' : 's'}${n('value') ? ` · ${usdShort(n('value'))} announced` : ''}`)
    if (n('patents')) bits.push(`${int(n('patents'))} patent application${n('patents') === 1 ? '' : 's'}`)
    if (a.new) bits.push(`new entrant (first seen ${a.first_seen})`)
  }
  if (r.p === 'invents_in' || r.p === 'paid_in') {
    if (n('share') != null) bits.push(`${n('share')}% of ${r.p === 'invents_in' ? 'area inventions' : `${a.stage ?? ''} obligations`}`)
    if (n('pilot_inventions')) bits.push(`${n('pilot_inventions')} pilot-market inventions`)
    if (a.window) bits.push(String(a.window))
  }
  if (r.p === 'awarded' && a.shared) bits.push('shared award')
  if (r.p === 'acquired_by' && a.effective) bits.push(`effective ${a.effective}`)
  if (r.p === 'subcontractor_to') bits.push([a.award && `award ${a.award}`, a.date, n('amount') ? usdShort(n('amount')) : null].filter(Boolean).join(' · '))
  if (r.p === 'cited_by' && n('citations')) bits.push(`${n('citations')} citation${n('citations') === 1 ? '' : 's'}`)
  if (r.p === 'serves' && a.phrase) bits.push(`matched “${a.phrase}”`)
  if (r.p === 'customer' && n('amount') != null) bits.push(`${usdShort(n('amount'))} obligated`)
  if (r.p === 'no_observable_link' && n('market_patents')) bits.push(`${n('market_patents')} market patents`)
  return bits.filter(Boolean).join(' · ')
}

export function Sources({ r }: { r: Rel }) {
  const s = r.a?.sources as string[] | undefined
  if (!s?.length) return null
  return <span className="ml-1">{s.map((u, i) => <a key={u} href={u} target="_blank" rel="noreferrer" className="text-accent-ink hover:underline">[source{s.length > 1 ? ` ${i + 1}` : ''}]</a>)}</span>
}

/** Relations of one entity, grouped by predicate, with evidence level and basis on every row. */
export function RelationGroups({ o, id, preds, dir = 'both', limit = 8, onSelect, empty }: {
  o: Ontology; id: string; preds?: string[]; dir?: 'out' | 'in' | 'both'; limit?: number; onSelect?: (id: string) => void; empty?: ReactNode
}) {
  const groups = useMemo(() => {
    const m = new Map<string, { label: string; rows: Rel[] }>()
    const add = (r: Rel, d: 'out' | 'in') => {
      if (preds && !preds.includes(r.p)) return
      const k = `${d}:${r.p}`
      const label = PRED[r.p]?.[d === 'out' ? 0 : 1] ?? r.p
      const g = m.get(k) ?? { label, rows: [] }
      g.rows.push(r); m.set(k, g)
    }
    if (dir !== 'in') (o.out.get(id) ?? []).forEach((r) => add(r, 'out'))
    if (dir !== 'out') (o.inn.get(id) ?? []).forEach((r) => add(r, 'in'))
    return [...m.entries()].sort((a, b) => (preds ? preds.indexOf(a[0].split(':')[1]) - preds.indexOf(b[0].split(':')[1]) : 0))
  }, [o, id, preds, dir])
  if (!groups.length) return <>{empty ?? <p className="text-[12px] text-muted">No relationships of this kind in the graph.</p>}</>
  return <div className="space-y-3">{groups.map(([k, g]) => <RelGroup key={k} o={o} id={id} label={g.label} rows={g.rows} limit={limit} onSelect={onSelect} />)}</div>
}

function RelGroup({ o, id, label, rows, limit, onSelect }: { o: Ontology; id: string; label: string; rows: Rel[]; limit: number; onSelect?: (id: string) => void }) {
  const [all, setAll] = useState(false)
  const sorted = [...rows].sort((a, b) => LEVEL_ORDER.indexOf(a.l) - LEVEL_ORDER.indexOf(b.l) || (o.byId.get(other(b, id))?.degree ?? 0) - (o.byId.get(other(a, id))?.degree ?? 0))
  const shown = all ? sorted : sorted.slice(0, limit)
  return (
    <div>
      <div className="mb-1 flex items-baseline justify-between"><span className="eyebrow">{label} <span className="text-ink-2">({rows.length})</span></span></div>
      <ul className="divide-y divide-line border-y border-line">
        {shown.map((r, i) => {
          const e = o.byId.get(other(r, id))
          return (
            <li key={i} className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 py-1.5 text-[12.5px]">
              <span className="min-w-0 flex-1">{e ? <EntityLink e={e} onSelect={onSelect} /> : other(r, id)}
                {relDetail(r) && <span className="ml-2 text-[11.5px] text-ink-2">{relDetail(r)}</span>}<Sources r={r} /></span>
              <span className="flex shrink-0 items-center gap-1.5" title={o.basis[r.b]?.text}>
                <span className="hidden text-[10.5px] text-muted sm:inline">{o.basis[r.b]?.source}</span><LevelBadge level={r.l} o={o} /></span>
            </li>)
        })}
      </ul>
      {rows.length > limit && <button onClick={() => setAll(!all)} className="mt-1 text-[11.5px] text-accent-ink hover:underline">{all ? 'Show fewer' : `Show all ${rows.length}`}</button>}
    </div>
  )
}

/** Where a number comes from: value, period, denominator, method, sources, caveats. */
export function Provenance({ f, compact = false }: { f: Finding; compact?: boolean }) {
  const rows: [string, ReactNode][] = [
    ['Period', f.period], ['Denominator', f.denominator], ['Method', f.method],
    ['Sources', f.sources.join(' · ')],
  ]
  return (
    <div className="border border-line bg-surface">
      <div className="border-b border-line px-3 py-1.5 eyebrow">Methodology and evidence</div>
      <dl className="grid grid-cols-[110px_1fr] gap-x-3 gap-y-1.5 px-3 py-2 text-[12.5px]">
        {rows.map(([k, v]) => <div key={k} className="contents"><dt className="text-muted">{k}</dt><dd className="text-ink">{v}</dd></div>)}
        {!compact && f.caveats.filter(Boolean).length > 0 && <div className="contents"><dt className="text-muted">Caveats</dt>
          <dd><ul className="list-disc space-y-0.5 pl-4 text-ink-2">{f.caveats.filter(Boolean).map((c) => <li key={c}>{c}</li>)}</ul></dd></div>}
      </dl>
    </div>
  )
}

export function FindingValue({ f, big = false }: { f: Finding; big?: boolean }) {
  const v = f.value
  if (!v) return <span className="text-muted">–</span>
  const sz = big ? 'text-[26px]' : 'text-[15px]'
  if (v.count != null) return <span className={`${sz} font-semibold tabular text-ink`}>{v.count}<span className="text-[0.6em] font-normal text-muted"> of {v.of}</span></span>
  const fmt = (x: number) => `${x < 10 ? x.toFixed(1) : x.toFixed(0)}${v.unit ?? ''}`
  return <span className="tabular whitespace-nowrap">{v.early != null && <span className="text-muted">{fmt(v.early)} → </span>}
    <span className={`${sz} font-semibold text-ink`}>{v.late != null ? fmt(v.late) : '–'}</span></span>
}

export function Crumbs({ items }: { items: [string, string?][] }) {
  return (
    <nav aria-label="Breadcrumb" className="mb-3 flex flex-wrap items-center gap-1 font-mono text-[10.5px] uppercase tracking-[0.1em] text-muted">
      {items.map(([label, to], i) => (
        <span key={i} className="flex items-center gap-1">
          {i > 0 && <span className="text-[var(--axis)]">/</span>}
          {to ? <Link to={to} className="hover:text-ink">{label}</Link> : <span className="text-ink-2 normal-case tracking-normal font-sans text-[12px]">{label}</span>}
        </span>))}
    </nav>
  )
}

/** Flat panel: thin border, mono title. The basic block of every page. */
export function Panel({ title, note, actions, children, className = '', pad = true }: {
  title?: ReactNode; note?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; pad?: boolean
}) {
  return (
    <section className={`min-w-0 border border-line bg-surface ${className}`}>
      {(title || actions) && <header className="flex flex-wrap items-baseline justify-between gap-2 border-b border-line px-3 py-2">
        <div className="min-w-0"><h2 className="font-mono text-[11px] font-semibold uppercase tracking-[0.1em] text-ink">{title}</h2>
          {note && <p className="mt-0.5 text-[11.5px] text-muted">{note}</p>}</div>{actions}</header>}
      <div className={pad ? 'p-3' : ''}>{children}</div>
    </section>
  )
}

/** Compact key figures in one row. */
export function Figures({ items }: { items: { label: string; value: ReactNode; note?: ReactNode; to?: string }[] }) {
  return (
    <div className="grid grid-cols-2 border-l border-t border-line bg-surface sm:grid-cols-3 lg:grid-cols-6">
      {items.map((it) => {
        const body = <><div className="eyebrow truncate">{it.label}</div><div className="mt-0.5 text-[18px] font-semibold tabular text-ink">{it.value}</div>
          {it.note && <div className="text-[11px] text-ink-2">{it.note}</div>}</>
        return it.to ? <Link key={it.label} to={it.to} className="border-b border-r border-line px-3 py-2 hover:bg-surface-2">{body}</Link>
          : <div key={it.label} className="border-b border-r border-line px-3 py-2">{body}</div>
      })}
    </div>
  )
}

export function Table({ head, children, minWidth = 640 }: { head: ReactNode[]; children: ReactNode; minWidth?: number }) {
  return (
    <div className="overflow-x-auto"><table className="w-full text-[12.5px]" style={{ minWidth }}>
      <thead className="border-b border-line bg-surface-2/50"><tr>{head.map((h, i) => <th key={i} className={th}>{h}</th>)}</tr></thead>
      <tbody className="[&>tr]:border-b [&>tr]:border-line [&>tr:last-child]:border-0">{children}</tbody>
    </table></div>
  )
}
export { td }

export function CohortTag({ o, cohort }: { o: Ontology; cohort?: string }) {
  if (!cohort) return null
  return <span className="whitespace-nowrap text-[11px] text-ink-2">{o.cohort_labels[cohort] ?? cohort}</span>
}

/** A note that something is not in this build of the data, never shown as zero. */
export function NotObserved({ children }: { children: ReactNode }) {
  return <p className="border border-dashed border-line px-3 py-2 text-[12px] text-muted">{children}</p>
}
