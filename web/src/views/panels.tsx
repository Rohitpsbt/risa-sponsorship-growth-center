import { useState } from 'react'
import { AlertTriangle, ArrowUpRight, Info } from 'lucide-react'
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { api, inr } from '../lib/api'
import { AssumptionTag, FunnelSteps, HealthChip, money, PaceChart, Panel, Section } from '../components/dash/parts'

/** Deep-dive tabs of the master Dashboard. `kinds` = suggestion kinds that relate to the tab (for its dot). */
export const DEEP_TABS = [
  { id: 'pace', label: 'Pace', kinds: ['pace', 'drought'] },
  { id: 'funnel', label: 'Funnel', kinds: [] as string[] },
  { id: 'campaigns', label: 'Campaigns', kinds: ['campaign_stop', 'campaign_review', 'decision_review'] },
  { id: 'pipeline', label: 'Pipeline', kinds: ['stalled', 'event_over', 'reversal'] },
  { id: 'team', label: 'Team', kinds: [] as string[] },
  { id: 'cash', label: 'Cash', kinds: ['no_po', 'payment_overdue'] },
  { id: 'budget', label: 'Budget', kinds: [] as string[] },
] as const
export type DeepTab = typeof DEEP_TABS[number]['id']

type P = { d: any; onAsk: (q: string) => void; onNavigate: (h: string) => void; owner?: string; onChanged?: () => void }

export function PacePanel({ d, onAsk }: P) {
  const pr = d.projection
  return (
    <Section title="Are we on pace?" onAsk={onAsk} ask="Are we on pace to hit our targets, and what would it take to close the gap?"
      sub={d.last_confirmation ? `Last new partnership confirmed ${d.last_confirmation.date}, ${d.last_confirmation.days_since} days before this snapshot.` : 'No partnerships confirmed yet.'}
      info="Cumulative actuals against the target plan in effect each week (the plan changed on 15 Mar). The dotted line projects confirmed partnerships to event day.">
      <Panel>
        <div className="grid gap-8 lg:grid-cols-2">
          <PaceChart series={d.series} metric="confirmed" goalKey="confirmed_goal" title="Confirmed partnerships" color="var(--color-series1)"
            eventDate={d.event.starts_at.slice(0, 10)} lastConfirmation={d.last_confirmation?.date}
            projection={pr.status === 'projecting' ? { weighted: pr.weighted.confirmed } : undefined} />
          <PaceChart series={d.series} metric="qualified" goalKey="qualified_goal" title="Qualified brands" color="var(--color-series2)"
            eventDate={d.event.starts_at.slice(0, 10)} />
        </div>
        <Backtest pr={pr} />
      </Panel>
    </Section>
  )
}

export function FunnelPanel({ d, onAsk }: P) {
  return (
    <Section title="Where do sponsors drop off?" onAsk={onAsk} ask="Where is the biggest drop-off in our sponsor funnel and what should we do about it?"
      info="Outreach counts attempts; deals count opportunities by the furthest stage reached. They are different groups, so conversion is only measured within each. Introductions and inbound requests arrive warm, so they count as reached without a delivery step.">
      <Panel>
        <div className="grid gap-8 lg:grid-cols-[1fr_auto_1fr]">
          <FunnelSteps title="Outreach (attempts)" steps={d.funnel.outreach} color="var(--color-series2)" />
          <div className="flex flex-row items-center justify-center gap-3 text-center lg:flex-col">
            <Bridge n={d.funnel.bridge.brands_touched} label="brands reached" />
            <Bridge n={d.funnel.bridge.brands_with_positive_reply} label="replied positively" />
            <Bridge n={d.funnel.bridge.qualified_brands} label="qualified" />
          </div>
          <FunnelSteps title="Deals (by stage reached)" steps={d.funnel.deals} color="var(--color-series1)" />
        </div>
        {d.funnel.deals.at(-1)?.count !== d.funnel.confirmed_now && (
          <p className="mt-4 text-xs text-muted">{d.funnel.deals.at(-1)?.count} deals reached confirmed at some point; {d.funnel.confirmed_now} are confirmed now (the rest were later withdrawn or lost).</p>
        )}
      </Panel>
    </Section>
  )
}

export function CampaignsPanel({ d, onAsk, onNavigate }: P) {
  return (
    <Section title="Scale, change or stop" onAsk={onAsk} ask="Which sponsor campaigns should we scale, change or stop, and why?"
      info={`Flags apply the strategy deck's thresholds (positive reply rate, proposals per 1,000 attempts, intros per week). A team decision (stopped or paused) overrides the rule. ${d.campaigns.some((c: any) => c.health?.ended) ? 'Ended campaigns are judged on their last active day.' : ''}`}>
      <Panel className="overflow-x-auto p-0 sm:p-0">
        <table className="w-full min-w-[880px] text-sm [&_td]:whitespace-nowrap">
          <thead className="text-left text-xs text-muted">
            <tr className="border-b border-line">
              {['Campaign', 'Decision', 'Attempts', 'Positive %', 'Meetings', 'Qualified', 'Deals', 'Confirmed', 'Value', 'Spent', 'Cost / confirmed'].map(h =>
                <th key={h} className={`px-2.5 py-3 font-medium ${h === 'Campaign' || h === 'Decision' ? '' : 'text-right'}`}>{h}</th>)}
            </tr>
          </thead>
          <tbody>
            {d.campaigns.map((c: any) => (
              <tr key={c.campaign_id} className="cursor-pointer border-b border-line last:border-0 hover:bg-sunken/60" onClick={() => onNavigate(`#/campaigns/${c.campaign_id}`)}>
                <td className="px-2.5 py-3">
                  <span className="inline-flex items-center gap-1 font-medium hover:underline">{c.campaign}<ArrowUpRight className="h-3 w-3 text-muted" /></span>
                  <p className="text-xs text-muted">{c.health?.bet_label}, {c.channel}</p>
                </td>
                <td className="px-2.5 py-3">
                  <HealthChip flag={c.health?.flag} title={c.health?.reason} />
                  {c.health?.caution && <p className="mt-1 flex max-w-[220px] items-start gap-1 text-[11px] leading-snug text-change"><AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />Rule says scale, but 0 confirmed</p>}
                </td>
                <td className="px-2.5 py-3 text-right tabular-nums">{c.attempts}</td>
                <td className="px-2.5 py-3 text-right tabular-nums">{c.positive_rate_pct ?? '–'}%</td>
                <td className="px-2.5 py-3 text-right tabular-nums">{c.meetings_held}</td>
                <td className="px-2.5 py-3 text-right tabular-nums">{c.qualified_brands}</td>
                <td className="px-2.5 py-3 text-right tabular-nums">{c.opportunities}</td>
                <td className="px-2.5 py-3 text-right font-medium tabular-nums">{c.confirmed}</td>
                <td className="px-2.5 py-3 text-right tabular-nums">{money(c.confirmed_value_inr)}</td>
                <td className="px-2.5 py-3 text-right tabular-nums">{money(c.budget?.spent_to_date_inr)}</td>
                <td className="px-2.5 py-3 text-right tabular-nums">{c.budget?.cost_per_confirmed_inr ? money(c.budget.cost_per_confirmed_inr) : <span className="text-muted">no deals</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="flex items-center gap-2 px-4 py-3 text-xs text-muted"><AssumptionTag /> Spent and cost use simulated budgets. Select a campaign to open its workspace.</p>
      </Panel>
    </Section>
  )
}

export function PipelinePanel({ d, onAsk, onNavigate }: P) {
  const max = Math.max(1, ...d.pipeline.by_stage.map((x: any) => x.deals))
  return (
    <Section title="Open pipeline" onAsk={onAsk} ask="Which open deals are closest to confirming?"
      info={`Open deals by current stage. Stalled means no stage change for more than ${d.pipeline.stall_days} days.`}>
      <Panel>
        <ul className="space-y-3">
          {d.pipeline.by_stage.map((s: any) => (
            <li key={s.stage}>
              <div className="mb-1 flex justify-between text-sm"><span className="capitalize">{s.stage.replace('_', ' ')}</span>
                <span className="text-muted">{s.deals} deals, {inr(s.proposed_inr)}{s.stalled ? `, ${s.stalled} stalled` : ''}</span></div>
              <div className="flex h-3 gap-0.5 overflow-hidden rounded-full bg-sunken" style={{ width: `${(100 * s.deals) / max}%` }}>
                <div className="h-3 bg-series1" style={{ width: `${(100 * (s.deals - s.stalled)) / s.deals}%` }} />
                <div className="h-3 bg-stop/70" style={{ width: `${(100 * s.stalled) / s.deals}%` }} />
              </div>
            </li>
          ))}
          {d.pipeline.by_stage.length === 0 && <li className="text-sm text-muted">No open deals at this date.</li>}
        </ul>
        <p className="mt-3 flex gap-4 text-[11px] text-muted"><span><span className="mr-1 inline-block h-2 w-3 rounded-sm bg-series1 align-middle" />Moving</span>
          <span><span className="mr-1 inline-block h-2 w-3 rounded-sm bg-stop/70 align-middle" />Stalled</span></p>
        {d.pipeline.stalled.length > 0 && (
          <div className="mt-4 max-h-64 overflow-auto">
            <table className="w-full text-xs">
              <thead className="sticky top-0 bg-surface text-left text-muted"><tr><th className="py-1 font-medium">Stalled deal</th><th className="py-1 font-medium">Stage</th><th className="py-1 text-right font-medium">Days</th><th className="py-1 pl-3 font-medium">Owner</th></tr></thead>
              <tbody>{[...d.pipeline.stalled].sort((a: any, b: any) => b.days_in_stage - a.days_in_stage).map((o: any) => (
                <tr key={o.opportunity_id} className="border-t border-line"><td className="py-1.5">{o.brand}</td><td className="py-1.5 capitalize">{o.stage.replace('_', ' ')}</td>
                  <td className="py-1.5 text-right tabular-nums">{o.days_in_stage}</td><td className="py-1.5 pl-3">{o.owner}</td></tr>))}</tbody>
            </table>
          </div>
        )}
        <button type="button" onClick={() => onNavigate('#/deals')} className="mt-3 inline-flex items-center gap-1 text-sm text-muted hover:text-ink">Move deals on the Deals board <ArrowUpRight className="h-3.5 w-3.5" /></button>
      </Panel>
    </Section>
  )
}

export function TeamPanel({ d, onAsk, owner }: P) {
  return (
    <Section title="Team" onAsk={onAsk} ask="Which team member needs help with their pipeline?" info="Confirmed results and open work per owner. Stalled counts open deals with no stage change for more than the stall threshold.">
      <Panel className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="text-left text-xs text-muted"><tr>{['Owner', 'Confirmed', 'Value', 'Open pipeline', 'Stalled'].map(h => <th key={h} className={`pb-2 font-medium ${h === 'Owner' ? '' : 'text-right'}`}>{h}</th>)}</tr></thead>
          <tbody>{[...d.owners].sort((a: any, b: any) => b.confirmed_value_inr - a.confirmed_value_inr).map((o: any) => (
            <tr key={o.owner} className={`border-t border-line ${owner === o.owner ? 'bg-marigold-soft/50 font-medium' : ''}`}>
              <td className="py-2 pl-1">{o.owner}</td><td className="py-2 text-right tabular-nums">{o.confirmed}</td>
              <td className="py-2 text-right tabular-nums">{money(o.confirmed_value_inr)}</td><td className="py-2 text-right tabular-nums">{money(o.open_pipeline_inr)}</td>
              <td className={`py-2 pr-1 text-right tabular-nums ${o.stalled >= 4 ? 'font-semibold text-stop' : ''}`}>{o.stalled}</td>
            </tr>))}</tbody>
        </table>
      </Panel>
    </Section>
  )
}

export function BudgetPanel({ d, onAsk }: P) {
  return (
    <Section title="Budget and cost efficiency" onAsk={onAsk} ask="Which campaign gives us the most confirmed value per rupee spent?"
      sub={`${inr(d.budget.total_spent_inr)} spent of ${inr(d.budget.total_budget_inr)} budgeted.`}
      info="Budgets are simulated planning assumptions (the dataset has no spend data). Spend accrues evenly over the days each campaign was active in its planned window. Edit budgets in a campaign's workspace.">
      <Panel>
        <div className="mb-3"><AssumptionTag /></div>
        <ul className="space-y-4">
          {d.budget.campaigns.map((b: any) => (
            <li key={b.campaign_id}>
              <div className="mb-1 flex flex-wrap justify-between gap-2 text-sm">
                <span className="font-medium" title={b.basis}>{b.campaign}</span>
                <span className="text-muted">{inr(b.spent_to_date_inr)} of {inr(b.budget_inr)}
                  {b.cost_per_confirmed_inr ? `, ${inr(b.cost_per_confirmed_inr)} per confirmed` : ', no confirmed deals yet'}
                  {b.confirmed_value_per_rupee ? `, ₹${b.confirmed_value_per_rupee} value per ₹1` : ''}</span>
              </div>
              <div className="h-2.5 rounded-full bg-sunken" role="img" aria-label={`${b.campaign}: ${b.budget_used_pct}% of budget used`}>
                <div className="h-2.5 rounded-full bg-series2" style={{ width: `${Math.min(100, b.budget_used_pct ?? 0)}%` }} />
              </div>
            </li>
          ))}
        </ul>
      </Panel>
    </Section>
  )
}

function Bridge({ n, label }: { n: number; label: string }) {
  return (
    <div className="rounded-xl bg-sunken px-3 py-2">
      <p className="font-display text-xl font-semibold tabular-nums">{n}</p>
      <p className="text-[11px] text-muted">{label}</p>
    </div>
  )
}

function Backtest({ pr }: { pr: any }) {
  const bt = pr.backtest
  if (pr.status === 'projecting') {
    return (
      <p className="mt-5 border-t border-line pt-3 text-xs text-muted">
        <span className="font-medium text-ink">Projection: {pr.weighted.confirmed} confirmed at event</span> (run-rate says {pr.run_rate.confirmed}).
        {' '}{pr.weighted.live_deals} of {pr.weighted.open_deals} open deals are still moving at a normal pace. {pr.limitation}
      </p>
    )
  }
  if (!bt?.available) return null
  return (
    <div className="mt-5 border-t border-line pt-3 text-sm">
      <p className="font-medium">Backtest: how well would the projection have predicted the event?</p>
      <div className="mt-2 overflow-x-auto">
        <table className="text-xs">
          <thead className="text-left text-muted"><tr><th className="pr-6 font-medium">Projected on</th><th className="pr-6 text-right font-medium">Confirmed then</th>
            <th className="pr-6 text-right font-medium">Time-aware (used)</th><th className="pr-6 text-right font-medium">Naive win-rate</th><th className="text-right font-medium">Actual at event</th></tr></thead>
          <tbody>{bt.rows.map((r: any) => (
            <tr key={r.made_on} className="border-t border-line"><td className="py-1 pr-6">{r.made_on}</td><td className="py-1 pr-6 text-right">{r.confirmed_then}</td>
              <td className="py-1 pr-6 text-right font-semibold">{r.time_aware}</td><td className="py-1 pr-6 text-right text-muted">{r.naive}</td><td className="py-1 text-right">{bt.actual_at_event}</td></tr>))}</tbody>
        </table>
      </div>
      <p className="mt-2 text-xs text-muted">The naive method assumes every open deal eventually closes and overshoots badly. The time-aware method discounts deals stuck longer than successful deals usually take: accurate from mid-March, low early on because deals not yet created are not modelled.</p>
    </div>
  )
}


const CASH_STATE: Record<string, string> = { no_po: 'No PO yet', po_raised: 'PO raised', invoiced: 'Invoiced', part_paid: 'Part paid', paid: 'Paid', written_off: 'Written off' }

export function DataTag({ simulated }: { simulated?: boolean }) {
  return (
    <span title={simulated ? 'Simulated sample scenario with assumed payment lags. The dataset has no payment data.' : 'Entered by the team in this app. The dataset has no payment data.'}
      className="inline-flex items-center gap-1 rounded-full bg-limit/10 px-2 py-0.5 text-[11px] font-medium text-limit">
      <Info className="h-3 w-3" /> {simulated ? 'Simulated' : 'Team-entered'}
    </span>
  )
}

export function CashPanel({ d, onAsk, onNavigate, onChanged }: P) {
  const c = d.cash
  const [busy, setBusy] = useState(false)
  const sample = async (load: boolean) => {
    setBusy(true)
    try { await (load ? api.loadSampleCollections() : api.clearSampleCollections()) } finally { setBusy(false); onChanged?.() }
  }
  if (!c.tracking) {
    return (
      <Section title="Cash collected" info="Challenge B's goal is cash collected before the festival. The sponsor dataset has no payment data, so cash is tracked from POs, invoices and payments the team records in this app.">
        <Panel>
          <p className="text-sm">No collections are recorded yet, so <span className="font-medium">cash collected is unknown, not zero</span>. Confirmed partnerships are worth {inr(c.confirmed_value_inr)} in reported value.</p>
          <div className="mt-4 flex flex-wrap gap-2">
            <button type="button" onClick={() => onNavigate('#/deals')} className="rounded-full bg-ink px-4 py-2 text-sm font-medium text-paper">Record a PO or payment on the Deals board</button>
            <button type="button" disabled={busy} onClick={() => sample(true)} className="rounded-full px-4 py-2 text-sm text-muted ring-1 ring-line hover:text-ink">{busy ? 'Loading…' : 'Load a simulated sample to explore'}</button>
          </div>
          <p className="mt-3 text-xs text-muted">The sample uses assumed lags (PO 3 to 15 days after signing, invoice 2 days later, payment 10 to 40 days after the invoice) and is labelled Simulated everywhere. Remove it here at any time.</p>
        </Panel>
      </Section>
    )
  }
  const steps = [
    { label: 'Confirmed', count: c.deals.length },
    { label: 'PO raised', count: c.deals.filter((x: any) => x.state !== 'no_po').length },
    { label: 'Invoiced', count: c.deals.filter((x: any) => ['invoiced', 'part_paid', 'paid'].includes(x.state)).length },
    { label: 'Any payment', count: c.deals.filter((x: any) => ['part_paid', 'paid'].includes(x.state)).length },
    { label: 'Fully paid', count: c.deals.filter((x: any) => x.state === 'paid').length },
  ].map((s, i, a) => ({ ...s, conversion_pct: i ? (a[i - 1].count ? Math.round((1000 * s.count) / a[i - 1].count) / 10 : null) : null }))
  const late = [...c.no_po_over_7d, ...c.deals.filter((x: any) => x.overdue)]
  return (
    <Section title="Cash collected" onAsk={onAsk} ask="How much sponsorship cash have we collected, and which deals are holding it up?"
      sub={`${inr(c.collected_inr)} collected of ${inr(c.confirmed_value_inr)} confirmed (${c.collection_rate_pct}%). ${inr(c.outstanding_invoiced_inr)} invoiced and unpaid.`}
      info="Collected = payments recorded in this app. The deck's early-cash rule: at least 70% of signed deals should have a PO within 7 days (scale); 40 to 70% change; under 40% by week 8 stop.">
      <Panel>
        <div className="mb-4 flex flex-wrap items-center gap-2 text-sm">
          <DataTag simulated={c.simulated} />
          {c.po_within_7d_pct != null && <span>PO within 7 days: <span className="font-semibold">{c.po_within_7d_pct}%</span> of signed deals{c.median_days_to_po != null ? `, median ${c.median_days_to_po} days to PO` : ''}</span>}
          {c.early_cash_rule && <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${c.early_cash_rule === 'scale' ? 'bg-scale/10 text-scale' : c.early_cash_rule === 'change' ? 'bg-change/10 text-change' : 'bg-stop/10 text-stop'}`}>Early-cash rule: {c.early_cash_rule}</span>}
          {c.simulated && <button type="button" disabled={busy} onClick={() => sample(false)} className="ml-auto text-xs text-muted underline decoration-dotted hover:text-ink">Remove simulated sample</button>}
        </div>
        <div className="grid gap-8 lg:grid-cols-2">
          <FunnelSteps title="From signature to cash (deals)" steps={steps} color="var(--color-series1)" />
          <figure>
            <figcaption className="mb-2 text-sm font-medium">Cash collected over time (cumulative)</figcaption>
            <div className="h-48">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={c.curve.map((p: any) => ({ ...p, label: p.as_of.slice(5) }))} margin={{ top: 8, right: 12, left: 0 }}>
                  <CartesianGrid stroke="var(--color-line)" vertical={false} />
                  <XAxis dataKey="label" tick={{ fontSize: 11, fill: 'var(--color-muted)' }} tickLine={false} />
                  <YAxis tick={{ fontSize: 11, fill: 'var(--color-muted)' }} width={56} tickFormatter={(v: number) => inr(v)} tickLine={false} axisLine={false} />
                  <Tooltip formatter={(v: number) => inr(v)} contentStyle={{ background: 'var(--color-surface)', border: '1px solid var(--color-line)', borderRadius: 12, fontSize: 12 }} />
                  <Line dataKey="collected_inr" name="Collected" stroke="var(--color-series2)" strokeWidth={2.5} dot={false} isAnimationActive={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          </figure>
        </div>
        {late.length > 0 && (
          <div className="mt-5 max-h-64 overflow-auto">
            <table className="w-full text-xs">
              <thead className="sticky top-0 bg-surface text-left text-muted"><tr><th className="py-1 font-medium">Needs chasing</th><th className="py-1 font-medium">State</th><th className="py-1 text-right font-medium">Unpaid</th><th className="py-1 pl-3 font-medium">Owner</th></tr></thead>
              <tbody>{late.map((x: any) => (
                <tr key={x.opportunity_id + x.state} className="border-t border-line"><td className="py-1.5">{x.brand}</td>
                  <td className="py-1.5 text-stop">{x.state === 'no_po' ? `No PO, ${x.days_since_confirmed} days since signing` : `Overdue since ${x.due_date}`}</td>
                  <td className="py-1.5 text-right tabular-nums">{inr(x.confirmed_value_inr - x.collected_inr)}</td><td className="py-1.5 pl-3">{x.owner}</td></tr>))}</tbody>
            </table>
          </div>
        )}
        <button type="button" onClick={() => onNavigate('#/deals')} className="mt-3 inline-flex items-center gap-1 text-sm text-muted hover:text-ink">Record POs and payments on the Deals board <ArrowUpRight className="h-3.5 w-3.5" /></button>
      </Panel>
    </Section>
  )
}

export { CASH_STATE }
