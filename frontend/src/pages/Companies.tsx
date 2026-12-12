import { useState } from 'react'
import { Link } from 'react-router-dom'
import { int, usd } from '../components/format'
import { TechSearch } from '../components/TechSearch'
import { Btn, Card, Empty, ErrorBox, Loading, PageHeader, Pagination, inputCls, td, th } from '../components/ui'
import { useAsync } from '../hooks/useAsync'
import { useQueryState } from '../hooks/useQueryState'
import { Crumbs } from '../components/entity'
import { api } from '../services/api'

const COLS: [string, string, boolean][] = [
  ['name', 'Company', false], ['direct_value', 'DoD contracts', true], ['ot_value', 'Other transactions', true],
  ['patents', 'Defense patents', true],
]

/** One row per company group (divisions and name variants combined). */
export default function Companies() {
  const { state, set } = useQueryState('companies-filters')
  const [q, setQ] = useState(state.q ?? '')
  const page = Number(state.page ?? 1)
  const params = { q: state.q, sort: state.sort ?? 'direct_value', order: state.order ?? 'desc', rollup: true, page, page_size: 50 }
  const res = useAsync(() => api.companies(params), [JSON.stringify(params)])

  return (
    <div className="mx-auto max-w-[1100px] space-y-4">
      <Crumbs items={[['Overview', '/'], ['Organizations', '/organizations'], ['Contractor directory']]} />
      <PageHeader title="Contractor directory"
        subtitle="Every company group with DoD announced awards, Other Transactions or defense patents, from the full database snapshot. Contract values are announced ceilings, not spending. For technology exposure and relationships, open the organization in the entity graph." />
      <TechSearch picked={state.tech ?? null} onPick={(k) => set({ tech: k }, false)} />
      <h2 className="pt-2 text-[15px] font-semibold text-ink">All companies</h2>
      <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); set({ q }) }}>
        <input className={`${inputCls} max-w-md`} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search a company" />
        <Btn type="submit" kind="primary">Search</Btn>
      </form>
      {res.error && <ErrorBox error={res.error} />}
      <Card pad={false}>
        {!res.data ? <Loading /> : res.data.items.length === 0 ? <div className="p-4"><Empty>No companies found.</Empty></div> : (
          <>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[640px] text-[14px]">
                <thead className="border-b border-line bg-surface-2/60"><tr>{COLS.map(([k, l, right]) => (
                  <th key={k} className={`${th} ${right ? 'text-right' : ''}`}>
                    <button className="hover:text-ink" onClick={() => set({ sort: k, order: params.sort === k && params.order === 'desc' ? 'asc' : 'desc' })}>
                      {l}{params.sort === k ? (params.order === 'asc' ? ' ▲' : ' ▼') : ''}</button></th>))}</tr></thead>
                <tbody>{res.data.items.map((c) => (
                  <tr key={c.company_id} className="border-b border-line last:border-0 hover:bg-surface-2/60">
                    <td className={td}><Link to={`/companies/${c.company_id}`} className="font-medium hover:text-accent-ink hover:underline">{c.canonical_name}</Link></td>
                    <td className={`${td} text-right tabular`}>{Number(c.direct_announced_value) > 0 ? usd(c.direct_announced_value) : <span className="text-muted">-</span>}
                      <div className="text-xs text-muted">{int(c.award_count)} award{c.award_count === 1 ? '' : 's'}</div></td>
                    <td className={`${td} text-right tabular`}>{c.ot_agreement_count ? usd(c.ot_value) : <span className="text-muted">-</span>}</td>
                    <td className={`${td} text-right tabular`}>{c.patent_count ? int(c.patent_count) : <span className="text-muted">-</span>}</td>
                  </tr>))}</tbody>
              </table>
            </div>
            <div className="border-t border-line"><Pagination page={page} pageSize={50} total={res.data.total} onPage={(p) => set({ page: p }, false)} /></div>
          </>)}
      </Card>
    </div>
  )
}
