// The search box: a large one on the home page, a compact one in the header. Typing shows the best matches by kind;
// Enter runs the full search (or opens the highlighted suggestion). "/" focuses the box from anywhere.
import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { hrefOf, TYPE } from '../services/ontology'
import { SCOPE_OF, suggest, type Scope } from '../services/search'
import { useOntology } from './entity'
import { usdShort } from './format'

export function Brand({ size = 'sm', to = '/' }: { size?: 'sm' | 'lg'; to?: string }) {
  const lg = size === 'lg'
  return (
    <Link to={to} className={`flex items-center ${lg ? 'gap-3.5' : 'gap-2.5'} font-semibold tracking-tight`} aria-label="Defense Index home">
      <span className={`grid place-items-center border border-accent bg-accent/15 font-mono font-bold ${lg ? 'h-12 w-12 text-[17px] text-ink' : 'h-6 w-6 text-[10px] text-bar-ink'}`}>DI</span>
      <span className={lg ? 'text-[34px] leading-none text-ink' : 'hidden text-[13px] text-bar-ink sm:inline'}>Defense Index</span>
    </Link>
  )
}

export const searchHref = (q: string, scope: Scope = 'all') =>
  `/search?q=${encodeURIComponent(q.trim())}${scope !== 'all' ? `&in=${scope}` : ''}`

export function SearchBox({ variant = 'bar', initial = '', scope = 'all', autoFocus = false }: {
  variant?: 'bar' | 'hero'; initial?: string; scope?: Scope; autoFocus?: boolean
}) {
  const o = useOntology()
  const nav = useNavigate()
  const [q, setQ] = useState(initial)
  const [open, setOpen] = useState(false)
  const [cur, setCur] = useState(-1)
  const ref = useRef<HTMLInputElement>(null)
  useEffect(() => { setQ(initial) }, [initial])

  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement
      if (e.key === '/' && !['INPUT', 'TEXTAREA', 'SELECT'].includes(t.tagName)) { e.preventDefault(); ref.current?.focus(); ref.current?.select() }
    }
    window.addEventListener('keydown', h)
    return () => window.removeEventListener('keydown', h)
  }, [])

  const items = useMemo(() => (o.data && q.trim().length > 1 ? suggest(o.data, q) : []), [o.data, q])

  const close = () => { setOpen(false); setCur(-1); ref.current?.blur() }
  const submit = () => {
    if (cur >= 0 && items[cur]) { close(); nav(hrefOf(items[cur].e.id)); return }
    if (!q.trim()) return
    close(); nav(searchHref(q, scope))
  }

  const hero = variant === 'hero'
  return (
    <form role="search" className="relative w-full" onSubmit={(e) => { e.preventDefault(); submit() }}>
      <div className={`flex items-center border transition-colors ${hero
        ? 'border-ink/25 bg-surface px-4 shadow-[0_1px_6px_rgba(17,20,24,0.08)] focus-within:border-accent hover:shadow-[0_1px_8px_rgba(17,20,24,0.14)]'
        : 'border-bar-line bg-[#1c2127] px-2.5 focus-within:border-accent'}`}>
        <SearchIcon className={hero ? 'h-[18px] w-[18px] text-muted' : 'h-3.5 w-3.5 text-bar-muted'} />
        <input ref={ref} value={q} autoFocus={autoFocus} role="combobox" aria-expanded={open && items.length > 0} aria-controls="suggestions"
          aria-autocomplete="list" aria-label="Search companies, technologies, contracts, OT agreements and patents"
          placeholder={hero ? 'Search a company, technology, contract or patent' : 'Search'}
          className={`w-full bg-transparent outline-none ${hero ? 'px-3 py-[15px] text-[17px] text-ink placeholder:text-muted' : 'px-2 py-[7px] text-[13px] text-bar-ink placeholder:text-bar-muted'}`}
          onChange={(e) => { setQ(e.target.value); setOpen(true); setCur(-1) }} onFocus={() => setOpen(true)} onBlur={() => setTimeout(() => setOpen(false), 150)}
          onKeyDown={(e) => {
            if (e.key === 'ArrowDown') { e.preventDefault(); setCur((c) => Math.min(items.length - 1, c + 1)) }
            else if (e.key === 'ArrowUp') { e.preventDefault(); setCur((c) => Math.max(-1, c - 1)) }
            else if (e.key === 'Escape') close()
          }} />
        {q && <button type="button" aria-label="Clear" onClick={() => { setQ(''); ref.current?.focus() }}
          className={`px-1.5 ${hero ? 'text-[18px] text-muted hover:text-ink' : 'text-[14px] text-bar-muted hover:text-bar-ink'}`}>×</button>}
        {hero
          ? <button type="submit" className="ml-1 hidden border-l border-line py-2 pl-4 font-mono text-[11px] font-semibold uppercase tracking-[0.12em] text-accent-ink hover:text-ink sm:block">Search</button>
          : <kbd className="hidden border border-bar-line px-1 font-mono text-[10px] text-bar-muted sm:block">/</kbd>}
      </div>
      {open && items.length > 0 && (
        <ul id="suggestions" role="listbox" className="absolute z-40 mt-px max-h-[70vh] w-full min-w-[340px] overflow-auto border border-line bg-surface py-1 shadow-xl">
          {items.map((it, i) => {
            const sc = SCOPE_OF[it.e.type]
            const head = i === 0 || items[i - 1].e.type !== it.e.type
            return [
              head && <li key={`h-${it.e.id}`} className="px-3 pb-0.5 pt-1.5 eyebrow">{TYPE[it.e.type].plural}</li>,
              <li key={it.e.id} role="option" aria-selected={i === cur}>
                <button type="button" onMouseDown={() => { close(); nav(hrefOf(it.e.id)) }} onMouseEnter={() => setCur(i)}
                  className={`flex w-full items-baseline gap-3 px-3 py-1.5 text-left ${i === cur ? 'bg-info-bg' : ''}`}>
                  <SearchIcon className="h-3 w-3 shrink-0 self-center text-muted" />
                  <span className="min-w-0 flex-1 truncate text-[13.5px] text-ink">{it.e.name}</span>
                  <span className="max-w-[45%] shrink-0 truncate text-[11.5px] text-muted">{hint(it.e, sc)}</span>
                </button></li>]
          })}
          <li className="mt-1 border-t border-line pt-1"><button type="button" onMouseDown={submit}
            className="w-full px-3 py-1.5 text-left text-[12.5px] text-accent-ink hover:bg-surface-2">See all results for “{q.trim()}” →</button></li>
        </ul>)}
    </form>
  )
}

function hint(e: ReturnType<typeof suggest>[number]['e'], sc: string | null): string {
  if (e.type === 'technology') return e.level === 'area' ? 'Technology area' : (e.syn ?? 'Technology')
  if (e.type === 'patent') return `US ${e.doc_id}${e.year ? ` · ${e.year}` : ''}`
  if (e.type === 'contract') return [e.date?.slice(0, 4), usdShort(e.value)].filter(Boolean).join(' · ')
  if (e.type === 'ota') return [e.piid, usdShort(e.obligated)].filter(Boolean).join(' · ')
  if (e.type === 'agency' || e.type === 'branch') return e.abbreviation ?? TYPE[e.type].label
  return sc ? '' : TYPE[e.type].label
}

export function SearchIcon({ className = '' }: { className?: string }) {
  return <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden className={className}>
    <circle cx="8.5" cy="8.5" r="6" /><path d="M13 13l5 5" strokeLinecap="square" /></svg>
}
