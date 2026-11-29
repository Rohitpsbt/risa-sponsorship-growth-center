import { useEffect, useMemo, useRef, useState } from 'react'
import { ArrowRight, ChevronDown, Pause, Play } from 'lucide-react'
import { api, inr, type Task } from '../lib/api'
import { Kpi } from '../components/dash/parts'
import { SuggestionCard, TaskCard } from '../components/actions'
import { BudgetPanel, CampaignsPanel, CashPanel, DataTag, DEEP_TABS, type DeepTab, FunnelPanel, PacePanel, PipelinePanel, TeamPanel } from './panels'

const SEEN_KEY = 'dashboard-last-seen'

function weeksBetween(start: string, end: string) {
  const out: string[] = []
  const d = new Date(start + 'T00:00:00'), e = new Date(end + 'T00:00:00')
  while (d <= e) { out.push(d.toISOString().slice(0, 10)); d.setDate(d.getDate() + 7) }
  if (out[out.length - 1] !== end) out.push(end)
  return out
}

/** "Since you last looked": diff this snapshot against the one this browser saw last time (same as-of date). */
function useSinceLastSeen(brief: any) {
  const [changes, setChanges] = useState<string[]>([])
  useEffect(() => {
    if (!brief) return
    let prev: any = null
    try { prev = JSON.parse(localStorage.getItem(SEEN_KEY) || 'null') } catch { /* storage unavailable */ }
    const now = { as_of: brief.as_of, confirmed: brief.confirmed_list.map((c: any) => c.opportunity_id),
      names: Object.fromEntries(brief.confirmed_list.map((c: any) => [c.opportunity_id, c.brand_name])),
      qualified: brief.kpis.qualified?.actual, suggestions: brief.do_next.map((s: any) => s.key) }
    const out: string[] = []
    if (prev && prev.as_of === now.as_of) {
      const added = now.confirmed.filter((x: string) => !prev.confirmed.includes(x))
      const removed = prev.confirmed.filter((x: string) => !now.confirmed.includes(x))
      if (added.length) out.push(`+${added.length} confirmed: ${added.map((x: string) => now.names[x]).join(', ')}`)
      if (removed.length) out.push(`${removed.length} no longer confirmed: ${removed.map((x: string) => prev.names?.[x] ?? x).join(', ')}`)
      if (prev.qualified !== undefined && prev.qualified !== now.qualified) out.push(`Qualified brands ${prev.qualified} → ${now.qualified}`)
      const fresh = now.suggestions.filter((k: string) => !prev.suggestions.includes(k))
      if (fresh.length) out.push(`${fresh.length} new suggestion${fresh.length > 1 ? 's' : ''} in Do next`)
    }
    setChanges(out)
    const t = setTimeout(() => { try { localStorage.setItem(SEEN_KEY, JSON.stringify(now)) } catch { /* ignore */ } }, 4000)
    return () => clearTimeout(t)
  }, [brief])
  return changes
}

function Skeleton() {
  const block = 'animate-pulse rounded-2xl bg-sunken'
  return (
    <div className="mx-auto w-full max-w-6xl px-4 pt-1 sm:px-6" aria-busy="true" aria-label="Loading the dashboard">
      <div className={`h-5 w-64 ${block}`} /><div className={`mt-3 h-8 w-full max-w-2xl ${block}`} />
      <div className="mt-5 grid grid-cols-2 gap-3 lg:grid-cols-5 [&>*]:h-full">{[0, 1, 2, 3, 4].map(i => <div key={i} className={`h-32 ${block}`} />)}</div>
      <div className="mt-8 grid gap-6 lg:grid-cols-[1.35fr_1fr]"><div className={`h-72 ${block}`} /><div className={`h-72 ${block}`} /></div>
    </div>
  )
}

export default function Home({ asOf, setAsOf, owner, owners, dataVersion, refreshKey, minDate, maxDate, tab, onTab, onAsk, onNavigate, onChanged }: {
  asOf: string; setAsOf: (d: string) => void; owner: string; owners: string[]; dataVersion: string; refreshKey: number
  minDate: string; maxDate: string; tab: DeepTab; onTab: (t: DeepTab, scroll?: boolean) => void
  onAsk: (q: string) => void; onNavigate: (h: string) => void; onChanged: () => void
}) {
  const [h, setH] = useState<any>(null)
  const [err, setErr] = useState('')
  const [toast, setToast] = useState('')
  const [moved, setMoved] = useState<Set<string>>(new Set())
  const [playing, setPlaying] = useState(false)
  const [showChanges, setShowChanges] = useState(false)
  const seq = useRef(0)
  const prev = useRef<any>(null)
  const tabsRef = useRef<HTMLDivElement>(null)

  const load = () => {
    const my = ++seq.current
    return api.home(asOf, owner).then(nh => {
      if (my !== seq.current) return  // a newer request (date, owner, data) superseded this one
      const p = prev.current
      if (p && p.dash.as_of === nh.dash.as_of && p.data_version !== nh.data_version) {  // data changed, not the date
        const keys = ['confirmed', 'qualified', 'confirmed_value_inr', 'open_pipeline_inr']
        setMoved(new Set(keys.filter(k => JSON.stringify(p.dash.kpis[k]) !== JSON.stringify(nh.dash.kpis[k]))))
        setTimeout(() => setMoved(new Set()), 6000)
      }
      prev.current = nh
      setH(nh); setErr('')
    }).catch(e => { if (my === seq.current) setErr(String(e.message || e)) })
  }
  useEffect(() => { load() }, [asOf, owner, dataVersion, refreshKey]) // eslint-disable-line react-hooks/exhaustive-deps

  const weeks = useMemo(() => weeksBetween(minDate, maxDate), [minDate, maxDate])
  const idx = Math.max(0, weeks.findIndex(w => w >= asOf))
  useEffect(() => {
    if (!playing) return
    if (idx >= weeks.length - 1) { setPlaying(false); return }
    const t = setTimeout(() => setAsOf(weeks[idx + 1]), 1500)
    return () => clearTimeout(t)
  }, [playing, idx, weeks, setAsOf])

  const changes = useSinceLastSeen(h?.brief)
  const openTab = (t: DeepTab) => { onTab(t); setTimeout(() => tabsRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 50) }
  const done = (msg: string) => { setToast(msg); setTimeout(() => setToast(''), 3500); load(); onChanged() }

  if (err) return <p className="p-8 text-sm text-warn">The dashboard could not load ({err}). Check that the API server is running, then refresh.</p>
  if (!h) return <Skeleton />

  const b = h.brief, d = h.dash, k = d.kpis, pr = d.projection
  const tone = b.verdict.tone === 'good' ? { cls: 'bg-grounded/12 text-grounded', label: 'On track' }
    : b.verdict.tone === 'behind' ? { cls: 'bg-stop/10 text-stop', label: 'Needs attention' } : { cls: 'bg-sunken text-muted', label: 'Status' }
  const over = d.event.days_to_event < 0
  const dot = (t: typeof DEEP_TABS[number]) => (t.kinds as readonly string[]).reduce((n, kd) => n + (b.suggestions_by_kind?.[kd] ?? 0), 0)
  const panelProps = { d, onAsk, onNavigate, owner, onChanged: () => { load(); onChanged() } }

  return (
    <div className="mx-auto w-full max-w-6xl px-4 pb-24 pt-1 sm:px-6">
      {/* 1. status line */}
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="min-w-0 max-w-3xl">
          <p className="flex flex-wrap items-center gap-2 text-sm text-muted">
            <span className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${tone.cls}`}>{tone.label}</span>
            {d.event.name}, week {d.program_week}, {over ? `event ran ${d.event.starts_at.slice(0, 10)}` : `${d.event.days_to_event} days to the event`}
          </p>
          <h1 className="mt-2 font-display text-2xl font-semibold leading-snug">{b.verdict.text}</h1>
        </div>
        <button type="button" onClick={() => { if (!playing && idx >= weeks.length - 1) setAsOf(weeks[0]); setPlaying(p => !p) }}
          className="inline-flex shrink-0 items-center gap-2 rounded-full bg-surface px-3.5 py-2 text-sm ring-1 ring-line hover:ring-marigold"
          aria-label={playing ? 'Pause replay' : 'Replay the season week by week'}>
          {playing ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4" />}{playing ? `Replaying ${asOf}` : 'Replay season'}
        </button>
      </div>

      {/* 2. KPI strip: the only row of numbers; each tile opens its deep dive */}
      <div className="mt-5 grid grid-cols-2 gap-3 lg:grid-cols-5 [&>*]:h-full">
        <Kpi label="Confirmed partnerships" value={`${k.confirmed?.actual ?? 0} / ${k.confirmed?.goal ?? '–'}`} progress={k.confirmed?.pct_of_goal}
          sub={k.confirmed?.gap > 0 ? `${k.confirmed.gap} to go` : 'Goal met'} done={k.confirmed?.gap <= 0}
          spark={b.kpis.spark_confirmed} sparkColor="var(--color-series1)" changed={moved.has('confirmed')} onClick={() => openTab('pace')} />
        <Kpi label="Qualified brands" value={`${k.qualified?.actual ?? 0} / ${k.qualified?.goal ?? '–'}`} progress={k.qualified?.pct_of_goal}
          sub={k.qualified?.gap > 0 ? `${k.qualified.gap} to go` : 'Goal met'} done={k.qualified?.gap <= 0}
          spark={b.kpis.spark_qualified} sparkColor="var(--color-series2)" changed={moved.has('qualified')} onClick={() => openTab('funnel')} />
        {d.cash.tracking
          ? <Kpi label="Cash collected" value={inr(d.cash.collected_inr)} sub={`of ${inr(k.confirmed_value_inr)} confirmed (${d.cash.collection_rate_pct}%)`}
              note={<DataTag simulated={d.cash.simulated} />} changed={moved.has('confirmed_value_inr')} onClick={() => openTab('cash')} />
          : <Kpi label="Cash collected" value="Not tracked" sub={`${inr(k.confirmed_value_inr)} confirmed (reported value, not cash)`}
              changed={moved.has('confirmed_value_inr')} onClick={() => openTab('cash')} />}
        <Kpi label="Open pipeline" value={inr(k.open_pipeline_inr)} sub={`${k.open_deals} deals, ${d.pipeline.stalled.length} stalled`} changed={moved.has('open_pipeline_inr')} onClick={() => openTab('pipeline')} />
        <div className="col-span-2 lg:col-span-1 [&>*]:h-full">
          {pr.status === 'projecting'
            ? <Kpi label="Projected at event" value={`${pr.weighted.confirmed}`} sub={`vs goal of ${pr.goal}`} onClick={() => openTab('pace')} />
            : <Kpi label="Final at event" value={`${pr.confirmed_at_event}`} sub={`vs goal of ${pr.goal}`} onClick={() => openTab('pace')} />}
        </div>
      </div>

      {/* 3. focus: what to do (filtered by View as) */}
      <div className="mt-8 grid gap-6 lg:grid-cols-[1.35fr_1fr]">
        <section aria-labelledby="do-next">
          <div className="mb-3 flex items-baseline justify-between gap-2">
            <h2 id="do-next" className="font-display text-lg font-semibold">Do next{b.suggestion_count > b.do_next.length ? <span className="text-muted"> ({b.do_next.length} of {b.suggestion_count})</span> : null}</h2>
            <button type="button" onClick={() => onNavigate('#/actions')} className="inline-flex items-center gap-1 text-sm text-muted hover:text-ink">All actions <ArrowRight className="h-3.5 w-3.5" /></button>
          </div>
          <div className="space-y-3">
            {b.do_next.length === 0 && <p className="rounded-2xl bg-surface p-4 text-sm text-muted ring-1 ring-line">Nothing new needs action{owner ? ` for ${owner}` : ''}. Suggestions that already have a task are on the Actions board.</p>}
            {b.do_next.map((s: any) => <SuggestionCard key={s.key} s={s} asOf={asOf} owners={owners} compact onDone={done} onAsk={onAsk} />)}
          </div>
        </section>
        <section aria-labelledby="due">
          <div className="mb-3 flex items-baseline justify-between gap-2">
            <h2 id="due" className="font-display text-lg font-semibold">{b.overdue ? `Due and overdue (${b.overdue} overdue)` : 'Due this week'}</h2>
            <button type="button" onClick={() => onNavigate('#/actions')} className="inline-flex items-center gap-1 text-sm text-muted hover:text-ink">Board <ArrowRight className="h-3.5 w-3.5" /></button>
          </div>
          <div className="space-y-2">
            {b.tasks.length === 0 && <p className="text-sm text-muted">No open tasks{owner ? ` for ${owner}` : ''}. Add one from Do next.</p>}
            {b.tasks.map((t: Task) => <TaskCard key={t.task_id} t={t} owners={owners} onChange={() => { load(); onChanged() }} onAsk={onAsk} />)}
          </div>
          <div className="mt-4 rounded-xl bg-sunken/60 px-3 py-2 text-sm">
            <button type="button" onClick={() => setShowChanges(s => !s)} aria-expanded={showChanges} disabled={!changes.length}
              className="flex w-full items-center justify-between gap-2 text-left">
              <span>{changes.length ? <><span className="font-medium">Since you last looked:</span> {changes[0]}{changes.length > 1 ? ` (+${changes.length - 1} more)` : ''}</> : <span className="text-muted">No changes since your last visit at this date.</span>}</span>
              {changes.length > 1 && <ChevronDown className={`h-4 w-4 shrink-0 transition-transform ${showChanges ? 'rotate-180' : ''}`} />}
            </button>
            {showChanges && <ul className="mt-2 space-y-1 text-muted">{changes.slice(1).map(c => <li key={c}>{c}</li>)}</ul>}
          </div>
          {owner && <p className="mt-3 text-xs text-muted">Numbers are team-wide; Do next and tasks are shown for {owner}.</p>}
        </section>
      </div>

      {/* 4. deep dive */}
      <div ref={tabsRef} className="sticky top-0 z-10 -mx-4 mt-10 scroll-mt-2 bg-paper/90 px-4 py-2 backdrop-blur sm:-mx-6 sm:px-6">
        <nav className="flex gap-1 overflow-x-auto" aria-label="Deep dive">
          <span className="mr-2 hidden self-center text-sm text-muted sm:inline">Deep dive</span>
          {DEEP_TABS.map(t => {
            const n = dot(t)
            return (
              <button key={t.id} type="button" onClick={() => onTab(t.id)} aria-current={tab === t.id ? 'page' : undefined}
                className={`inline-flex shrink-0 items-center gap-1.5 rounded-full px-4 py-1.5 text-sm ${tab === t.id ? 'bg-ink font-medium text-paper' : 'text-muted hover:bg-sunken hover:text-ink'}`}>
                {t.label}
                {n > 0 && <span className="grid h-4 min-w-4 place-items-center rounded-full bg-marigold px-1 text-[10px] font-semibold text-ink" aria-label={`${n} open suggestion${n > 1 ? 's' : ''}`}>{n}</span>}
              </button>
            )
          })}
        </nav>
      </div>
      <div className="mt-4">
        {tab === 'pace' && <PacePanel {...panelProps} />}
        {tab === 'funnel' && <FunnelPanel {...panelProps} />}
        {tab === 'campaigns' && <CampaignsPanel {...panelProps} />}
        {tab === 'pipeline' && <PipelinePanel {...panelProps} />}
        {tab === 'team' && <TeamPanel {...panelProps} />}
        {tab === 'cash' && <CashPanel {...panelProps} />}
        {tab === 'budget' && <BudgetPanel {...panelProps} />}
      </div>

      {toast && <div role="status" className="fixed bottom-6 left-1/2 z-50 -translate-x-1/2 rounded-full bg-ink px-4 py-2 text-sm text-paper shadow-lg">{toast}</div>}
    </div>
  )
}
