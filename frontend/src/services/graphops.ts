// Read-only aggregations over the entity graph, shared by entity pages and the explorer. Each one follows explicit
// relations and keeps the weakest evidence level on the path, so a summary never looks stronger than its links.
import { LEVEL_ORDER, rels, type Entity, type Level, type Ontology } from './ontology'

export interface Agg { e: Entity; n: number; value: number; level: Level }

function bump(m: Map<string, Agg>, o: Ontology, id: string, value: number, level: Level) {
  const e = o.byId.get(id)
  if (!e) return
  const a = m.get(id) ?? { e, n: 0, value: 0, level }
  a.n += 1; a.value += value
  if (LEVEL_ORDER.indexOf(level) > LEVEL_ORDER.indexOf(a.level)) a.level = level   // keep the weakest link
  m.set(id, a)
}
const sorted = (m: Map<string, Agg>) => [...m.values()].sort((a, b) => b.n - a.n || b.value - a.value)
const recValue = (e: Entity) => Number(e.value ?? e.obligated ?? 0) || 0

/** Organizations behind a set of records (awardees, owners, OT recipients). */
export function orgsOfRecords(o: Ontology, recIds: string[]): Agg[] {
  const m = new Map<string, Agg>()
  recIds.forEach((id) => {
    const rec = o.byId.get(id)
    if (!rec) return
    rels(o, id, 'in', ['awarded', 'holds', 'ot_recipient']).forEach((r) => bump(m, o, r.s, recValue(rec), r.l))
  })
  return sorted(m)
}

/** Technologies of a set of records (keyword rules, so at best inferred). */
export function techsOfRecords(o: Ontology, recIds: string[], level?: 'area' | 'specific'): Agg[] {
  const m = new Map<string, Agg>()
  recIds.forEach((id) => {
    const rec = o.byId.get(id)
    rels(o, id, 'out', 'tagged').forEach((r) => {
      const t = o.byId.get(r.o)
      if (!t) return
      if (!level || t.level === level) bump(m, o, t.id, rec ? recValue(rec) : 0, 'inferred')
      if (level === 'area' && t.level === 'specific') bump(m, o, `tech:area.${t.area}`, rec ? recValue(rec) : 0, 'inferred')
    })
  })
  return sorted(m)
}

/** Buying agencies / owning branches of a set of records. */
export function agenciesOfRecords(o: Ontology, recIds: string[]): Agg[] {
  const m = new Map<string, Agg>()
  recIds.forEach((id) => {
    const rec = o.byId.get(id)
    rels(o, id, 'out', ['buyer', 'owned_by']).forEach((r) => bump(m, o, r.o, rec ? recValue(rec) : 0, r.l))
  })
  return sorted(m)
}

export function prioritiesOfRecords(o: Ontology, recIds: string[]): Agg[] {
  const m = new Map<string, Agg>()
  recIds.forEach((id) => rels(o, id, 'out', 'serves').forEach((r) => bump(m, o, r.o, 0, r.l)))
  return sorted(m)
}

/** Records tagged to a technology (an area includes its specific technologies). */
export function recordsOfTech(o: Ontology, techId: string): Entity[] {
  const t = o.byId.get(techId)
  const ids = new Set<string>([techId])
  if (t?.level === 'area') rels(o, techId, 'in', 'part_of').forEach((r) => ids.add(r.s))
  const out = new Map<string, Entity>()
  ids.forEach((tid) => rels(o, tid, 'in', 'tagged').forEach((r) => { const e = o.byId.get(r.s); if (e) out.set(e.id, e) }))
  return [...out.values()]
}

/** Specific technologies of an area. */
export function specificsOf(o: Ontology, areaId: string): Entity[] {
  return rels(o, areaId, 'in', 'part_of').map((r) => o.byId.get(r.s)!).filter((e) => e?.type === 'technology')
}

/** Organizations sharing technologies with an organization: a derived peer list, not a relationship. */
export function peersOf(o: Ontology, orgId: string, limit = 12): { e: Entity; shared: Entity[] }[] {
  const mine = new Set(rels(o, orgId, 'out', 'active_in').map((r) => r.o))
  const m = new Map<string, Set<string>>()
  mine.forEach((t) => rels(o, t, 'in', 'active_in').forEach((r) => {
    if (r.s === orgId) return
    const s = m.get(r.s) ?? new Set(); s.add(t); m.set(r.s, s)
  }))
  return [...m.entries()].filter(([, s]) => s.size >= 2).sort((a, b) => b[1].size - a[1].size || (o.byId.get(b[0])!.degree - o.byId.get(a[0])!.degree))
    .slice(0, limit).map(([id, s]) => ({ e: o.byId.get(id)!, shared: [...s].map((t) => o.byId.get(t)!) }))
}

export const stageOf = (e: Entity): string | null => {
  const s = (e.stage ?? '').toLowerCase()
  if (!s) return null
  if (s.includes('prototype')) return 'prototype'
  if (s.includes('production')) return 'production'
  if (s.includes('research')) return 'research'
  return s
}
