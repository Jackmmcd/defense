// Specific technologies (config/tech_specifics.yaml, backend/tech/specifics.py): contract value, patent surge, new entrants.
import { STATIC, staticGet } from './staticData'

const BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? ''

async function get<T>(path: string): Promise<T> {
  if (STATIC) return staticGet<T>(path)
  const res = await fetch(BASE + path)
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`)
  return res.json() as Promise<T>
}

export interface TechSummary {
  value_recent: number; value_prior: number; value_growth: number | null
  awards_recent: number; awards_prior: number; awards_growth: number | null
  patents_recent: number; patents_prior: number; patent_surge: number | null
  new_entrants: number; companies: number; new_entrant_value_share: number | null
  cohort_value_share: Record<string, number>; top_new: string[]
}
export interface Windows {
  patent_complete_through: number; patent_recent: [number, number]; patent_prior: [number, number]
  contract_last_full_year: number; contract_recent: [number, number]; contract_prior: [number, number]
}
export interface TechIndexRow { key: string; name: string; syn: string; area: string; area_name: string; summary: TechSummary }
export interface TechIndex {
  computed_at: string; windows: Windows; new_since: number; method: string[]; cohort_labels: Record<string, string>
  technologies: TechIndexRow[]
}
export interface TechCompany {
  key: string; company_id: number | null; name: string; cohort: string; first_seen: number | null
  first_award: number | null; first_patent: number | null; awards: number; awards_recent: number
  value: number; value_recent: number; patents: number; patents_recent: number; new: boolean
  // source records behind the figures (keyword matches); absent in snapshots computed before they were added
  awards_sole?: number
  evidence_awards?: { id: number; date: string; value: number; shared: boolean; what: string }[]
  evidence_patents?: { doc_id: string; year: number | null; title: string }[]
}
export interface TechDetail extends TechIndexRow {
  years_contract: { y: number; awards: number; value: number }[]
  years_patent: { y: number; n: number; complete: boolean }[]
  new_entrants: TechCompany[]; leaders: TechCompany[]; inventors: TechCompany[]
  recent_awards: { id: number; date: string; what: string; value: number; companies: string[] }[]
}

export const specificsApi = {
  index: () => get<TechIndex>('/api/tech/specifics'),
  detail: (key: string) => get<TechDetail>(`/api/tech/specifics/${encodeURIComponent(key)}`),
}
