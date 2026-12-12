import { useEffect } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router-dom'
import { useAsync } from '../hooks/useAsync'
import { api } from '../services/api'
import { UniversalSearch } from './Search'

// Exploration environments first, curated research last. The explorer remembers its last filters (per tab), so
// leaving an investigation for an entity page and coming back keeps the context.
const EXPLORE_KEY = 'explorer-last'
export const lastExplorer = () => { try { return sessionStorage.getItem(EXPLORE_KEY) ?? '' } catch { return '' } }

const NAV = [
  { to: '/', label: 'Overview', end: true },
  { to: '/explore', label: 'Explore' },
  { to: '/technologies', label: 'Technologies' },
  { to: '/organizations', label: 'Organizations' },
  { to: '/procurement', label: 'Procurement' },
  { to: '/patents', label: 'Patents' },
  { to: '/research', label: 'Research' },
]

const linkCls = ({ isActive }: { isActive: boolean }) =>
  `relative whitespace-nowrap px-2.5 py-3 font-mono text-[11px] font-medium uppercase tracking-[0.12em] transition-colors ${isActive
    ? 'text-bar-ink after:absolute after:inset-x-2.5 after:-bottom-px after:h-[2px] after:bg-accent'
    : 'text-bar-muted hover:text-bar-ink'}`

export default function Layout() {
  const health = useAsync(() => api.health().catch(() => null), [])
  const loc = useLocation()
  useEffect(() => {
    if (loc.pathname === '/explore') { try { sessionStorage.setItem(EXPLORE_KEY, loc.search) } catch { /* unavailable */ } }
  }, [loc.pathname, loc.search])
  useEffect(() => { if (!loc.hash) window.scrollTo(0, 0) }, [loc.pathname, loc.hash])
  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-30 border-b border-bar-line bg-bar">
        <div className="mx-auto flex max-w-[1480px] flex-wrap items-center gap-x-5 px-4">
          <NavLink to="/" className="flex items-center gap-2.5 py-2.5 text-[13px] font-semibold tracking-tight text-bar-ink">
            <span className="grid h-6 w-6 place-items-center border border-accent bg-accent/15 font-mono text-[10px] font-bold text-bar-ink">DI</span>
            Defense Innovation Tracker
          </NavLink>
          <nav className="flex items-center self-stretch overflow-x-auto" aria-label="Main">
            {NAV.map((n) => (
              <NavLink key={n.to} to={n.to === '/explore' && loc.pathname !== '/explore' ? `/explore${lastExplorer()}` : n.to} end={n.end}
                className={(s) => linkCls({ isActive: n.to === '/explore' ? loc.pathname === '/explore' : s.isActive })}>{n.label}</NavLink>))}
          </nav>
          <div className="ml-auto py-2"><UniversalSearch /></div>
        </div>
        {health.data?.contains_synthetic_data && (
          <div className="border-t border-line bg-warn-bg px-4 py-1.5 text-center text-xs text-ink">
            <strong>Synthetic test data present.</strong> Records marked <em>synthetic</em> come from hand-written parser
            fixtures, not real DoD announcements. Do not cite them.
          </div>
        )}
      </header>
      <main className="mx-auto max-w-[1480px] px-4 py-5">
        <Outlet />
      </main>
    </div>
  )
}
