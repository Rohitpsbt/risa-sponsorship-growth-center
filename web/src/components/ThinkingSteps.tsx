import { useState } from 'react'
import { Check, ChevronDown, Loader2 } from 'lucide-react'
import { TOOL_LABELS, type Step } from '../lib/api'

function ResultView({ result }: { result: unknown }) {
  if (!result || typeof result !== 'object') return null
  const r = result as Record<string, any>
  const listKey = ['rows', 'campaigns', 'owners', 'opportunities', 'cumulative_weekly_snapshots', 'tasks']
    .find(k => Array.isArray(r[k]) && r[k].length && typeof r[k][0] === 'object')
  if (listKey) {
    const rows = r[listKey] as Record<string, any>[]
    const cols = Object.keys(rows[0]).filter(c => typeof rows[0][c] !== 'object').slice(0, 7)
    return (
      <div className="max-h-56 overflow-auto rounded-lg border border-line">
        <table className="w-full text-[11px]">
          <thead className="sticky top-0 bg-sunken text-muted">
            <tr>{cols.map(c => <th key={c} className="px-2 py-1 text-left font-medium">{c}</th>)}</tr>
          </thead>
          <tbody>
            {rows.slice(0, 40).map((row, i) => (
              <tr key={i} className="border-t border-line">
                {cols.map(c => <td key={c} className="px-2 py-1 whitespace-nowrap">{String(row[c] ?? '')}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
        {rows.length > 40 && <p className="px-2 py-1 text-[11px] text-muted">{rows.length - 40} more rows</p>}
      </div>
    )
  }
  return <pre className="max-h-56 overflow-auto rounded-lg bg-sunken p-2 text-[11px] leading-snug">{JSON.stringify(r, null, 1)}</pre>
}

export default function ThinkingSteps({ steps, live, thinking }: { steps: Step[]; live?: boolean; thinking?: boolean }) {
  const [open, setOpen] = useState(false)
  const [openStep, setOpenStep] = useState<number | null>(null)
  const totalMs = steps.reduce((a, s) => a + (s.ms || 0), 0)
  if (!steps.length && !live) return null

  const header = live
    ? (steps.length ? TOOL_LABELS[steps[steps.length - 1].tool] ?? 'Working' : 'Planning which data to check')
    : `Checked ${steps.length} data source${steps.length === 1 ? '' : 's'}`

  return (
    <div className="mb-3">
      <button
        type="button"
        onClick={() => setOpen(o => !o)}
        className="inline-flex items-center gap-2 rounded-full px-3 py-1 text-sm text-muted hover:bg-sunken"
        aria-expanded={open || live}
      >
        {live ? <Loader2 className="h-3.5 w-3.5 animate-spin text-marigold" /> : <Check className="h-3.5 w-3.5 text-grounded" />}
        <span>{header}{live && thinking && steps.length ? ', then thinking' : ''}</span>
        {!live && totalMs > 0 && <span className="text-xs opacity-70">{totalMs} ms of queries</span>}
        {!live && <ChevronDown className={`h-3.5 w-3.5 transition-transform ${open ? 'rotate-180' : ''}`} />}
      </button>

      {(open || live) && steps.length > 0 && (
        <ol className="ml-4 mt-2 border-l-2 border-line pl-4">
          {steps.map((s, i) => (
            <li key={i} className="relative pb-2">
              <span className={`absolute -left-[23px] top-1.5 h-2.5 w-2.5 rounded-full ${s.done === false ? 'pulse-dot bg-marigold' : 'bg-grounded'}`} />
              <button type="button" className="text-left text-sm hover:underline" onClick={() => setOpenStep(openStep === i ? null : i)}>
                {TOOL_LABELS[s.tool] ?? s.tool}
                {Object.keys(s.args || {}).length > 0 && (
                  <span className="ml-2 text-xs text-muted">
                    {Object.entries(s.args).map(([k, v]) => `${k}=${String(v).slice(0, 60)}`).join(', ')}
                  </span>
                )}
              </button>
              {openStep === i && s.result !== undefined && <div className="mt-2"><ResultView result={s.result} /></div>}
            </li>
          ))}
        </ol>
      )}
    </div>
  )
}
