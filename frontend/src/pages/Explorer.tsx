// Intelligence explorer: filters (left), results and analysis (center), context and evidence (right).
// The whole state lives in the URL, so an investigation can be shared, bookmarked and resumed.
import { useMemo, useState, type ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import {
  CohortTag, Crumbs, EntityLink, LevelBadge, Panel, RelationGroups, TypeChip, WithOntology, td,
} from '../components/entity'
import { int, usdShort } from '../components/format'
import { th } from '../components/ui'
import {
  LEVEL_LABEL, LEVEL_ORDER, MECHANISMS, PILOT_LABEL, TYPE, TYPE_ORDER, hrefOf, recordsOf, rels, search, yearOf,
  type EType, type Entity, type Finding, type Level, type Ontology,
} from '../services/ontology'

type P = Record<string, string>
const APPLIES: Record<EType, string[]> = {
  org: ['tech', 'cohort', 'level', 'priority', 'agency', 'period', 'mech', 'has', 'new', 'minareas'],
  technology: ['tech', 'level', 'priority', 'pattern'],
  contract: ['tech', 'cohort', 'level', 'priority', 'agency', 'period', 'mech'],
  ota: ['tech', 'cohort', 'level', 'priority', 'agency', 'period', 'mech'],
  patent: ['tech', 'cohort', 'level', 'priority', 'agency', 'period'],
  agency: ['tech', 'level'], branch: ['tech', 'level'], priority: ['tech', 'priority'],
}

/** Discovery questions (relationship-based), each a preset filter state. */
const QUESTIONS: [string, string][] = [
  ['Which organizations are developing technology in an area?', 'type=org&tech=tech:area.ai_autonomy&sort=techs'],
  ['Which agencies fund activity in an area?', 'type=agency&tech=tech:area.space&sort=records'],
  ['Which organizations appear in both patent and procurement records?', 'type=org&has=both&sort=patents'],
  ['Which hold IP but show no observable procurement here?', 'type=org&has=ip_only&sort=patents'],
  ['Which newer entrants receive prototype funding?', 'type=org&cohort=neo_prime,scaled_entrant&sort=contracts'],
  ['Which organizations span several technology areas?', 'type=org&minareas=3&sort=areas'],
  ['Where is invention distributed while buying stays concentrated?', 'type=technology&pattern=B&sort=value'],
  ['Which organizations entered a technology since 2021?', 'type=org&new=1&sort=techs'],
]

export default function Explorer() {
  return <WithOntology>{(o) => <ExplorerView o={o} />}</WithOntology>
}

interface Row { e: Entity; m: Record<string, number>; extra?: string }

function ExplorerView({ o }: { o: Ontology }) {
  const [params, setParams] = useSearchParams()
  const p: P = Object.fromEntries(params.entries())
  const type = (p.type as EType) in TYPE ? (p.type as EType) : 'org'
  const set = (patch: Record<string, string | null>) => setParams((cur) => {
    const n = new URLSearchParams(cur)
    Object.entries(patch).forEach(([k, v]) => (v == null || v === '' ? n.delete(k) : n.set(k, v)))
    return n
  }, { replace: true })
  const applies = APPLIES[type]
  const cohorts = p.cohort ? p.cohort.split(',') : []

  const rows = useMemo<Row[]>(() => {
    let pool = o.byType.get(type) ?? []
    if (p.q) { const ids = new Set(search(o, p.q, [type], 5000).map((h) => h.e.id)); pool = pool.filter((e) => ids.has(e.id)) }
    const from = Number(p.from) || 0, to = Number(p.to) || 9999
    return pool.filter((e) => {
      const f = o.facets.get(e.id)!
      if (applies.includes('tech') && p.tech && !f.techs.has(p.tech)) return false
      if (applies.includes('cohort') && cohorts.length && !cohorts.some((c) => f.cohorts.has(c))) return false
      if (applies.includes('level') && p.level && !f.levels.has(p.level as Level)) return false
      if (applies.includes('priority') && p.priority && !f.priorities.has(p.priority)) return false
      if (applies.includes('agency') && p.agency && !f.agencies.has(p.agency)) return false
      if (applies.includes('mech') && p.mech && !f.mechanisms.has(p.mech)) return false
      if (applies.includes('period') && (p.from || p.to) && !f.years.some((y) => y >= from && y <= to)) return false
      if (applies.includes('pattern') && p.pattern && e.gap?.pattern !== p.pattern) return false
      if (type === 'org') {
        const m = orgMetrics(o, e)
        if (p.has === 'both' && !(m.patents > 0 && m.contracts + m.otas > 0)) return false
        if (p.has === 'ip_only' && !(m.patents > 0 && m.contracts + m.otas === 0)) return false
        if (p.has === 'proc_only' && !(m.patents === 0 && m.contracts + m.otas > 0)) return false
        if (p.new && !rels(o, e.id, 'out', 'active_in').some((r) => r.a?.new)) return false
        if (p.minareas && m.areas < Number(p.minareas)) return false
      }
      return true
    }).map((e) => ({ e, m: metrics(o, e) }))
  }, [o, type, p.q, p.tech, p.cohort, p.level, p.priority, p.agency, p.mech, p.from, p.to, p.pattern, p.has, p.new, p.minareas]) // eslint-disable-line react-hooks/exhaustive-deps

  const cols = COLS[type]
  const sortKey = cols.find((c) => c[0] === p.sort)?.[0] ?? cols.find((c) => c[2])?.[0] ?? 'degree'
  const dir = p.dir === 'asc' ? 1 : -1
  const sorted = useMemo(() => [...rows].sort((a, b) => ((a.m[sortKey] ?? -Infinity) - (b.m[sortKey] ?? -Infinity)) * dir || b.e.degree - a.e.degree), [rows, sortKey, dir])
  const [limit, setLimit] = useState(50)
  const cmp = p.cmp ? p.cmp.split(',').filter((id) => o.byId.has(id)) : []
  const toggleCmp = (id: string) => set({ cmp: (cmp.includes(id) ? cmp.filter((x) => x !== id) : [...cmp, id].slice(-4)).join(',') || null })
  const sel = p.sel && o.byId.has(p.sel) ? o.byId.get(p.sel)! : null
  const active = Object.entries(p).filter(([k, v]) => v && !['type', 'sort', 'dir', 'sel', 'cmp'].includes(k))
  const ADV = ['agency', 'mech', 'level', 'priority', 'has', 'new', 'minareas', 'pattern']
  const advOn = active.filter(([k]) => ADV.includes(k)).length
  const advOpen = advOn > 0

  return (
    <div>
      <Crumbs items={[['Home', '/'], ['Explore'], ...(p.tech && o.byId.has(p.tech) ? [[o.byId.get(p.tech)!.name] as [string]] : [])]} />
      <div className="grid gap-3 lg:grid-cols-[250px_minmax(0,1fr)_330px]">
        {/* ------------------------------------------------------------------ left: navigation and filters */}
        <aside className="space-y-3 lg:sticky lg:top-16 lg:max-h-[calc(100vh-5rem)] lg:overflow-y-auto">
          <Panel title="Common questions" pad={false}>
            <ul className="divide-y divide-line">{QUESTIONS.map(([q, qs]) => <li key={q}><Link to={`/explore?${qs}`} className="block px-3 py-1.5 text-[12px] text-ink-2 hover:bg-surface-2 hover:text-ink">{q}</Link></li>)}</ul>
          </Panel>
          <Panel title="Show me" pad={false}>
            <ul>{TYPE_ORDER.map((t) => (
              <li key={t}><button onClick={() => set({ type: t, sort: null, dir: null })}
                className={`flex w-full items-center gap-2 px-3 py-1 text-left text-[12.5px] ${t === type ? 'bg-info-bg text-ink' : 'text-ink-2 hover:bg-surface-2'}`}>
                <TypeChip type={t} /><span className="flex-1">{TYPE[t].plural}</span><span className="tabular text-[11px] text-muted">{int(o.counts.entities[t] ?? 0)}</span></button></li>))}</ul>
          </Panel>
          <Panel title="Filters" actions={active.length ? <button onClick={() => setParams(new URLSearchParams({ type }), { replace: true })} className="text-[11px] text-accent-ink hover:underline">Clear</button> : null}>
            <div className="space-y-2.5">
              <Filter label="Search within">
                <input key={p.q} defaultValue={p.q ?? ''} placeholder="name, alias, id…" className={inp}
                  onKeyDown={(ev) => { if (ev.key === 'Enter') set({ q: (ev.target as HTMLInputElement).value || null }) }} onBlur={(ev) => set({ q: ev.target.value || null })} /></Filter>
              <Filter label="Technology area" off={!applies.includes('tech')}>
                <select className={inp} value={p.tech ?? ''} onChange={(ev) => set({ tech: ev.target.value || null })}>
                  <option value="">All technologies</option>
                  {areas(o).map((a) => [<option key={a.id} value={a.id}>{a.name}</option>,
                    ...specs(o, a.id).map((t) => <option key={t.id} value={t.id}>&nbsp;&nbsp;· {t.name}</option>)])}
                </select></Filter>
              <Filter label="Time period" off={!applies.includes('period')}>
                <div className="flex gap-1"><input className={inp} placeholder="from" inputMode="numeric" defaultValue={p.from ?? ''} key={`f${p.from}`} onBlur={(ev) => set({ from: ev.target.value || null })} />
                  <input className={inp} placeholder="to" inputMode="numeric" defaultValue={p.to ?? ''} key={`t${p.to}`} onBlur={(ev) => set({ to: ev.target.value || null })} /></div></Filter>
              <Filter label="Organization classification" off={!applies.includes('cohort')}>
                <div className="space-y-0.5">{Object.entries(o.cohort_labels).map(([k, l]) => (
                  <label key={k} className="flex items-center gap-1.5 text-[12px] text-ink-2"><input type="checkbox" checked={cohorts.includes(k)}
                    onChange={() => set({ cohort: (cohorts.includes(k) ? cohorts.filter((c) => c !== k) : [...cohorts, k]).join(',') || null })} />{l}</label>))}</div></Filter>
              <details open={advOpen} className="group">
                <summary className="cursor-pointer text-[12px] text-accent-ink">More filters{advOn ? ` (${advOn})` : ''}</summary>
                <div className="mt-2 space-y-2.5">
              <Filter label="Military branch / agency" off={!applies.includes('agency')}>
                <select className={inp} value={p.agency ?? ''} onChange={(ev) => set({ agency: ev.target.value || null })}>
                  <option value="">Any</option>
                  <optgroup label="Military branches">{(o.byType.get('branch') ?? []).map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</optgroup>
                  <optgroup label="Agencies">{[...(o.byType.get('agency') ?? [])].sort((a, b) => a.name.localeCompare(b.name)).map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</optgroup>
                </select></Filter>
              <Filter label="Procurement mechanism" off={!applies.includes('mech')}>
                <select className={inp} value={p.mech ?? ''} onChange={(ev) => set({ mech: ev.target.value || null })}>
                  <option value="">Any</option>{Object.entries(MECHANISMS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Filter>
              <Filter label="Evidence quality" off={!applies.includes('level')}>
                <select className={inp} value={p.level ?? ''} onChange={(ev) => set({ level: ev.target.value || null })}>
                  <option value="">Any</option>{LEVEL_ORDER.map((l) => <option key={l} value={l}>Has {LEVEL_LABEL[l].toLowerCase()} relationships</option>)}</select></Filter>
              <Filter label="Strategic priority" off={!applies.includes('priority')}>
                <select className={inp} value={p.priority ?? ''} onChange={(ev) => set({ priority: ev.target.value || null })}>
                  <option value="">Any</option>{(o.byType.get('priority') ?? []).map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</select></Filter>
              {type === 'org' && <Filter label="Record mix">
                <select className={inp} value={p.has ?? ''} onChange={(ev) => set({ has: ev.target.value || null })}>
                  <option value="">Any</option><option value="both">Patents and procurement</option><option value="ip_only">Patents, no procurement records</option>
                  <option value="proc_only">Procurement, no patent records</option></select>
                <label className="mt-1 flex items-center gap-1.5 text-[12px] text-ink-2"><input type="checkbox" checked={!!p.new} onChange={() => set({ new: p.new ? null : '1' })} />New entrant in a technology ({o.windows.new_since}+)</label>
                <label className="mt-1 flex items-center gap-1.5 text-[12px] text-ink-2">At least <input className="w-10 border border-line bg-surface px-1" defaultValue={p.minareas ?? ''} key={`m${p.minareas}`} onBlur={(ev) => set({ minareas: ev.target.value || null })} /> areas</label>
              </Filter>}
              {type === 'technology' && <Filter label="Gap pattern (areas)">
                <select className={inp} value={p.pattern ?? ''} onChange={(ev) => set({ pattern: ev.target.value || null })}>
                  <option value="">Any</option><option value="A">A · concentrated on both sides</option><option value="B">B · distributed invention, concentrated buying</option>
                  <option value="C">C · concentrated invention, distributed buying</option><option value="D">D · distributed on both</option></select></Filter>}
                </div>
              </details>
            </div>
          </Panel>
        </aside>

        {/* ------------------------------------------------------------------ center: results and analysis */}
        <section className="min-w-0 space-y-3">
          <div className="flex flex-wrap items-baseline justify-between gap-2 border border-line bg-surface px-3 py-2">
            <div className="text-[13px]"><span className="font-semibold tabular text-ink">{int(rows.length)}</span> <span className="text-ink-2">{TYPE[type].plural.toLowerCase()}</span>
              {active.map(([k, v]) => <Chip key={k} onClear={() => set({ [k]: null })}>{chipLabel(o, k, v)}</Chip>)}
              {active.some(([k]) => !applies.includes(k) && k !== 'q') && <span className="ml-2 text-[11px] text-muted">(some filters do not apply to {TYPE[type].plural.toLowerCase()})</span>}
            </div>
            <span className="text-[11px] text-muted">Click a row for context · ⌘/Ctrl-click to open its page · tick up to 4 to compare</span>
          </div>
          <RelevantFindings o={o} p={p} type={type} />
          {cmp.length >= 2 && <Compare o={o} ids={cmp} onClear={() => set({ cmp: null })} />}
          {type === 'org' && rows.length > 0 && <CohortMix o={o} rows={rows} />}
          <div className="border border-line bg-surface">
            <div className="overflow-x-auto"><table className="w-full min-w-[720px] text-[12.5px]">
              <thead className="border-b border-line bg-surface-2/50"><tr><th className={`${th} w-6`} />
                {cols.map(([k, label, numeric]) => <th key={k} className={`${th} ${numeric ? 'text-right' : ''}`}>
                  {numeric ? <button className={sortKey === k ? 'text-accent-ink' : 'hover:text-ink'} onClick={() => set({ sort: k, dir: sortKey === k && dir === -1 ? 'asc' : null })}>
                    {label}{sortKey === k ? (dir === -1 ? ' ▼' : ' ▲') : ''}</button> : label}</th>)}</tr></thead>
              <tbody>{sorted.slice(0, limit).map((r) => (
                <tr key={r.e.id} onClick={() => set({ sel: r.e.id })} className={`cursor-pointer border-b border-line last:border-0 ${sel?.id === r.e.id ? 'bg-info-bg' : 'hover:bg-surface-2/60'}`}>
                  <td className="px-2" onClick={(ev) => ev.stopPropagation()}><input type="checkbox" aria-label={`Compare ${r.e.name}`} checked={cmp.includes(r.e.id)} onChange={() => toggleCmp(r.e.id)} /></td>
                  {cols.map(([k, , numeric, render]) => <td key={k} className={`${td} ${numeric ? 'text-right tabular' : ''}`}>{render(o, r, (id) => set({ sel: id }))}</td>)}
                </tr>))}</tbody></table></div>
            {rows.length === 0 && <p className="px-3 py-6 text-center text-[12.5px] text-muted">Nothing matches these filters. The graph holds the records behind the research views, so a missing
              match is not evidence that no such activity exists.</p>}
            {rows.length > limit && <button onClick={() => setLimit(limit + 100)} className="w-full border-t border-line py-1.5 text-[12px] text-accent-ink hover:bg-surface-2">Show more ({int(rows.length - limit)} remaining)</button>}
          </div>
        </section>

        {/* ------------------------------------------------------------------ right: context and evidence */}
        <aside className="lg:sticky lg:top-16 lg:max-h-[calc(100vh-5rem)] lg:overflow-y-auto">
          {sel ? <Preview o={o} e={sel} onSelect={(id) => set({ sel: id })} onClose={() => set({ sel: null })} />
            : <Panel title="Context and evidence"><p className="text-[12.5px] text-ink-2">Select a row to see its relationships, key figures and source records here
              without leaving the investigation.</p><div className="mt-3 space-y-1 text-[11.5px] text-muted">{LEVEL_ORDER.map((l) => <div key={l} className="flex items-start gap-2"><LevelBadge level={l} o={o} /><span>{o.levels[l]}</span></div>)}</div></Panel>}
        </aside>
      </div>
    </div>
  )
}

const inp = 'w-full border border-line bg-surface px-2 py-1 text-[12px] text-ink focus:border-accent focus:outline-none'
function Filter({ label, off, children }: { label: string; off?: boolean; children: ReactNode }) {
  if (off) return null   // a filter that cannot apply to this type is hidden, not greyed out
  return <div><div className="eyebrow mb-1">{label}</div>{children}</div>
}
function Chip({ children, onClear }: { children: ReactNode; onClear: () => void }) {
  return <span className="ml-2 inline-flex items-center gap-1 border border-line bg-surface-2 px-1.5 py-px text-[11.5px] text-ink-2">{children}<button aria-label="Remove filter" onClick={onClear} className="text-muted hover:text-ink">×</button></span>
}
function chipLabel(o: Ontology, k: string, v: string): string {
  if (['tech', 'agency', 'priority'].includes(k)) return o.byId.get(v)?.name ?? v
  if (k === 'cohort') return v.split(',').map((c) => o.cohort_labels[c] ?? c).join(' or ')
  if (k === 'level') return `has ${LEVEL_LABEL[v as Level]?.toLowerCase()}`
  if (k === 'mech') return MECHANISMS[v] ?? v
  if (k === 'has') return ({ both: 'patents + procurement', ip_only: 'patents, no procurement records', proc_only: 'procurement only' } as P)[v] ?? v
  if (k === 'new') return `new entrant ${o.windows.new_since}+`
  if (k === 'minareas') return `≥${v} areas`
  if (k === 'pattern') return `pattern ${v}`
  if (k === 'from') return `from ${v}`
  if (k === 'to') return `to ${v}`
  return `“${v}”`
}

const areas = (o: Ontology) => (o.byType.get('technology') ?? []).filter((t) => t.level === 'area').sort((a, b) => a.name.localeCompare(b.name))
const specs = (o: Ontology, areaId: string) => rels(o, areaId, 'in', 'part_of').map((r) => o.byId.get(r.s)!).sort((a, b) => a.name.localeCompare(b.name))

// ------------------------------------------------------------------------------------------------ metrics
const orgCache = new WeakMap<Entity, Record<string, number>>()
function orgMetrics(o: Ontology, e: Entity) {
  let m = orgCache.get(e)
  if (!m) {
    const recs = recordsOf(o, e.id)
    const act = rels(o, e.id, 'out', 'active_in')
    const areaSet = new Set(act.map((r) => o.byId.get(r.o)?.area))
    rels(o, e.id, 'out', ['invents_in', 'paid_in']).forEach((r) => areaSet.add(o.byId.get(r.o)?.area))
    m = {
      techs: act.length, areas: [...areaSet].filter(Boolean).length,
      contracts: recs.filter((x) => x.e.type === 'contract').length, otas: recs.filter((x) => x.e.type === 'ota').length,
      patents: recs.filter((x) => x.e.type === 'patent').length,
      degree: e.degree,
      confirmed: [...(o.out.get(e.id) ?? []), ...(o.inn.get(e.id) ?? [])].filter((r) => r.l === 'confirmed').length,
    }
    orgCache.set(e, m)
  }
  return m
}
function metrics(o: Ontology, e: Entity): Record<string, number> {
  if (e.type === 'org') return orgMetrics(o, e)
  if (e.type === 'technology') {
    const s = e.summary
    return { value: s?.value_recent ?? e.gap?.procurement.all?.dollars ?? 0, growth: s?.value_growth ?? NaN, patents: s?.patents_recent ?? e.gap?.patents.inventions ?? 0,
      surge: s?.patent_surge ?? NaN, orgs: s?.companies ?? rels(o, e.id, 'in', 'active_in').length, new: s?.new_entrants ?? NaN, degree: e.degree }
  }
  if (e.type === 'agency' || e.type === 'branch' || e.type === 'priority') {
    const recs = rels(o, e.id, 'in', ['buyer', 'owned_by', 'serves'])
    return { records: recs.length, orgs: rels(o, e.id, 'in', 'customer').length, degree: e.degree }
  }
  return { year: yearOf(e) ?? 0, value: Number(e.value ?? e.obligated ?? 0), degree: e.degree }
}

// Human labels and formats for the metrics shown in Preview and Compare.
const METRIC_LABEL: Record<string, string> = {
  techs: 'Technologies', areas: 'Tech areas', contracts: 'Contract records', otas: 'OT records', patents: 'Patent records',
  confirmed: 'Confirmed links', value: 'Value', growth: 'Value growth', surge: 'Patent surge', orgs: 'Organizations',
  new: 'New entrants', records: 'Records', year: 'Year',
}
const fmtMetric = (k: string, v: number) => (k === 'value' ? usdShort(v) : k === 'growth' || k === 'surge' ? pc(v) : k === 'year' ? (v ? String(v) : '–') : n(v))

type Col = [string, string, boolean, (o: Ontology, r: Row, sel: (id: string) => void) => ReactNode]
const nameCol = (label = 'Name'): Col => ['name', label, false, (_o, r) => <span className="font-medium"><a href={hrefOf(r.e.id)} onClick={(ev) => { if (!(ev.metaKey || ev.ctrlKey)) ev.preventDefault() }} className="text-ink hover:text-accent-ink hover:underline">{r.e.name}</a></span>]
const owners = (o: Ontology, id: string) => rels(o, id, 'in', ['awarded', 'holds', 'ot_recipient']).map((r) => o.byId.get(r.s)?.name).filter(Boolean).slice(0, 2).join(', ')
const techNames = (o: Ontology, id: string) => rels(o, id, 'out', 'tagged').map((r) => o.byId.get(r.o)?.name).join(', ')
const n = (v: number | undefined) => (v == null || Number.isNaN(v) ? '–' : int(v))
const pc = (v: number | undefined) => (v == null || Number.isNaN(v) ? '–' : `${v > 0 ? '+' : ''}${Math.round(v)}%`)

const COLS: Record<EType, Col[]> = {
  org: [nameCol('Organization'), ['cohort', 'Cohort', false, (o, r) => <CohortTag o={o} cohort={r.e.cohort} />],
    ['techs', 'Techs', true, (_o, r) => n(r.m.techs)], ['areas', 'Areas', true, (_o, r) => n(r.m.areas)],
    ['contracts', 'Contracts', true, (_o, r) => n(r.m.contracts)], ['otas', 'OTs', true, (_o, r) => n(r.m.otas)],
    ['patents', 'Patents', true, (_o, r) => n(r.m.patents)], ['confirmed', 'Confirmed', true, (_o, r) => n(r.m.confirmed)],
  ],
  technology: [nameCol('Technology'), ['level', 'Level', false, (o, r) => <span className="text-[11.5px] text-ink-2">{r.e.level === 'area' ? 'Area' : o.byId.get(`tech:area.${r.e.area}`)?.name}</span>],
    ['value', 'Announced $ / obligations', true, (_o, r) => usdShort(r.m.value)], ['growth', 'Value growth', true, (_o, r) => pc(r.m.growth)],
    ['patents', 'Inventions', true, (_o, r) => n(r.m.patents)], ['surge', 'Patent surge', true, (_o, r) => pc(r.m.surge)],
    ['orgs', 'Orgs', true, (_o, r) => n(r.m.orgs)], ['new', 'New entrants', true, (_o, r) => n(r.m.new)],
    ['pattern', 'Gap', false, (_o, r) => r.e.gap?.pattern ?? ''],
  ],
  contract: [['year', 'Date', true, (_o, r) => r.e.date ?? r.m.year ?? '–'], nameCol('Contract'), ['value', 'Value', true, (_o, r) => usdShort(r.m.value)],
    ['src', 'Source', false, (_o, r) => <span className="text-[11px] text-ink-2">{r.e.source === 'usaspending' ? 'USAspending' : 'Announcement'}</span>],
    ['who', 'Recipient', false, (o, r) => owners(o, r.e.id)], ['tech', 'Technologies', false, (o, r) => <span className="text-[11.5px] text-ink-2">{techNames(o, r.e.id)}</span>]],
  ota: [['year', 'Date', true, (_o, r) => r.e.date ?? '–'], nameCol('Agreement'), ['value', 'Obligated', true, (_o, r) => usdShort(r.m.value)],
    ['stage', 'Stage', false, (_o, r) => r.e.stage ?? '–'], ['who', 'Recipient', false, (o, r) => owners(o, r.e.id)]],
  patent: [['year', 'Year', true, (_o, r) => r.m.year || '–'], nameCol('Title'), ['who', 'Owner', false, (o, r) => owners(o, r.e.id)],
    ['tech', 'Technologies', false, (o, r) => <span className="text-[11.5px] text-ink-2">{techNames(o, r.e.id)}</span>]],
  agency: [nameCol('Agency'), ['abbr', 'Abbr.', false, (_o, r) => r.e.abbreviation], ['records', 'Records', true, (_o, r) => n(r.m.records)], ['orgs', 'Organizations paid', true, (_o, r) => n(r.m.orgs)]],
  branch: [nameCol('Branch'), ['abbr', 'Abbr.', false, (_o, r) => r.e.abbreviation], ['records', 'Records', true, (_o, r) => n(r.m.records)], ['orgs', 'Organizations paid', true, (_o, r) => n(r.m.orgs)]],
  priority: [nameCol('Priority'), ['group', 'Group', false, (_o, r) => (r.e.group ?? '').replace(/_/g, ' ')], ['records', 'Records matched', true, (_o, r) => n(r.m.records)]],
}

// ------------------------------------------------------------------------------------------------ analysis blocks
function RelevantFindings({ o, p, type }: { o: Ontology; p: P; type: EType }) {
  const want = new Set<string>()
  const tech = p.tech ? o.byId.get(p.tech) : null
  if (tech) { want.add('innovation-procurement-gap'); want.add('decentralization-by-technology'); if (tech.area === 'directed_energy') want.add('unlinked-inventors') }
  if (p.cohort?.includes('neo_prime') || p.cohort?.includes('scaled_entrant') || p.mech === 'ot_prototype') want.add('prototype-entrants')
  if (p.cohort?.includes('traditional')) want.add('prime-contract-share')
  if (p.level === 'unobservable' || p.has === 'ip_only') { want.add('unlinked-inventors'); want.add('patents-predict-contracts') }
  if (p.level === 'potential') want.add('citation-validation')
  if (type === 'patent' && !want.size) want.add('inventor-concentration')
  const fs = o.findings.filter((f) => want.has(f.id)).slice(0, 3)
  if (!fs.length) return null
  return (
    <div className={`grid gap-px border border-line bg-[var(--border)] ${['', 'sm:grid-cols-1', 'sm:grid-cols-2', 'sm:grid-cols-3'][fs.length]}`}>
      {fs.map((f: Finding) => <Link key={f.id} to={`/findings/${f.id}`} className="bg-surface px-3 py-2 hover:bg-surface-2">
        <div className="eyebrow eyebrow-accent">Research finding</div><div className="text-[12.5px] font-medium text-ink">{f.title}</div>
        <div className="mt-0.5 line-clamp-2 text-[11.5px] text-ink-2">{f.statement}</div></Link>)}
    </div>
  )
}

function CohortMix({ o, rows }: { o: Ontology; rows: Row[] }) {
  const m = new Map<string, number>(); rows.forEach((r) => m.set(r.e.cohort ?? 'other', (m.get(r.e.cohort ?? 'other') ?? 0) + 1))
  const tot = rows.length
  const order = ['traditional', 'scaled_entrant', 'neo_prime', 'university', 'government', 'other']
  return (
    <div className="border border-line bg-surface px-3 py-2">
      <div className="eyebrow mb-1">Results by organization classification</div>
      <div className="flex h-3 w-full overflow-hidden">{order.filter((c) => m.get(c)).map((c) => <div key={c} title={`${o.cohort_labels[c]}: ${m.get(c)}`} style={{ width: `${(100 * m.get(c)!) / tot}%`, background: `var(--s${order.indexOf(c) + 1})` }} />)}</div>
      <div className="mt-1 flex flex-wrap gap-x-3 text-[11px] text-ink-2">{order.filter((c) => m.get(c)).map((c) => <span key={c} className="flex items-center gap-1"><span className="inline-block h-2 w-2" style={{ background: `var(--s${order.indexOf(c) + 1})` }} />{o.cohort_labels[c]} {m.get(c)}</span>)}</div>
    </div>
  )
}

function Compare({ o, ids, onClear }: { o: Ontology; ids: string[]; onClear: () => void }) {
  const es = ids.map((id) => o.byId.get(id)!)
  const keys = Object.keys(metrics(o, es[0])).filter((k) => k !== 'degree')
  return (
    <Panel title="Comparison" actions={<button onClick={onClear} className="text-[11px] text-accent-ink hover:underline">Clear</button>} pad={false}>
      <div className="overflow-x-auto"><table className="w-full text-[12.5px]"><thead><tr className="border-b border-line"><th className={th}>Measure</th>{es.map((e) => <th key={e.id} className={th}><EntityLink e={e} chip={false} /></th>)}</tr></thead>
        <tbody>{keys.map((k) => <tr key={k} className="border-b border-line last:border-0"><td className={`${td} text-ink-2`}>{METRIC_LABEL[k] ?? k}</td>{es.map((e) => <td key={e.id} className={`${td} tabular`}>{fmtMetric(k, metrics(o, e)[k])}</td>)}</tr>)}
          <tr><td className={`${td} text-ink-2`}>Classification</td>{es.map((e) => <td key={e.id} className={`${td} text-[11.5px]`}>{e.cohort ? o.cohort_labels[e.cohort] : e.level ?? TYPE[e.type].label}</td>)}</tr>
          {es[0].type === 'org' && <tr><td className={`${td} text-ink-2`}>Shared technologies</td><td colSpan={es.length} className={`${td} text-[11.5px]`}>{(() => {
            const sets = es.map((e) => new Set(rels(o, e.id, 'out', 'active_in').map((r) => r.o)))
            const shared = [...sets[0]].filter((t) => sets.every((s) => s.has(t)))
            return shared.length ? shared.map((t) => o.byId.get(t)!.name).join(', ') : 'none in common'
          })()}</td></tr>}
        </tbody></table></div>
    </Panel>
  )
}

function Preview({ o, e, onSelect, onClose }: { o: Ontology; e: Entity; onSelect: (id: string) => void; onClose: () => void }) {
  const m = metrics(o, e)
  return (
    <Panel title={<span className="flex items-center gap-2 normal-case tracking-normal"><TypeChip type={e.type} /><span className="font-sans text-[13px]">{e.name}</span></span>}
      actions={<button onClick={onClose} aria-label="Close preview" className="text-muted hover:text-ink">×</button>}>
      <div className="space-y-3">
        <div className="text-[11.5px] text-ink-2">{e.type === 'org' ? o.cohort_labels[e.cohort ?? ''] : TYPE[e.type].label}{e.pilot ? ` · ${PILOT_LABEL[e.pilot.evidence]}` : ''}</div>
        <dl className="grid grid-cols-3 gap-px border border-line bg-[var(--border)] text-center">{Object.entries(m).filter(([k]) => k !== 'degree').slice(0, 6).map(([k, v]) => (
          <div key={k} className="bg-surface px-1 py-1"><dt className="eyebrow truncate" title={METRIC_LABEL[k] ?? k}>{METRIC_LABEL[k] ?? k}</dt><dd className="text-[13px] font-semibold tabular">{fmtMetric(k, v)}</dd></div>))}</dl>
        {e.what && <p className="text-[12px] text-ink-2">{e.what}</p>}
        <RelationGroups o={o} id={e.id} limit={4} onSelect={onSelect} />
        <Link to={hrefOf(e.id)} className="block border border-accent px-3 py-1.5 text-center text-[12.5px] font-medium text-accent-ink hover:bg-info-bg">Open full profile →</Link>
      </div>
    </Panel>
  )
}
