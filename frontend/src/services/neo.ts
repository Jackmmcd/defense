// National priorities (NSS / NSSTS missions) and neo-prime money: backend/neo, backend/tech (read-only).
import { STATIC, staticGet } from './staticData'

const BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? ''

async function get<T>(path: string): Promise<T> {
  if (STATIC) return staticGet<T>(path)
  const res = await fetch(BASE + path)
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`)
  return res.json() as Promise<T>
}

export interface NeoCompany {
  key: string; name: string; segment: string; segment_name: string; scaled: boolean; first_fy: number | null
  contracts: number[]; ot: number[]; total: number[]; new_ot_agreements: number[]
  total_recent3: number; ot_share_recent3: number | null; total_last_complete: number; total_provisional: number; total_all: number
}
export interface Series3 { contracts: number[]; ot: number[]; total: number[] }
export interface NeoOverview {
  years: number[]; provisional_fy: number
  ot_coverage: { start: string | null; end: string | null; first_fy: number | null; months_missing: number }
  companies: NeoCompany[]; segments: Record<string, number[]>; segment_names: Record<string, string>
  cohort: Series3; cohort_excl_scaled: Series3; dod: Series3
  benchmark: Record<string, number[]>; benchmark_total: number[]; benchmark_names: Record<string, string>
  share_of_dod: (number | null)[]; share_of_dod_ot: (number | null)[]; ot_by_type: Record<string, number[]>; method: string[]
}
export interface NeoCompanyDetail {
  company: { key: string; name: string; segment: string; scaled?: boolean; ueis: string[] }
  ot_agreements: { piid: string; signed: string | null; agency: string | null; description: string | null; obligated: number | null
    ceiling: number | null; type_of_agreement: string | null; fpds_url: string | null }[]
  agencies: { agency: string; amount: number | null; n: number }[]
  announced: { id: number; date: string; what: string; value: number | null; missions: string[] | null }[]
  patents_by_year: { kind: string; y: number; n: number; defense_core: number }[]
  mission_names: Record<string, string>
}
export interface NeoPriorities {
  rows: { kind: 'mission' | 'area'; key: string; y: number; n: number; neo_n: number; v: number; neo_v: number }[]
  mission_names: Record<string, string>; area_names: Record<string, string>; mission_groups: Record<string, string>
}
export interface MissionRow {
  key: string; name: string; group: string; defined_by_area: string | null
  patents_recent: number; patents_prior: number; patent_growth_pct: number | null
  share_recent: number | null; share_change_pts: number | null
  contract_awards_recent: number; contract_value_recent: number
  contract_share_recent: number | null; contract_share_change_pts: number | null
}
export interface MissionsResponse {
  windows: { patent_complete_through: number; patent_recent: [number, number]; patent_prior: [number, number]
    contract_recent: [number, number]; contract_prior: [number, number] }
  rows: MissionRow[]; source: string; groups: Record<string, string>; announcement_days?: Record<string, number>
}

export const neoApi = {
  overview: () => get<NeoOverview>('/api/neo/overview'),
  company: (key: string) => get<NeoCompanyDetail>(`/api/neo/companies/${key}`),
  priorities: () => get<NeoPriorities>('/api/neo/priorities'),
  missions: () => get<MissionsResponse>('/api/tech/missions?kind=p&basis=filing&scope=defense_core'),
}
