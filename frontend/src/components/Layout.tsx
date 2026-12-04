import { NavLink, Outlet } from 'react-router-dom'
import { useAsync } from '../hooks/useAsync'
import { api } from '../services/api'

// Two tabs: the answer to the site's question, and the companies behind it.
const NAV = [{ to: '/', label: 'Research', end: true }, { to: '/companies', label: 'Tech & Companies' }]

const linkCls = ({ isActive }: { isActive: boolean }) =>
  `relative whitespace-nowrap px-3 py-3 font-mono text-[11px] font-medium uppercase tracking-[0.12em] transition-colors ${isActive
    ? 'text-bar-ink after:absolute after:inset-x-3 after:-bottom-px after:h-[2px] after:bg-accent'
    : 'text-bar-muted hover:text-bar-ink'}`

export default function Layout() {
  const health = useAsync(() => api.health(), [])
  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-20 border-b border-bar-line bg-bar">
        <div className="mx-auto flex max-w-[1400px] flex-wrap items-center gap-x-6 px-4">
          <NavLink to="/" className="flex items-center gap-2.5 py-2.5 text-[13px] font-semibold tracking-tight text-bar-ink">
            <span className="grid h-6 w-6 place-items-center border border-accent bg-accent/15 font-mono text-[10px] font-bold text-bar-ink">DI</span>
            Defense Innovation Tracker
          </NavLink>
          <nav className="flex items-center self-stretch" aria-label="Main">
            {NAV.map((n) => <NavLink key={n.to} to={n.to} end={n.end} className={linkCls}>{n.label}</NavLink>)}
          </nav>
        </div>
        {health.data?.contains_synthetic_data && (
          <div className="border-t border-line bg-warn-bg px-4 py-1.5 text-center text-xs text-ink">
            <strong>Synthetic test data present.</strong> Records marked <em>synthetic</em> come from hand-written parser
            fixtures, not real DoD announcements. Do not cite them.
          </div>
        )}
      </header>
      <main className="mx-auto max-w-[1400px] px-4 py-6">
        <Outlet />
      </main>
    </div>
  )
}
