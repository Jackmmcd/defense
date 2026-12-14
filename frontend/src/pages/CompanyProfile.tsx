import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ColumnChart } from '../components/charts'
import { date, int, num, usd } from '../components/format'
import { GroupingControl, groupingMethodLabel } from '../components/GroupingControl'
import { OtTable } from '../components/OtTable'
import { Card, ErrorBox, Loading, PageHeader, Stat, td, th } from '../components/ui'
import { useAsync } from '../hooks/useAsync'
import { api } from '../services/api'
import { STATIC } from '../services/staticData'
import { Crumbs, useOntology } from '../components/entity'
import { hrefOf } from '../services/ontology'

/** The graph organization that this company record belongs to, if any. */
function GraphLink({ id }: { id: number }) {
  const o = useOntology()
  const org = o.data?.entities.find((e) => e.type === 'org' && e.company_ids?.includes(id))
  return org ? <Link to={hrefOf(org.id)} className="border border-accent px-2.5 py-1 text-[12px] text-accent-ink hover:bg-info-bg">Technology exposure, relationships and evidence for {org.name} →</Link> : null
}

/** One company group: what it wins from DoD and what it invents. */
export default function CompanyProfile() {
  const { id } = useParams()
  const res = useAsync(() => api.company(id!), [id])
  if (res.error) return <ErrorBox error={res.error} />
  if (!res.data) return <Loading />
  const { company: c, metrics: m, by_year, largest_awards } = res.data
  const ot = res.data.other_transactions
  const pat = res.data.patents
  const hasOt = !!ot && ot.agreements.length > 0
  const members = c.divisions

  return (
    <div className="mx-auto max-w-[1100px] space-y-5">
      <Crumbs items={[['Overview', '/'], ['Organizations', '/organizations'], ['Contractor directory', '/companies'], [c.canonical_name]]} />
      <PageHeader title={c.canonical_name} actions={<GraphLink id={c.id} />}
        subtitle={members.length > 0 ? `Includes ${members.length} related compan${members.length === 1 ? 'y' : 'ies'}: ${members.slice(0, 3).map((d) => d.name).join(', ')}${members.length > 3 ? '…' : ''}`
          : c.parent_company ? <>Part of <Link to={`/companies/${c.parent_company.id}`} className="text-accent-ink hover:underline">{c.parent_company.name}</Link></> : undefined} />

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <Stat label="DoD contracts" value={usd(m.direct_announced_value)}
              note={`${int(m.award_count)} announced awards${m.first_date ? `, ${new Date(m.first_date).getFullYear()}–${new Date(m.last_date!).getFullYear()}` : ''}`} />
        <Stat label="Other transactions" value={hasOt ? usd(ot!.metrics.ot_value) : '-'}
              note={hasOt ? `${int(ot!.metrics.ot_agreement_count)} agreements (FPDS)` : 'none reported'} />
        <Stat label="Patents (granted)" value={pat && pat.total ? int(pat.total) : '-'}
              note={pat && pat.total ? `${pat.defense_core != null ? `${int(pat.defense_core)} defense-core, ` : ''}${int(pat.dod_funded)} DoD-funded` : 'none matched to this company'} />
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        <Card title="DoD contract value by year" subtitle="Announced value of awards it won alone">
          {by_year.length ? <ColumnChart measure="announced_value" series={['Value']} height={220}
            data={by_year.map((r) => ({ x: String(r.label), Value: num(r.direct_value) ?? 0 }))} /> : <p className="text-[13px] text-muted">No announced awards.</p>}
        </Card>
        <Card title="Patents by filing year" subtitle="Granted patents it owns (any patent class)">
          {pat && pat.by_year.length ? <ColumnChart measure="award_count" series={['Defense-core', 'Other']} height={220}
            data={pat.by_year.map((r) => ({ x: String(r.year), 'Defense-core': r.defense_core ?? 0, Other: r.n - (r.defense_core ?? 0) }))} />
            : <p className="text-[13px] text-muted">No granted patents matched to this company.</p>}
        </Card>
      </div>

      {largest_awards.length > 0 && <Card title="Largest contracts" pad={false}>
        <div className="overflow-x-auto"><table className="w-full min-w-[640px] text-[13px]">
          <thead className="border-b border-line"><tr><th className={th}>Date</th><th className={th}>Buyer</th><th className={`${th} text-right`}>Value</th><th className={th}>What</th></tr></thead>
          <tbody>{largest_awards.slice(0, 10).map((a) => (
            <tr key={a.id} className="border-b border-line last:border-0 hover:bg-surface-2/60">
              <td className={`${td} whitespace-nowrap`}><Link to={`/awards/${a.id}`} className="text-accent-ink hover:underline">{date(a.announcement_date)}</Link></td>
              <td className={td}>{a.agency}</td>
              <td className={`${td} text-right tabular font-medium`}>{usd(a.announced_value)}{a.company_count > 1 && <div className="text-xs font-normal text-muted">shared with {a.company_count - 1} others</div>}</td>
              <td className={`${td} text-ink-2`}>{a.description}</td></tr>))}</tbody></table></div>
      </Card>}

      {hasOt && <Card title="Other transaction agreements" subtitle="Reported to FPDS; a separate source, not added to contract value" pad={false}>
        <OtTable rows={ot!.agreements.slice(0, 10)} showCompany={false} />
      </Card>}

      {pat && pat.recent.length > 0 && <Card title="Latest patents" pad={false}>
        <ul className="divide-y divide-line text-[13px]">{pat.recent.map((p) => (
          <li key={p.doc_id} className="flex items-baseline justify-between gap-3 px-4 py-2">
            <span>{p.title}</span><span className="shrink-0 text-xs text-muted">{p.year}{p.defense_core ? ' · defense-core' : ''}{p.dod_funded ? ' · DoD-funded' : ''}</span></li>))}</ul>
      </Card>}

      <GroupSection company={c} onChanged={res.reload} />
    </div>
  )
}

/** Which records make up this company, and the control to change it. Collapsed by default. */
function GroupSection({ company: c, onChanged }: { company: Parameters<typeof GroupingControl>[0]['company']; onChanged: () => void }) {
  const [open, setOpen] = useState(false)
  return (
    <div className="border-t border-line pt-3 text-[13px]">
      <button className="text-muted hover:text-ink" onClick={() => setOpen(!open)}>{open ? '▾' : '▸'} Records in this company</button>
      {open && <div className="mt-2 space-y-1.5">
        {c.parent_company && <div>Grouped under <Link className="text-accent-ink hover:underline" to={`/companies/${c.parent_company.id}`}>{c.parent_company.name}</Link>
          <span className="text-xs text-muted"> · {groupingMethodLabel(c.parent_method)}</span></div>}
        {c.divisions.map((d) => <div key={d.id}><Link className="text-accent-ink hover:underline" to={`/companies/${d.id}`}>{d.name}</Link>
          <span className="text-xs text-muted"> · {groupingMethodLabel(d.method)}</span></div>)}
        {!c.parent_company && c.divisions.length === 0 && <div className="text-muted">A single record.</div>}
        {!STATIC && <GroupingControl company={c} onChanged={onChanged} />}
      </div>}
    </div>
  )
}
