import { useState } from 'react'
import { api } from '../services/api'
import type { CompanyDetail, CompanyRow } from '../types/api'
import { Btn, inputCls } from './ui'

const METHOD_LABEL: Record<string, string> = {
  published: 'published in announcement', name_family: 'automatic, shared name', manual: 'set by reviewer',
}

export const groupingMethodLabel = (m: string | null | undefined) => (m ? METHOD_LABEL[m] ?? m : '')

/** Group this company under another (or keep it standalone). Groups are one level deep and only
 *  change rolled-up views; awards stay on each entity. */
export function GroupingControl({ company, onChanged }: { company: CompanyDetail['company']; onChanged: () => void }) {
  const [open, setOpen] = useState(false)
  const [q, setQ] = useState('')
  const [hits, setHits] = useState<CompanyRow[]>([])
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)

  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true); setErr(null)
    try { await fn(); setOpen(false); setHits([]); setQ(''); onChanged() } catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }
  const search = async () => {
    if (!q.trim()) return
    setBusy(true); setErr(null)
    try {
      const res = await api.companies({ q, rollup: true, page_size: 8, sort: 'awards' })
      setHits(res.items.filter((r) => r.company_id !== company.id))
    } catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }

  return (
    <div className="mt-1.5 text-xs">
      <div className="flex flex-wrap gap-1.5">
        <Btn small kind="ghost" onClick={() => setOpen(!open)}>{company.parent_company ? 'Change group' : 'Group under…'}</Btn>
        {company.parent_company && <Btn small kind="ghost" disabled={busy} onClick={() => run(() => api.setParent(company.id, { parent_company_id: null }))}>Keep standalone</Btn>}
        {company.parent_method === 'manual' && <Btn small kind="ghost" disabled={busy} title="Return to automatic grouping"
          onClick={() => run(() => api.clearParentDecision(company.id))}>Undo manual decision</Btn>}
      </div>
      {open && (
        <div className="mt-2 space-y-1.5">
          <form className="flex gap-1.5" onSubmit={(e) => { e.preventDefault(); search() }}>
            <input className={inputCls} value={q} autoFocus onChange={(e) => setQ(e.target.value)} placeholder="Search parent company" />
            <Btn small type="submit" disabled={busy}>Find</Btn>
          </form>
          {hits.map((h) => (
            <button key={h.company_id} type="button" disabled={busy}
                    className="flex w-full items-center justify-between rounded px-2 py-1 text-left hover:bg-surface-2"
                    onClick={() => run(() => api.setParent(company.id, { parent_company_id: h.company_id }))}>
              <span className="text-ink">{h.canonical_name}</span><span className="text-muted">{h.award_count} awards</span>
            </button>
          ))}
        </div>
      )}
      {err && <div className="mt-1 rounded bg-crit-bg px-2 py-1 text-ink">{err}</div>}
    </div>
  )
}
