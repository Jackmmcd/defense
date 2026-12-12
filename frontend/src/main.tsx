import { StrictMode, Suspense, lazy, type ComponentProps, type ComponentType } from 'react'
import { createRoot } from 'react-dom/client'
import { createBrowserRouter, Navigate, RouterProvider } from 'react-router-dom'
import './index.css'
import Layout from './components/Layout'

// Pages load on demand so the first screen does not pay for every chart and table in the platform.
const page = <T extends ComponentType<any>>(f: () => Promise<{ default: T }>) => {
  const C = lazy(f)
  return (props: ComponentProps<T>) => <Suspense fallback={<div className="py-10 text-[12px] text-muted">Loading…</div>}><C {...props} /></Suspense>
}
const Research = page(() => import('./pages/Research'))
const AwardDetail = page(() => import('./pages/AwardDetail'))
const Companies = page(() => import('./pages/Companies'))
const CompanyProfile = page(() => import('./pages/CompanyProfile'))
const Overview = page(() => import('./pages/Overview'))
const Explorer = page(() => import('./pages/Explorer'))
const EntityRoute = page(() => import('./pages/Entity'))
const FindingPage = page(() => import('./pages/Finding'))
const FindingsIndex = page(() => import('./pages/Finding').then((m) => ({ default: m.FindingsIndex })))
const sec = (k: 'Agencies' | 'Organizations' | 'Patents' | 'Priorities' | 'Procurement' | 'Technologies') => page(() => import('./pages/Sections').then((m) => ({ default: m[k] })))
const [Agencies, Organizations, Patents, Priorities, Procurement, Technologies] =
  (['Agencies', 'Organizations', 'Patents', 'Priorities', 'Procurement', 'Technologies'] as const).map(sec)

// Overview and exploration environments over one entity graph; Research keeps the curated findings and methods.
// Every entity has a shareable page; the contractor directory and record pages from the database snapshot remain.
const router = createBrowserRouter([
  {
    element: <Layout />,
    children: [
      { path: '/', element: <Overview /> },
      { path: '/explore', element: <Explorer /> },
      { path: '/technologies', element: <Technologies /> },
      { path: '/technologies/:key', element: <EntityRoute type="technology" /> },
      { path: '/organizations', element: <Organizations /> },
      { path: '/organizations/:key', element: <EntityRoute type="org" /> },
      { path: '/procurement', element: <Procurement /> },
      { path: '/patents', element: <Patents /> },
      { path: '/patents/record/:key', element: <EntityRoute type="patent" /> },
      { path: '/contracts/:key', element: <EntityRoute type="contract" /> },
      { path: '/ota/:key', element: <EntityRoute type="ota" /> },
      { path: '/agencies', element: <Agencies /> },
      { path: '/agencies/:key', element: <EntityRoute type="agency" /> },
      { path: '/priorities', element: <Priorities /> },
      { path: '/priorities/:key', element: <EntityRoute type="priority" /> },
      { path: '/research', element: <Research /> },
      { path: '/findings', element: <FindingsIndex /> },
      { path: '/findings/:id', element: <FindingPage /> },
      { path: '/companies', element: <Companies /> },
      { path: '/companies/:id', element: <CompanyProfile /> },
      { path: '/awards/:id', element: <AwardDetail /> },
      { path: '*', element: <Navigate to="/" replace /> },
    ],
  },
])

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <RouterProvider router={router} />
  </StrictMode>,
)
