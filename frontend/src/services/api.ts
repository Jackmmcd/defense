import type {
  Agency, AwardDetail, AwardListItem, BreakdownRow, Category, CompanyDetail, CompanyRow, Methodology, OtList,
  OtTransaction, Overview, Page, ReviewItem, TimeRow,
} from '../types/api'
import { STATIC, staticGet, staticWrite } from './staticData'

const BASE = import.meta.env.VITE_API_BASE ?? ''

export type Params = Record<string, string | number | boolean | null | undefined>

export function qs(params?: Params): string {
  if (!params) return ''
  const u = new URLSearchParams()
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '') u.set(k, String(v))
  })
  const s = u.toString()
  return s ? `?${s}` : ''
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  if (STATIC) return !init?.method || init.method === 'GET' ? staticGet<T>(path) : staticWrite()
  const res = await fetch(BASE + path, { headers: { 'Content-Type': 'application/json' }, ...init })
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`
    try {
      const body = await res.json()
      if (body?.detail) detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail)
    } catch { /* not JSON */ }
    throw new Error(detail)
  }
  return res.json() as Promise<T>
}

const get = <T,>(path: string, params?: Params) => request<T>(path + qs(params))
const post = <T,>(path: string, body: unknown) => request<T>(path, { method: 'POST', body: JSON.stringify(body) })

export const api = {
  health: () => get<{ status: string; parser_version: string; contains_synthetic_data: boolean }>('/api/health'),
  overview: () => get<Overview>('/api/analytics/overview'),
  methodology: () => get<Methodology>('/api/analytics/methodology'),
  awards: (p: Params) => get<Page<AwardListItem>>('/api/awards', p),
  awardsExportUrl: (p: Params) => `${BASE}/api/awards/export${qs(p)}`,
  award: (id: number | string) => get<AwardDetail>(`/api/awards/${id}`),
  companies: (p: Params) => get<Page<CompanyRow>>('/api/companies', p),
  company: (id: number | string) => get<CompanyDetail>(`/api/companies/${id}`),
  otherTransactions: (p: Params) => get<OtList>('/api/other-transactions', p),
  otTransactions: (piid: string, referenced_idv_piid?: string | null) =>
    get<{ piid: string; transactions: OtTransaction[] }>('/api/other-transactions/transactions', { piid, referenced_idv_piid }),
  agencies: () => get<Agency[]>('/api/agencies'),
  categories: () => get<Category[]>('/api/categories'),
  timeseries: (p: Params) => get<{ rows: TimeRow[]; methodology: Methodology }>('/api/analytics/timeseries', p),
  contractors: (p: Params) => get<{ rows: CompanyRow[] }>('/api/analytics/contractors', p),
  categoryAnalytics: () => get<{ rows: BreakdownRow[]; concentration: { category: string; companies: number; sole_award_value: string; cr4: string | null }[] }>('/api/analytics/categories'),
  breakdown: (dimension: string) => get<{ rows: BreakdownRow[] }>('/api/analytics/breakdown', { dimension }),
  ingestion: () => get<IngestionStatus>('/api/ingestion/status'),
  reviewQueue: (p: Params) => get<Page<ReviewItem> & { reason_counts: Record<string, number> }>('/api/review-queue', p),
  resolve: (id: number, body: { action: string; value?: unknown; note?: string; field_name?: string }) =>
    post<ReviewItem>(`/api/review-queue/${id}/resolve`, body),
  reclassify: (id: number, body: { category: string; subcategory?: string | null; note?: string }) =>
    post(`/api/awards/${id}/reclassify`, body),
  setParent: (id: number, body: { parent_company_id: number | null; note?: string }) =>
    post<{ id: number; parent_company_id: number | null; parent_method: string | null }>(`/api/companies/${id}/parent`, body),
  clearParentDecision: (id: number) =>
    request<{ id: number; parent_company_id: number | null }>(`/api/companies/${id}/parent`, { method: 'DELETE' }),
  mergeCompanies: (body: { source_company_id: number; target_company_id: number; note?: string }) =>
    post<{ merged: number; into: number; aliases_moved: number }>('/api/companies/merge', body),
  supersede: (id: number) => post(`/api/awards/${id}/supersede`, {}),
  restore: (id: number) => post(`/api/awards/${id}/restore`, {}),
}

export interface IngestionStatus {
  parser_version: string
  archive_pages: {
    by_status: Record<string, number>
    total: number
    pages: { page_number: number; crawl_status: string; http_status: number | null; discovered_article_count: number | null; earliest_date: string | null; latest_date: string | null; needs_investigation: boolean; error_message: string | null; fetched_at: string | null; attempts: number }[]
  }
  articles: { by_crawl_status: Record<string, number>; by_parse_status: Record<string, number>; synthetic: number; duplicates: number }
  awards: { total: number; published: number; by_review_status: Record<string, number>; by_extraction_method: Record<string, number> }
  review_queue: Record<string, number>
  crawl_errors: { source_url: string; stage: string; error_type: string; http_status: number | null; message: string | null; retry_count: number; resolved: boolean; last_attempted_at: string }[]
  parse_failures: { id: number; title: string | null; url: string; parse_status: string; error: string | null }[]
  runs: { id: number; stage: string; status: string; started_at: string; finished_at: string | null; stats: Record<string, number> | null; message: string | null }[]
  last_successful_ingestion: string | null
}
