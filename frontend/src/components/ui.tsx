import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { VALUE_TYPE_LABEL, label } from './format'

export function Card({ title, subtitle, actions, children, className = '', pad = true }: {
  title?: ReactNode; subtitle?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; pad?: boolean
}) {
  return (
    <section className={`rounded-lg border border-line bg-surface ${className}`}>
      {(title || actions) && (
        <header className="flex flex-wrap items-start justify-between gap-2 border-b border-line px-4 py-3">
          <div>
            {title && <h2 className="font-mono text-[11px] font-semibold uppercase tracking-[0.1em] text-ink">{title}</h2>}
            {subtitle && <p className="mt-0.5 text-xs text-muted">{subtitle}</p>}
          </div>
          {actions}
        </header>
      )}
      <div className={pad ? 'p-4' : ''}>{children}</div>
    </section>
  )
}

export function Stat({ label: l, value, note, to }: { label: string; value: ReactNode; note?: ReactNode; to?: string }) {
  const body = (
    <div className="rounded-lg border border-line bg-surface px-4 py-3 h-full">
      <div className="eyebrow">{l}</div>
      <div className="mt-1 text-2xl font-semibold tabular text-ink">{value}</div>
      {note && <div className="mt-1 text-xs text-ink-2">{note}</div>}
    </div>
  )
  return to ? <Link to={to} className="block hover:[&>div]:border-accent">{body}</Link> : body
}

const TONES = {
  neutral: 'bg-surface-2 text-ink-2',
  info: 'bg-info-bg text-accent-ink',
  warn: 'bg-warn-bg text-ink',
  crit: 'bg-crit-bg text-ink',
  good: 'bg-surface-2 text-[var(--good-ink)]',
}

export function Badge({ children, tone = 'neutral', title }: { children: ReactNode; tone?: keyof typeof TONES; title?: string }) {
  return <span title={title} className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] font-medium whitespace-nowrap ${TONES[tone]}`}>{children}</span>
}

export function ReviewBadge({ status }: { status: string }) {
  if (status === 'needs_review') return <Badge tone="warn" title="Has open review items">⚠ Needs review</Badge>
  if (status === 'reviewed') return <Badge tone="good" title="Human-reviewed">✓ Reviewed</Badge>
  if (status === 'superseded') return <Badge tone="neutral" title="Excluded from totals">Superseded</Badge>
  return <Badge tone="neutral">OK</Badge>
}

export function SeverityBadge({ severity }: { severity: string }) {
  if (severity === 'error') return <Badge tone="crit">● Error</Badge>
  if (severity === 'warning') return <Badge tone="warn">▲ Warning</Badge>
  return <Badge tone="info">i Info</Badge>
}

export function ValueType({ type }: { type: string | null }) {
  if (!type) return <span className="text-muted">-</span>
  const shared = type.startsWith('collective') || type === 'per_contractor_each'
  return <Badge tone={shared ? 'info' : 'neutral'} title={type}>{VALUE_TYPE_LABEL[type] ?? label(type)}</Badge>
}

export function Loading({ what = 'Loading' }: { what?: string }) {
  return <div className="py-10 text-center text-sm text-muted">{what}…</div>
}

export function ErrorBox({ error }: { error: string }) {
  return (
    <div className="rounded-lg border border-line bg-crit-bg px-4 py-3 text-sm">
      <strong className="font-semibold">Could not load data.</strong> {error}
      <div className="mt-1 text-xs text-ink-2">Is the API running? <code>uvicorn backend.main:app --port 8000</code></div>
    </div>
  )
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="rounded-lg border border-dashed border-line px-4 py-8 text-center text-sm text-muted">{children}</div>
}

export function Pagination({ page, pageSize, total, onPage }: { page: number; pageSize: number; total: number; onPage: (p: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / pageSize))
  const from = total === 0 ? 0 : (page - 1) * pageSize + 1
  const to = Math.min(total, page * pageSize)
  return (
    <div className="flex items-center justify-between gap-2 px-4 py-2.5 text-xs text-ink-2">
      <span className="tabular">{from.toLocaleString()}-{to.toLocaleString()} of {total.toLocaleString()}</span>
      <div className="flex items-center gap-1">
        <Btn small disabled={page <= 1} onClick={() => onPage(page - 1)}>← Prev</Btn>
        <span className="px-2 tabular">Page {page} / {pages}</span>
        <Btn small disabled={page >= pages} onClick={() => onPage(page + 1)}>Next →</Btn>
      </div>
    </div>
  )
}

export function Btn({ children, onClick, disabled, kind = 'secondary', small, type = 'button', title }: {
  children: ReactNode; onClick?: () => void; disabled?: boolean; kind?: 'primary' | 'secondary' | 'ghost'; small?: boolean
  type?: 'button' | 'submit'; title?: string
}) {
  const base = `inline-flex items-center gap-1 rounded-md font-medium transition-colors disabled:opacity-40 disabled:cursor-not-allowed ${small ? 'px-2 py-1 text-xs' : 'px-3 py-1.5 text-[13px]'}`
  const style = kind === 'primary' ? 'bg-accent text-white hover:opacity-90'
    : kind === 'ghost' ? 'text-ink-2 hover:bg-surface-2' : 'border border-line bg-surface text-ink hover:bg-surface-2'
  return <button type={type} title={title} className={`${base} ${style}`} onClick={onClick} disabled={disabled}>{children}</button>
}

export const inputCls = 'w-full rounded-md border border-line bg-surface px-2.5 py-1.5 text-[13px] text-ink placeholder:text-muted focus:border-accent focus:outline-none'

export function Field({ label: l, children }: { label: string; children: ReactNode }) {
  return (
    <label className="block">
      <span className="eyebrow mb-1 block">{l}</span>
      {children}
    </label>
  )
}

export function PageHeader({ title, subtitle, actions }: { title: ReactNode; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-ink">{title}</h1>
        {subtitle && <p className="mt-1 max-w-3xl text-[13px] text-ink-2">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  )
}

export function KV({ rows }: { rows: [ReactNode, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[minmax(110px,max-content)_1fr] gap-x-4 gap-y-1.5 text-[13px]">
      {rows.map(([k, v], i) => (
        <div key={i} className="contents">
          <dt className="text-muted">{k}</dt>
          <dd className="min-w-0 break-words text-ink">{v ?? <span className="text-muted">-</span>}</dd>
        </div>
      ))}
    </dl>
  )
}

export const th = 'px-3 py-2 text-left font-mono text-[10.5px] font-medium uppercase tracking-[0.1em] text-muted whitespace-nowrap'
export const td = 'px-3 py-2 align-top'
