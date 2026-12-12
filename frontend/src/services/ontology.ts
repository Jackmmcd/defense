// The entity graph every page navigates (backend/ontology/build.py, served at /api/ontology).
// Loaded once, indexed in memory: entities by id, relations by source and by target, a search index, and the
// per-entity facets the explorer filters on. Nothing here computes a new measure; it only follows relations.
import bundledUrl from '../../../storage/ontology/ontology.json?url'
import { STATIC } from './staticData'

export type EType = 'org' | 'technology' | 'patent' | 'contract' | 'ota' | 'agency' | 'branch' | 'priority'
export type Level = 'confirmed' | 'inferred' | 'potential' | 'unobservable' | 'definitional'

export interface Alias { name: string; rule: string; source: string }
export interface TechSummary {
  value_recent: number; value_prior: number; value_growth: number | null; awards_recent: number; awards_prior: number
  awards_growth: number | null; patents_recent: number; patents_prior: number; patent_surge: number | null
  new_entrants: number; companies: number; new_entrant_value_share: number | null
  cohort_value_share: Record<string, number>; top_new: string[]
}
export interface Dist { organizations: number; hhi: number; top4: number; cohort_share: Record<string, number>; top: { group: string; share: number }[] }
export interface Entity {
  id: string; type: EType; name: string; degree: number
  // org
  cohort?: string; aliases?: Alias[]; company_ids?: number[]; consortium_manager?: boolean
  neo?: { key: string; segment: string; ueis: string[]; scaled: boolean }
  pilot?: { market: string; evidence: 'direct_confirmed' | 'indirect_confirmed' | 'knowledge_signal' | 'unresolved'; market_patents: number }
  obligations?: { fiscal_years: number[]; contracts: number[]; ot: number[]; total: number[]; provisional_fy?: number }
  // technology
  level?: 'area' | 'specific'; area?: string; group?: string; syn?: string; framework?: string; summary?: TechSummary
  years_contract?: { y: number; awards: number; value: number }[]; years_patent?: { y: number; n: number; complete: boolean }[]
  gap?: { pattern: string | null; sufficient: boolean; procurement_basis: string
    patents: Dist & { inventions: number; owner_unknown: number }; procurement: Record<string, Dist & { dollars: number; contracts: number }> }
  mix?: { kind: string; sufficient: boolean; decentralizing: string[]; patents: { share: { early: number; late: number } }
    dollars: { share: { early: number; late: number }; amount: { early: number; late: number } } }
  gap_sensitivity?: { pattern: string | null; patent_trad_share: number; inventions: number }
  // records
  doc_id?: string; year?: number | null; record_id?: number | string; date?: string | null; value?: number | null; what?: string | null
  source?: 'announcement' | 'usaspending'; stage?: string | null; piid?: string; obligated?: number | null; ceiling?: number | null
  fpds_url?: string | null
  // agency / branch
  abbreviation?: string; agency_type?: string; parent?: string
}
export interface Rel { s: string; p: string; o: string; l: Level; b: string; a?: Record<string, unknown> }
export interface Finding {
  id: string; title: string; statement: string; period: string; denominator: string; method: string
  value: { early?: number | null; late?: number | null; unit?: string; count?: number; of?: number } | null
  sources: string[]; caveats: string[]; entities: string[]; question: string
}
export interface OntologyFile {
  version: string; built_at: string; sources: { research_report: string; tech_specifics: string; snapshot: string[] }
  windows: { specifics: { patent_recent: [number, number]; patent_prior: [number, number]; contract_recent: [number, number]; contract_prior: [number, number]; patent_complete_through: number } | null; new_since: number; invention_years: [number, number] }
  cohort_labels: Record<string, string>; levels: Record<Level, string>; basis: Record<string, { text: string; source: string }>
  counts: { entities: Record<string, number>; relations: number; by_level: Record<string, number> }
  coverage: string[]; findings: Finding[]; entities: Entity[]; relations: Rel[]
  trends?: Trends | null
}
/** How DoD buys: obligations by contract pricing type (USAspending/FPDS) and Other Transactions (FPDS OT feed). */
export type PricingGroup = 'fixed' | 'cost_plus' | 'cost_other' | 'tm' | 'other'
type PricingAmounts = Record<PricingGroup | 'unreported' | 'ffp', number>
/** One fiscal year: amounts per pricing group (dollars, or deals = contract awards signed that year) and their shares. */
export interface PricingYear { fiscal_year: number; total: number; dollars?: PricingAmounts; deals?: PricingAmounts; share: PricingAmounts }
export type PricingScope = 'all' | 'rd' | 'product' | 'service'
export interface OtYear { fiscal_year: number; prototype: number; production: number; contracts: number | null; ot_share: number | null; consortium_share: number | null }
export interface Trends {
  source: string; fetched_at?: string
  groups: Record<PricingGroup, { label: string; codes: Record<string, string> }>
  pricing: Partial<Record<PricingScope, PricingYear[]>>
  /** Share of deals: 'all' = every contract award (A-D), 'definitive' = definitive contracts (D) only. */
  deals?: Partial<Record<'all' | 'definitive', Partial<Record<PricingScope, PricingYear[]>>>>; deals_source?: string
  ot?: { source: string; years: OtYear[] }
}
export interface Ontology extends OntologyFile {
  byId: Map<string, Entity>; out: Map<string, Rel[]>; inn: Map<string, Rel[]>; byType: Map<EType, Entity[]>
  facets: Map<string, Facets>
}
export interface Facets {
  techs: Set<string>; cohorts: Set<string>; levels: Set<Level>; priorities: Set<string>; agencies: Set<string>
  years: number[]; mechanisms: Set<string>
}

// ------------------------------------------------------------------------------------------- loading
let cache: Promise<Ontology> | null = null
export function loadOntology(): Promise<Ontology> {
  if (!cache) {
    // An export built with the "ontology" phase is enriched (agencies, neo-prime customers); the bundled copy is the
    // repository build and always present.
    const primary = STATIC ? '/data/fixed/ontology.json' : `${import.meta.env.VITE_API_BASE ?? ''}/api/ontology`
    cache = fetch(primary).then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
      .catch(() => fetch(bundledUrl).then((r) => { if (!r.ok) throw new Error(`ontology ${r.status}`); return r.json() }))
      .then((d: OntologyFile) => index(d))
    cache.catch(() => { cache = null })
  }
  return cache
}

function push<K, V>(m: Map<K, V[]>, k: K, v: V) { const a = m.get(k); if (a) a.push(v); else m.set(k, [v]) }

function index(d: OntologyFile): Ontology {
  const byId = new Map(d.entities.map((e) => [e.id, e]))
  const out = new Map<string, Rel[]>(), inn = new Map<string, Rel[]>(), byType = new Map<EType, Entity[]>()
  d.relations.forEach((r) => { push(out, r.s, r); push(inn, r.o, r) })
  d.entities.forEach((e) => push(byType, e.type, e))
  const o: Ontology = { ...d, byId, out, inn, byType, facets: new Map() }
  d.entities.forEach((e) => o.facets.set(e.id, facetsOf(o, e)))
  return o
}

const RECORD_TYPES: EType[] = ['contract', 'patent', 'ota']

/** What the explorer filters on, derived by following relations one or two steps. */
function facetsOf(o: Ontology, e: Entity): Facets {
  const f: Facets = { techs: new Set(), cohorts: new Set(), levels: new Set(), priorities: new Set(), agencies: new Set(), years: [], mechanisms: new Set() }
  const rels = [...(o.out.get(e.id) ?? []), ...(o.inn.get(e.id) ?? [])]
  rels.forEach((r) => f.levels.add(r.l))
  const addTech = (id: string) => {
    const t = o.byId.get(id)
    if (!t || t.type !== 'technology') return
    f.techs.add(id)
    if (t.level === 'specific') f.techs.add(`tech:area.${t.area}`)
  }
  const recordFacets = (rec: Entity) => {
    for (const r of o.out.get(rec.id) ?? []) {
      if (r.p === 'tagged') addTech(r.o)
      if (r.p === 'serves') f.priorities.add(r.o)
      if (r.p === 'buyer' || r.p === 'owned_by') f.agencies.add(r.o)
    }
    const y = rec.year ?? (rec.date ? Number(rec.date.slice(0, 4)) : null)
    if (y) f.years.push(y)
    f.mechanisms.add(mechanism(rec))
  }
  if (e.type === 'org') {
    if (e.cohort) f.cohorts.add(e.cohort)
    for (const r of o.out.get(e.id) ?? []) {
      if (['active_in', 'invents_in', 'paid_in', 'no_observable_link'].includes(r.p)) addTech(r.o)
      if (r.p === 'customer') f.agencies.add(r.o)
      const t = o.byId.get(r.o)
      if (t && RECORD_TYPES.includes(t.type)) recordFacets(t)
    }
  } else if (RECORD_TYPES.includes(e.type)) {
    recordFacets(e)
    for (const r of o.inn.get(e.id) ?? []) {
      const org = o.byId.get(r.s)
      if (org?.type === 'org' && org.cohort) f.cohorts.add(org.cohort)
    }
  } else if (e.type === 'technology') {
    addTech(e.id)
    for (const r of o.inn.get(`tech:area.${e.area}`) ?? []) if (r.p === 'defined_by') f.priorities.add(r.s)
  } else if (e.type === 'priority') {
    f.priorities.add(e.id)
    for (const r of o.out.get(e.id) ?? []) if (r.p === 'defined_by') addTech(r.o)
  } else if (e.type === 'agency' || e.type === 'branch') {
    f.agencies.add(e.id)
    for (const r of o.inn.get(e.id) ?? []) {
      const rec = o.byId.get(r.s)
      if (rec && RECORD_TYPES.includes(rec.type)) { recordFacets(rec); f.agencies.add(e.id) }
    }
  }
  // a priority defined by an area covers everything in that area
  for (const t of f.techs) for (const r of o.inn.get(t) ?? []) if (r.p === 'defined_by') f.priorities.add(r.s)
  return f
}

export function mechanism(rec: Entity): string {
  if (rec.type === 'patent') return 'patent'
  if (rec.type === 'ota') return rec.stage && /production/i.test(rec.stage) ? 'ot_production' : 'ot_prototype'
  return rec.source === 'usaspending' ? 'usaspending' : 'announced'
}
export const MECHANISMS: Record<string, string> = {
  announced: 'Announced contract ($7.5M+)', usaspending: 'USAspending prime award', ot_prototype: 'Prototype OT',
  ot_production: 'Production OT', patent: 'Patent (invention)',
}

// ------------------------------------------------------------------------------------------- vocabulary
export const TYPE: Record<EType, { label: string; plural: string; code: string; base: string }> = {
  org: { label: 'Organization', plural: 'Organizations', code: 'ORG', base: '/organizations' },
  technology: { label: 'Technology', plural: 'Technologies', code: 'TEC', base: '/technologies' },
  patent: { label: 'Patent', plural: 'Patents', code: 'PAT', base: '/patents/record' },
  contract: { label: 'Contract', plural: 'Contracts', code: 'CON', base: '/contracts' },
  ota: { label: 'OT agreement', plural: 'OT agreements', code: 'OTA', base: '/ota' },
  agency: { label: 'Agency', plural: 'Agencies', code: 'AGY', base: '/agencies' },
  branch: { label: 'Military branch', plural: 'Military branches', code: 'BR', base: '/agencies' },
  priority: { label: 'Strategic priority', plural: 'Strategic priorities', code: 'PRI', base: '/priorities' },
}
export const TYPE_ORDER: EType[] = ['org', 'technology', 'priority', 'agency', 'branch', 'contract', 'ota', 'patent']

const keyOf = (id: string) => id.slice(id.indexOf(':') + 1)
/** Id prefix of each type ("tech:counter_uas", "org:anduril", ...). */
export const PREFIX: Record<EType, string> = { org: 'org', technology: 'tech', patent: 'patent', contract: 'contract', ota: 'ota', agency: 'agency', branch: 'branch', priority: 'priority' }
const TYPE_OF_PREFIX = Object.fromEntries(Object.entries(PREFIX).map(([t, p]) => [p, t])) as Record<string, EType>
export const typeOfId = (id: string): EType | undefined => TYPE_OF_PREFIX[id.slice(0, id.indexOf(':'))]
export const hrefOf = (id: string) => {
  const t = typeOfId(id)
  return `${t ? TYPE[t].base : '/explore'}/${encodeURIComponent(keyOf(id))}`
}
/** Route params back to an entity id (agencies and branches share /agencies/:key). */
export function idFromRoute(o: Ontology, type: EType, key: string): string | undefined {
  if (type === 'agency' || type === 'branch') return ['agency', 'branch'].map((t) => `${t}:${key}`).find((x) => o.byId.has(x))
  const id = `${PREFIX[type]}:${key}`
  return o.byId.has(id) ? id : undefined
}

/** Predicate labels, read from the subject (out) or from the object (in). */
export const PRED: Record<string, [string, string]> = {
  awarded: ['Awarded', 'Awardees'], holds: ['Holds patent', 'Owner (as printed)'], tagged: ['Technology', 'Records tagged'],
  active_in: ['Active in', 'Organizations active'], part_of: ['Part of', 'Includes'], defined_by: ['Defined by', 'Defines priority'],
  invents_in: ['Leading inventor in', 'Leading inventors'], paid_in: ['Leading recipient in', 'Leading recipients'],
  acquired_by: ['Acquired by', 'Acquired'], subcontractor_to: ['Reported subcontractor to', 'Reported subcontractors'],
  cited_by: ['Patents cited by', 'Cites patents of'], no_observable_link: ['No observable procurement link in', 'Inventors with no observable procurement link'],
  serves: ['Serves priority', 'Records serving this priority'], owned_by: ['Owned by (as printed)', 'Patents owned'],
  ot_recipient: ['OT agreement', 'OT recipient'], customer: ['DoD customer', 'Customer of'], buyer: ['Buying agency', 'Bought'],
}
export const LEVEL_ORDER: Level[] = ['confirmed', 'inferred', 'potential', 'unobservable', 'definitional']
export const LEVEL_LABEL: Record<Level, string> = {
  confirmed: 'Confirmed', inferred: 'Inferred', potential: 'Potential', unobservable: 'Not observable', definitional: 'Definitional',
}
export const PILOT_LABEL: Record<string, string> = {
  direct_confirmed: 'Direct award (confirmed)', indirect_confirmed: 'Indirect link (confirmed)',
  knowledge_signal: 'Citation signal only', unresolved: 'No observable link',
}

// ------------------------------------------------------------------------------------------- search
const norm = (s: string) => s.toLowerCase().normalize('NFKD').replace(/[^\p{L}\p{N}]+/gu, ' ').trim()

export interface Hit { e: Entity; score: number; via?: string }

/** Ranked search over names, aliases, synonyms and record ids. Every query word must match somewhere. */
export function search(o: Ontology, q: string, types?: EType[], limit = 30): Hit[] {
  const words = norm(q).split(' ').filter(Boolean)
  if (!words.length) return []
  const hits: Hit[] = []
  for (const e of o.entities) {
    if (types && !types.includes(e.type)) continue
    const name = norm(e.name)
    const extra = [e.syn, e.abbreviation, e.doc_id, e.piid, e.record_id ? String(e.record_id) : '', e.what].filter(Boolean).map((x) => norm(String(x)))
    const aliases = (e.aliases ?? []).map((a) => norm(a.name))
    const hay = [name, ...extra, ...aliases].join(' | ')
    if (!words.every((w) => hay.includes(w))) continue
    const full = words.join(' ')
    let score = name === full ? 100 : name.startsWith(full) ? 60 : name.split(' ').some((t) => t.startsWith(words[0])) ? 35 : 15
    let via: string | undefined
    if (!words.every((w) => name.includes(w))) {
      const al = (e.aliases ?? []).find((a) => words.every((w) => norm(a.name).includes(w)))
      via = al ? `alias: ${al.name}` : e.syn && words.every((w) => norm(e.syn!).includes(w)) ? `also: ${e.syn}` : undefined
      score -= 8
    }
    if (['org', 'technology', 'priority', 'agency', 'branch'].includes(e.type)) score += 12
    score += Math.log2(1 + e.degree) * 3
    hits.push({ e, score, via })
  }
  return hits.sort((a, b) => b.score - a.score).slice(0, limit)
}

export function searchFindings(o: Ontology, q: string): Finding[] {
  const words = norm(q).split(' ').filter(Boolean)
  if (!words.length) return []
  return o.findings.filter((f) => { const h = norm(`${f.title} ${f.statement} ${f.question}`); return words.every((w) => h.includes(w)) })
}

// ------------------------------------------------------------------------------------------- helpers
export function rels(o: Ontology, id: string, dir: 'out' | 'in', p?: string | string[]): Rel[] {
  const ps = p === undefined ? null : Array.isArray(p) ? p : [p]
  return ((dir === 'out' ? o.out : o.inn).get(id) ?? []).filter((r) => !ps || ps.includes(r.p))
}
export const other = (r: Rel, id: string) => (r.s === id ? r.o : r.s)

/** Unique records (contracts, OTs, patents) linked to an organization, with the relation that links them. */
export function recordsOf(o: Ontology, orgId: string) {
  const out: { e: Entity; r: Rel }[] = []
  for (const r of rels(o, orgId, 'out', ['awarded', 'holds', 'ot_recipient'])) {
    const e = o.byId.get(r.o)
    if (e) out.push({ e, r })
  }
  return out
}
export function techsOf(o: Ontology, recId: string): Entity[] {
  return rels(o, recId, 'out', 'tagged').map((r) => o.byId.get(r.o)!).filter(Boolean)
}
export function yearOf(e: Entity): number | null {
  return e.year ?? (e.date ? Number(e.date.slice(0, 4)) : null)
}
