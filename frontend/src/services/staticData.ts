// Read-only static snapshot mode (VITE_STATIC=1): serves /api/* GETs from JSON exported by
// scripts/export_static.py into /data. Shard functions must match that script.
export const STATIC = import.meta.env.VITE_STATIC === '1'

const COMPANY_SHARDS = 512
const AWARD_SHARDS = 1024
const OT_SHARDS = 256

function fnv1a(s: string): number {
  let h = 0x811c9dc5
  for (const b of new TextEncoder().encode(s)) {
    h ^= b
    h = Math.imul(h, 0x01000193) >>> 0
  }
  return h >>> 0
}

const cache = new Map<string, Promise<unknown>>()
function load<T>(file: string): Promise<T> {
  let p = cache.get(file)
  if (!p) {
    p = fetch(`/data/${file}`).then((r) => {
      if (!r.ok) throw new Error(`${r.status} ${r.statusText}`)
      return r.json()
    })
    p.catch(() => cache.delete(file))
    cache.set(file, p)
  }
  return p as Promise<T>
}

const notFound = (what: string) => new Error(`${what} is not in this snapshot`)

async function fromShard<T>(dir: string, shard: number, key: string, what: string): Promise<T> {
  const d = await load<Record<string, T>>(`${dir}/${shard}.json`).catch(() => ({} as Record<string, T>))
  if (!(key in d)) throw notFound(what)
  return d[key]
}

// [id, name, direct_value, award_count, ot_count, ot_value, patents, search text]
type IndexRow = [number, string, number | null, number, number, number | null, number, string]

async function companies(p: URLSearchParams) {
  const idx = await load<IndexRow[]>('companies_index.json')
  const q = (p.get('q') ?? '').trim().toLowerCase()
  const rows = q ? idx.filter((r) => r[7].includes(q)) : idx.slice()
  const col: Record<string, number> = { name: 1, direct_value: 2, awards: 3, ot_agreements: 4, ot_value: 5, patents: 6 }
  const c = col[p.get('sort') ?? 'direct_value'] ?? 2
  const dir = p.get('order') === 'asc' ? 1 : -1
  rows.sort((a, b) => {
    const x = a[c], y = b[c]
    if (x == null && y != null) return 1
    if (y == null && x != null) return -1
    if (x != null && y != null && x !== y) return (typeof x === 'string' ? x.localeCompare(y as string) : (x as number) - (y as number)) * dir
    return a[1].localeCompare(b[1])
  })
  const page = Math.max(1, Number(p.get('page') ?? 1))
  const size = Number(p.get('page_size') ?? 50)
  const items = rows.slice((page - 1) * size, page * size).map((r) => ({
    company_id: r[0], canonical_name: r[1], direct_announced_value: String(r[2] ?? 0), award_count: r[3],
    ot_agreement_count: r[4], ot_value: r[5] == null ? null : String(r[5]), patent_count: r[6],
  }))
  return { items, total: rows.length, page, page_size: size }
}

/** Resolve an API path (with query string) against the snapshot. */
export async function staticGet<T>(path: string): Promise<T> {
  const u = new URL(path, 'http://x')
  const p = u.searchParams
  const seg = u.pathname.replace(/^\/api\//, '').split('/').map(decodeURIComponent)
  const r = (v: unknown) => v as T
  switch (seg[0]) {
    case 'health': return load<T>('fixed/health.json')
    case 'research':
      if (seg[1] === 'report') return load<T>('fixed/research_report.json')
      if (seg[1] === 'relationships') {
        const rows = await load<{ src_key: string; dst_key: string; dst_label?: string }[]>(
          `fixed/relationships_${p.get('level') ?? 'confirmed'}_${p.get('rel_type') ?? 'acquired'}.json`)
        const co = p.get('company')?.toLowerCase()
        return r(co ? rows.filter((e) => [e.src_key, e.dst_key, e.dst_label].some((s) => s?.toLowerCase().includes(co))) : rows)
      }
      break
    case 'neo':
      if (seg[1] === 'overview') return load<T>('fixed/neo_overview.json')
      if (seg[1] === 'priorities') return load<T>('fixed/neo_priorities.json')
      if (seg[1] === 'companies' && seg[2]) return load<T>(`neo/${seg[2]}.json`)
      break
    case 'tech':
      if (seg[1] === 'missions') return load<T>('fixed/tech_missions.json')
      if (seg[1] === 'specifics') return load<T>(seg[2] ? `specifics/${seg[2]}.json` : 'fixed/tech_specifics.json')
      break
    case 'companies':
      if (!seg[1]) return r(await companies(p))
      return fromShard<T>('company', Number(seg[1]) % COMPANY_SHARDS, seg[1], 'This company')
    case 'awards':
      if (seg[1]) return fromShard<T>('award', Number(seg[1]) % AWARD_SHARDS, seg[1], 'This award')
      break
    case 'other-transactions':
      if (seg[1] === 'transactions') {
        const key = `${p.get('piid') ?? ''}|${p.get('referenced_idv_piid') ?? ''}`
        return fromShard<T>('ot', fnv1a(key) % OT_SHARDS, key, 'This agreement history')
      }
      break
  }
  throw notFound(u.pathname)
}

export function staticWrite(): never {
  throw new Error('This is a read-only snapshot; changes are disabled.')
}
