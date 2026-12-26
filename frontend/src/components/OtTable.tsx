import { Fragment, useState } from 'react'
import { Link } from 'react-router-dom'
import { useAsync } from '../hooks/useAsync'
import { api } from '../services/api'
import type { OtAgreement } from '../types/api'
import { date, usd } from './format'
import { Badge, ErrorBox, Loading, td, th } from './ui'

const KIND_LABEL: Record<string, string> = { agreement: 'Agreement', order: 'Order', idv: 'OT IDV' }

export function OtKind({ row }: { row: OtAgreement }) {
  return (
    <span className="flex flex-wrap gap-1">
      <Badge tone={row.record_kind === 'idv' ? 'info' : 'neutral'}
             title={row.record_kind === 'idv' ? 'Ordering vehicle: its orders carry the spending, so its value is never added to agreement totals' : undefined}>
        {KIND_LABEL[row.record_kind] ?? row.record_kind}</Badge>
      {row.type_of_agreement && <Badge>{row.type_of_agreement.toLowerCase()}</Badge>}
      {row.is_consortium && <Badge tone="warn" title="Consortium-managed: the listed vendor is the consortium manager, not necessarily the performing company">consortium</Badge>}
      {row.announced_contract_id != null && <Badge tone="good" title="This agreement number also appears in a daily contract announcement">also announced</Badge>}
    </span>
  )
}

function History({ row }: { row: OtAgreement }) {
  const res = useAsync(() => api.otTransactions(row.piid, row.referenced_idv_piid), [row.agreement_key])
  if (res.error) return <ErrorBox error={res.error} />
  if (!res.data) return <Loading what="Loading FPDS actions" />
  return (
    <table className="w-full text-[12px]">
      <thead><tr><th className={th}>Mod</th><th className={th}>Signed</th><th className={th}>Action</th>
        <th className={`${th} text-right`}>Obligated (this action)</th><th className={`${th} text-right`}>Total value after action</th><th className={th}>Description</th></tr></thead>
      <tbody>{res.data.transactions.map((t) => (
        <tr key={t.mod_number + (t.signed_date ?? '')} className="border-t border-line">
          <td className={`${td} font-mono`}>{t.fpds_url ? <a href={t.fpds_url} target="_blank" rel="noreferrer" className="text-accent-ink hover:underline">{t.mod_number}</a> : t.mod_number}</td>
          <td className={`${td} whitespace-nowrap`}>{date(t.signed_date)}</td>
          <td className={`${td} text-ink-2`}>{t.reason_for_modification ?? t.action_type_description ?? '-'}</td>
          <td className={`${td} text-right tabular`}>{usd(t.obligated_amount)}</td>
          <td className={`${td} text-right tabular`}>{usd(t.total_base_and_all_options_value)}</td>
          <td className={`${td} text-ink-2`}>{t.description}</td>
        </tr>))}</tbody>
    </table>
  )
}

export function OtTable({ rows, showCompany = true }: { rows: OtAgreement[]; showCompany?: boolean }) {
  const [open, setOpen] = useState<string | null>(null)
  const cols = showCompany ? 7 : 6
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[900px] text-[13px]">
        <thead className="border-b border-line bg-surface-2/60"><tr>
          <th className={th}>Agreement</th>
          {showCompany && <th className={th}>Vendor (as reported to FPDS)</th>}
          <th className={th}>Type</th>
          <th className={`${th} text-right`} title="Total base and all options value, from the latest reported action">Value incl. options</th>
          <th className={`${th} text-right`}>Obligated</th>
          <th className={th}>Effective · last action</th>
          <th className={th}>Description · office</th>
        </tr></thead>
        <tbody>{rows.map((r) => (
          <Fragment key={r.agreement_key}>
            <tr className="border-b border-line hover:bg-surface-2/60">
              <td className={`${td} whitespace-nowrap`}>
                <button className="font-mono text-accent-ink hover:underline" onClick={() => setOpen(open === r.agreement_key ? null : r.agreement_key)}
                        aria-expanded={open === r.agreement_key}>{open === r.agreement_key ? '▾' : '▸'} {r.piid}</button>
                {r.referenced_idv_piid && <div className="text-xs text-muted">under {r.referenced_idv_piid}</div>}
                <div className="text-xs text-muted">{r.transaction_count} action{r.transaction_count === 1 ? '' : 's'}</div>
              </td>
              {showCompany && <td className={td}>
                {r.company_id ? <Link to={`/company/db/${r.company_id}`} className="font-medium hover:text-accent-ink hover:underline">{r.vendor_name}</Link> : r.vendor_name}
                {r.company_name && r.company_name.toUpperCase() !== (r.vendor_name ?? '').toUpperCase() && <div className="text-xs text-muted">matched to {r.company_name}</div>}
              </td>}
              <td className={td}><OtKind row={r} /></td>
              <td className={`${td} text-right tabular font-medium`}>{usd(r.total_base_and_all_options_value)}</td>
              <td className={`${td} text-right tabular text-ink-2`}>{usd(r.total_obligated_amount)}</td>
              <td className={`${td} whitespace-nowrap text-ink-2`}>{date(r.effective_date)}<div className="text-xs text-muted">{date(r.last_signed_date)}</div></td>
              <td className={`${td} text-ink-2`}>{r.description ?? r.parent_idv_description ?? '-'}
                <div className="text-xs text-muted">{[r.contracting_agency_name, r.contracting_office_name].filter(Boolean).join(' · ')}</div></td>
            </tr>
            {open === r.agreement_key && <tr className="border-b border-line bg-surface-2/40"><td colSpan={cols} className="px-3 py-2"><History row={r} /></td></tr>}
          </Fragment>))}</tbody>
      </table>
    </div>
  )
}
