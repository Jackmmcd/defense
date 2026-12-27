// The full database behind the graph, when it is reachable. The entity graph holds the companies, technologies and
// source records of the research build; the PostgreSQL API (or a static export of it) holds every announced award,
// every FPDS Other Transaction and the whole contractor directory. Search asks both; when the API is not there (a
// plain static build), these calls fail quietly and the graph answers alone.
import type { AwardListItem, CompanyDetail, CompanyRow, OtAgreement } from '../types/api'
import { api } from './api'
import { STATIC } from './staticData'

export interface LiveResults { companies: CompanyRow[]; companiesTotal: number; awards: AwardListItem[]; awardsTotal: number; ots: OtAgreement[]; otsTotal: number }
const EMPTY: LiveResults = { companies: [], companiesTotal: 0, awards: [], awardsTotal: 0, ots: [], otsTotal: 0 }

let available: boolean | null = null
const cache = new Map<string, Promise<LiveResults>>()

/** Full-text search of the database. Award and OT full text need the live API; a static export answers companies only. */
export function liveSearch(q: string, size = 10): Promise<LiveResults> {
  const k = `${q}|${size}`
  let p = cache.get(k)
  if (!p) {
    if (available === false || !q.trim()) return Promise.resolve(EMPTY)
    const none = { items: [], total: 0 }
    p = Promise.all([
      api.companies({ q, page_size: size, sort: 'direct_value' }).catch(() => null),
      STATIC ? Promise.resolve(none) : api.awards({ q, page_size: size, sort: 'date' }).catch(() => none),
      STATIC ? Promise.resolve(none) : api.otherTransactions({ q, page_size: size, sort: 'value' }).catch(() => none),
    ]).then(([c, a, t]) => {
      if (c === null) { available = false; return EMPTY }
      available = true
      return { companies: c.items, companiesTotal: c.total, awards: a.items, awardsTotal: a.total, ots: t.items, otsTotal: t.total }
    })
    cache.set(k, p)
  }
  return p
}

/** A company's database record (all announced awards, OTs and patents), or null when unavailable. */
export function liveCompany(id: number): Promise<CompanyDetail | null> {
  return api.company(id).catch(() => null)
}

/** Every announced award of a company (live API only), newest first. */
export function liveAwards(companyId: number, page = 1, size = 50) {
  if (STATIC) return Promise.resolve(null)
  return api.awards({ company_id: companyId, page, page_size: size, sort: 'date' }).catch(() => null)
}
