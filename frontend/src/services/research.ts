// Industrial-base research: who invents, who develops, who delivers, where the gap is, how innovation moves.
import { STATIC, staticGet } from './staticData'

const BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? ''

async function get<T>(path: string): Promise<T> {
  if (STATIC) return staticGet<T>(path)
  const res = await fetch(BASE + path)
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`)
  return res.json() as Promise<T>
}

export type Cohort = 'traditional' | 'scaled_entrant' | 'neo_prime' | 'university' | 'government' | 'other'
export type CohortShare = Record<Cohort, number>

export interface InventionYear {
  year: number; inventions_total: number; owner_unknown: number; inventions: number; organizations: number
  hhi: number; top10: number; cohort_share: CohortShare
  companies: { hhi: number; top5: number; top10: number; top20: number; organizations: number }
}
export interface ProcurementYear {
  fiscal_year: number; total: number; top_n_share: number; hhi: number; top5: number; top10: number; top20: number
  groups_in_top_n: number; cohort_share: CohortShare
}
export interface OtYear { fiscal_year: number; total: number; consortium_unresolved_share: number; hhi_resolved: number; cohort_share: CohortShare }
export interface Dist { organizations: number; hhi: number; top4: number; cohort_share: CohortShare; top: { group: string; share: number }[] }
export interface GapArea {
  area: string; name: string; pattern: string | null; sufficient: boolean; procurement_basis: string
  patents: Dist & { inventions: number; owner_unknown: number }
  procurement: Record<'all' | 'rd' | 'production', Dist & { dollars: number; contracts: number }>
}
export interface Pathway {
  inventor: string; cohort: string; market_patents: number; evidence: 'direct_confirmed' | 'indirect_confirmed' | 'knowledge_signal' | 'unresolved'
  direct_awards: { id: string; stage: string; amount: number | null }[]
  acquired_by: { acquirer: string; effective: string; sources: string[]; acquirer_market_awards: number } | null
  subcontracts: { prime: string; award: string; amount: number | null; date: string | null }[]
  cited_by_producers: { citing: string; citations: number; producer_awards: number }[]
}
/** A narrative sentence: short takeaway plus the full sourced sentence (older snapshots send plain strings). */
export type NarrativeItem = string | { lead: string; text: string }
/** A headline number for the top of the page: early -> late share, or a count out of a total. */
export interface KeyStat { label: string; note: string; early?: number; late?: number; unit?: string; from?: string; to?: string; count?: number; of?: number }
type Periods<T> = { early: T; late: T }
export interface MixConcentration { patent_hhi: number; patent_companies: number; contract_hhi: number; contract_recipients: number; non_prime_dollar_share: number | null }
export interface MixArea {
  area: string; name: string; sufficient: boolean; decentralizing: string[]
  patents: { share: Periods<number>; count: Periods<number> }
  dollars: { share: Periods<number>; amount: Periods<number>; contracts: Periods<number> }
  patent_move: string; dollar_move: string; kind: string; score: number | null; concentration: Periods<MixConcentration>
}
/** Technology mix, early vs late period, on both the invention and the contract side. */
export interface TechMix {
  periods: Periods<{ patents: string; contracts: string }>; areas: MixArea[]; method: string
  summary: { sufficient_areas: number; contract_hhi_fell: number; contract_hhi_rose: number; patent_hhi_fell: number; non_prime_dollar_share_rose: number; all_three_signals: string[] }
}
export interface ResearchReport {
  question: string
  narrative: { headline?: string; key?: KeyStat[]; facts: NarrativeItem[]; associations: NarrativeItem[]; interpretations: NarrativeItem[] }
  tech_mix?: TechMix
  hypotheses?: { tests: Record<string, { name: string; rule: string; consistent: boolean; why: string }> }
  invention: { years: [number, number]; definitions: Record<string, { total: number; years: InventionYear[] }> }
  procurement: { scopes: Record<string, ProcurementYear[]>; ot: Record<string, OtYear[]> }
  gap: { areas: GapArea[]; years: { patents: [number, number] }; coverage: { defense_inventions: number; defense_inventions_in_an_area: number; note: string } }
  pilot: {
    patents: { name: string; inventions: number; definition: string; windows: { window: string; inventions: number; owner_unknown: number; hhi: number; cohort_share: CohortShare }[]
      top_holders: { group: string; cohort: string; total: number }[] }
    pathways: { inventors: Pathway[]; summary: Record<string, number> }
    relationship_counts: Record<string, number>
    validation?: { candidate_relationships: number; verified_by_independent_link: number; verified_share: number | null
      caci_sa_photonics_test: { sa_photonics_defense_relevant_grants: number; cited_by_caci_patents: number; acquisition_recorded: boolean; reading: string } }
  }
  association?: Record<'all' | 'rd', {
    early_window: [number, number]; later_fiscal_years: [number, number]
    by_portfolio_size_excluding_primes: { patents: string; organizations: number; share_with_obligations: number }[]
    spearman_patents_vs_later_obligations_excluding_primes: number | null
  }>
  cohort_labels: Record<Cohort, string>
}
export interface Relationship {
  id: number; src_kind: string; src_key: string; rel_type: string; dst_kind: string; dst_key: string; dst_label: string | null
  evidence_level: string; observed_date: string | null; evidence: Record<string, unknown>; sources: string[]; method: string
}

export const researchApi = {
  report: () => get<ResearchReport>('/api/research/report'),
  relationships: (q: { level?: string; rel_type?: string; company?: string }) =>
    get<Relationship[]>(`/api/research/relationships?${new URLSearchParams(Object.entries(q).filter(([, v]) => v) as [string, string][])}`),
}
