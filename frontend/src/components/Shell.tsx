// Page frame. The home page is a bare search box; every other page carries the search box in a slim header, so a new
// query is always one keystroke ("/") away.
import { useEffect } from 'react'
import { Outlet, useLocation, useSearchParams } from 'react-router-dom'
import { useAsync } from '../hooks/useAsync'
import { api } from '../services/api'
import { isScope } from '../services/search'
import { Brand, SearchBox } from './SearchBox'

export default function Shell() {
  const loc = useLocation()
  const [params] = useSearchParams()
  const health = useAsync(() => api.health().catch(() => null), [])
  const home = loc.pathname === '/'
  useEffect(() => { if (!loc.hash) window.scrollTo(0, 0) }, [loc.pathname, loc.hash])
  const scope = params.get('in')

  return (
    <div className="flex min-h-screen flex-col">
      {!home && (
        <header className="sticky top-0 z-30 border-b border-bar-line bg-bar">
          <div className="mx-auto flex max-w-[1240px] items-center gap-4 px-4 py-2 sm:gap-6">
            <div className="shrink-0"><Brand /></div>
            <div className="w-full max-w-[640px]">
              <SearchBox initial={loc.pathname === '/search' ? params.get('q') ?? '' : ''} scope={loc.pathname === '/search' && isScope(scope) ? scope : 'all'} />
            </div>
          </div>
        </header>)}
      {health.data?.contains_synthetic_data && (
        <div className="border-b border-line bg-warn-bg px-4 py-1.5 text-center text-xs text-ink">
          <strong>Synthetic test data present.</strong> Records marked <em>synthetic</em> come from parser fixtures, not real DoD announcements.
        </div>)}
      <main className={home ? 'flex flex-1 flex-col' : 'mx-auto w-full max-w-[1240px] flex-1 px-4 pb-16 pt-4'}>
        <Outlet />
      </main>
      <footer className="border-t border-line bg-surface-2/60">
        <div className="mx-auto flex max-w-[1240px] flex-wrap items-center justify-between gap-x-6 gap-y-1 px-4 py-3 text-[11.5px] text-muted">
          <span>Sources: DoD daily contract announcements, USAspending.gov, FPDS Other Transactions, USPTO patent publications.</span>
          <span className="font-mono text-[10.5px] uppercase tracking-[0.1em]">Announced values are often ceilings, not spending</span>
        </div>
      </footer>
    </div>
  )
}
