import { useState } from 'react'
import { CheckCircle2, ListPlus } from 'lucide-react'
import { api, type Proposal } from '../lib/api'

export default function ProposalCard({ proposal, messageId, index, owners, onChange, onSubmit }: {
  proposal: Proposal; messageId?: number; index: number; owners: string[]
  onChange: (p: Proposal) => void
  /** Optional custom save (e.g. accepting a suggestion with edits). Defaults to creating a task. */
  onSubmit?: (draft: Proposal) => Promise<void>
}) {
  const [draft, setDraft] = useState(proposal)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  if (proposal.status === 'confirmed') {
    return (
      <div className="flex items-center gap-2 rounded-2xl border border-line bg-surface px-4 py-3 text-sm">
        <CheckCircle2 className="h-4 w-4 text-grounded" />
        <span>Task #{proposal.task_id} added: {proposal.title}</span>
      </div>
    )
  }
  if (proposal.status === 'dismissed') {
    return <p className="text-sm text-muted">Task dismissed: {proposal.title}</p>
  }

  const confirm = async () => {
    setBusy(true); setError('')
    try {
      if (onSubmit) { await onSubmit(draft); return }
      const r = await api.createTask({ ...draft, message_id: messageId, proposal_index: index })
      onChange({ ...draft, status: 'confirmed', task_id: r.task_id })
    } catch {
      setError('The task was not saved. Check the server is running, then confirm again.')
    } finally { setBusy(false) }
  }
  const dismiss = async () => {
    if (messageId !== undefined) await api.dismissProposal(messageId, index).catch(() => {})
    onChange({ ...proposal, status: 'dismissed' })
  }

  const field = 'w-full rounded-lg border border-line bg-paper px-3 py-2 text-sm text-ink'
  return (
    <div className="rounded-2xl border-2 border-marigold/60 bg-surface p-4">
      <div className="mb-3 flex items-center gap-2 text-sm font-medium">
        <ListPlus className="h-4 w-4 text-marigold" /> Suggested task. Not saved until you confirm.
      </div>
      <div className="grid gap-2 sm:grid-cols-[1fr_160px_150px]">
        <label className="text-xs text-muted">Task
          <input className={field} value={draft.title} onChange={e => setDraft({ ...draft, title: e.target.value })} />
        </label>
        <label className="text-xs text-muted">Owner
          <select className={field} value={draft.owner_name ?? ''} onChange={e => setDraft({ ...draft, owner_name: e.target.value })}>
            <option value="">Unassigned</option>
            {[...new Set([...(draft.owner_name ? [draft.owner_name] : []), ...owners])].map(o => <option key={o}>{o}</option>)}
          </select>
        </label>
        <label className="text-xs text-muted">Due
          <input type="date" className={field} value={draft.due_date ?? ''} onChange={e => setDraft({ ...draft, due_date: e.target.value })} />
        </label>
      </div>
      {draft.rationale && <p className="mt-3 text-sm text-muted"><span className="font-medium text-ink">Why: </span>{draft.rationale}</p>}
      {draft.linked_entity && <p className="mt-1 text-xs text-muted">Linked to {draft.linked_entity}</p>}
      {error && <p className="mt-2 text-sm text-warn">{error}</p>}
      <div className="mt-4 flex gap-2">
        <button type="button" disabled={busy || !draft.title.trim()} onClick={confirm}
          className="rounded-full bg-ink px-4 py-2 text-sm font-medium text-paper disabled:opacity-50">
          {busy ? 'Saving…' : 'Confirm task'}
        </button>
        <button type="button" onClick={dismiss} className="rounded-full px-4 py-2 text-sm text-muted hover:bg-sunken">Dismiss</button>
      </div>
    </div>
  )
}
