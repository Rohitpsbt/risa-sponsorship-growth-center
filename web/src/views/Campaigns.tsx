import { useEffect, useRef, useState } from 'react'
import { AlertTriangle, ArrowLeft, ArrowUpRight, Gavel, Plus } from 'lucide-react'
import { api, inr, type Task } from '../lib/api'
import { AssumptionTag, FunnelSteps, HealthChip, Panel } from '../components/dash/parts'
import { TaskCard } from '../components/actions'
import ProposalCard from '../components/ProposalCard'
import { field, ghostBtn, Modal, primaryBtn, STAGE_LABEL, STATUS_STYLE, StatusDot, useToast } from '../components/manage/ui'

const DECISION_COPY: Record<string, { label: string; effect: string }> = {
  scale: { label: 'Scale', effect: 'Keeps running, optionally with a bigger budget.' },
  change: { label: 'Change', effect: 'Keeps running with a change in approach (write what changes).' },
  stop: { label: 'Stop', effect: 'Status becomes Stopped from this date: spend stops accruing and its suggestions go quiet.' },
  keep: { label: 'Keep', effect: 'No change; records that the team reviewed it.' },
}

function Timeline({ start, end, asOf }: { start: string; end: string; asOf: string }) {
  const s = +new Date(start), e = +new Date(end), n = +new Date(asOf)
  const pct = Math.max(0, Math.min(100, ((n - s) / Math.max(1, e - s)) * 100))
  return (
    <div className="flex items-center gap-2 text-[11px] text-muted">
      <span>{start.slice(5)}</span>
      <div className="relative h-1.5 w-28 rounded-full bg-sunken" role="img" aria-label={`Planned ${start} to ${end}; ${Math.round(pct)}% elapsed`}>
        <div className="h-1.5 rounded-full bg-series2/70" style={{ width: `${pct}%` }} />
      </div>
      <span>{end.slice(5)}</span>
    </div>
  )
}

export default function Campaigns({ asOf, owner, owners, dataVersion, refreshKey, campaignId, onNavigate, onAsk, onChanged }: {
  asOf: string; owner: string; owners: string[]; dataVersion: string; refreshKey: number; campaignId?: string
  onNavigate: (h: string) => void; onAsk: (q: string) => void; onChanged: () => void
}) {
  return campaignId
    ? <Workspace id={campaignId} asOf={asOf} owner={owner} owners={owners} dataVersion={dataVersion} refreshKey={refreshKey} onNavigate={onNavigate} onAsk={onAsk} onChanged={onChanged} />
    : <List asOf={asOf} owner={owner} owners={owners} dataVersion={dataVersion} refreshKey={refreshKey} onNavigate={onNavigate} onChanged={onChanged} />
}

function List({ asOf, owner, owners, dataVersion, refreshKey, onNavigate, onChanged }: {
  asOf: string; owner: string; owners: string[]; dataVersion: string; refreshKey: number; onNavigate: (h: string) => void; onChanged: () => void
}) {
  const [d, setD] = useState<any>(null)
  const [err, setErr] = useState('')
  const [status, setStatus] = useState('')
  const [creating, setCreating] = useState(false)
  const toast = useToast()
  const seq = useRef(0)
  const load = () => { const my = ++seq.current; api.campaigns(asOf, owner).then(nd => { if (my === seq.current) { setD(nd); setErr('') } }).catch(e => setErr(String(e.message || e))) }
  useEffect(load, [asOf, owner, dataVersion, refreshKey]) // eslint-disable-line react-hooks/exhaustive-deps
  if (err) return <p className="p-8 text-sm text-warn">Campaigns could not load ({err}).</p>
  if (!d) return <p className="p-8 text-sm text-muted">Loading campaigns…</p>
  const rows = d.campaigns.filter((c: any) => !status || c.health?.status === status)
  return (
    <div className="mx-auto w-full max-w-6xl px-4 pb-12 pt-2 sm:px-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="font-display text-3xl font-bold tracking-tight">Campaigns</h1>
          <p className="mt-1 text-sm text-muted">Campaigns needing a decision are listed first. Open one to change it or record a decision.</p>
        </div>
        <div className="flex items-center gap-2">
          <select value={status} onChange={e => setStatus(e.target.value)} aria-label="Filter by status" className="rounded-full bg-surface px-3 py-2 text-sm ring-1 ring-line">
            <option value="">All statuses</option>{Object.entries(STATUS_STYLE).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
          </select>
          <button type="button" data-tour="new-campaign" onClick={() => setCreating(true)} className={`inline-flex items-center gap-1.5 ${primaryBtn}`}><Plus className="h-4 w-4" /> New campaign</button>
        </div>
      </div>
      <ul data-tour="campaign-list" className="mt-6 space-y-3">
        {rows.map((c: any) => (
          <li key={c.campaign_id}>
            <button type="button" onClick={() => onNavigate(`#/campaigns/${c.campaign_id}`)}
              className="grid w-full gap-3 rounded-2xl bg-surface p-4 text-left ring-1 ring-line hover:ring-marigold md:grid-cols-[1.4fr_1fr_1.2fr]">
              <div>
                <p className="flex flex-wrap items-center gap-2 font-medium">{c.campaign}{c.is_user_created && <span className="rounded-full bg-sunken px-2 text-[11px] text-muted">New</span>}</p>
                <p className="mt-0.5 text-xs text-muted">{c.health?.bet_label}, {c.channel}. Owner {c.owner}</p>
                <div className="mt-2"><Timeline start={c.planned_start_at} end={c.planned_end_at} asOf={asOf} /></div>
              </div>
              <div className="flex flex-col gap-1.5">
                <StatusDot status={c.health?.status} />
                <div className="flex flex-wrap items-center gap-2"><HealthChip flag={c.health?.flag} title={c.health?.reason} />
                  {c.health?.caution && <span className="inline-flex items-center gap-1 text-[11px] text-change"><AlertTriangle className="h-3 w-3" />0 confirmed from proposals</span>}</div>
              </div>
              <div className="grid grid-cols-3 gap-2 text-sm">
                <Mini label="Confirmed" value={c.goal?.confirmed != null ? `${c.confirmed}/${c.goal.confirmed}` : `${c.confirmed}`} warn={c.goal?.confirmed != null && c.confirmed < c.goal.confirmed} />
                <Mini label="Spent" value={c.budget ? `${inr(c.budget.spent_to_date_inr)}` : '–'} sub={c.budget ? `of ${inr(c.budget.budget_inr)}` : ''} />
                <Mini label="Open tasks" value={`${c.open_tasks}`} />
              </div>
            </button>
          </li>
        ))}
      </ul>
      {creating && <NewCampaign asOf={asOf} owners={owners} owner={owner} onClose={() => setCreating(false)}
        onCreated={id => { setCreating(false); onChanged(); toast.show({ text: 'Campaign created' }); onNavigate(`#/campaigns/${id}`) }} />}
      {toast.node}
    </div>
  )
}

function Mini({ label, value, sub, warn }: { label: string; value: string; sub?: string; warn?: boolean }) {
  return <div><p className="text-[11px] text-muted">{label}</p><p className={`font-medium tabular-nums ${warn ? 'text-stop' : ''}`}>{value}</p>{sub && <p className="text-[11px] text-muted">{sub}</p>}</div>
}

function Workspace({ id, asOf, owner, owners, dataVersion, refreshKey, onNavigate, onAsk, onChanged }: {
  id: string; asOf: string; owner: string; owners: string[]; dataVersion: string; refreshKey: number
  onNavigate: (h: string) => void; onAsk: (q: string) => void; onChanged: () => void
}) {
  const [c, setC] = useState<any>(null)
  const [err, setErr] = useState('')
  const [deciding, setDeciding] = useState(false)
  const [adding, setAdding] = useState(false)
  const toast = useToast()
  const seq = useRef(0)
  const load = () => { const my = ++seq.current; api.campaign(id, asOf).then(nd => { if (my === seq.current) { setC(nd); setErr('') } }).catch(e => setErr(String(e.message || e))) }
  useEffect(load, [id, asOf, dataVersion, refreshKey]) // eslint-disable-line react-hooks/exhaustive-deps

  const patch = async (body: any, msg: string) => {
    try { await api.patchCampaign(id, { effective_date: asOf, actor: owner || undefined, ...body }); toast.show({ text: msg }); load(); onChanged() }
    catch (e) { toast.show({ text: (e as Error).message, tone: 'error' }) }
  }
  if (err) return <p className="p-8 text-sm text-warn">This campaign could not load ({err}).</p>
  if (!c) return <p className="p-8 text-sm text-muted">Loading campaign…</p>
  const meta = c.campaign, h = c.health, perf = c.performance, b = c.budget
  return (
    <div className="mx-auto w-full max-w-6xl space-y-6 px-4 pb-12 pt-2 sm:px-6">
      <button type="button" onClick={() => onNavigate('#/campaigns')} className="inline-flex items-center gap-1 text-sm text-muted hover:text-ink"><ArrowLeft className="h-4 w-4" /> All campaigns</button>

      {/* header */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <h1 className="font-display text-3xl font-bold tracking-tight">{meta.campaign_name}</h1>
          <p className="mt-1 max-w-2xl text-sm text-muted">{meta.objective}{meta.audience ? `. Audience: ${meta.audience}` : ''}</p>
          <div className="mt-3 flex flex-wrap items-center gap-3 text-sm">
            <label className="inline-flex items-center gap-2"><span className="text-muted">Status</span>
              <select value={h.status} onChange={e => patch({ status: e.target.value, rationale: 'Status changed in the workspace' }, `Status set to ${e.target.value}`)}
                className="rounded-full bg-surface px-3 py-1 ring-1 ring-line">{Object.entries(STATUS_STYLE).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}</select></label>
            <label className="inline-flex items-center gap-2"><span className="text-muted">Owner</span>
              <select value={meta.owner_name} onChange={e => patch({ owner_name: e.target.value }, `Owner set to ${e.target.value}`)}
                className="rounded-full bg-surface px-3 py-1 ring-1 ring-line">{owners.map(o => <option key={o}>{o}</option>)}</select></label>
            <span className="text-muted">{h.bet_label}, {meta.channel}</span>
          </div>
        </div>
        <div className="flex gap-2">
          <button type="button" onClick={() => onAsk(`Should we scale, change or stop ${meta.campaign_name}? Explain with the data.`)} className="inline-flex items-center gap-1 rounded-full px-4 py-2 text-sm text-muted ring-1 ring-line hover:text-ink">Ask GOD mode <ArrowUpRight className="h-3.5 w-3.5" /></button>
          <button type="button" onClick={() => setDeciding(true)} className={`inline-flex items-center gap-1.5 ${primaryBtn}`}><Gavel className="h-4 w-4" /> Record decision</button>
        </div>
      </div>

      {/* health */}
      <Panel>
        <div className="flex flex-wrap items-center gap-2"><HealthChip flag={h.flag} /><span className="text-sm">{h.reason}</span></div>
        {h.flag !== h.rule_flag && <p className="mt-1 text-xs text-muted">Rule-based flag would be {h.rule_flag}: {h.rule_reason}</p>}
        {h.caution && <p className="mt-2 flex items-start gap-1.5 text-sm text-change"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />{h.caution}</p>}
      </Panel>

      {/* plan vs actual */}
      <div className="grid gap-4 lg:grid-cols-3">
        <Panel>
          <p className="mb-3 text-sm font-medium">Goal vs actual</p>
          <Goal label="Confirmed partnerships" actual={perf.confirmed} goal={meta.goal_confirmed} onSave={v => patch({ goal_confirmed: v }, 'Goal updated')} />
          <Goal label="Qualified brands" actual={perf.qualified_brands} goal={meta.goal_qualified} onSave={v => patch({ goal_qualified: v }, 'Goal updated')} />
          <p className="mt-3 text-xs text-muted">{perf.attempts} attempts, {perf.positive_rate_pct ?? 0}% positive, {perf.opportunities} deals, {inr(perf.confirmed_value_inr)} confirmed value.</p>
        </Panel>
        <Panel>
          <p className="mb-3 text-sm font-medium">Plan</p>
          <DateRange start={String(meta.planned_start_at).slice(0, 10)} end={String(meta.planned_end_at).slice(0, 10)}
            onSave={(s, e) => patch({ planned_start_at: s, planned_end_at: e }, 'Planned dates updated')} />
          <div className="mt-3"><Timeline start={String(meta.planned_start_at).slice(0, 10)} end={String(meta.planned_end_at).slice(0, 10)} asOf={asOf} /></div>
        </Panel>
        <Panel>
          <div className="mb-3 flex items-center justify-between"><p className="text-sm font-medium">Budget</p><AssumptionTag /></div>
          {b ? <BudgetEdit budget={b} onSave={v => patch({ budget_inr: v, rationale: 'Budget edited in the workspace' }, 'Budget updated')} /> : <p className="text-sm text-muted">No budget set.</p>}
        </Panel>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Panel><FunnelSteps title="Outreach funnel (attempts)" steps={c.funnel.outreach} color="var(--color-series2)" /></Panel>
        <Panel><FunnelSteps title="Deal funnel" steps={c.funnel.deals} color="var(--color-series1)" /></Panel>
      </div>

      {/* decisions + work */}
      <div className="grid gap-6 lg:grid-cols-[1.2fr_1fr]">
        <section aria-labelledby="log">
          <h2 id="log" className="mb-3 font-display text-lg font-semibold">Decisions and changes</h2>
          {c.events.length === 0 && <p className="rounded-2xl bg-surface p-4 text-sm text-muted ring-1 ring-line">No decisions yet. Use Record decision to log scale, change, stop or keep, with the reason and the data at that moment.</p>}
          <ol className="space-y-3">
            {c.events.map((e: any) => e.type === 'decision' ? (
              <li key={e.id} className={`rounded-2xl bg-surface p-4 ring-1 ring-line ${e.future ? 'opacity-50' : ''}`}>
                <div className="flex flex-wrap items-center gap-2"><HealthChip flag={e.decision} /><span className="text-xs text-muted">{e.effective_date}{e.actor ? `, ${e.actor}` : ''}{e.future ? ' (after the selected date)' : ''}</span></div>
                <p className="mt-2 text-sm">{e.rationale}</p>
                {e.evidence && <p className="mt-2 text-xs text-muted">At the time: rule said {e.evidence.rule_flag}; {e.evidence.positive_rate_pct}% positive, {e.evidence.opportunities} deals, {e.evidence.confirmed} confirmed{e.evidence.spent_to_date_inr != null ? `, ${inr(e.evidence.spent_to_date_inr)} spent` : ''}.</p>}
                {e.outcome && !e.future && <p className="mt-2 rounded-lg bg-marigold-soft/60 px-3 py-1.5 text-xs font-medium">{e.outcome.summary}</p>}
              </li>
            ) : (
              <li key={e.id} className={`px-1 text-xs text-muted ${e.future ? 'opacity-50' : ''}`}>
                {e.effective_date}: {describe(e)}{e.actor ? ` (${e.actor})` : ''}
              </li>
            ))}
          </ol>
        </section>

        <section aria-labelledby="work" className="space-y-6">
          <div>
            <div className="mb-3 flex items-center justify-between">
              <h2 id="work" className="font-display text-lg font-semibold">Tasks</h2>
              <button type="button" onClick={() => setAdding(a => !a)} className="text-sm text-muted hover:text-ink">+ Add task</button>
            </div>
            {adding && <div className="mb-3"><ProposalCard proposal={{ title: '', owner_name: meta.owner_name, due_date: asOf, linked_entity: id, status: 'pending' }} index={0} owners={owners}
              onChange={p => { if (p.status !== 'pending') { setAdding(false); load(); onChanged() } }} /></div>}
            <div className="space-y-2">
              {c.tasks.length === 0 && !adding && <p className="text-sm text-muted">No tasks linked to this campaign.</p>}
              {c.tasks.map((t: Task) => <TaskCard key={t.task_id} t={t} owners={owners} onChange={() => { load(); onChanged() }} onAsk={onAsk} />)}
            </div>
          </div>
          <div>
            <h2 className="mb-2 font-display text-lg font-semibold">Deals ({c.deals.length})</h2>
            <ul className="divide-y divide-line rounded-2xl bg-surface text-sm ring-1 ring-line">
              {c.deals.map((o: any) => (
                <li key={o.opportunity_id} className="flex items-center justify-between gap-2 px-4 py-2">
                  <span className="truncate">{o.brand}</span>
                  <span className="shrink-0 text-xs text-muted">{STAGE_LABEL[o.stage]}, <span className={o.stalled ? 'font-semibold text-stop' : ''}>{o.days_in_stage}d</span>, {inr(o.proposed_value_inr)}</span>
                </li>))}
              {c.deals.length === 0 && <li className="px-4 py-3 text-muted">No deals yet.</li>}
            </ul>
            <button type="button" onClick={() => onNavigate('#/deals')} className="mt-2 text-sm text-muted hover:text-ink">Manage deals →</button>
          </div>
        </section>
      </div>

      {deciding && <DecisionDialog c={c} asOf={asOf} owner={owner} onClose={() => setDeciding(false)}
        onDone={r => { setDeciding(false); toast.show({ text: ['Decision recorded', ...r.effects].join('. ') + '.' }); load(); onChanged() }} />}
      {toast.node}
    </div>
  )
}

function describe(e: any) {
  const a = e.after || {}, b = e.before || {}
  const k = Object.keys(a)[0]
  if (e.type === 'created') return 'Campaign created'
  if (e.type === 'status') return `Status ${b.status} → ${a.status}${e.rationale ? `: ${e.rationale}` : ''}`
  if (e.type === 'budget') return `Budget ${b.budget_inr != null ? inr(b.budget_inr) : '–'} → ${inr(a.budget_inr)}`
  return `${(k || e.type).replace(/_/g, ' ')}: ${b[k] ?? '–'} → ${a[k] ?? '–'}`
}

function Goal({ label, actual, goal, onSave }: { label: string; actual: number; goal: number | null; onSave: (v: number) => void }) {
  const [edit, setEdit] = useState(false)
  const [v, setV] = useState<number>(goal ?? actual)
  const pct = goal ? Math.min(100, (actual / goal) * 100) : 0
  return (
    <div className="mb-3">
      <div className="flex items-baseline justify-between text-sm"><span>{label}</span>
        {edit ? (
          <span className="flex items-center gap-1"><input type="number" min={0} value={v} onChange={e => setV(+e.target.value)} className="w-16 rounded-md bg-paper px-1.5 py-0.5 text-right ring-1 ring-line" aria-label={`${label} goal`} />
            <button type="button" onClick={() => { onSave(v); setEdit(false) }} className="text-xs font-medium">Save</button></span>
        ) : (
          <button type="button" onClick={() => setEdit(true)} className="text-muted hover:text-ink">{actual}{goal != null ? ` of ${goal}` : ''} <span className="text-xs underline decoration-dotted">{goal != null ? 'edit goal' : 'set goal'}</span></button>
        )}
      </div>
      {goal != null && <div className="mt-1 h-1.5 rounded-full bg-sunken"><div className={`h-1.5 rounded-full ${pct >= 100 ? 'bg-scale' : 'bg-series1'}`} style={{ width: `${pct}%` }} /></div>}
    </div>
  )
}

function DateRange({ start, end, onSave }: { start: string; end: string; onSave: (s: string, e: string) => void }) {
  const [s, setS] = useState(start), [e, setE] = useState(end)
  useEffect(() => { setS(start); setE(end) }, [start, end])
  return (
    <div className="space-y-2 text-sm">
      <div className="grid grid-cols-2 gap-2">
        <label className="text-xs text-muted">Start<input type="date" value={s} onChange={x => setS(x.target.value)} className={`mt-1 ${field}`} /></label>
        <label className="text-xs text-muted">End<input type="date" value={e} onChange={x => setE(x.target.value)} className={`mt-1 ${field}`} /></label>
      </div>
      {(s !== start || e !== end) && <button type="button" onClick={() => onSave(s, e)} className={primaryBtn}>Save dates</button>}
    </div>
  )
}

function BudgetEdit({ budget, onSave }: { budget: any; onSave: (v: number) => void }) {
  const [v, setV] = useState<number>(budget.budget_inr)
  useEffect(() => setV(budget.budget_inr), [budget.budget_inr])
  return (
    <div className="text-sm">
      <p>{inr(budget.spent_to_date_inr)} spent of {inr(budget.budget_inr)}</p>
      <div className="mt-1 h-2 rounded-full bg-sunken"><div className="h-2 rounded-full bg-series2" style={{ width: `${Math.min(100, budget.budget_used_pct ?? 0)}%` }} /></div>
      <p className="mt-2 text-xs text-muted">{budget.cost_per_confirmed_inr ? `${inr(budget.cost_per_confirmed_inr)} per confirmed partnership. ` : 'No confirmed deals yet. '}{budget.basis}</p>
      <div className="mt-3 flex gap-2">
        <input type="number" min={0} step={1000} value={v} onChange={e => setV(+e.target.value)} className={field} aria-label="Budget in rupees" />
        <button type="button" disabled={v === budget.budget_inr} onClick={() => onSave(v)} className={primaryBtn}>Save</button>
      </div>
    </div>
  )
}

function DecisionDialog({ c, asOf, owner, onClose, onDone }: { c: any; asOf: string; owner: string; onClose: () => void; onDone: (r: any) => void }) {
  const rec = ['scale', 'change', 'stop', 'keep'].includes(c.health.rule_flag) ? c.health.rule_flag : 'keep'
  const [decision, setDecision] = useState(rec)
  const [why, setWhy] = useState('')
  const [budget, setBudget] = useState<number>(Math.round(((c.budget?.budget_inr ?? 0) * 1.25) / 1000) * 1000)
  const [raise, setRaise] = useState(false)
  const [review, setReview] = useState(true)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const save = async () => {
    setBusy(true); setError('')
    try {
      onDone(await api.decide(c.campaign.sponsor_campaign_id, { decision, rationale: why, effective_date: asOf, actor: owner || undefined,
        new_budget: decision === 'scale' && raise ? budget : undefined, review_task: review }))
    } catch (e) { setError((e as Error).message) } finally { setBusy(false) }
  }
  return (
    <Modal title={`Decision on ${c.campaign.campaign_name}`} onClose={onClose} wide>
      <div className="rounded-xl bg-sunken/70 p-3 text-sm">
        <p><span className="font-medium">The rule says {c.health.rule_flag}:</span> {c.health.rule_reason}.</p>
        {c.health.caution && <p className="mt-1 text-change">{c.health.caution}</p>}
        <p className="mt-1 text-xs text-muted">{c.performance.positive_rate_pct ?? 0}% positive replies, {c.performance.opportunities} deals, {c.performance.confirmed} confirmed. Effective {asOf}.</p>
      </div>
      <fieldset className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-4">
        <legend className="sr-only">Decision</legend>
        {Object.entries(DECISION_COPY).map(([k, v]) => (
          <label key={k} className={`cursor-pointer rounded-xl p-3 text-sm ring-1 ${decision === k ? 'bg-ink text-paper ring-ink' : 'ring-line hover:ring-marigold'}`}>
            <input type="radio" name="decision" value={k} checked={decision === k} onChange={() => setDecision(k)} className="sr-only" />
            <span className="font-medium">{v.label}</span>{k === rec && <span className={`ml-1 text-[11px] ${decision === k ? 'text-paper/80' : 'text-muted'}`}>(rule)</span>}
          </label>
        ))}
      </fieldset>
      <p className="mt-2 text-xs text-muted">{DECISION_COPY[decision].effect}</p>
      <label className="mt-4 block text-sm">Why? <span className="text-muted">(saved with today's numbers so it can be reviewed later)</span>
        <textarea value={why} onChange={e => setWhy(e.target.value)} rows={2} className={`mt-1 ${field}`} placeholder="e.g. Proposals never convert; move effort to warm intros" autoFocus />
      </label>
      {decision === 'scale' && c.budget && (
        <label className="mt-3 flex flex-wrap items-center gap-2 text-sm">
          <input type="checkbox" checked={raise} onChange={e => setRaise(e.target.checked)} /> Raise budget from {inr(c.budget.budget_inr)} to
          <input type="number" min={0} step={1000} value={budget} onChange={e => setBudget(+e.target.value)} disabled={!raise} className="w-28 rounded-md bg-paper px-2 py-1 ring-1 ring-line" aria-label="New budget" />
        </label>
      )}
      <label className="mt-3 flex items-center gap-2 text-sm"><input type="checkbox" checked={review} onChange={e => setReview(e.target.checked)} /> Add a task to review the result in 14 days</label>
      {error && <p className="mt-3 text-sm text-stop">{error}</p>}
      <div className="mt-5 flex justify-end gap-2">
        <button type="button" onClick={onClose} className={ghostBtn}>Cancel</button>
        <button type="button" disabled={busy || why.trim().length < 3} onClick={save} className={primaryBtn}>{busy ? 'Saving…' : `Record ${DECISION_COPY[decision].label.toLowerCase()}`}</button>
      </div>
    </Modal>
  )
}

function NewCampaign({ asOf, owners, owner, onClose, onCreated }: { asOf: string; owners: string[]; owner: string; onClose: () => void; onCreated: (id: string) => void }) {
  const end = new Date(asOf); end.setDate(end.getDate() + 21)
  const [f, setF] = useState({ name: '', channel: 'email', owner_name: owner || owners[0] || '', planned_start_at: asOf,
    planned_end_at: end.toISOString().slice(0, 10), objective: '', audience: '', budget_inr: 10000, budget_basis: '', goal_confirmed: '' as number | '' })
  const [error, setError] = useState('')
  const set = (k: string, v: any) => setF(x => ({ ...x, [k]: v }))
  const create = async () => {
    setError('')
    try { const r = await api.createCampaign({ ...f, goal_confirmed: f.goal_confirmed === '' ? null : f.goal_confirmed, effective_date: asOf, actor: owner || undefined }); onCreated(r.campaign_id) }
    catch (e) { setError((e as Error).message) }
  }
  return (
    <Modal title="New campaign" onClose={onClose} wide>
      <div className="grid gap-3 text-sm sm:grid-cols-2">
        <label className="sm:col-span-2">Name<input value={f.name} onChange={e => set('name', e.target.value)} className={`mt-1 ${field}`} autoFocus /></label>
        <label>Channel<select value={f.channel} onChange={e => set('channel', e.target.value)} className={`mt-1 ${field}`}>
          {['email', 'linkedin', 'introduction', 'web_inbound', 'event', 'other'].map(c => <option key={c}>{c}</option>)}</select></label>
        <label>Owner<select value={f.owner_name} onChange={e => set('owner_name', e.target.value)} className={`mt-1 ${field}`}>{owners.map(o => <option key={o}>{o}</option>)}</select></label>
        <label>Start<input type="date" value={f.planned_start_at} onChange={e => set('planned_start_at', e.target.value)} className={`mt-1 ${field}`} /></label>
        <label>End<input type="date" value={f.planned_end_at} onChange={e => set('planned_end_at', e.target.value)} className={`mt-1 ${field}`} /></label>
        <label className="sm:col-span-2">Objective<input value={f.objective} onChange={e => set('objective', e.target.value)} className={`mt-1 ${field}`} placeholder="What should this campaign achieve?" /></label>
        <label className="sm:col-span-2">Audience<input value={f.audience} onChange={e => set('audience', e.target.value)} className={`mt-1 ${field}`} /></label>
        <label>Budget (₹, assumption)<input type="number" min={0} step={1000} value={f.budget_inr} onChange={e => set('budget_inr', +e.target.value)} className={`mt-1 ${field}`} /></label>
        <label>Goal: confirmed partnerships<input type="number" min={0} value={f.goal_confirmed} onChange={e => set('goal_confirmed', e.target.value === '' ? '' : +e.target.value)} className={`mt-1 ${field}`} placeholder="optional" /></label>
        <label className="sm:col-span-2">Budget basis<input value={f.budget_basis} onChange={e => set('budget_basis', e.target.value)} className={`mt-1 ${field}`} placeholder="e.g. venue ₹5,000 + printing ₹3,000" /></label>
      </div>
      {error && <p className="mt-3 text-sm text-stop">{error}</p>}
      <div className="mt-5 flex justify-end gap-2">
        <button type="button" onClick={onClose} className={ghostBtn}>Cancel</button>
        <button type="button" disabled={f.name.trim().length < 3} onClick={create} className={primaryBtn}>Create campaign</button>
      </div>
    </Modal>
  )
}
