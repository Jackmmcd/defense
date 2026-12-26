import { StrictMode, Suspense, lazy, type ComponentProps, type ComponentType } from 'react'
import { createRoot } from 'react-dom/client'
import { createBrowserRouter, Navigate, RouterProvider, useParams } from 'react-router-dom'
import './index.css'
import Shell from './components/Shell'

// A search tool: a home page with the search box, a results page, and a profile page for everything a result can be
// (company, technology, contract, OT agreement, patent, agency). Pages load on demand.
const page = <T extends ComponentType<any>>(f: () => Promise<{ default: T }>) => {
  const C = lazy(f)
  return (props: ComponentProps<T>) => <Suspense fallback={<div className="py-10 text-[12px] text-muted">Loading…</div>}><C {...props} /></Suspense>
}
const Home = page(() => import('./pages/Home'))
const SearchPage = page(() => import('./pages/SearchPage'))
const Company = page(() => import('./pages/Company'))
const DbCompany = page(() => import('./pages/Company').then((m) => ({ default: m.DbCompanyRoute })))
const Technology = page(() => import('./pages/Technology'))
const RecordPage = page(() => import('./pages/Record'))
const Agency = page(() => import('./pages/Agency'))
const AwardDetail = page(() => import('./pages/AwardDetail'))

/** Links shared from the earlier research platform keep working. */
function Moved({ to }: { to: string }) {
  const p = useParams()
  return <Navigate replace to={to.replace(/:(\w+)/g, (_, k) => encodeURIComponent(p[k] ?? ''))} />
}

const router = createBrowserRouter([
  {
    element: <Shell />,
    children: [
      { path: '/', element: <Home /> },
      { path: '/search', element: <SearchPage /> },
      { path: '/company/db/:id', element: <DbCompany /> },
      { path: '/company/:key', element: <Company /> },
      { path: '/technology/:key', element: <Technology /> },
      { path: '/contract/:key', element: <RecordPage type="contract" /> },
      { path: '/ot/:key', element: <RecordPage type="ota" /> },
      { path: '/patent/:key', element: <RecordPage type="patent" /> },
      { path: '/agency/:key', element: <Agency /> },
      { path: '/award/:id', element: <AwardDetail /> },
      // earlier addresses
      { path: '/organizations/:key', element: <Moved to="/company/:key" /> },
      { path: '/technologies/:key', element: <Moved to="/technology/:key" /> },
      { path: '/contracts/:key', element: <Moved to="/contract/:key" /> },
      { path: '/ota/:key', element: <Moved to="/ot/:key" /> },
      { path: '/patents/record/:key', element: <Moved to="/patent/:key" /> },
      { path: '/agencies/:key', element: <Moved to="/agency/:key" /> },
      { path: '/companies/:id', element: <Moved to="/company/db/:id" /> },
      { path: '/awards/:id', element: <Moved to="/award/:id" /> },
      { path: '*', element: <Navigate to="/" replace /> },
    ],
  },
])

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <RouterProvider router={router} />
  </StrictMode>,
)
