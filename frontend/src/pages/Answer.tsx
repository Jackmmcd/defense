import type { ReactNode } from 'react'
import { ChartOrTable, DivergingBars, RankingBars, TrendLine } from '../components/charts'
import { ErrorBox, Loading, td, th } from '../components/ui'
import { useAsync } from '../hooks/useAsync'
import { storyApi, type Story } from '../services/patents'

/** Home page: the site's question, answered in three steps. Every sentence comes from the API. */
export default function Answer() {
  const st = useAsync(() => storyApi.story(), [])
  if (st.error) return <ErrorBox error={`${st.error}. Patent data must be loaded (python -m backend.cli patents-load, patents-flags).`} />
  if (!st.data) return <Loading what="Computing the answer from the patent data" />
  const d = st.data
  return (
    <div className="mx-auto max-w-[1100px] space-y-10">
      <header className="pt-2">
        <p className="eyebrow eyebrow-accent">The question</p>
        <h1 className="mt-1 max-w-3xl text-2xl font-semibold leading-snug tracking-tight text-ink sm:text-[28px]">
          What are defense patents for, which military branches drive them, and which specific technologies are rising?
        </h1>
        <p className="mt-2 max-w-3xl text-[14px] text-ink-2">
          From {d.basis.documents.replace('published ', '')} published {d.basis.windows.prior.split('-')[0]} to {d.basis.complete_through}
          {d.basis.partial_label ? `, plus ${d.basis.partial_label}` : ''}.
        </p>
      </header>
      <Section n={1} id="purpose" q="What are defense patents for?" answer={d.purpose.answer}><Purpose d={d} /></Section>
      <Section n={2} id="branches" q="Which branch funds what?" answer={d.branches.answer}><Branches d={d} /></Section>
      <Section n={3} id="specifics" q="Which specific technologies are rising?" answer={d.specifics.answer}><Specifics d={d} /></Section>
      <Method d={d} />
    </div>
  )
}

// ---------------------------------------------------------------- pieces ---
function Section({ n, id, q, answer, children }: { n: number; id: string; q: string; answer: string; children?: ReactNode }) {
  return (
    <section id={id} className="scroll-mt-20 border-t border-line pt-8">
      <div className="flex items-start gap-3">
        <span className="mt-0.5 grid h-7 w-7 shrink-0 place-items-center rounded-full bg-accent text-[13px] font-semibold text-white">{n}</span>
        <div className="min-w-0">
          <h2 className="text-lg font-semibold tracking-tight text-ink">{q}</h2>
          <p className="mt-1.5 max-w-3xl text-[14px] leading-relaxed text-ink">{answer}</p>
        </div>
      </div>
      {children && <div className="mt-5">{children}</div>}
    </section>
  )
}

function Panel({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  return (
    <div className="min-w-0 rounded-lg border border-line bg-surface p-4">
      <h3 className="text-[13px] font-semibold text-ink">{title}</h3>
      {note && <p className="mt-0.5 text-xs text-muted">{note}</p>}
      <div className="mt-3">{children}</div>
    </div>
  )
}

const usdShort = (v: number) => (v >= 1e12 ? `$${(v / 1e12).toFixed(1)}T` : v >= 1e9 ? `$${Math.round(v / 1e9)}B` : `$${Math.round(v / 1e6)}M`)

// ------------------------------------------------------------ step 1 ---
function Purpose({ d }: { d: Story }) {
  const p = d.purpose
  const rows = p.rows.filter((r) => r.key !== 'other')
  const moves = [...rows].sort((a, b) => b.change_pts - a.change_pts)
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Panel title={`Share of defense patents by purpose, ${p.windows.recent}`} note="Each patent counted once, by its main patent class">
        <RankingBars measure="percent" rows={rows.map((r) => ({ label: r.purpose, value: r.share }))} />
      </Panel>
      <Panel title="Change in share" note={`${p.windows.recent} against ${p.windows.prior}, percentage points`}>
        <DivergingBars suffix=" pts" rows={moves.map((r) => ({ label: r.purpose, value: r.change_pts }))} />
      </Panel>
    </div>
  )
}

// ------------------------------------------------------------ step 2 ---
const BRANCH_COLOR: Record<string, number> = { Army: 0, Navy: 1, 'Air Force': 2, DARPA: 3, 'Other DoD': 4 }

function Branches({ d }: { d: Story }) {
  const b = d.branches
  return (
    <div className="grid gap-4 lg:grid-cols-[3fr_2fr]">
      <Panel title="Share of DoD-funded patents, by branch" note="Branch named in each patent's funding statement; each year adds up to 100%">
        <ChartOrTable
          chart={<TrendLine measure="percent" series={b.order} colorIndex={BRANCH_COLOR} height={280}
                            data={b.series.map((s) => ({ x: String(s.year), ...Object.fromEntries(b.order.map((k) => [k, s[k]])) }))} />}
          table={<table className="w-full text-[12px]"><thead><tr className="border-b border-line"><th className={th}>Year</th>{b.order.map((k) => <th key={k} className={th}>{k}</th>)}</tr></thead>
            <tbody>{b.series.map((s) => <tr key={s.year} className="border-b border-line last:border-0"><td className={td}>{s.year}</td>
              {b.order.map((k) => <td key={k} className={`${td} tabular`}>{s[k]}%</td>)}</tr>)}</tbody></table>} />
      </Panel>
      <Panel title={`Patents vs contract dollars, ${b.windows.recent}`} note="Share of DoD-funded patents (count) and of announced contract value ($), with each branch's largest areas">
        <ul className="space-y-3.5 text-[13px]">{b.rows.map((r) => (
          <li key={r.branch}>
            <div className="flex items-baseline justify-between gap-2">
              <span className="font-semibold text-ink">{r.branch}</span>
              <span className="tabular text-ink-2"><strong className="text-ink">{r.share.toFixed(0)}%</strong> of patents
                · <strong className="text-ink">{r.contract_share < 1 ? r.contract_share.toFixed(1) : r.contract_share.toFixed(0)}%</strong> of contract $ ({usdShort(r.contract_value)})</span>
            </div>
            <div className="mt-0.5 text-ink-2"><span className="text-muted">Patents:</span> {r.focus.map((f) => `${f.purpose} ${f.share}%`).join(' · ')}</div>
            <div className="text-ink-2"><span className="text-muted">Buys:</span> {r.buys.length ? r.buys.map((f) => `${f.category} ${f.share}%`).join(' · ') : '-'}</div>
          </li>))}</ul>
      </Panel>
    </div>
  )
}

// ------------------------------------------------------------ step 3 ---
function Specifics({ d }: { d: Story }) {
  const s = d.specifics
  const row = (r: Story['specifics']['rising'][number]) => ({ label: r.label, value: Math.round(r.growth_pct ?? 0) })
  return (
    <div className="grid gap-4 lg:grid-cols-[3fr_2fr]">
      <Panel title="Fastest-rising specific technologies" note={`Change in defense patents, ${s.windows.recent} against ${s.windows.prior}`}>
        <DivergingBars rows={s.rising.map(row)} />
      </Panel>
      <Panel title="Shrinking most" note={`Technologies with at least ${2 * s.min_base} patents in ${s.windows.prior}`}>
        <DivergingBars rows={s.falling.map(row)} />
      </Panel>
    </div>
  )
}

// ---------------------------------------------------------------- method ---
function Method({ d }: { d: Story }) {
  return (
    <section className="border-t border-line pt-6 text-[13px] text-ink-2">
      <h2 className="text-[13px] font-semibold text-ink">How this is counted</h2>
      <ul className="mt-2 list-disc space-y-1 pl-5">
        <li><strong className="text-ink">Defense patent</strong>: {d.basis.definition_text}.</li>
        {d.caveats.map((c) => <li key={c}>{c}</li>)}
        <li>Sources: {d.sources}</li>
      </ul>
    </section>
  )
}
