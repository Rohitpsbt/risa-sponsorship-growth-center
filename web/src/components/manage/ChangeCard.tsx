import { useState } from 'react'
import { CheckCircle2, Gavel, Handshake } from 'lucide-react'
import { api, inr, type Proposal } from '../../lib/api'
import { STAGE_LABEL } from './ui'

/** A chatbot-proposed campaign or deal change. Nothing is written until the user clicks Confirm. */
export default function ChangeCard({ proposal: p, messageId, index, asOf, actor, onChange }: {
  proposal: Proposal; messageId?: number; index: number; asOf: string; actor?: string; onChange: (p: Proposal) => void
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const deal = p.type === 'deal_update'
  const summary = deal
    ? p.stage
      ? `Move ${p.brand}: ${STAGE_LABEL[p.current_stage] ?? p.current_stage} → ${STAGE_LABEL[p.stage]}${p.stage === 'partner_confirmed' && p.confirmed_value ? ` at ${inr(p.confirmed_value)}` : ''}${p.reason ? ` (${p.reason})` : ''}`
      : `Update ${p.brand}: ${[p.proposed_value != null && `proposed value ${inr(p.proposed_value)}`, p.owner_name && `owner ${p.owner_name}`].filter(Boolean).join(', ')}`
    : p.decision
      ? `Record a ${p.decision.toUpperCase()} decision on ${p.campaign}${p.decision === 'stop' ? ' (the campaign will be stopped)' : ''}${p.budget_inr ? `, budget ${inr(p.budget_inr)}` : ''}`
      : `Change ${p.campaign}: ${['status', 'owner_name', 'planned_start_at', 'planned_end_at', 'goal_confirmed', 'goal_qualified', 'budget_inr']
          .filter(k => p[k] != null && p[k] !== '').map(k => `${k.replace(/_/g, ' ')} ${k === 'budget_inr' ? inr(p[k]) : p[k]}`).join(', ')}`

  if (p.status === 'confirmed') return <p className="flex items-center gap-2 rounded-2xl bg-surface px-4 py-3 text-sm ring-1 ring-line"><CheckCircle2 className="h-4 w-4 text-grounded" />Done: {summary}</p>
  if (p.status === 'dismissed') return <p className="text-sm text-muted">Dismissed: {summary}</p>
  const confirm = async () => {
    if (messageId === undefined) return
    setBusy(true); setError('')
    try { await api.executeProposal(messageId, index, { as_of: asOf, actor }); onChange({ ...p, status: 'confirmed' }) }
    catch (e) { setError((e as Error).message) } finally { setBusy(false) }
  }
  const Icon = deal ? Handshake : Gavel
  return (
    <div className="rounded-2xl border-2 border-marigold/60 bg-surface p-4">
      <p className="flex items-center gap-2 text-sm font-medium"><Icon className="h-4 w-4 text-marigold" /> Suggested change. Nothing changes until you confirm.</p>
      <p className="mt-2 text-[15px]">{summary}</p>
      {p.rationale && <p className="mt-1 text-sm text-muted"><span className="font-medium text-ink">Why: </span>{p.rationale}</p>}
      <p className="mt-1 text-xs text-muted">Effective {asOf}. It will be logged in the change history{actor ? ` as ${actor}` : ''}.</p>
      {error && <p className="mt-2 text-sm text-stop">{error}</p>}
      <div className="mt-3 flex gap-2">
        <button type="button" disabled={busy} onClick={confirm} className="rounded-full bg-ink px-4 py-2 text-sm font-medium text-paper disabled:opacity-50">{busy ? 'Applying…' : 'Confirm change'}</button>
        <button type="button" onClick={async () => { if (messageId !== undefined) await api.dismissProposal(messageId, index).catch(() => {}); onChange({ ...p, status: 'dismissed' }) }}
          className="rounded-full px-4 py-2 text-sm text-muted hover:bg-sunken">Dismiss</button>
      </div>
    </div>
  )
}
