// Universal search over every entity type and the research findings. Used in the header (press "/") and on the
// homepage. Enter opens the highlighted result (or an exact name match); otherwise it opens the explorer with the query.
import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { TYPE, TYPE_ORDER, hrefOf, search, searchFindings, type EType } from '../services/ontology'
import { TypeChip, useOntology } from './entity'

interface Item { key: string; href: string; label: string; sub?: string; type?: EType; finding?: boolean }

export function UniversalSearch({ variant = 'bar', autoFocus = false }: { variant?: 'bar' | 'hero'; autoFocus?: boolean }) {
  const o = useOntology()
  const nav = useNavigate()
  const [q, setQ] = useState('')
  const [open, setOpen] = useState(false)
  const [cur, setCur] = useState(-1)
  const ref = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (variant !== 'bar') return
    const h = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement
      if (e.key === '/' && !['INPUT', 'TEXTAREA', 'SELECT'].includes(t.tagName)) { e.preventDefault(); ref.current?.focus() }
    }
    window.addEventListener('keydown', h)
    return () => window.removeEventListener('keydown', h)
  }, [variant])

  const items = useMemo<Item[]>(() => {
    if (!o.data || !q.trim()) return []
    const hits = search(o.data, q, undefined, 40)
    const byType = new Map<EType, typeof hits>()
    hits.forEach((h) => byType.set(h.e.type, [...(byType.get(h.e.type) ?? []), h]))
    const out: Item[] = searchFindings(o.data, q).slice(0, 3).map((f) => ({ key: f.id, href: `/findings/${f.id}`, label: f.title, sub: f.statement, finding: true }))
    TYPE_ORDER.forEach((t) => (byType.get(t) ?? []).slice(0, t === 'org' || t === 'technology' ? 6 : 4).forEach((h) => out.push({
      key: h.e.id, href: hrefOf(h.e.id), label: h.e.name, type: h.e.type,
      sub: h.via ?? (h.e.type === 'org' ? o.data!.cohort_labels[h.e.cohort ?? ''] : h.e.type === 'technology' ? (h.e.level === 'area' ? 'Technology area' : h.e.syn) : h.e.type === 'patent' ? `US ${h.e.doc_id} · ${h.e.year ?? ''}` : h.e.date ?? undefined),
    })))
    return out
  }, [o.data, q])

  const go = (href: string) => { setOpen(false); setQ(''); setCur(-1); ref.current?.blur(); nav(href) }
  const submit = () => {
    if (cur >= 0 && items[cur]) return go(items[cur].href)
    // An exact name match opens that entity; anything else is a question for the explorer.
    const exact = items.find((it) => !it.finding && it.label.toLowerCase() === q.trim().toLowerCase())
    if (exact) go(exact.href); else if (q.trim()) go(`/explore?q=${encodeURIComponent(q.trim())}`)
  }

  const hero = variant === 'hero'
  return (
    <div className={`relative ${hero ? 'w-full' : 'w-full max-w-[420px]'}`}>
      <div className={`flex items-center border ${hero ? 'border-ink/30 bg-surface px-3 focus-within:border-accent' : 'border-bar-line bg-[#1c2127] px-2 focus-within:border-accent'}`}>
        <span aria-hidden className={`font-mono ${hero ? 'text-[13px] text-muted' : 'text-[11px] text-bar-muted'}`}>⌕</span>
        <input ref={ref} value={q} autoFocus={autoFocus} role="combobox" aria-expanded={open && !!q} aria-controls="search-results" aria-label="Search the defense industrial base"
          placeholder={hero ? 'Search companies, technologies, patents, contracts, agencies, priorities…' : 'Search everything'}
          className={`w-full bg-transparent outline-none ${hero ? 'px-2 py-3 text-[16px] text-ink placeholder:text-muted' : 'px-2 py-1.5 text-[12.5px] text-bar-ink placeholder:text-bar-muted'}`}
          onChange={(e) => { setQ(e.target.value); setOpen(true); setCur(-1) }} onFocus={() => setOpen(true)} onBlur={() => setTimeout(() => setOpen(false), 150)}
          onKeyDown={(e) => {
            if (e.key === 'ArrowDown') { e.preventDefault(); setCur((c) => Math.min(items.length - 1, c + 1)) }
            else if (e.key === 'ArrowUp') { e.preventDefault(); setCur((c) => Math.max(-1, c - 1)) }
            else if (e.key === 'Enter') { e.preventDefault(); submit() }
            else if (e.key === 'Escape') { setOpen(false); ref.current?.blur() }
          }} />
        {!hero && <kbd className="hidden border border-bar-line px-1 font-mono text-[10px] text-bar-muted sm:block">/</kbd>}
      </div>
      {open && q.trim() && (
        <ul id="search-results" role="listbox" className={`absolute z-40 mt-px max-h-[70vh] w-full overflow-auto border border-line bg-surface shadow-xl ${hero ? '' : 'min-w-[380px]'}`}>
          {!o.data && <li className="px-3 py-2 text-[12px] text-muted">Loading the entity graph…</li>}
          {o.data && items.length === 0 && <li className="px-3 py-2 text-[12px] text-muted">No entity matches “{q}”. Press Enter to search in the explorer.</li>}
          {items.map((it, i) => {
            const head = i === 0 || (items[i - 1].type !== it.type || !!items[i - 1].finding !== !!it.finding)
            return [
              head && <li key={`h${it.key}`} className="border-t border-line bg-surface-2/60 px-3 py-0.5 eyebrow first:border-0">{it.finding ? 'Research findings' : TYPE[it.type!].plural}</li>,
              <li key={it.key} role="option" aria-selected={i === cur}>
                <button type="button" onMouseDown={() => go(it.href)} onMouseEnter={() => setCur(i)}
                  className={`flex w-full items-baseline gap-2 px-3 py-1.5 text-left ${i === cur ? 'bg-info-bg' : ''}`}>
                  {it.type ? <TypeChip type={it.type} /> : <span className="min-w-[30px] font-mono text-[9.5px] text-accent-ink">FND</span>}
                  <span className="min-w-0 flex-1 truncate text-[13px] text-ink">{it.label}</span>
                  {it.sub && <span className="max-w-[45%] truncate text-[11px] text-muted">{it.sub}</span>}
                </button></li>]
          })}
          {o.data && <li className="border-t border-line"><button type="button" onMouseDown={() => go(`/explore?q=${encodeURIComponent(q.trim())}`)}
            className="w-full px-3 py-1.5 text-left text-[12px] text-accent-ink hover:bg-surface-2">Open “{q.trim()}” in the explorer →</button></li>}
        </ul>)}
    </div>
  )
}
