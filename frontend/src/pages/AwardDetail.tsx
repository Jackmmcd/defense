import { useMemo, useState, type ReactNode } from 'react'
import { Link, useParams } from 'react-router-dom'
import { date, datetime, label, num, usd } from '../components/format'
import { Badge, Card, ErrorBox, KV, Loading, PageHeader, ReviewBadge, SeverityBadge, ValueType, td, th } from '../components/ui'
import { useAsync } from '../hooks/useAsync'
import { api } from '../services/api'
import type { AwardDetail as Detail } from '../types/api'

/** Highlight every evidence snippet that occurs in the source paragraph; the active one stands out. */
function HighlightedSource({ text, snippets, active }: { text: string; snippets: { key: string; text: string }[]; active?: string }) {
  const ranges = useMemo(() => {
    const out: { start: number; end: number; key: string }[] = []
    for (const s of snippets) {
      if (!s.text || s.text.length < 3) continue
      const i = text.indexOf(s.text)
      if (i >= 0) out.push({ start: i, end: i + s.text.length, key: s.key })
    }
    // Active first so it wins overlaps; then by position
    out.sort((a, b) => (a.key === active ? -1 : b.key === active ? 1 : a.start - b.start))
    const chosen: typeof out = []
    for (const r of out) if (!chosen.some((c) => r.start < c.end && c.start < r.end)) chosen.push(r)
    return chosen.sort((a, b) => a.start - b.start)
  }, [text, snippets, active])
  const parts: ReactNode[] = []
  let pos = 0
  ranges.forEach((r, i) => {
    if (r.start > pos) parts.push(text.slice(pos, r.start))
    parts.push(<mark key={i} className={`evidence ${r.key === active ? 'evidence-active' : ''}`} title={r.key}>{text.slice(r.start, r.end)}</mark>)
    pos = r.end
  })
  parts.push(text.slice(pos))
  return <p className="whitespace-pre-wrap text-[14px] leading-relaxed text-ink">{parts}</p>
}

function methodBadge(m: string | undefined) {
  if (!m) return <Badge>not extracted</Badge>
  if (m.includes('manual')) return <Badge tone="good">human-reviewed</Badge>
  if (m.includes('ai')) return <Badge tone="warn">AI-suggested</Badge>
  return <Badge tone="info">rule-based</Badge>
}

export default function AwardDetail() {
  const { id } = useParams()
  const res = useAsync(() => api.award(id!), [id])
  const [active, setActive] = useState<string>()
  if (res.error) return <ErrorBox error={res.error} />
  if (!res.data) return <Loading />
  const d: Detail = res.data
  const a = d.award
  const ev = new Map(d.evidence.map((e) => [e.field_name, e]))
  const snippets = d.evidence.filter((e) => e.source_text).map((e) => ({ key: e.field_name, text: e.source_text! }))
  d.amounts.forEach((x) => snippets.push({ key: `amount:${x.amount_type}`, text: x.raw_phrase }))
  const missing = new Set(a.missing_fields ?? [])
  const ambiguous = new Set(a.ambiguous_fields ?? [])

  const row = (field: string, title: string, value: ReactNode): [ReactNode, ReactNode] => [
    <button className={`text-left hover:text-ink ${active === field ? 'font-medium text-ink' : ''}`} onClick={() => setActive(active === field ? undefined : field)}>{title}</button>,
    <span className="flex flex-wrap items-center gap-1.5">
      {value ?? <span className="text-muted">{missing.has(field) ? 'not stated in source' : '-'}</span>}
      {ambiguous.has(field) && <Badge tone="warn">ambiguous</Badge>}
      {ev.get(field) && <span className="opacity-70">{methodBadge(ev.get(field)!.extraction_method)}</span>}
    </span>,
  ]

  return (
    <div className="space-y-4">
      <div className="text-xs text-muted"><button onClick={() => history.back()} className="hover:text-ink">← Back</button></div>
      <PageHeader
        title={<>{d.companies[0]?.published_name ?? 'Unidentified contractor'}{d.companies.length > 1 && <span className="text-ink-2"> + {d.companies.length - 1} more</span>}</>}
        subtitle={<span className="flex flex-wrap items-center gap-2">
          <span>{date(a.announcement_date)} · {a.agency ?? a.original_agency_heading as string ?? 'no agency heading'}</span>
          <Badge>{label(a.action_type)}</Badge><ValueType type={a.value_type} /><ReviewBadge status={a.review_status} />
          {d.article.is_synthetic && <Badge tone="warn">synthetic fixture</Badge>}
        </span>}
      />

      <div className="grid gap-4 xl:grid-cols-2">
        {/* ---------------- extracted record ---------------- */}
        <div className="space-y-4">
          <Card title="Financial breakdown" subtitle="Each amount is typed separately; only the announced value feeds totals.">
            <div className="mb-3 flex flex-wrap items-baseline gap-x-3">
              <span className="text-3xl font-semibold tabular">{usd(a.announced_value)}</span>
              <ValueType type={a.value_type} />
              {d.companies.length > 1 && <span className="text-xs text-ink-2">Shared by {d.companies.length} contractors - not divided among them.</span>}
            </div>
            {d.amounts.length ? (
              <table className="w-full text-[13px]">
                <thead><tr className="border-b border-line"><th className={th}>Amount</th><th className={th}>Meaning</th><th className={th}>FY</th><th className={th}>Phrase</th></tr></thead>
                <tbody>{d.amounts.map((x) => (
                  <tr key={x.position} className="cursor-pointer border-b border-line last:border-0 hover:bg-surface-2" onClick={() => setActive(`amount:${x.amount_type}`)}>
                    <td className={`${td} tabular font-medium`}>{usd(x.amount)}</td><td className={td}>{label(x.amount_type)}</td>
                    <td className={td}>{x.fiscal_year ?? '-'}</td><td className={`${td} font-mono text-xs`}>{x.raw_phrase}</td></tr>))}</tbody>
              </table>) : <p className="text-sm text-muted">No dollar amounts appear in the source paragraph.</p>}
          </Card>

          <Card title="Extracted fields" subtitle="Click a field name to highlight its evidence in the source.">
            <KV rows={[
              row('action_type', 'Action type', label(a.action_type)),
              row('contract_type', 'Contract type', a.contract_type as string),
              row('description', 'Description', a.description as string),
              row('program_name', 'Program / platform', a.program_name as string),
              row('parent_contract_number', 'Parent contract', a.parent_contract_number ? <span className="font-mono">{a.parent_contract_number as string}</span> : null),
              row('modification_number', 'Modification no.', a.modification_number as string),
              row('completion_date', 'Est. completion', a.completion_date ? date(a.completion_date as string) : (a.completion_text as string)),
              row('bid_count', 'Bids / offers', a.bid_count != null ? String(a.bid_count) : null),
              ['Competition', a.is_sole_source === true ? 'Sole source / not competed' : a.is_sole_source === false ? 'Competitively procured' : <span className="text-muted">not stated</span>],
              row('contracting_office', 'Contracting activity', a.contracting_office ? <>{a.contracting_office as string}{a.contracting_office_location ? <span className="text-ink-2">, {a.contracting_office_location as string}</span> : null}</> : null),
              row('funding_text', 'Funding', a.funding_text ? <span className="text-xs text-ink-2">{a.funding_fiscal_years ? <strong>FY {a.funding_fiscal_years as string}: </strong> : null}{a.funding_text as string}</span> : null),
              ['IDIQ / multiple-award', [a.is_idiq && 'IDIQ', a.is_multiple_award && 'multiple-award', a.is_order && 'order'].filter(Boolean).join(', ') || '-'],
            ]} />
          </Card>

          <Card title={`Contractors (${d.companies.length})`} pad={false}>
            <table className="w-full text-[13px]"><thead><tr className="border-b border-line"><th className={th}>As published</th><th className={th}>Location</th><th className={th}>Canonical entity</th><th className={th}>Contract no.</th></tr></thead>
              <tbody>{d.companies.map((c) => (
                <tr key={c.company_order} className="border-b border-line last:border-0">
                  <td className={td}>{c.published_name}{c.small_business_marker && <span title="Marked * (small business) in source" className="ml-1 text-xs text-muted">*SB</span>}
                    {c.affiliation_text && <div className="text-xs text-muted">{c.affiliation_text} (as published)</div>}</td>
                  <td className={td}>{c.published_location ?? '-'}</td>
                  <td className={td}>{c.company_id ? <Link className="text-accent-ink hover:underline" to={`/companies/${c.company_id}`}>{c.canonical_name}</Link> : '-'}
                    <div className="text-xs text-muted">{label(c.match_method)} {c.match_confidence != null && `(${Number(c.match_confidence).toFixed(2)})`}</div></td>
                  <td className={`${td} font-mono text-xs`}>{c.company_contract_number ?? '-'}</td>
                </tr>))}</tbody></table>
          </Card>

          <div className="grid gap-4 md:grid-cols-2">
            <Card title="Contract identifiers">
              {d.identifiers.length ? <ul className="space-y-1 text-[13px]">{d.identifiers.map((i) => (
                <li key={i.identifier + i.identifier_type}><span className="font-mono">{i.identifier}</span> <Badge>{i.identifier_type}</Badge>
                  {i.published_company_name && <span className="text-xs text-muted"> · {i.published_company_name}</span>}</li>))}</ul>
                : <p className="text-sm text-muted">None published.</p>}
            </Card>
            <Card title="Work locations">
              {d.locations.filter((l) => l.location_type === 'work').length ? <ul className="space-y-1 text-[13px]">
                {d.locations.filter((l) => l.location_type === 'work').map((l, i) => (
                  <li key={i} className="flex justify-between gap-2"><span>{l.original_text}</span>{l.work_percentage && <span className="tabular text-ink-2">{num(l.work_percentage)}%</span>}</li>))}</ul>
                : <p className="text-sm text-muted">Not stated.</p>}
            </Card>
          </div>

          <Card title="Classification" subtitle={`${a.classification_method ?? '-'} · taxonomy ${a.taxonomy_version ?? '-'}`}>
            <KV rows={[
              ['Category', <>{a.category ?? '-'} {a.subcategory && <span className="text-ink-2">› {a.subcategory}</span>}</>],
              ['Confidence', a.classification_confidence != null ? Number(a.classification_confidence).toFixed(2) : '-'],
              ['Matched terms', a.classification_evidence ?? '-'],
              ['Tags', d.tags.length ? <span className="flex flex-wrap gap-1">{d.tags.map((t) => <Badge key={t.name} tone={t.type === 'technology' ? 'info' : 'neutral'} title={`${t.method}: ${t.evidence ?? ''}`}>{t.name}</Badge>)}</span> : '-'],
            ]} />
            <p className="mt-2 text-xs text-muted">Classification is an interpretation; tags never change the award's value.</p>
          </Card>
        </div>

        {/* ---------------- source ---------------- */}
        <div className="space-y-4 xl:sticky xl:top-20 xl:self-start">
          <Card title="Original announcement text" subtitle={<>As published under <strong>{a.original_agency_heading as string ?? 'no heading'}</strong> · {d.segment?.paragraph_count ?? 1} paragraph(s)</>}
                actions={<a href={d.article.canonical_url} target="_blank" rel="noreferrer" className="text-xs text-accent-ink hover:underline">Official source ↗</a>}>
            <HighlightedSource text={a.raw_text} snippets={snippets} active={active} />
            <div className="mt-4 border-t border-line pt-3"><KV rows={[
              ['Article', <span>{d.article.title}</span>],
              ['Article ID', d.article.external_article_id],
              ['Source kind', d.article.is_synthetic ? <Badge tone="warn">synthetic fixture - not a real announcement</Badge> : label(d.article.source_kind)],
              ['Retrieved via', d.article.retrieved_via === 'wayback' && d.article.mirror_url
                ? <a href={d.article.mirror_url} target="_blank" rel="noreferrer" className="text-accent-ink hover:underline">Internet Archive snapshot {d.article.snapshot_timestamp} ↗</a>
                : label(d.article.retrieved_via ?? d.article.source_kind)],
              ['Fetched', datetime(d.article.fetched_at)],
              ['Content hash', <span className="font-mono text-xs">{d.article.content_hash?.slice(0, 16)}…</span>],
              ['URL aliases', d.article.aliases.length ? <span className="text-xs">{d.article.aliases.join(' · ')}</span> : '-'],
              ['Extraction', <>{d.award.extraction_method} · confidence {Number(a.extraction_confidence ?? 0).toFixed(2)} · parser {a.parser_version}</>],
              ['Segmentation', d.segment ? <span className="text-xs">confidence {Number(d.segment.confidence).toFixed(2)}{d.segment.notes ? ` · ${d.segment.notes}` : ''}</span> : '-'],
            ]} /></div>
          </Card>

          {d.review_items.length > 0 && (
            <Card title="Data-quality flags">
              <ul className="space-y-2 text-[13px]">{d.review_items.map((r) => (
                <li key={r.id} className="flex gap-2"><SeverityBadge severity={r.severity} />
                  <span><strong className="font-medium">{label(r.field_name)}</strong>: {r.reason} <span className="text-xs text-muted">({r.resolution_status})</span></span></li>))}</ul>
            </Card>)}

          {d.related.length > 0 && (
            <Card title="Related contract actions" pad={false}>
              <table className="w-full text-[13px]"><tbody>{d.related.map((r) => (
                <tr key={r.id} className="border-b border-line last:border-0 hover:bg-surface-2">
                  <td className={`${td} whitespace-nowrap`}><Link to={`/awards/${r.id}`} className="text-accent-ink hover:underline">{date(r.announcement_date)}</Link></td>
                  <td className={td}>{label(r.action_type)}<div className="text-xs text-muted">{r.relation}</div></td>
                  <td className={`${td} text-right tabular`}>{usd(r.announced_value)}</td></tr>))}</tbody></table>
            </Card>)}

          {d.manual_corrections.length > 0 && (
            <Card title="Audit trail (human corrections)">
              <ul className="space-y-1 text-xs">{d.manual_corrections.map((m) => (
                <li key={m.id} className={m.active ? '' : 'text-muted line-through'}>{datetime(m.created_at)} · <strong>{m.field_name}</strong> {m.type}: {String(m.previous_value ?? '∅')} → {JSON.stringify(m.corrected_value)} {m.note && `- ${m.note}`}</li>))}</ul>
            </Card>)}
        </div>
      </div>
    </div>
  )
}
