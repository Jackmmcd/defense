import { qs, type Params } from './api'

const BASE = import.meta.env.VITE_API_BASE ?? ''

async function get<T>(path: string, params?: Params): Promise<T> {
  const res = await fetch(BASE + path + qs(params))
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`)
  return res.json() as Promise<T>
}

export interface PatentMethodology {
  source: string
  definitions: Record<string, string>
  caveats: string[]
}

export type Scope = 'defense_core' | 'dod_funded' | 'dod_owned' | 'us_gov_owned' | 'defense_cpc_core' | 'defense_cpc_dual' |
  'contractor_owned' | 'contractor_defense'

export const SCOPE_LABEL: Record<Scope, string> = {
  defense_core: 'Defense (core)',
  dod_funded: 'DoD-funded',
  dod_owned: 'DoD-owned',
  us_gov_owned: 'US government-owned',
  defense_cpc_core: 'Military tech classes',
  defense_cpc_dual: 'Dual-use tech classes',
  contractor_owned: 'DoD contractors (all)',
  contractor_defense: 'DoD contractors (defense classes)',
}

export interface PatentOverview {
  by_kind: Record<string, Record<string, number>>
  all_documents: Record<string, number>
  data_end: string
  complete_through: Record<string, number>
  methodology: PatentMethodology
}

export type YearRow = { year: number; all_patents: number; defense_core_share: number | null; complete: boolean } & Record<Scope, number>

export const patentsApi = {
  overview: () => get<PatentOverview>('/api/patents/overview'),
  timeseries: (p: Params) => get<{ rows: YearRow[]; complete_through: number }>('/api/patents/timeseries', p),
  agencies: (p: Params) => get<{ dod_funded_by_component_year: { year: number; component: string; n: number }[];
    dod_owned_by_component: { component: string; n: number; first_year: number; last_year: number }[];
    federal_funding_by_department: { agency: string; n: number }[] }>('/api/patents/agencies', p),
  topics: (p: Params) => get<{ rows: { year: number; topic: string; n: number }[]; complete_through: number;
    growth: { topic: string; recent: number; prior: number; total: number; growth_pct: number | null; recent_window: string; prior_window: string }[] }>('/api/patents/topics', p),
  cpcGrowth: (p: Params) => get<{ recent_window: string; prior_window: string;
    rows: { code: string; title: string | null; recent: number; prior: number; growth_pct: string | null }[] }>('/api/patents/cpc-growth', p),
  assignees: (p: Params) => get<{ window: string; top_assignees: { name: string; owner_type: string; n: number }[];
    owner_mix_by_year: { year: number; owner_type: string; n: number }[];
    concentration_by_year: { year: number; total: number; top10_share: string; hhi: string }[];
    new_assignees_by_year: { year: number; new_assignees: number }[] }>('/api/patents/assignees', p),
  contractors: (p: Params) => get<{ recent_window: string; prior_window: string; rows: { company_id: number; canonical_name: string;
    all_patents: number; defense_class_patents: number; dod_funded_patents: number; recent: number; prior: number;
    growth_pct: string | null; award_actions: number | null; direct_award_value: string | null }[] }>('/api/patents/contractors', p),
  contractLinks: () => get<{ by_year: { year: number; patents: number; contracts: number }[];
    top_contracts: { contract_id: number; display_number: string; patents: number; first_announced: string | null;
      contract_description: string | null; contractors: string | null }[] }>('/api/patents/contract-links'),
}

// ------------------------------------------------------------ the answer ---
export interface Story {
  question: string
  basis: {
    documents: string; year: string; windows: { prior: string; recent: string }; complete_through: number
    partial_year: number | null; partial_label: string | null; data_end: string; documents_counted: number; definition_text: string
  }
  purpose: {
    answer: string; windows: { prior: string; recent: string }
    rows: { key: string; purpose: string; recent: number; prior: number; share: number; prior_share: number
      partial_share: number | null; change_pts: number }[]
  }
  branches: {
    answer: string; windows: { prior: string; recent: string }; order: string[]; funded_share: { prior: number; recent: number }
    rows: { branch: string; recent: number; prior: number; growth_pct: number | null; share: number; prior_share: number
      focus: { purpose: string; share: number }[]
      contract_value: number; contract_prior_value: number; contract_share: number; contract_prior_share: number
      buys: { category: string; share: number }[] }[]
    series: ({ year: number } & Record<string, number>)[]
  }
  specifics: {
    answer: string; windows: { prior: string; recent: string }; min_base: number
    rising: SpecificTech[]; falling: SpecificTech[]
  }
  caveats: string[]
  sources: string
}
export interface SpecificTech { code: string; label: string; title: string | null; recent: number; prior: number; growth_pct: number | null }

export const storyApi = { story: () => get<Story>('/api/patents/story') }
