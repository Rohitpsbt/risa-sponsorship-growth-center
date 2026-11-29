import { useEffect, useMemo, useRef, useState } from 'react'
import { ArrowUpRight, ChevronDown, LayoutGrid, ListChecks, Plus, Rows3, Search, X } from 'lucide-react'
import { api, inr, type Deal, type Task } from '../lib/api'
import { Avatar, TaskCard } from '../components/actions'
import ProposalCard from '../components/ProposalCard'
import { field, ghostBtn, Modal, OPEN_STAGES, primaryBtn, STAGE_LABEL, useToast } from '../components/manage/ui'
import { CASH_STATE } from './panels'

type Pending = { deal: Deal; stage: string } | null

export default function Deals({ asOf, owner, owners, dataVersion, refreshKey, onAsk, onChanged }: {
  asOf: string; owner: string; owners: string[]; dataVersion: string; refreshKey: number
  onAsk: (q: string) => void; onChanged: () => void
}) {
  const [d, setD] = useState<any>(null)
  const [err, setErr] = useState('')
  const [view, setView] = useState<'board' | 'table'>('board')
  const [q, setQ] = useState('')
  const [campaign, setCampaign] = useState('')
  const [stalledOnly, setStalledOnly] = useState(false)
  const [showClosed, setShowClosed] = useState(false)
  const [pending, setPending] = useState<Pending>(null)
  const [drawer, setDrawer] = useState<string | null>(null)
  const [creating, setCreating] = useState(false)
  const [dragOver, setDragOver] = useState<string | null>(null)
  const [cashFor, setCashFor] = useState<Deal | null>(null)
  const toast = useToast()
  const seq = useRef(0)

  const load = () => {
    const my = ++seq.current
    return api.deals(asOf, owner).then(nd => { if (my === seq.current) { setD(nd); setErr('') } })
      .catch(e => { if (my === seq.current) setErr(String(e.message || e)) })
  }
  useEffect(() => { load() }, [asOf, owner, dataVersion, refreshKey]) // eslint-disable-line react-hooks/exhaustive-deps

  const deals: Deal[] = useMemo(() => (d?.deals ?? []).filter((x: Deal) =>
    (!q || x.brand.toLowerCase().includes(q.toLowerCase())) && (!campaign || x.campaign_id === campaign) && (!stalledOnly || x.stalled)), [d, q, campaign, stalledOnly])
  const campaigns = useMemo(() => [...new Map((d?.deals ?? []).map((x: Deal) => [x.campaign_id, x.originating_campaign])).entries()]
    .filter(([id]) => id) as [string, string][], [d])

  const move = async (deal: Deal, stage: string, extra: { confirmed_value?: number; reason?: string } = {}) => {
    try {
      await api.moveDeal(deal.opportunity_id, { stage, effective_date: asOf, actor: owner || undefined, ...extra })
      toast.show({ text: `${deal.brand} moved to ${STAGE_LABEL[stage]}`, action: { label: 'Undo', run: async () => {
        try { await api.undoDeal(deal.opportunity_id); toast.show({ text: `${deal.brand} moved back to ${STAGE_LABEL[deal.stage]}` }) }
        catch (e) { toast.show({ text: (e as Error).message, tone: 'error' }) }
        load(); onChanged()
      } } })
      setPending(null); load(); onChanged()
    } catch (e) { toast.show({ text: (e as Error).message, tone: 'error' }) }
  }
  /** Stages that need extra input open a small dialog; the rest move in one click. */
  const requestMove = (deal: Deal, stage: string) => {
    if (stage === deal.stage) return
    if (['partner_confirmed', 'lost', 'withdrawn'].includes(stage)) setPending({ deal, stage })
    else move(deal, stage)
  }

  if (err) return <p className="p-8 text-sm text-warn">Deals could not load ({err}). Check that the API server is running, then refresh.</p>
  if (!d) return <p className="p-8 text-sm text-muted">Loading deals…</p>

  const closed = deals.filter(x => ['lost', 'withdrawn'].includes(x.stage))
  const cols = [...OPEN_STAGES, 'partner_confirmed']
  return (
    <div className="mx-auto w-full max-w-7xl px-4 pb-12 pt-2 sm:px-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="font-display text-3xl font-bold tracking-tight">Deals</h1>
          <p className="mt-1 text-sm text-muted">Move a deal with its menu or by dragging. Changes take effect on {asOf}
            {owner ? `; showing ${owner}'s deals` : ''}.</p>
        </div>
        <button type="button" onClick={() => setCreating(true)} className={`inline-flex items-center gap-1.5 ${primaryBtn}`}><Plus className="h-4 w-4" /> New deal</button>
      </div>

      <div data-tour="deal-tools" className="mt-4 flex flex-wrap items-center gap-2">
        <label className="relative">
          <span className="sr-only">Search brands</span>
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-muted" />
          <input value={q} onChange={e => setQ(e.target.value)} placeholder="Search brand" className="w-48 rounded-full bg-surface py-2 pl-9 pr-3 text-sm ring-1 ring-line" />
        </label>
        <select value={campaign} onChange={e => setCampaign(e.target.value)} aria-label="Filter by campaign" className="rounded-full bg-surface px-3 py-2 text-sm ring-1 ring-line">
          <option value="">All campaigns</option>{campaigns.map(([id, n]) => <option key={id} value={id}>{n}</option>)}
        </select>
        <label className="inline-flex items-center gap-2 rounded-full bg-surface px-3 py-2 text-sm ring-1 ring-line">
          <input type="checkbox" checked={stalledOnly} onChange={e => setStalledOnly(e.target.checked)} /> Stalled only
        </label>
        <div className="ml-auto flex rounded-full bg-surface p-1 ring-1 ring-line" role="group" aria-label="View">
          {([['board', LayoutGrid, 'Board'], ['table', Rows3, 'Table']] as const).map(([v, Icon, l]) => (
            <button key={v} type="button" onClick={() => setView(v)} aria-pressed={view === v}
              className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-sm ${view === v ? 'bg-ink text-paper' : 'text-muted'}`}><Icon className="h-3.5 w-3.5" />{l}</button>
          ))}
        </div>
      </div>

      {view === 'board' ? (
        <>
          <div data-tour="deal-board" className="mt-5 grid gap-3 md:grid-cols-3 xl:grid-cols-5">
            {cols.map(stage => {
              const items = deals.filter(x => x.stage === stage).sort((a, b) => Number(b.stalled) - Number(a.stalled) || b.days_in_stage - a.days_in_stage)
              const total = items.reduce((s, x) => s + (stage === 'partner_confirmed' ? x.confirmed_value_inr : x.proposed_value_inr), 0)
              return (
                <section key={stage} aria-label={STAGE_LABEL[stage]}
                  onDragOver={e => { e.preventDefault(); setDragOver(stage) }} onDragLeave={() => setDragOver(null)}
                  onDrop={e => { e.preventDefault(); setDragOver(null); const deal = deals.find(x => x.opportunity_id === e.dataTransfer.getData('text/plain')); if (deal) requestMove(deal, stage) }}
                  className={`rounded-2xl p-2.5 transition-colors ${dragOver === stage ? 'bg-marigold-soft ring-2 ring-marigold' : 'bg-sunken/50'}`}>
                  <div className="mb-2 flex items-baseline justify-between px-1">
                    <p className="text-sm font-medium">{STAGE_LABEL[stage]} <span className="text-muted">{items.length}</span></p>
                    <p className="text-xs text-muted">{inr(total)}</p>
                  </div>
                  <div className="space-y-2">
                    {items.map(x => <DealCard key={x.opportunity_id} deal={x} stages={d.stages} onMove={s => requestMove(x, s)} onOpen={() => setDrawer(x.opportunity_id)} onCash={() => setCashFor(x)} />)}
                    {items.length === 0 && <p className="px-1 py-3 text-xs text-muted">No deals here.</p>}
                  </div>
                </section>
              )
            })}
          </div>
          {closed.length > 0 && (
            <div className="mt-4">
              <button type="button" onClick={() => setShowClosed(s => !s)} className="inline-flex items-center gap-1 text-sm text-muted hover:text-ink" aria-expanded={showClosed}>
                <ChevronDown className={`h-4 w-4 transition-transform ${showClosed ? 'rotate-180' : ''}`} /> Closed: {closed.length} lost or withdrawn
              </button>
              {showClosed && <div className="mt-2 grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
                {closed.map(x => <DealCard key={x.opportunity_id} deal={x} stages={d.stages} onMove={s => requestMove(x, s)} onOpen={() => setDrawer(x.opportunity_id)} />)}</div>}
            </div>
          )}
        </>
      ) : <DealTable deals={deals} onOpen={setDrawer} />}

      {pending && <MoveDialog p={pending} reasons={d.lost_reasons} onCancel={() => setPending(null)} onConfirm={extra => move(pending.deal, pending.stage, extra)} />}
      {drawer && <DealDrawer id={drawer} deal={(d.deals as Deal[]).find(x => x.opportunity_id === drawer)} asOf={asOf} owner={owner} owners={owners}
        stages={d.stages} dataVersion={dataVersion} onMove={s => { const deal = (d.deals as Deal[]).find(x => x.opportunity_id === drawer); if (deal) requestMove(deal, s) }}
        onClose={() => setDrawer(null)} onAsk={onAsk} onChanged={() => { load(); onChanged() }} toast={toast.show} />}
      {cashFor && <CashDialog deal={cashFor} asOf={asOf} owner={owner} onClose={() => setCashFor(null)}
        onSaved={msg => { setCashFor(null); toast.show({ text: msg }); load(); onChanged() }} />}
      {creating && <NewDeal asOf={asOf} owner={owner} campaigns={campaigns} onClose={() => setCreating(false)}
        onCreated={(name) => { setCreating(false); toast.show({ text: `${name} added to Prospecting` }); load(); onChanged() }} />}
      {toast.node}
    </div>
  )
}

function CashChip({ cash }: { cash?: Deal['cash'] }) {
  if (!cash || cash.state === 'untracked') return null
  const cls = cash.state === 'paid' ? 'bg-scale/10 text-scale' : cash.overdue || cash.state === 'no_po' ? 'bg-stop/10 text-stop' : 'bg-change/10 text-change'
  return <span className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${cls}`} title={cash.simulated ? 'Simulated sample' : 'Team-entered'}>
    {cash.overdue ? 'Invoice overdue' : CASH_STATE[cash.state] ?? cash.state}</span>
}

function DealCard({ deal, stages, onMove, onOpen, onCash }: { deal: Deal; stages: string[]; onMove: (s: string) => void; onOpen: () => void; onCash?: () => void }) {
  const [menu, setMenu] = useState(false)
  const value = deal.stage === 'partner_confirmed' ? deal.confirmed_value_inr : deal.proposed_value_inr
  return (
    <article draggable onDragStart={e => e.dataTransfer.setData('text/plain', deal.opportunity_id)}
      className={`relative cursor-grab rounded-xl bg-surface p-3 ring-1 active:cursor-grabbing ${deal.stalled ? 'ring-stop/40' : 'ring-line'}`}>
      <button type="button" onClick={onOpen} className="block w-full text-left">
        <p className="text-sm font-medium leading-snug hover:underline">{deal.brand}</p>
        <p className="mt-0.5 truncate text-xs text-muted">{deal.originating_campaign}</p>
      </button>
      <div className="mt-2 flex items-center gap-2 text-xs">
        <span className="font-medium tabular-nums">{inr(value)}</span>
        <span className={`tabular-nums ${deal.stalled ? 'font-semibold text-stop' : 'text-muted'}`} title="Days in current stage">{deal.days_in_stage}d</span>
        {deal.open_tasks > 0 && <span className="inline-flex items-center gap-0.5 text-muted" title={`${deal.open_tasks} open task(s)`}><ListChecks className="h-3 w-3" />{deal.open_tasks}</span>}
        <span className="ml-auto"><Avatar name={deal.owner} /></span>
      </div>
      {deal.stage === 'partner_confirmed' && (
        <div className="mt-2 flex items-center justify-between gap-2">
          <CashChip cash={deal.cash} />
          {onCash && deal.cash?.state !== 'paid' && deal.cash?.state !== 'written_off' &&
            <button type="button" onClick={onCash} className="ml-auto text-[11px] font-medium text-ink underline decoration-dotted">Record PO / payment</button>}
        </div>
      )}
      <button type="button" onClick={() => setMenu(m => !m)} aria-haspopup="menu" aria-expanded={menu}
        className="mt-2 w-full rounded-lg bg-sunken/70 px-2 py-1 text-left text-xs text-muted hover:text-ink">Move to…</button>
      {menu && (
        <div role="menu" className="absolute left-2 right-2 top-full z-20 mt-1 rounded-xl bg-surface p-1 text-sm shadow-lg ring-1 ring-line"
          onKeyDown={e => { if (e.key === 'Escape') setMenu(false) }}>
          {stages.filter(s => s !== deal.stage).map(s => (
            <button key={s} role="menuitem" type="button" onClick={() => { setMenu(false); onMove(s) }}
              className="block w-full rounded-lg px-3 py-1.5 text-left hover:bg-sunken">{STAGE_LABEL[s]}</button>
          ))}
        </div>
      )}
    </article>
  )
}

function MoveDialog({ p, reasons, onCancel, onConfirm }: { p: NonNullable<Pending>; reasons: string[]; onCancel: () => void
  onConfirm: (extra: { confirmed_value?: number; reason?: string }) => void }) {
  const [value, setValue] = useState(p.deal.proposed_value_inr)
  const [reason, setReason] = useState(reasons[0])
  const [other, setOther] = useState('')
  const confirmed = p.stage === 'partner_confirmed'
  return (
    <Modal title={confirmed ? `Confirm ${p.deal.brand}` : `Mark ${p.deal.brand} as ${STAGE_LABEL[p.stage].toLowerCase()}`} onClose={onCancel}>
      {confirmed ? (
        <label className="block text-sm">Confirmed partnership value (₹)
          <input type="number" min={0} step={5000} value={value} onChange={e => setValue(+e.target.value)} className={`mt-1 ${field}`} autoFocus />
          <span className="mt-1 block text-xs text-muted">Proposed was {inr(p.deal.proposed_value_inr)}. This is the reported value, not cash received.</span>
        </label>
      ) : (
        <div className="space-y-2 text-sm">
          <label className="block">Reason
            <select value={reason} onChange={e => setReason(e.target.value)} className={`mt-1 ${field}`}>{reasons.map(r => <option key={r}>{r}</option>)}</select>
          </label>
          {reason === 'other' && <input value={other} onChange={e => setOther(e.target.value)} placeholder="What happened?" className={field} autoFocus />}
        </div>
      )}
      <div className="mt-5 flex justify-end gap-2">
        <button type="button" onClick={onCancel} className={ghostBtn}>Cancel</button>
        <button type="button" className={primaryBtn} disabled={!confirmed && reason === 'other' && !other.trim()}
          onClick={() => onConfirm(confirmed ? { confirmed_value: value } : { reason: reason === 'other' ? other.trim() : reason })}>
          {confirmed ? 'Confirm partnership' : `Mark ${STAGE_LABEL[p.stage].toLowerCase()}`}</button>
      </div>
    </Modal>
  )
}

function DealTable({ deals, onOpen }: { deals: Deal[]; onOpen: (id: string) => void }) {
  const [sort, setSort] = useState<'days' | 'value' | 'brand'>('days')
  const rows = [...deals].sort((a, b) => sort === 'days' ? b.days_in_stage - a.days_in_stage : sort === 'value' ? b.proposed_value_inr - a.proposed_value_inr : a.brand.localeCompare(b.brand))
  const H = ({ k, children, right }: { k: typeof sort; children: React.ReactNode; right?: boolean }) => (
    <th className={`px-3 py-2.5 font-medium ${right ? 'text-right' : ''}`}><button type="button" onClick={() => setSort(k)} className={sort === k ? 'text-ink' : ''} aria-pressed={sort === k}>{children}</button></th>)
  return (
    <div className="mt-5 overflow-x-auto rounded-2xl bg-surface ring-1 ring-line">
      <table className="w-full min-w-[760px] text-sm [&_td]:whitespace-nowrap">
        <thead className="text-left text-xs text-muted"><tr className="border-b border-line"><H k="brand">Brand</H><th className="px-3 font-medium">Stage</th>
          <th className="px-3 font-medium">Campaign</th><th className="px-3 font-medium">Owner</th><H k="value" right>Proposed</H><H k="days" right>Days in stage</H></tr></thead>
        <tbody>{rows.map(x => (
          <tr key={x.opportunity_id} onClick={() => onOpen(x.opportunity_id)} className="cursor-pointer border-b border-line last:border-0 hover:bg-sunken/60">
            <td className="px-3 py-2.5 font-medium">{x.brand}</td><td className="px-3">{STAGE_LABEL[x.stage]}</td><td className="px-3 text-muted">{x.originating_campaign}</td>
            <td className="px-3">{x.owner}</td><td className="px-3 text-right tabular-nums">{inr(x.proposed_value_inr)}</td>
            <td className={`px-3 text-right tabular-nums ${x.stalled ? 'font-semibold text-stop' : ''}`}>{x.days_in_stage}</td></tr>))}</tbody>
      </table>
    </div>
  )
}

function DealDrawer({ id, deal, asOf, owner, owners, stages, dataVersion, onMove, onClose, onAsk, onChanged, toast }: {
  id: string; deal?: Deal; asOf: string; owner: string; owners: string[]; stages: string[]; dataVersion: string
  onMove: (s: string) => void; onClose: () => void; onAsk: (q: string) => void; onChanged: () => void
  toast: (t: { text: string; tone?: 'ok' | 'error' }) => void
}) {
  const [tl, setTl] = useState<any>(null)
  const [tasks, setTasks] = useState<Task[]>([])
  const [value, setValue] = useState<number | ''>(deal?.proposed_value_inr ?? '')
  const [adding, setAdding] = useState(false)
  useEffect(() => {
    api.dealTimeline(id).then(setTl).catch(() => {})
    api.actions(asOf, '').then(a => setTasks(a.tasks.filter((t: Task) => (t.entity_ids || []).includes(id) || (t.linked_entity || '').includes(id)))).catch(() => {})
  }, [id, asOf, dataVersion])
  useEffect(() => { setValue(deal?.proposed_value_inr ?? '') }, [deal?.proposed_value_inr])
  const save = async (f: { proposed_value?: number; owner_name?: string }) => {
    try { await api.patchDeal(id, { effective_date: asOf, actor: owner || undefined, ...f }); toast({ text: 'Deal updated' }); onChanged() }
    catch (e) { toast({ text: (e as Error).message, tone: 'error' }) }
  }
  const items = (tl?.items ?? []).filter((i: any) => i.at.slice(0, 10) <= asOf)
  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-black/20" onClick={onClose}>
      <aside className="h-full w-full max-w-lg overflow-y-auto bg-paper p-5 shadow-xl" onClick={e => e.stopPropagation()} aria-label="Deal detail">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 className="font-display text-2xl font-semibold">{deal?.brand ?? tl?.brand ?? 'Deal'}</h2>
            {deal && <p className="mt-1 text-sm text-muted">{STAGE_LABEL[deal.stage]} for {deal.days_in_stage} days, from {deal.originating_campaign}</p>}
          </div>
          <button type="button" onClick={onClose} aria-label="Close deal" className="rounded-full p-1.5 hover:bg-sunken"><X className="h-4 w-4" /></button>
        </div>

        {deal && (
          <div className="mt-4 grid grid-cols-2 gap-3 rounded-2xl bg-surface p-4 ring-1 ring-line text-sm">
            <label className="text-xs text-muted">Stage
              <select value={deal.stage} onChange={e => onMove(e.target.value)} className={`mt-1 ${field}`}>{stages.map(s => <option key={s} value={s}>{STAGE_LABEL[s]}</option>)}</select>
            </label>
            <label className="text-xs text-muted">Owner
              <select value={deal.owner} onChange={e => save({ owner_name: e.target.value })} className={`mt-1 ${field}`}>{owners.map(o => <option key={o}>{o}</option>)}</select>
            </label>
            <label className="col-span-2 text-xs text-muted">Proposed value (₹)
              <div className="mt-1 flex gap-2">
                <input type="number" min={0} step={5000} value={value} onChange={e => setValue(e.target.value === '' ? '' : +e.target.value)} className={field} />
                <button type="button" disabled={value === '' || value === deal.proposed_value_inr} onClick={() => save({ proposed_value: Number(value) })} className={primaryBtn}>Save</button>
              </div>
            </label>
            <p className="col-span-2 text-[11px] text-muted">Edits are saved as a new version effective {asOf}; the history below is kept.</p>
          </div>
        )}

        <div className="mt-4 flex flex-wrap gap-2">
          <button type="button" onClick={() => setAdding(a => !a)} className="rounded-full bg-ink px-3 py-1.5 text-xs font-medium text-paper">Add task</button>
          <button type="button" onClick={() => onAsk(`What's the situation with the ${deal?.brand} deal and what should we do next?`)}
            className="inline-flex items-center gap-1 rounded-full px-3 py-1.5 text-xs text-muted ring-1 ring-line hover:text-ink">Ask GOD mode <ArrowUpRight className="h-3 w-3" /></button>
        </div>
        {adding && deal && <div className="mt-3"><ProposalCard proposal={{ title: `Follow up with ${deal.brand}`, owner_name: deal.owner, due_date: asOf, linked_entity: id, status: 'pending' }}
          index={0} owners={owners} onChange={p => { if (p.status !== 'pending') { setAdding(false); onChanged() } }} /></div>}
        {tasks.length > 0 && <div className="mt-4 space-y-2"><p className="text-sm font-medium">Tasks</p>{tasks.map(t => <TaskCard key={t.task_id} t={t} owners={owners} onChange={onChanged} />)}</div>}

        <p className="mb-2 mt-6 text-sm font-medium">History</p>
        <ol className="space-y-3 border-l-2 border-line pl-4">
          {[...items].reverse().map((i: any, n: number) => (
            <li key={n} className="relative text-sm">
              <span className={`absolute -left-[23px] top-1.5 h-2.5 w-2.5 rounded-full ${i.type === 'stage' ? 'bg-series1' : i.type === 'qualification' ? 'bg-series2' : i.type === 'cash' ? 'bg-scale' : 'bg-line'}`} />
              <p className="text-xs text-muted">{i.at.slice(0, 10)}{i.by_app ? ', edited in the app' : ''}</p>
              {i.type === 'stage' && <p><span className="font-medium">{STAGE_LABEL[i.stage]}</span>, {inr(i.stage === 'partner_confirmed' ? i.confirmed : i.value)}{i.note ? `: ${i.note}` : ''}</p>}
              {i.type === 'outreach' && <p className="text-muted">{i.event.replace('_', ' ')} ({i.outcome}) with {i.contact}, {i.campaign}</p>}
              {i.type === 'qualification' && <p className="text-muted">Brand {i.status}: {i.reason}</p>}
              {i.type === 'cash' && <p><span className="font-medium">{i.status === 'po_raised' ? 'PO raised' : i.status === 'invoiced' ? `Invoiced ${inr(i.amount)}${i.due ? `, due ${i.due}` : ''}` : i.status === 'paid' ? `Paid ${inr(i.amount)}` : 'Written off'}</span>
                <span className="text-muted">{i.simulated ? ' (simulated)' : ' (team-entered)'}</span></p>}
            </li>
          ))}
        </ol>
      </aside>
    </div>
  )
}

function NewDeal({ asOf, owner, campaigns, onClose, onCreated }: { asOf: string; owner: string; campaigns: [string, string][]
  onClose: () => void; onCreated: (name: string) => void }) {
  const [q, setQ] = useState('')
  const [results, setResults] = useState<any[]>([])
  const [brand, setBrand] = useState<any>(null)
  const [campaign, setCampaign] = useState(campaigns[0]?.[0] ?? '')
  const [value, setValue] = useState(50000)
  const [support, setSupport] = useState('cash')
  const [error, setError] = useState('')
  useEffect(() => { const t = setTimeout(() => api.brands(q).then(setResults).catch(() => {}), 200); return () => clearTimeout(t) }, [q])
  const create = async () => {
    setError('')
    try { const r = await api.createDeal({ brand_id: brand.brand_id, campaign_id: campaign, proposed_value: value, effective_date: asOf, support_type: support, actor: owner || undefined }); onCreated(r.name) }
    catch (e) { setError((e as Error).message) }
  }
  return (
    <Modal title="New deal" onClose={onClose}>
      <div className="space-y-3 text-sm">
        {brand ? (
          <p className="flex items-center justify-between rounded-lg bg-sunken px-3 py-2"><span><span className="font-medium">{brand.brand_name}</span> <span className="text-muted">{brand.industry}</span></span>
            <button type="button" onClick={() => setBrand(null)} className="text-xs text-muted hover:text-ink">Change</button></p>
        ) : (
          <label className="block">Brand
            <input value={q} onChange={e => setQ(e.target.value)} placeholder="Search brands" className={`mt-1 ${field}`} autoFocus />
            <ul className="mt-1 max-h-40 overflow-y-auto rounded-lg ring-1 ring-line">{results.map(b => (
              <li key={b.brand_id}><button type="button" onClick={() => setBrand(b)} className="w-full px-3 py-1.5 text-left hover:bg-sunken">{b.brand_name} <span className="text-muted">{b.industry}</span></button></li>))}</ul>
          </label>
        )}
        <label className="block">Source campaign
          <select value={campaign} onChange={e => setCampaign(e.target.value)} className={`mt-1 ${field}`}>{campaigns.map(([id, n]) => <option key={id} value={id}>{n}</option>)}</select>
        </label>
        <div className="grid grid-cols-2 gap-3">
          <label className="block">Proposed value (₹)<input type="number" min={0} step={5000} value={value} onChange={e => setValue(+e.target.value)} className={`mt-1 ${field}`} /></label>
          <label className="block">Support type<select value={support} onChange={e => setSupport(e.target.value)} className={`mt-1 ${field}`}><option value="cash">Cash</option><option value="in_kind">In kind</option></select></label>
        </div>
        <p className="text-xs text-muted">The deal starts in Prospecting, effective {asOf}.</p>
        {error && <p className="text-sm text-stop">{error}</p>}
      </div>
      <div className="mt-5 flex justify-end gap-2">
        <button type="button" onClick={onClose} className={ghostBtn}>Cancel</button>
        <button type="button" disabled={!brand || !campaign} onClick={create} className={primaryBtn}>Add deal</button>
      </div>
    </Modal>
  )
}


function CashDialog({ deal, asOf, owner, onClose, onSaved }: { deal: Deal; asOf: string; owner: string; onClose: () => void; onSaved: (msg: string) => void }) {
  const next = !deal.cash || ['untracked', 'no_po'].includes(deal.cash.state) ? 'po_raised' : deal.cash.state === 'po_raised' ? 'invoiced' : 'paid'
  const [status, setStatus] = useState(next)
  const [date, setDate] = useState(asOf)
  const remaining = deal.confirmed_value_inr - (deal.cash?.collected_inr ?? 0)
  const [amount, setAmount] = useState<number>(remaining)
  const due = new Date(asOf); due.setDate(due.getDate() + 30)
  const [dueDate, setDueDate] = useState(due.toISOString().slice(0, 10))
  const [error, setError] = useState('')
  const save = async () => {
    setError('')
    try {
      await api.recordCollection(deal.opportunity_id, { status, event_date: date, amount_inr: ['invoiced', 'paid'].includes(status) ? amount : undefined,
        due_date: status === 'invoiced' ? dueDate : undefined, actor: owner || undefined })
      onSaved(`${deal.brand}: ${status === 'po_raised' ? 'PO recorded' : status === 'invoiced' ? `invoice of ${inr(amount)} recorded` : status === 'paid' ? `${inr(amount)} payment recorded` : 'written off'}`)
    } catch (e) { setError((e as Error).message) }
  }
  return (
    <Modal title={`Cash for ${deal.brand}`} onClose={onClose}>
      <p className="text-sm text-muted">Confirmed value {inr(deal.confirmed_value_inr)}{deal.cash?.collected_inr ? `, ${inr(deal.cash.collected_inr)} collected so far` : ''}. Recorded entries are labelled team-entered; the dataset has no payment data.</p>
      <div className="mt-4 grid grid-cols-2 gap-3 text-sm">
        <label className="col-span-2">What happened
          <select value={status} onChange={e => setStatus(e.target.value)} className={`mt-1 ${field}`}>
            <option value="po_raised">Sponsor raised a PO</option><option value="invoiced">We sent an invoice</option>
            <option value="paid">Payment received</option><option value="written_off">Write off (will not be paid)</option>
          </select></label>
        <label>Date<input type="date" value={date} onChange={e => setDate(e.target.value)} className={`mt-1 ${field}`} /></label>
        {['invoiced', 'paid'].includes(status) && <label>Amount (₹)<input type="number" min={0} step={5000} value={amount} onChange={e => setAmount(+e.target.value)} className={`mt-1 ${field}`} /></label>}
        {status === 'invoiced' && <label>Due date<input type="date" value={dueDate} onChange={e => setDueDate(e.target.value)} className={`mt-1 ${field}`} /></label>}
      </div>
      {error && <p className="mt-3 text-sm text-stop">{error}</p>}
      <div className="mt-5 flex justify-end gap-2">
        <button type="button" onClick={onClose} className={ghostBtn}>Cancel</button>
        <button type="button" onClick={save} className={primaryBtn}>Save</button>
      </div>
    </Modal>
  )
}
