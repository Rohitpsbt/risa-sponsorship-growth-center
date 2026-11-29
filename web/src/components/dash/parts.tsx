import { ArrowUpRight, CheckCircle2, CircleDot, CirclePause, Info, OctagonX, Repeat2, TrendingUp } from 'lucide-react'
import { CartesianGrid, ComposedChart, Line, ReferenceDot, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { inr } from '../../lib/api'

/** Small "i" that reveals method / definition text on hover or focus, instead of long captions. */
export function InfoTip({ text }: { text: string }) {
  return (
    <span className="group relative inline-flex align-middle">
      <button type="button" aria-label={text} className="rounded-full text-muted hover:text-ink focus:text-ink"><Info className="h-3.5 w-3.5" /></button>
      <span role="tooltip" className="pointer-events-none absolute left-1/2 top-full z-30 mt-2 hidden w-72 -translate-x-1/2 rounded-xl bg-surface p-3 text-left text-xs font-normal leading-relaxed text-ink shadow-lg ring-1 ring-line group-hover:block group-focus-within:block">{text}</span>
    </span>
  )
}

export function Section({ title, sub, info, ask, onAsk, children, id }: {
  title: string; sub?: string; info?: string; ask?: string; onAsk?: (q: string) => void; children: React.ReactNode; id?: string
}) {
  return (
    <section id={id} className="scroll-mt-20">
      <div className="mb-3 flex flex-wrap items-end justify-between gap-x-4 gap-y-1">
        <div>
          <h2 className="flex items-center gap-2 font-display text-xl font-semibold">{title}{info && <InfoTip text={info} />}</h2>
          {sub && <p className="mt-0.5 max-w-2xl text-sm text-muted">{sub}</p>}
        </div>
        {ask && onAsk && (
          <button type="button" onClick={() => onAsk(ask)} className="inline-flex items-center gap-1 text-sm text-muted hover:text-ink">
            Ask the analyst about this <ArrowUpRight className="h-3.5 w-3.5" />
          </button>
        )}
      </div>
      {children}
    </section>
  )
}

export function Panel({ children, className = '' }: { children: React.ReactNode; className?: string }) {
  return <div className={`rounded-2xl bg-surface p-4 ring-1 ring-line sm:p-5 ${className}`}>{children}</div>
}

export function AssumptionTag({ title }: { title?: string }) {
  return (
    <span title={title ?? 'Simulated planning assumption. The sponsor dataset has no spend data.'}
      className="inline-flex items-center gap-1 rounded-full bg-limit/10 px-2 py-0.5 text-[11px] font-medium text-limit">
      <Info className="h-3 w-3" /> Assumption
    </span>
  )
}

const HEALTH: Record<string, { label: string; cls: string; Icon: typeof TrendingUp }> = {
  scale: { label: 'Scale', cls: 'text-scale bg-scale/10', Icon: TrendingUp },
  change: { label: 'Change', cls: 'text-change bg-change/10', Icon: Repeat2 },
  stop: { label: 'Stop', cls: 'text-stop bg-stop/10', Icon: OctagonX },
  keep: { label: 'Keep', cls: 'text-muted bg-sunken', Icon: CircleDot },
  stopped: { label: 'Stopped', cls: 'text-stop bg-stop/10', Icon: OctagonX },
  paused: { label: 'Paused', cls: 'text-change bg-change/10', Icon: CirclePause },
}

export function HealthChip({ flag, title }: { flag: string; title?: string }) {
  const h = HEALTH[flag] ?? HEALTH.keep
  return (
    <span title={title} className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ${h.cls}`}>
      <h.Icon className="h-3 w-3" aria-hidden /> {h.label}
    </span>
  )
}

export function Kpi({ label, value, sub, progress, changed, note, onClick, spark, sparkColor, done }: {
  label: string; value: string; sub?: string; progress?: number; changed?: boolean; note?: React.ReactNode
  onClick?: () => void; spark?: number[]; sparkColor?: string; done?: boolean
}) {
  const Tag = onClick ? 'button' : 'div'
  return (
    <Tag type={onClick ? 'button' : undefined} onClick={onClick}
      className={`block w-full rounded-2xl bg-surface p-4 text-left ring-1 transition-shadow ${changed ? 'ring-2 ring-marigold' : 'ring-line'} ${onClick ? 'hover:ring-marigold' : ''}`}>
      <div className="flex items-start justify-between gap-2">
        <p className="text-sm text-muted">{label}</p>
        {spark && sparkColor && <Spark values={spark} color={sparkColor} />}
      </div>
      <p className="mt-1 flex items-center gap-2 font-display text-3xl font-semibold tracking-tight">{value}{done && <CheckCircle2 className="h-5 w-5 text-grounded" aria-label="Goal met" />}</p>
      {progress !== undefined && (
        <div className="mt-2 h-1.5 rounded-full bg-sunken" aria-hidden>
          <div className={`h-1.5 rounded-full ${progress >= 100 ? 'bg-scale' : 'bg-series1'}`} style={{ width: `${Math.min(100, progress)}%` }} />
        </div>
      )}
      {sub && <p className="mt-2 text-xs text-muted">{sub}</p>}
      {note && <div className="mt-2">{note}</div>}
    </Tag>
  )
}

export function Spark({ values, color }: { values: number[]; color: string }) {
  if (values.length < 2) return null
  const max = Math.max(...values, 1)
  const pts = values.map((v, i) => `${(i / (values.length - 1)) * 100},${22 - (v / max) * 20}`).join(' ')
  return (
    <svg viewBox="0 0 100 24" className="h-6 w-16 shrink-0" preserveAspectRatio="none" aria-hidden>
      <polyline points={pts} fill="none" stroke={color} strokeWidth="2" vectorEffect="non-scaling-stroke" strokeLinejoin="round" />
    </svg>
  )
}

const tip = { background: 'var(--color-surface)', border: '1px solid var(--color-line)', borderRadius: 12, fontSize: 12 }

/** Cumulative actual vs the target in effect (step line), with projections to event day. One series per chart. */
export function PaceChart({ series, metric, goalKey, title, color, eventDate, projection, lastConfirmation }: {
  series: any[]; metric: string; goalKey: string; title: string; color: string; eventDate: string
  projection?: { weighted?: number; runRate?: number }; lastConfirmation?: string
}) {
  const data = series.map(p => ({ ...p, label: p.as_of.slice(5) }))
  const last = data[data.length - 1]
  const extra: any[] = []
  if (projection?.weighted !== undefined && last && last.as_of < eventDate) {
    extra.push({ as_of: eventDate, label: eventDate.slice(5), projected: projection.weighted, [goalKey]: last[goalKey] })
    last.projected = last[metric]
  }
  const all = [...data, ...extra]
  return (
    <figure>
      <figcaption className="mb-2 flex items-baseline justify-between gap-2 text-sm">
        <span className="font-medium">{title}</span>
        <span className="text-xs text-muted">{last ? `${last[metric]} of ${last[goalKey] ?? '–'} goal` : ''}</span>
      </figcaption>
      <div className="h-56">
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={all} margin={{ top: 12, right: 16, left: 0, bottom: 0 }}>
            <CartesianGrid stroke="var(--color-line)" vertical={false} />
            <XAxis dataKey="label" tick={{ fontSize: 11, fill: 'var(--color-muted)' }} tickLine={false} axisLine={{ stroke: 'var(--color-line)' }} interval="preserveStartEnd" />
            <YAxis tick={{ fontSize: 11, fill: 'var(--color-muted)' }} width={32} tickLine={false} axisLine={false} allowDecimals={false} />
            <Tooltip contentStyle={tip} labelFormatter={l => `Week of ${l}`} formatter={(v: number, n: string) => [v, n]} />
            <Line type="stepAfter" dataKey={goalKey} name="Goal (plan in effect)" stroke="var(--color-muted)" strokeDasharray="4 4" strokeWidth={1.5} dot={false} isAnimationActive={false} />
            <Line type="monotone" dataKey={metric} name="Actual" stroke={color} strokeWidth={2.5} dot={{ r: 3, fill: color, stroke: 'var(--color-surface)', strokeWidth: 2 }} activeDot={{ r: 5 }} isAnimationActive={false} />
            {extra.length > 0 && (
              <Line type="linear" dataKey="projected" name="Projected (time-aware)" stroke={color} strokeDasharray="2 5" strokeWidth={2} dot={false} isAnimationActive={false} connectNulls />
            )}
            {extra.length > 0 && <ReferenceDot x={extra[0].label} y={extra[0].projected} r={5} fill="var(--color-surface)" stroke={color} strokeWidth={2} />}
            {lastConfirmation && <ReferenceLine x={data.find(d => d.as_of >= lastConfirmation)?.label} stroke="var(--color-stop)" strokeDasharray="3 3"
              label={{ value: 'last confirmation', position: 'insideTopRight', fontSize: 10, fill: 'var(--color-stop)' }} />}
          </ComposedChart>
        </ResponsiveContainer>
      </div>
      <p className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-muted">
        <span><span className="mr-1 inline-block h-0.5 w-4 align-middle" style={{ background: color }} />Actual (cumulative)</span>
        <span><span className="mr-1 inline-block w-4 border-t-2 border-dashed border-muted align-middle" />Goal in effect</span>
        {extra.length > 0 && <span><span className="mr-1 inline-block w-4 border-t-2 border-dotted align-middle" style={{ borderColor: color }} />Projected to event day</span>}
      </p>
    </figure>
  )
}

/** Horizontal step funnel in HTML: bar length = count relative to the first step; conversion shown between steps. */
export function FunnelSteps({ title, steps, color }: { title: string; steps: any[]; color: string }) {
  const max = steps[0]?.count || 1
  return (
    <div>
      <p className="mb-3 text-sm font-medium">{title}</p>
      <ol className="space-y-2">
        {steps.map((s, i) => (
          <li key={s.label}>
            {i > 0 && (
              <p className={`mb-1 pl-1 text-[11px] ${s.bottleneck ? 'font-semibold text-change' : 'text-muted'}`}>
                {s.conversion_pct === null || s.conversion_pct === undefined
                  ? '↓ no activity at the previous step yet'
                  : `↓ ${s.conversion_pct}% convert${s.bottleneck ? ', the biggest drop-off' : ''}`}
              </p>
            )}
            <div className="flex items-center gap-3">
              <span className="w-28 shrink-0 text-sm sm:w-32">{s.label}</span>
              <div className="h-6 flex-1 rounded-md bg-sunken">
                <div className="h-6 rounded-md" style={{ width: `${Math.max(2, (100 * s.count) / max)}%`, background: color, opacity: s.bottleneck ? 1 : 0.85 }} />
              </div>
              <span className="w-10 text-right text-sm font-medium tabular-nums">{s.count}</span>
            </div>
          </li>
        ))}
      </ol>
    </div>
  )
}

export const money = (v?: number | null) => (v === null || v === undefined ? '–' : inr(v))
