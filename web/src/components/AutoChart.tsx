import { useState } from 'react'
import { Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { inr, type Chart } from '../lib/api'

const SERIES_COLORS = ['var(--color-marigold)', 'var(--color-limit)']

const fmt = (key: string) => (v: number) => (key.includes('inr') ? inr(v) : v.toLocaleString('en-IN'))
const short = (s: string) => (s.length > 14 ? s.slice(0, 13) + '…' : s)

export default function AutoChart({ chart }: { chart: Chart }) {
  const [table, setTable] = useState(false)

  if (chart.kind === 'progress') {
    return (
      <figure className="rounded-2xl border border-line bg-surface p-4">
        <figcaption className="mb-3 text-sm font-medium">{chart.title}</figcaption>
        {chart.data.map(d => {
          const pct = Math.min(100, (d.actual / d.goal) * 100)
          return (
            <div key={d.label} className="mb-3 last:mb-0">
              <div className="mb-1 flex justify-between text-sm">
                <span>{d.label}</span>
                <span className="text-muted">{d.actual} of {d.goal}</span>
              </div>
              <div className="h-2 rounded-full bg-sunken" role="progressbar" aria-valuenow={d.actual} aria-valuemax={d.goal} aria-label={d.label}>
                <div className={`h-2 rounded-full ${pct >= 100 ? 'bg-grounded' : 'bg-marigold'}`} style={{ width: `${pct}%` }} />
              </div>
            </div>
          )
        })}
      </figure>
    )
  }

  const series = chart.series ?? []
  const x = chart.x ?? 'x'
  const horizontal = chart.kind === 'funnel'
  return (
    <figure className="rounded-2xl border border-line bg-surface p-4">
      <div className="mb-2 flex items-baseline justify-between gap-2">
        <figcaption className="text-sm font-medium">{chart.title}</figcaption>
        <button type="button" onClick={() => setTable(t => !t)} className="text-xs text-muted hover:text-ink">
          {table ? 'Show chart' : 'Show table'}
        </button>
      </div>
      {table ? (
        <div className="max-h-64 overflow-auto">
          <table className="w-full text-xs">
            <thead className="text-muted"><tr><th className="py-1 text-left font-medium">{x}</th>
              {series.map(s => <th key={s.key} className="py-1 text-right font-medium">{s.label}</th>)}</tr></thead>
            <tbody>{chart.data.map((d, i) => (
              <tr key={i} className="border-t border-line"><td className="py-1">{d[x]}</td>
                {series.map(s => <td key={s.key} className="py-1 text-right">{fmt(s.key)(d[s.key])}</td>)}</tr>))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="h-56">
          <ResponsiveContainer width="100%" height="100%">
            {chart.kind === 'line' ? (
              <LineChart data={chart.data} margin={{ left: 4, right: 8, top: 8 }}>
                <CartesianGrid stroke="var(--color-line)" vertical={false} />
                <XAxis dataKey={x} tick={{ fontSize: 11, fill: 'var(--color-muted)' }} tickFormatter={v => String(v).slice(5)} />
                <YAxis tick={{ fontSize: 11, fill: 'var(--color-muted)' }} width={56} tickFormatter={fmt(series[0]?.key ?? '')} />
                <Tooltip formatter={(v: number) => fmt(series[0]?.key ?? '')(v)} contentStyle={{ background: 'var(--color-surface)', border: '1px solid var(--color-line)', borderRadius: 12 }} />
                {series.map((s, i) => <Line key={s.key} dataKey={s.key} name={s.label} stroke={SERIES_COLORS[i]} strokeWidth={2.5} dot={false} />)}
              </LineChart>
            ) : (
              <BarChart data={chart.data} layout={horizontal ? 'vertical' : 'horizontal'} margin={{ left: 4, right: 8, top: 8 }}>
                <CartesianGrid stroke="var(--color-line)" vertical={horizontal} horizontal={!horizontal} />
                {/* Recharts 2 + React 19: axes must be direct children (no fragments) or they are ignored */}
                {horizontal
                  ? <XAxis type="number" tick={{ fontSize: 11, fill: 'var(--color-muted)' }} />
                  : <XAxis dataKey={x} tick={{ fontSize: 11, fill: 'var(--color-muted)' }} tickFormatter={short} interval={0} />}
                {horizontal
                  ? <YAxis type="category" dataKey={x} width={110} tick={{ fontSize: 11, fill: 'var(--color-muted)' }} />
                  : <YAxis tick={{ fontSize: 11, fill: 'var(--color-muted)' }} width={56} tickFormatter={fmt(series[0]?.key ?? '')} />}
                <Tooltip cursor={{ fill: 'var(--color-sunken)' }} formatter={(v: number, _n, item) => fmt(String(item.dataKey))(v)}
                  contentStyle={{ background: 'var(--color-surface)', border: '1px solid var(--color-line)', borderRadius: 12 }} />
                {series.map((s, i) => <Bar key={s.key} dataKey={s.key} name={s.label} fill={SERIES_COLORS[i]} radius={horizontal ? [0, 6, 6, 0] : [6, 6, 0, 0]} />)}
              </BarChart>
            )}
          </ResponsiveContainer>
        </div>
      )}
      {chart.as_of && <p className="mt-1 text-[11px] text-muted">Data as of {chart.as_of}</p>}
    </figure>
  )
}
