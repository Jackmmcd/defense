// The search engine behind every page. One query is matched against companies, technologies and records (contracts,
// OT agreements, patents) in the entity graph, then expanded along its relations, the way a search engine follows
// links: a company query also returns that company's records, and a technology query returns the records tagged to
// it and the companies active in it. Every expanded result says why it is there ("via").
import { recordsOfTech, stageOf } from './graphops'
import { rels, techsOf, yearOf, type EType, type Entity, type Ontology } from './ontology'

export type Scope = 'all' | 'company' | 'technology' | 'contract' | 'ota' | 'patent'
export type ListScope = Exclude<Scope, 'all'>

export const SCOPES: { k: Scope; label: string; short: string }[] = [
  { k: 'all', label: 'All', short: 'All' },
  { k: 'company', label: 'Companies', short: 'Companies' },
  { k: 'technology', label: 'Technologies', short: 'Tech' },
  { k: 'contract', label: 'Contracts', short: 'Contracts' },
  { k: 'ota', label: 'OT agreements', short: 'OTs' },
  { k: 'patent', label: 'Patents', short: 'Patents' },
]
export const SCOPE_OF: Record<EType, ListScope | null> = {
  org: 'company', technology: 'technology', contract: 'contract', ota: 'ota', patent: 'patent', agency: null, branch: null, priority: null,
}
export const isScope = (s: string | null): s is Scope => SCOPES.some((x) => x.k === s)

/** `expanded`: reached by following a relation from a matched company or technology, not by matching the text. */
export interface Result { e: Entity; score: number; via?: string; expanded?: boolean }
export interface Results {
  q: string; words: string[]; ms: number
  lists: Record<ListScope, Result[]>
  agencies: Result[]
  total: number
}

export const norm = (s: string) => s.toLowerCase().normalize('NFKD').replace(/[^\p{L}\p{N}]+/gu, ' ').trim()
export const wordsOf = (q: string) => norm(q).split(' ').filter(Boolean)

// ------------------------------------------------------------------------------------------- per-company figures
export interface OrgStats {
  contracts: number; contractValue: number; otas: number; otValue: number; patents: number
  first: number | null; last: number | null; techs: { e: Entity; value: number; awards: number; patents: number }[]
}
const statsCache = new WeakMap<Ontology, Map<string, OrgStats>>()

/** Records and technology exposure of one company, from the graph (computed once per company). */
export function orgStats(o: Ontology, id: string): OrgStats {
  let m = statsCache.get(o)
  if (!m) { m = new Map(); statsCache.set(o, m) }
  const hit = m.get(id)
  if (hit) return hit
  const s: OrgStats = { contracts: 0, contractValue: 0, otas: 0, otValue: 0, patents: 0, first: null, last: null, techs: [] }
  for (const r of rels(o, id, 'out', ['awarded', 'holds', 'ot_recipient'])) {
    const rec = o.byId.get(r.o)
    if (!rec) continue
    if (rec.type === 'contract') { s.contracts++; s.contractValue += Number(rec.value ?? rec.obligated ?? 0) || 0 }
    else if (rec.type === 'ota') { s.otas++; s.otValue += Number(rec.obligated ?? 0) || 0 }
    else if (rec.type === 'patent') s.patents++
    const y = yearOf(rec)
    if (y) { s.first = Math.min(s.first ?? y, y); s.last = Math.max(s.last ?? y, y) }
  }
  s.techs = rels(o, id, 'out', 'active_in').map((r) => ({
    e: o.byId.get(r.o)!, value: Number(r.a?.value ?? 0), awards: Number(r.a?.awards ?? 0), patents: Number(r.a?.patents ?? 0),
  })).filter((t) => t.e).sort((a, b) => b.value - a.value || b.patents - a.patents)
  m.set(id, s)
  return s
}

/** Records tagged to a technology, split by kind, plus the companies active in it. */
export function techStats(o: Ontology, id: string) {
  const recs = recordsOfTech(o, id)
  const t = o.byId.get(id)
  const ids = new Set([id])
  if (t?.level === 'area') rels(o, id, 'in', 'part_of').forEach((r) => ids.add(r.s))
  const orgs = new Set<string>()
  ids.forEach((tid) => rels(o, tid, 'in', 'active_in').forEach((r) => orgs.add(r.s)))
  return {
    recs, orgs: orgs.size,
    contracts: recs.filter((r) => r.type === 'contract').length,
    otas: recs.filter((r) => r.type === 'ota').length,
    patents: recs.filter((r) => r.type === 'patent').length,
  }
}

export const recValue = (e: Entity) => Number(e.value ?? e.obligated ?? 0) || 0

/** Companies behind a record. */
export function partiesOf(o: Ontology, recId: string): Entity[] {
  return rels(o, recId, 'in', ['awarded', 'holds', 'ot_recipient']).map((r) => o.byId.get(r.s)!).filter(Boolean)
}
export function buyersOf(o: Ontology, recId: string): Entity[] {
  return rels(o, recId, 'out', ['buyer', 'owned_by']).map((r) => o.byId.get(r.o)!).filter(Boolean)
}

// ------------------------------------------------------------------------------------------- matching
const SEARCHABLE: EType[] = ['org', 'technology', 'contract', 'ota', 'patent', 'agency', 'branch']

function haystack(e: Entity) {
  const name = norm(e.name)
  const aliases = (e.aliases ?? []).map((a) => norm(a.name))
  const extra = [e.syn, e.abbreviation, e.doc_id, e.piid, e.record_id != null ? String(e.record_id) : '', e.what, e.parent]
    .filter(Boolean).map((x) => norm(String(x)))
  return { name, aliases, all: [name, ...aliases, ...extra].join(' | ') }
}

/** Run a query. Synchronous and fast (a few thousand entities); results are complete, not truncated. */
export function runSearch(o: Ontology, q: string): Results {
  const t0 = performance.now()
  const words = wordsOf(q)
  const lists: Record<ListScope, Result[]> = { company: [], technology: [], contract: [], ota: [], patent: [] }
  const agencies: Result[] = []
  if (!words.length) return { q, words, ms: 0, lists, agencies, total: 0 }
  const full = words.join(' ')
  const found = new Map<string, Result>()

  // 1. direct matches: name, alias, synonyms, identifiers, description
  for (const e of o.entities) {
    if (!SEARCHABLE.includes(e.type)) continue
    const h = haystack(e)
    if (!words.every((w) => h.all.includes(w))) continue
    let score: number
    let via: string | undefined
    if (h.name === full) score = 100
    else if (h.name.startsWith(full)) score = 70
    else if (words.every((w) => h.name.split(' ').some((t) => t.startsWith(w)))) score = 50
    else if (words.every((w) => h.name.includes(w))) score = 32
    else {
      const al = (e.aliases ?? []).find((a) => words.every((w) => norm(a.name).includes(w)))
      if (al) { score = h.aliases.some((a) => a === full || a.startsWith(full)) ? 60 : 40; via = `Published as “${al.name}”` }
      else if (e.syn && words.every((w) => norm(e.syn!).includes(w))) { score = 45; via = `Also known as: ${e.syn}` }
      else score = 20
    }
    if (e.type === 'org' || e.type === 'technology') score += 10
    score += Math.log2(1 + e.degree) * 2
    found.set(e.id, { e, score, via })
  }

  // 2. follow relations from strong company and technology matches
  const strong = [...found.values()].filter((r) => r.score >= 50)
  const add = (e: Entity | undefined, score: number, via: string) => {
    if (!e || found.has(e.id)) return
    found.set(e.id, { e, score, via: via || undefined, expanded: true })
  }
  for (const s of strong) {
    if (s.e.type === 'org') {
      for (const r of rels(o, s.e.id, 'out', ['awarded', 'holds', 'ot_recipient'])) {
        const rec = o.byId.get(r.o)
        add(rec, s.score * 0.4 + Math.log10(1 + (rec ? recValue(rec) : 0)), '')
      }
    } else if (s.e.type === 'technology') {
      for (const rec of recordsOfTech(o, s.e.id)) add(rec, s.score * 0.3 + Math.log10(1 + recValue(rec)), `Technology: ${s.e.name}`)
      const ids = [s.e.id, ...(s.e.level === 'area' ? rels(o, s.e.id, 'in', 'part_of').map((r) => r.s) : [])]
      for (const tid of ids) for (const r of rels(o, tid, 'in', 'active_in')) {
        const v = Number(r.a?.value ?? 0), p = Number(r.a?.patents ?? 0)
        add(o.byId.get(r.s), s.score * 0.35 + Math.log10(1 + v) + Math.log2(1 + p), `Active in ${o.byId.get(tid)?.name ?? s.e.name}`)
      }
    }
  }

  for (const r of found.values()) {
    const sc = SCOPE_OF[r.e.type]
    if (sc) lists[sc].push(r)
    else if (r.e.type === 'agency' || r.e.type === 'branch') agencies.push(r)
  }
  Object.values(lists).forEach((l) => l.sort((a, b) => b.score - a.score))
  agencies.sort((a, b) => b.score - a.score)
  const total = Object.values(lists).reduce((n, l) => n + l.length, 0)
  return { q, words, ms: performance.now() - t0, lists, agencies, total }
}

/** Quick suggestions for the type-ahead: the best few per kind. */
export function suggest(o: Ontology, q: string) {
  const r = runSearch(o, q)
  return [
    ...r.lists.company.filter((x) => !x.expanded).slice(0, 5), ...r.lists.technology.slice(0, 3), ...r.agencies.slice(0, 2),
    ...(['contract', 'ota', 'patent'] as const).flatMap((k) => r.lists[k].filter((x) => !x.expanded).slice(0, 2)),
  ]
}

// ------------------------------------------------------------------------------------------- record lists
export type Sort = 'relevance' | 'newest' | 'oldest' | 'value' | 'name'
export const SORT_LABEL: Record<Sort, string> = { relevance: 'Relevance', newest: 'Newest', oldest: 'Oldest', value: 'Largest value', name: 'A–Z' }

export function sortResults(rows: Result[], sort: Sort): Result[] {
  const out = [...rows]
  const y = (e: Entity) => e.date ?? (yearOf(e) ? String(yearOf(e)) : '')
  if (sort === 'newest') out.sort((a, b) => y(b.e).localeCompare(y(a.e)))
  else if (sort === 'oldest') out.sort((a, b) => (y(a.e) || '9').localeCompare(y(b.e) || '9'))
  else if (sort === 'value') out.sort((a, b) => recValue(b.e) - recValue(a.e))
  else if (sort === 'name') out.sort((a, b) => a.e.name.localeCompare(b.e.name))
  return out
}

/** Distinct years of a set of records, newest first. */
export function yearsOf(rows: Entity[]): number[] {
  return [...new Set(rows.map(yearOf).filter((y): y is number => !!y))].sort((a, b) => b - a)
}

export { stageOf, techsOf, yearOf }

// ------------------------------------------------------------------------------------------- remembered query
const LAST = 'last-search'
export const rememberSearch = (qs: string) => { try { sessionStorage.setItem(LAST, qs) } catch { /* unavailable */ } }
export const lastSearch = () => { try { return sessionStorage.getItem(LAST) ?? '' } catch { return '' } }
