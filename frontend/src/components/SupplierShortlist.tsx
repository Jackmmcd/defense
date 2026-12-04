import { Fragment, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { date, int, usdShort } from './format'
import { Btn, td, th } from './ui'
import { api } from '../services/api'
import type { CompanyDetail } from '../types/api'
import type { TechCompany, TechDetail } from '../services/specifics'

/*
 * Supplier shortlist for one technology. Candidates are the companies already listed for the technology
 * (new entrants, biggest players, patent holders); nothing is scored or ranked beyond that existing order.
 * Evidence is split into what DoD records show (awards, Other Transactions) and what is only inferred
 * (keyword-matched patent applications). Comparison data is each company's existing profile.
 */

const patentUrl = (docId: string) => `https://patents.google.com/patent/US${docId}A1`
const abs = (path: string) => `${window.location.origin}${path}`
const COHORT: Record<string, string> = { neo_prime: 'Neo-prime', scaled_entrant: 'Scaled entrant', traditional: 'Traditional prime', other: '' }

// government owners the cohort rules miss ("The United States of America, as represented by the Secretary of the Navy")
const GOVERNMENT = /(united states of america|secretary of|department of|government)/i

function candidates(t: TechDetail): TechCompany[] {
  const seen = new Map<string, TechCompany>()
  for (const c of [...t.new_entrants, ...t.leaders, ...t.inventors])
    if (!seen.has(c.key) && c.cohort !== 'government' && c.cohort !== 'university' && !GOVERNMENT.test(c.name)) seen.set(c.key, c)
  return [...seen.values()]
}

/** How long the company has been active, from the records we have. */
function status(c: TechCompany, newSince: number, d?: CompanyDetail): string {
  const parts: string[] = []
  if (c.cohort === 'traditional') parts.push('Established prime')
  else if (COHORT[c.cohort]) parts.push(COHORT[c.cohort])
  parts.push(c.new ? `new to this technology since ${c.first_seen}` : c.first_seen ? `in this technology since ${c.first_seen}` : '')
  if (d) {
    const first = d.metrics.first_date ? Number(d.metrics.first_date.slice(0, 4)) : null
    const otFirst = d.other_transactions?.agreements.reduce<string | null>((m, a) => {
      const s = a.effective_date ?? a.award_signed_date
      return s && (!m || s < m) ? s : m
    }, null)
    if (first) parts.push(first >= newSince ? `newer DoD contractor (first announced award ${first})` : `DoD contractor since ${first}`)
    else if (otFirst) parts.push(`DoD record is Other Transactions only (from ${otFirst.slice(0, 4)})`)
    else parts.push('no DoD contract record observed')
  }
  return parts.filter(Boolean).join(' · ')
}

function otCounts(d?: CompanyDetail) {
  const ag = (d?.other_transactions?.agreements ?? []).filter((a) => a.record_kind !== 'idv')
  return {
    prototype: ag.filter((a) => a.type_of_agreement === 'PROTOTYPE').length,
    production: ag.filter((a) => a.type_of_agreement === 'PRODUCTION').length,
  }
}

/** Limitations that follow from the records; each is a question to resolve, not a verdict. */
function openQuestions(c: TechCompany, d?: CompanyDetail): string[] {
  const q: string[] = []
  if (!c.company_id) q.push('Patent holder not matched to any DoD contractor record.')
  if (c.awards === 0 && c.patents > 0) q.push('Relevance to this technology rests on patent applications only; patents do not show the company can deliver or produce.')
  if (c.awards > 0 && c.awards_sole === 0) q.push('All matched awards in this technology are shared multiple-award vehicles; a place on a vehicle is not delivered work.')
  if (c.patents === 0) q.push('No patent applications matched to this technology.')
  if (d) {
    const ot = d.other_transactions?.metrics
    const { prototype, production } = otCounts(d)
    if (!d.metrics.award_count && !ot?.ot_agreement_count) q.push('No DoD contract or Other Transaction record observed.')
    else if (!d.metrics.award_count) q.push('No announced DoD contract observed (only awards of $7.5M+ are announced).')
    if (prototype > 0 && production === 0 && !d.metrics.award_count) q.push('Only prototype agreements observed; no production contract or production agreement.')
    if (!ot?.ot_agreement_count) q.push('No Other Transaction agreements in FPDS.')
  }
  return q
}

function useDetails(ids: number[]) {
  const [cache, setCache] = useState<Record<number, CompanyDetail | 'error'>>({})
  const key = ids.join(',')
  useEffect(() => {
    for (const id of ids) {
      if (cache[id]) continue
      api.company(id).then((d) => setCache((m) => ({ ...m, [id]: d })), () => setCache((m) => ({ ...m, [id]: 'error' })))
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])
  return cache
}

function loadPicked(k: string): string[] {
  try { return JSON.parse(localStorage.getItem(`shortlist:${k}`) ?? '[]') } catch { return [] }
}

export function SupplierShortlist({ tech, newSince }: { tech: TechDetail; newSince: number }) {
  const all = useMemo(() => candidates(tech), [tech])
  const [picked, setPicked] = useState<string[]>(() => loadPicked(tech.key))
  const [open, setOpen] = useState<string | null>(null)
  const [copied, setCopied] = useState(false)
  useEffect(() => { try { localStorage.setItem(`shortlist:${tech.key}`, JSON.stringify(picked)) } catch { /* private mode */ } }, [tech.key, picked])

  const chosen = all.filter((c) => picked.includes(c.key))
  const details = useDetails(chosen.map((c) => c.company_id).filter((x): x is number => x != null))
  const det = (c: TechCompany) => { const d = c.company_id ? details[c.company_id] : undefined; return d && d !== 'error' ? d : undefined }
  const toggle = (k: string) => setPicked((p) => (p.includes(k) ? p.filter((x) => x !== k) : [...p, k]))
  const hasEvidence = all.some((c) => c.evidence_awards)

  const summary = () => report(tech, newSince, chosen, det)
  const copy = async () => {
    try { await navigator.clipboard.writeText(summary()); setCopied(true); setTimeout(() => setCopied(false), 2000) } catch { download() }
  }
  const download = () => {
    const a = document.createElement('a')
    a.href = URL.createObjectURL(new Blob([summary()], { type: 'text/markdown' }))
    a.download = `supplier-shortlist-${tech.key}.md`
    a.click()
    URL.revokeObjectURL(a.href)
  }

  return (
    <div className="space-y-3 rounded-lg border border-line p-3">
      <div>
        <h4 className="text-[13px] font-semibold text-ink">Supplier shortlist</h4>
        <p className="text-[11px] text-muted">Companies already listed for this technology (government and universities left out). Tick the ones worth investigating.
          <b className="font-medium text-ink-2"> Demonstrated</b> = DoD awards matched to this technology; <b className="font-medium text-ink-2">inferred</b> = patent applications matched by keyword.
          Patents do not show a company can supply. Contract values are announced ceilings, not spending.</p>
      </div>

      <div className="overflow-x-auto rounded-lg border border-line"><table className="w-full min-w-[620px] text-[12px]">
        <thead className="border-b border-line"><tr><th className={th}></th><th className={th}>Company</th>
          <th className={`${th} text-right`}>Demonstrated: awards here</th><th className={`${th} text-right`}>Inferred: patent apps</th><th className={th}>Evidence</th></tr></thead>
        <tbody>{all.map((c) => (<Fragment key={c.key}>
          <tr className="border-b border-line last:border-0">
            <td className={`${td} w-8`}><input type="checkbox" aria-label={`Add ${c.name} to shortlist`} checked={picked.includes(c.key)} onChange={() => toggle(c.key)} /></td>
            <td className={td}>{c.company_id ? <Link to={`/companies/${c.company_id}`} className="text-ink hover:text-accent-ink hover:underline">{c.name}</Link> : <span className="text-ink">{c.name}</span>}
              <div className="text-[11px] text-muted">{status(c, newSince)}</div></td>
            <td className={`${td} text-right tabular`}>{c.awards ? <>{c.awards}{c.value ? <span className="text-ink-2"> · {usdShort(c.value)} won alone</span> : <span className="text-muted"> · shared only</span>}</> : <span className="text-muted">none</span>}</td>
            <td className={`${td} text-right tabular`}>{c.patents || <span className="text-muted">none</span>}</td>
            <td className={td}>{(c.evidence_awards?.length || c.evidence_patents?.length)
              ? <button className="text-accent-ink hover:underline" onClick={() => setOpen(open === c.key ? null : c.key)}>{open === c.key ? 'Hide' : 'Sources'}</button>
              : <span className="text-muted">-</span>}</td>
          </tr>
          {open === c.key && <tr className="border-b border-line bg-surface-2/40"><td></td><td colSpan={4} className={td}><Evidence c={c} /></td></tr>}
        </Fragment>))}</tbody></table></div>
      {!hasEvidence && <p className="text-[11px] text-muted">Source links per company appear after the technology snapshot is next recomputed.</p>}

      {chosen.length > 0 && <div className="space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h4 className="text-[13px] font-semibold text-ink">Compare {chosen.length} shortlisted</h4>
          <div className="flex gap-2"><Btn small onClick={copy}>{copied ? 'Copied' : 'Copy summary'}</Btn><Btn small onClick={download}>Download .md</Btn>
            <Btn small kind="ghost" onClick={() => setPicked([])}>Clear</Btn></div>
        </div>
        <div className="overflow-x-auto rounded-lg border border-line"><table className="w-full min-w-[760px] text-[12px]">
          <thead className="border-b border-line"><tr><th className={th}>Company</th><th className={th}>Announced DoD awards (all)</th>
            <th className={th}>Other transactions (FPDS)</th><th className={th}>Defense patents (all)</th><th className={th}>Open questions</th></tr></thead>
          <tbody>{chosen.map((c) => {
            const d = det(c), m = d?.metrics, ot = d?.other_transactions?.metrics, oc = otCounts(d)
            const loading = c.company_id != null && !details[c.company_id]
            return (
              <tr key={c.key} className="border-b border-line last:border-0">
                <td className={td}><span className="font-medium text-ink">{c.name}</span><div className="text-[11px] text-muted">{status(c, newSince, d)}</div></td>
                <td className={`${td} tabular`}>{loading ? '…' : m?.award_count ? <>{int(m.award_count)} · {usdShort(m.direct_announced_value)} won alone
                  {Number(m.shared_vehicle_value) > 0 && <div className="text-[11px] text-muted">+ {m.shared_award_count} shared vehicles</div>}
                  {m.first_date && <div className="text-[11px] text-muted">first {date(m.first_date)}</div>}</> : <span className="text-muted">none</span>}</td>
                <td className={`${td} tabular`}>{loading ? '…' : ot?.ot_agreement_count ? <>{ot.ot_agreement_count} · {usdShort(ot.ot_value)} value
                  <div className="text-[11px] text-muted">{usdShort(ot.ot_obligated)} obligated · {oc.prototype} prototype / {oc.production} production</div></> : <span className="text-muted">none</span>}</td>
                <td className={`${td} tabular`}>{loading ? '…' : d?.patents?.total ? int(d.patents.total) : <span className="text-muted">none</span>}</td>
                <td className={`${td} text-ink-2`}><ul className="list-disc space-y-0.5 pl-4">{openQuestions(c, d).map((q) => <li key={q}>{q}</li>)}</ul></td>
              </tr>)
          })}</tbody></table></div>
        <p className="text-[11px] text-muted">For further investigation, not a recommendation or a judgement of qualification. Other Transaction value is base and all options; obligated is money committed.
          Prototype/production counts cover the agreements listed on each profile.</p>
      </div>}
    </div>
  )
}

function Evidence({ c }: { c: TechCompany }) {
  return (
    <div className="grid gap-3 md:grid-cols-2">
      <div><div className="text-[11px] font-medium text-ink-2">Demonstrated: largest matched DoD awards</div>
        {c.evidence_awards?.length ? <ul className="mt-1 space-y-1">{c.evidence_awards.map((a) => (
          <li key={a.id}><Link to={`/awards/${a.id}`} className="text-accent-ink hover:underline">{date(a.date)} · {usdShort(a.value)}{a.shared ? ' (shared vehicle)' : ''}</Link>
            <span className="text-ink-2"> {a.what || '(no description extracted; see the announcement)'}</span></li>))}</ul> : <p className="mt-1 text-muted">None</p>}</div>
      <div><div className="text-[11px] font-medium text-ink-2">Inferred: latest matched patent applications</div>
        {c.evidence_patents?.length ? <ul className="mt-1 space-y-1">{c.evidence_patents.map((p) => (
          <li key={p.doc_id}><a href={patentUrl(p.doc_id)} target="_blank" rel="noreferrer" className="text-accent-ink hover:underline">{p.year ?? ''} · US {p.doc_id}</a>
            <span className="text-ink-2"> {p.title}</span></li>))}</ul> : <p className="mt-1 text-muted">None</p>}</div>
    </div>
  )
}

function report(t: TechDetail, newSince: number, chosen: TechCompany[], det: (c: TechCompany) => CompanyDetail | undefined): string {
  const L: string[] = [
    `# Supplier research shortlist: ${t.name}`, '',
    `Prepared ${new Date().toISOString().slice(0, 10)} from the Defense Innovation Tracker. For further investigation; not a recommendation, ranking or assessment of qualification.`, '',
    'How to read this:',
    '- Demonstrated = DoD records: contract announcements and Other Transaction agreements reported to FPDS.',
    '- Inferred = patent applications matched to the technology by keyword. Patents do not show a company can deliver or produce.',
    '- Technology matches use keywords in award descriptions and patent text; confirm each record is in scope.',
    '- Announced contract values are ceilings, not spending. Other Transaction value is base and all options; obligated is money committed.', '',
  ]
  for (const c of chosen) {
    const d = det(c), m = d?.metrics, ot = d?.other_transactions?.metrics, oc = otCounts(d)
    L.push(`## ${c.name}`, '', `Status: ${status(c, newSince, d)}`)
    if (c.company_id) L.push(`Profile: ${abs(`/companies/${c.company_id}`)}`)
    L.push('', '**Demonstrated (DoD records)**')
    L.push(c.awards ? `- In this technology: ${c.awards} announced award(s), ${c.awards_sole ?? '?'} won alone (${usdShort(c.value)} announced ceiling)` : '- In this technology: no announced awards matched')
    for (const a of c.evidence_awards ?? []) L.push(`  - ${a.date}, ${usdShort(a.value)}${a.shared ? ' (shared vehicle)' : ''}: ${a.what || 'no description extracted'} (${abs(`/awards/${a.id}`)})`)
    if (d) {
      L.push(m?.award_count ? `- All announced DoD awards: ${m.award_count}, ${usdShort(m.direct_announced_value)} won alone (ceiling)${m.first_date ? `, first ${m.first_date}` : ''}` : '- All announced DoD awards: none observed')
      L.push(ot?.ot_agreement_count ? `- Other Transactions (FPDS): ${ot.ot_agreement_count} agreements/orders, ${usdShort(ot.ot_value)} value, ${usdShort(ot.ot_obligated)} obligated; ${oc.prototype} prototype / ${oc.production} production listed` : '- Other Transactions (FPDS): none observed')
    }
    L.push('', '**Inferred technical relevance (not qualification)**')
    L.push(c.patents ? `- ${c.patents} defense patent application(s) matched to this technology${c.first_patent ? ` (first filed ${c.first_patent})` : ''}` : '- No patent applications matched to this technology')
    for (const p of c.evidence_patents ?? []) L.push(`  - ${p.year ?? ''} ${p.title} (${patentUrl(p.doc_id)})`)
    if (d?.patents?.total) L.push(`- Granted defense patents, all technologies: ${d.patents.total}`)
    const q = openQuestions(c, d)
    L.push('', '**Unresolved**', ...(q.length ? q.map((x) => `- ${x}`) : ['- None flagged from the records; production capacity and past performance still need checking.']), '')
  }
  return L.join('\n')
}
