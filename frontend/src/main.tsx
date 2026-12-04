import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { createBrowserRouter, Navigate, RouterProvider } from 'react-router-dom'
import './index.css'
import Layout from './components/Layout'
import Research from './pages/Research'
import AwardDetail from './pages/AwardDetail'
import Companies from './pages/Companies'
import CompanyProfile from './pages/CompanyProfile'

// Two tabs: the research investigation, and companies. An award's record page is reached from a company profile.
const router = createBrowserRouter([
  {
    element: <Layout />,
    children: [
      { path: '/', element: <Research /> },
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
