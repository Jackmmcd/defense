// Result presentation shared by the results page and the profile pages: one compact, scannable row per company,
// technology or record, the filter bar above record lists, the stat strip and the activity-by-year bars.
import { Fragment, useMemo, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { MECHANISMS, TYPE, hrefOf, mechanism, type Entity, type Ontology } from '../services/ontology'
import {
  SORT_LABEL, buyersOf, orgStats, partiesOf, recValue, sortResults, stageOf, techStats, techsOf, wordsOf, yearOf, yearsOf,
  type Result, type Sort,
} from '../services/search'
import type { AwardListItem, CompanyRow, OtAgreement } from '../types/api'
import { date, int, usdShort } from './format'
import { inputCls } from './ui'

// ------------------------------------------------------------------------------------------- text
const esc = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

/** Bold the query words inside a piece of text. */
export function Hl({ text, words }: { text: string; words: string[] }) {
  if (!words.length || !text) return <>{text}</>
  const re = new RegExp(`(${words.filter((w) => w.length > 1).map(esc).join('|')})`, 'gi')
  if (re.source === '()') return <>{text}</>
  return <>{text.split(re).map((p, i) => (i % 2 ? <mark key={i} className="hl">{p}</mark> : <Fragment key={i}>{p}</Fragment>))}</>
}

export const Dot = () => <span aria-hidden className="mx-1.5 text-line">·</span>

/** Items joined by middots; empty ones are dropped. `lead` puts a dot before the first, to continue a label. */
export function Meta({ items, lead = false }: { items: ReactNode[]; lead?: boolean }) {
  const xs = items.filter((x) => x !== null && x !== undefined && x !== false && x !== '' && x !== 0)
  return <>{xs.map((x, i) => <Fragment key={i}>{(i > 0 || lead) && <Dot />}{x}</Fragment>)}</>
}

export function Chip({ to, children, title }: { to?: string; children: ReactNode; title?: string }) {
  const cls = 'inline-block border border-line bg-surface px-1.5 py-px text-[11.5px] text-ink-2 whitespace-nowrap'
  return to ? <Link to={to} title={title} className={`${cls} hover:border-accent hover:text-accent-ink`}>{children}</Link> : <span title={title} className={cls}>{children}</span>
}

export function KindTag({ e }: { e: Entity }) {
  return <span className="font-mono text-[10px] font-semibold uppercase tracking-[0.12em] text-muted">{TYPE[e.type].label}</span>
}

// ------------------------------------------------------------------------------------------- result rows
export function ResultRow({ o, r, words }: { o: Ontology; r: Result; words: string[] }) {
  const e = r.e
  if (e.type === 'org') return <CompanyResult o={o} e={e} words={words} via={r.via} />
  if (e.type === 'technology') return <TechResult o={o} e={e} words={words} via={r.via} />
  return <RecordResult o={o} e={e} words={words} via={r.via} />
}

function Via({ via }: { via?: string }) {
  return via ? <div className="mt-0.5 text-[11.5px] text-muted">↳ {via}</div> : null
}

function CompanyResult({ o, e, words, via }: { o: Ontology; e: Entity; words: string[]; via?: string }) {
  const s = orgStats(o, e.id)
  return (
    <article className="py-3.5">
      <div className="flex items-center gap-2 text-[11.5px] text-muted">
        <KindTag e={e} /><Meta items={[o.cohort_labels[e.cohort ?? ''], s.first && (s.first === s.last ? `${s.first}` : `${s.first}–${s.last}`)]} />
      </div>
      <h3 className="mt-0.5 text-[17px] leading-snug"><Link to={hrefOf(e.id)} className="text-accent-ink hover:underline"><Hl text={e.name} words={words} /></Link></h3>
      <div className="mt-1 text-[13px] text-ink-2 tabular">
        <Meta items={[
          s.contracts > 0 && <span key="c"><b className="font-semibold text-ink">{int(s.contracts)}</b> contract{s.contracts === 1 ? '' : 's'}{s.contractValue ? ` (${usdShort(s.contractValue)})` : ''}</span>,
          s.otas > 0 && <span key="o"><b className="font-semibold text-ink">{int(s.otas)}</b> OT agreement{s.otas === 1 ? '' : 's'}</span>,
          s.patents > 0 && <span key="p"><b className="font-semibold text-ink">{int(s.patents)}</b> patent{s.patents === 1 ? '' : 's'}</span>,
          !s.contracts && !s.otas && !s.patents && <span key="n" className="text-muted">No records in the index</span>,
        ]} />
      </div>
      {s.techs.length > 0 && <div className="mt-1.5 flex flex-wrap gap-1">{s.techs.slice(0, 5).map((t) => <Chip key={t.e.id} to={hrefOf(t.e.id)}>{t.e.name}</Chip>)}
        {s.techs.length > 5 && <span className="self-center text-[11.5px] text-muted">+{s.techs.length - 5}</span>}</div>}
      <Via via={via} />
    </article>
  )
}

function TechResult({ o, e, words, via }: { o: Ontology; e: Entity; words: string[]; via?: string }) {
  const s = techStats(o, e.id)
  const area = e.level === 'specific' ? o.byId.get(`tech:area.${e.area}`) : null
  return (
    <article className="py-3.5">
      <div className="flex items-center gap-2 text-[11.5px] text-muted"><KindTag e={e} /><Meta items={[e.level === 'area' ? 'Technology area' : area?.name]} /></div>
      <h3 className="mt-0.5 text-[17px] leading-snug"><Link to={hrefOf(e.id)} className="text-accent-ink hover:underline"><Hl text={e.name} words={words} /></Link></h3>
      {e.syn && <p className="mt-0.5 text-[12.5px] text-ink-2"><Hl text={e.syn} words={words} /></p>}
      <div className="mt-1 text-[13px] text-ink-2 tabular">
        <Meta items={[`${int(s.orgs)} companies`, `${int(s.contracts)} contracts`, s.otas ? `${int(s.otas)} OTs` : null, `${int(s.patents)} patents`,
          e.summary?.value_recent ? `${usdShort(e.summary.value_recent)} announced recently` : null]} />
      </div>
      <Via via={via} />
    </article>
  )
}

export function RecordResult({ o, e, words, via, showParties = true }: { o: Ontology; e: Entity; words: string[]; via?: string; showParties?: boolean }) {
  const parties = partiesOf(o, e.id)
  const buyers = buyersOf(o, e.id)
  const techs = techsOf(o, e.id)
  const v = recValue(e)
  return (
    <article className="py-3">
      <div className="flex flex-wrap items-center gap-x-2 text-[11.5px] text-muted tabular">
        <KindTag e={e} />
        <Meta items={[
          e.date ? date(e.date) : yearOf(e) ? (e.type === 'patent' ? `Filed ${yearOf(e)}` : `${yearOf(e)}`) : null,
          e.type === 'patent' ? `US ${e.doc_id}` : e.piid ?? null,
          v ? <b key="v" className="font-semibold text-ink">{usdShort(v)}</b> : null,
          e.type === 'ota' ? stageOf(e) : e.type === 'contract' && e.source === 'usaspending' ? 'USAspending award' : null,
          buyers[0] && <Link key="b" to={hrefOf(buyers[0].id)} className="hover:text-accent-ink hover:underline">{buyers[0].abbreviation ?? buyers[0].name}</Link>,
        ]} />
      </div>
      <h3 className="mt-0.5 text-[15px] leading-snug"><Link to={hrefOf(e.id)} className="text-accent-ink hover:underline"><Hl text={cap(e.name)} words={words} /></Link></h3>
      {(showParties && parties.length > 0) && (
        <div className="mt-0.5 text-[12.5px] text-ink-2">
          {e.type === 'patent' ? 'Owner' : 'Awarded to'}{' '}
          {parties.slice(0, 3).map((p, i) => <Fragment key={p.id}>{i > 0 && ', '}<Link to={hrefOf(p.id)} className="text-ink hover:text-accent-ink hover:underline"><Hl text={p.name} words={words} /></Link></Fragment>)}
          {parties.length > 3 && <span className="text-muted"> +{parties.length - 3} more</span>}
        </div>)}
      {techs.length > 0 && <div className="mt-1 flex flex-wrap gap-1">{techs.slice(0, 4).map((t) => <Chip key={t.id} to={hrefOf(t.id)}>{t.name}</Chip>)}</div>}
      <Via via={via} />
    </article>
  )
}

/** Sentence case for announcement fragments ("provide a pilot…" → "Provide a pilot…"). */
export const cap = (s: string) => (s && /^[a-z]/.test(s) ? s[0].toUpperCase() + s.slice(1) : s)

// ------------------------------------------------------------------------------------------- record list + filters
const PAGE = 20

/** A list of records with a local filter, year and sort controls, and "show more". */
export function RecordList({ o, rows, words = [], showParties = true, defaultSort = 'newest', empty, sorts }: {
  o: Ontology; rows: Result[]; words?: string[]; showParties?: boolean; defaultSort?: Sort; empty?: ReactNode; sorts?: Sort[]
}) {
  const [filter, setFilter] = useState('')
  const [year, setYear] = useState('')
  const [sort, setSort] = useState<Sort>(defaultSort)
  const [limit, setLimit] = useState(PAGE)
  const years = useMemo(() => yearsOf(rows.map((r) => r.e)), [rows])
  const fw = wordsOf(filter)
  const shown = useMemo(() => {
    let xs = rows
    if (year) xs = xs.filter((r) => String(yearOf(r.e)) === year)
    if (fw.length) xs = xs.filter((r) => {
      const hay = [r.e.name, r.e.what, r.e.doc_id, r.e.piid, ...partiesOf(o, r.e.id).map((p) => p.name), ...techsOf(o, r.e.id).map((t) => t.name)].join(' ').toLowerCase()
      return fw.every((w) => hay.includes(w))
    })
    return sortResults(xs, sort)
  }, [rows, year, sort, fw.join(' '), o]) // eslint-disable-line react-hooks/exhaustive-deps
  if (!rows.length) return <Empty>{empty ?? 'Nothing here.'}</Empty>
  const opts = sorts ?? (['relevance', 'newest', 'oldest', 'value'] as Sort[])
  return (
    <div>
      <Toolbar>
        {rows.length > 6 && <input value={filter} onChange={(e) => { setFilter(e.target.value); setLimit(PAGE) }} placeholder="Filter these results"
          className={`${inputCls} max-w-[260px]`} aria-label="Filter results" />}
        {years.length > 1 && <select value={year} onChange={(e) => { setYear(e.target.value); setLimit(PAGE) }} className={`${inputCls} !w-auto`} aria-label="Year">
          <option value="">All years</option>{years.map((y) => <option key={y} value={y}>{y}</option>)}</select>}
        <select value={sort} onChange={(e) => setSort(e.target.value as Sort)} className={`${inputCls} !w-auto`} aria-label="Sort">
          {opts.map((s) => <option key={s} value={s}>Sort: {SORT_LABEL[s]}</option>)}</select>
        <span className="ml-auto text-[12px] text-muted tabular">{shown.length === rows.length ? `${int(rows.length)} results` : `${int(shown.length)} of ${int(rows.length)}`}</span>
      </Toolbar>
      {shown.length ? <div className="max-w-[880px] divide-y divide-line">{shown.slice(0, limit).map((r) => <RecordResult key={r.e.id} o={o} e={r.e} words={[...words, ...fw]} via={r.via} showParties={showParties} />)}</div>
        : <Empty>No results match these filters.</Empty>}
      {shown.length > limit && <MoreButton onClick={() => setLimit(limit + PAGE * 2)} left={shown.length - limit} />}
    </div>
  )
}

export function Toolbar({ children }: { children: ReactNode }) {
  return <div className="mb-1 flex flex-wrap items-center gap-2 border-b border-line pb-3">{children}</div>
}

export function MoreButton({ onClick, left }: { onClick: () => void; left: number }) {
  return <button onClick={onClick} className="mt-3 w-full border border-line bg-surface py-2 font-mono text-[11px] uppercase tracking-[0.12em] text-ink-2 hover:border-accent hover:text-accent-ink">
    More results <span className="text-muted">({int(left)} more)</span></button>
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="border border-dashed border-line px-4 py-8 text-center text-[13px] text-muted">{children}</div>
}

// ------------------------------------------------------------------------------------------- database rows
export function DbCompanyRow({ c, graphHref }: { c: CompanyRow; graphHref?: string }) {
  return (
    <article className="py-3">
      <div className="text-[11.5px] text-muted"><span className="font-mono text-[10px] font-semibold uppercase tracking-[0.12em]">Company</span><Dot />Contractor directory</div>
      <h3 className="mt-0.5 text-[16px]"><Link to={graphHref ?? `/company/db/${c.company_id}`} className="text-accent-ink hover:underline">{c.canonical_name}</Link></h3>
      <div className="mt-0.5 text-[13px] text-ink-2 tabular"><Meta items={[
        `${int(c.award_count)} announced awards (${usdShort(c.direct_announced_value)})`,
        c.ot_agreement_count ? `${int(c.ot_agreement_count)} OT agreements` : null,
        c.first_date && c.last_date ? `${c.first_date.slice(0, 4)}–${c.last_date.slice(0, 4)}` : null]} /></div>
    </article>
  )
}

export function DbAwardRow({ a, words = [] }: { a: AwardListItem; words?: string[] }) {
  return (
    <article className="py-3">
      <div className="text-[11.5px] text-muted tabular"><span className="font-mono text-[10px] font-semibold uppercase tracking-[0.12em]">Contract</span><Dot />
        <Meta items={[date(a.announcement_date), a.announced_value ? <b key="v" className="font-semibold text-ink">{usdShort(a.announced_value)}</b> : null, a.agency, a.contract_numbers[0]]} /></div>
      <h3 className="mt-0.5 text-[15px] leading-snug"><Link to={`/award/${a.id}`} className="text-accent-ink hover:underline"><Hl text={cap(a.description ?? a.program_name ?? 'Announced award')} words={words} /></Link></h3>
      <div className="mt-0.5 text-[12.5px] text-ink-2">Awarded to {a.contractors.slice(0, 3).map((n, i) => <Fragment key={i}>{i > 0 && ', '}
        {a.company_ids[i] ? <Link to={`/company/db/${a.company_ids[i]}`} className="text-ink hover:text-accent-ink hover:underline"><Hl text={n} words={words} /></Link> : <Hl text={n} words={words} />}</Fragment>)}
        {a.contractors.length > 3 && <span className="text-muted"> +{a.contractors.length - 3} more</span>}</div>
    </article>
  )
}

export function DbOtRow({ t, words = [] }: { t: OtAgreement; words?: string[] }) {
  return (
    <article className="py-3">
      <div className="text-[11.5px] text-muted tabular"><span className="font-mono text-[10px] font-semibold uppercase tracking-[0.12em]">OT agreement</span><Dot />
        <Meta items={[date(t.effective_date ?? t.award_signed_date), t.piid, t.total_base_and_all_options_value ? <b key="v" className="font-semibold text-ink">{usdShort(t.total_base_and_all_options_value)}</b> : null,
          t.type_of_agreement?.toLowerCase(), t.contracting_agency_name]} /></div>
      <h3 className="mt-0.5 text-[15px] leading-snug">{t.fpds_url ? <a href={t.fpds_url} target="_blank" rel="noreferrer" className="text-accent-ink hover:underline"><Hl text={cap(t.description ?? t.parent_idv_description ?? `Other Transaction ${t.piid}`)} words={words} /> ↗</a>
        : <span className="text-ink"><Hl text={cap(t.description ?? t.parent_idv_description ?? `Other Transaction ${t.piid}`)} words={words} /></span>}</h3>
      <div className="mt-0.5 text-[12.5px] text-ink-2">Recipient {t.company_id ? <Link to={`/company/db/${t.company_id}`} className="text-ink hover:text-accent-ink hover:underline">{t.vendor_name}</Link> : t.vendor_name}
        {t.is_consortium && <span className="text-muted"> (consortium manager)</span>}</div>
    </article>
  )
}

// ------------------------------------------------------------------------------------------- figures
export function Facts({ items }: { items: { label: string; value: ReactNode; note?: ReactNode; onClick?: () => void }[] }) {
  return (
    <div className="grid grid-cols-2 border-l border-t border-line bg-surface sm:grid-cols-4">
      {items.map((it) => {
        const body = <><div className="eyebrow">{it.label}</div><div className="mt-1 text-[22px] font-semibold leading-tight text-ink tabular">{it.value}</div>
          {it.note && <div className="mt-0.5 text-[11.5px] text-ink-2">{it.note}</div>}</>
        return it.onClick
          ? <button key={it.label} onClick={it.onClick} className="flex flex-col justify-start border-b border-r border-line px-4 py-3 text-left hover:bg-info-bg">{body}</button>
          : <div key={it.label} className="border-b border-r border-line px-4 py-3">{body}</div>
      })}
    </div>
  )
}

/** Small multiples: one row of bars per series, aligned on the same years. */
export function ActivityBars({ series, height = 34 }: { series: { label: string; color: string; data: Map<number, number>; fmt?: (n: number) => string }[]; height?: number }) {
  const ys = series.flatMap((s) => [...s.data.keys()])
  if (!ys.length) return null
  const y0 = Math.min(...ys), y1 = Math.max(...ys)
  const years = Array.from({ length: y1 - y0 + 1 }, (_, i) => y0 + i)
  return (
    <div className="space-y-2.5">
      {series.filter((s) => s.data.size).map((s) => {
        const max = Math.max(...s.data.values(), 1)
        const total = [...s.data.values()].reduce((a, b) => a + b, 0)
        return (
          <div key={s.label}>
            <div className="mb-1 flex items-baseline justify-between text-[11.5px]"><span className="text-ink-2">{s.label}</span><span className="tabular text-muted">{s.fmt ? s.fmt(total) : int(total)}</span></div>
            <div className="flex items-end gap-[2px]" style={{ height }}>
              {years.map((y) => {
                const v = s.data.get(y) ?? 0
                return <div key={y} title={`${y}: ${s.fmt ? s.fmt(v) : int(v)}`} className="flex-1" style={{ height: v ? `${Math.max(8, (v / max) * 100)}%` : 1, background: v ? s.color : 'var(--grid)' }} />
              })}
            </div>
          </div>)
      })}
      <div className="flex justify-between font-mono text-[10px] text-muted tabular"><span>{y0}</span><span>{y1}</span></div>
    </div>
  )
}

export function yearCounts(recs: Entity[], by: 'n' | 'value' = 'n') {
  const m = new Map<number, number>()
  recs.forEach((r) => { const y = yearOf(r); if (y) m.set(y, (m.get(y) ?? 0) + (by === 'n' ? 1 : recValue(r))) })
  return m
}

// ------------------------------------------------------------------------------------------- page bits
export function Tabs<K extends string>({ tabs, cur, onChange }: { tabs: { k: K; label: string; n?: number }[]; cur: K; onChange: (k: K) => void }) {
  return (
    <nav className="flex gap-1 overflow-x-auto border-b border-line" aria-label="Sections">
      {tabs.map((t) => (
        <button key={t.k} onClick={() => onChange(t.k)} aria-current={cur === t.k}
          className={`-mb-px whitespace-nowrap border-b-2 px-3 py-2 text-[13px] ${cur === t.k ? 'border-accent font-medium text-ink' : 'border-transparent text-muted hover:text-ink'}`}>
          {t.label}{t.n !== undefined && <span className="ml-1.5 font-mono text-[11px] text-muted tabular">{t.n > 999 ? `${Math.floor(t.n / 1000)}k+` : t.n}</span>}
        </button>))}
    </nav>
  )
}

export function Crumbs({ items }: { items: [string, string?][] }) {
  return (
    <nav className="mb-2 flex flex-wrap items-center gap-1 text-[12px] text-muted" aria-label="Breadcrumb">
      {items.map(([l, to], i) => <Fragment key={i}>{i > 0 && <span aria-hidden>›</span>}
        {to ? <Link to={to} className="hover:text-accent-ink hover:underline">{l}</Link> : <span className="max-w-[420px] truncate text-ink-2">{l}</span>}</Fragment>)}
    </nav>
  )
}

export function Section({ title, note, children, action }: { title: ReactNode; note?: ReactNode; children: ReactNode; action?: ReactNode }) {
  return (
    <section>
      <div className="mb-2 flex items-baseline justify-between gap-3 border-b border-line pb-1.5">
        <h2 className="eyebrow !text-ink">{title}</h2>{action}
      </div>
      {note && <p className="-mt-1 mb-2 text-[11.5px] text-muted">{note}</p>}
      {children}
    </section>
  )
}

export function mechanismLabel(e: Entity) { return MECHANISMS[mechanism(e)] }
