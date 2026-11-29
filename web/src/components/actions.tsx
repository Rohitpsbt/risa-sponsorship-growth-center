import { useState } from 'react'
import { AlarmClock, ArrowUpRight, Check, CheckCircle2, ChevronDown, CircleDot, Loader2, MoreHorizontal, Trash2, TriangleAlert, Users } from 'lucide-react'
import { api, type Suggestion, type Task } from '../lib/api'
import ProposalCard from './ProposalCard'

const SEV: Record<string, { cls: string; label: string }> = {
  high: { cls: 'text-stop', label: 'High priority' },
  medium: { cls: 'text-change', label: 'Medium priority' },
  low: { cls: 'text-muted', label: 'Low priority' },
}

export const initials = (n?: string) => (n ? n.split(' ').map(p => p[0]).join('').slice(0, 2).toUpperCase() : '–')

export function Avatar({ name }: { name?: string }) {
  return (
    <span title={name || 'Unassigned'} className="grid h-6 w-6 shrink-0 place-items-center rounded-full bg-sunken text-[10px] font-semibold text-ink">
      {initials(name)}
    </span>
  )
}

/** A suggested action: one click turns it into an owned, dated task. */
export function SuggestionCard({ s, asOf, owners, compact, onDone, onAsk }: {
  s: Suggestion; asOf: string; owners: string[]; compact?: boolean
  onDone: (msg: string) => void; onAsk: (q: string) => void
}) {
  const [busy, setBusy] = useState<string | null>(null)
  const [edit, setEdit] = useState(false)
  const [menu, setMenu] = useState(false)
  const act = async (verb: 'accept' | 'snooze' | 'dismiss', extra = {}) => {
    setBusy(verb); setMenu(false)
    try {
      const r = await api.suggestion(s.key, verb, asOf, extra)
      onDone(verb === 'accept' ? `Task #${r.task_id} added for ${s.task.owner_name || 'the team'}` : verb === 'snooze' ? 'Snoozed for 7 days' : 'Dismissed. It returns only if it gets worse.')
    } catch { onDone('That action failed. The suggestion may no longer apply at this date.') } finally { setBusy(null) }
  }
  const sev = SEV[s.severity]
  return (
    <div className="rounded-2xl bg-surface p-4 ring-1 ring-line">
      <div className="flex gap-3">
        <TriangleAlert className={`mt-0.5 h-4 w-4 shrink-0 ${sev.cls}`} aria-label={sev.label} />
        <div className="min-w-0 flex-1">
          <p className="font-medium leading-snug">{s.title}</p>
          {!compact && <p className="mt-1 text-sm text-muted">{s.detail}</p>}
          <p className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted">
            {s.scope === 'team' ? <span className="inline-flex items-center gap-1"><Users className="h-3 w-3" />Team</span>
              : <span className="inline-flex items-center gap-1"><Avatar name={s.owner} />{s.owner}</span>}
            <span>Due {s.task.due_date}</span>
          </p>
        </div>
      </div>
      {!edit && (
        <div className="mt-3 flex flex-wrap items-center gap-2 pl-7">
          <button type="button" disabled={!!busy} onClick={() => act('accept')}
            className="inline-flex items-center gap-1.5 rounded-full bg-ink px-3.5 py-1.5 text-xs font-medium text-paper disabled:opacity-60">
            {busy === 'accept' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Check className="h-3.5 w-3.5" />} Add task
          </button>
          <button type="button" onClick={() => onAsk(s.ask)} className="rounded-full px-3 py-1.5 text-xs text-muted ring-1 ring-line hover:text-ink">Ask why</button>
          <div className="relative">
            <button type="button" onClick={() => setMenu(m => !m)} aria-label="More options" aria-expanded={menu}
              className="rounded-full p-1.5 text-muted hover:bg-sunken hover:text-ink"><MoreHorizontal className="h-4 w-4" /></button>
            {menu && (
              <div className="absolute left-0 top-full z-20 mt-1 w-48 rounded-xl bg-surface p-1 text-sm shadow-lg ring-1 ring-line">
                <button type="button" onClick={() => { setEdit(true); setMenu(false) }} className="block w-full rounded-lg px-3 py-2 text-left hover:bg-sunken">Edit, then add</button>
                <button type="button" onClick={() => act('snooze')} className="block w-full rounded-lg px-3 py-2 text-left hover:bg-sunken">Snooze 7 days</button>
                <button type="button" onClick={() => act('dismiss', { reason: 'not useful' })} className="block w-full rounded-lg px-3 py-2 text-left hover:bg-sunken">Dismiss</button>
              </div>
            )}
          </div>
        </div>
      )}
      {edit && (
        <div className="mt-3">
          <ProposalCard proposal={{ ...s.task, status: 'pending' }} index={0} owners={owners}
            onSubmit={draft => act('accept', { overrides: draft })}
            onChange={p => { if (p.status === 'dismissed') setEdit(false) }} />
        </div>
      )}
    </div>
  )
}

const EVIDENCE: Record<string, { cls: string; Icon: typeof CheckCircle2 }> = {
  resolved: { cls: 'text-grounded', Icon: CheckCircle2 },
  partial: { cls: 'text-change', Icon: CircleDot },
  open: { cls: 'text-stop', Icon: CircleDot },
  info: { cls: 'text-muted', Icon: CircleDot },
}

export const STATUS_LABEL: Record<Task['status'], string> = { todo: 'To do', in_progress: 'In progress', done: 'Done' }

/** A task with live evidence: does the data still show the problem this task was created for? */
export function TaskCard({ t, owners, onChange, onAsk }: { t: Task; owners: string[]; onChange: () => void; onAsk?: (q: string) => void }) {
  const [open, setOpen] = useState(false)
  const patch = async (f: Partial<Task>) => { await api.patchTask(t.task_id, f); onChange() }
  const ev = t.evidence ? EVIDENCE[t.evidence.state] : null
  const done = t.status === 'done'
  return (
    <article className={`rounded-xl bg-surface p-3 ring-1 ${t.overdue ? 'ring-stop/40' : 'ring-line'} ${done ? 'opacity-70' : ''}`}>
      <div className="flex items-start gap-2">
        <button type="button" onClick={() => patch({ status: done ? 'todo' : 'done' })} aria-label={done ? 'Reopen task' : 'Mark task done'}
          className={`mt-0.5 grid h-4 w-4 shrink-0 place-items-center rounded border ${done ? 'border-grounded bg-grounded text-paper' : 'border-muted'}`}>
          {done && <Check className="h-3 w-3" />}
        </button>
        <p className={`min-w-0 flex-1 text-sm font-medium leading-snug ${done ? 'line-through' : ''}`}>{t.title}</p>
        <button type="button" onClick={() => setOpen(o => !o)} aria-label="Task details" aria-expanded={open} className="rounded p-0.5 text-muted hover:text-ink">
          <ChevronDown className={`h-4 w-4 transition-transform ${open ? 'rotate-180' : ''}`} />
        </button>
      </div>
      {ev && t.evidence && !done && (
        <p className={`mt-2 flex items-start gap-1.5 text-xs ${ev.cls}`}>
          <ev.Icon className="mt-0.5 h-3 w-3 shrink-0" />
          <span>{t.evidence.state === 'resolved' ? 'Resolved in the data: ' : ''}{t.evidence.text}</span>
        </p>
      )}
      {t.evidence?.state === 'resolved' && !done && (
        <button type="button" onClick={() => patch({ status: 'done' })} className="mt-2 rounded-full bg-grounded/15 px-2.5 py-1 text-xs font-medium text-grounded">Mark done</button>
      )}
      <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-muted">
        <Avatar name={t.owner_name} />
        {t.due_date && (
          <span className={`inline-flex items-center gap-1 ${t.overdue ? 'font-semibold text-stop' : ''}`}>
            <AlarmClock className="h-3 w-3" />{t.overdue ? `Overdue, ${t.due_date}` : `Due ${t.due_date}`}
          </span>
        )}
        {t.linked_entity && <span className="truncate">{t.linked_entity}</span>}
      </div>
      {open && (
        <div className="mt-3 space-y-2 border-t border-line pt-3 text-xs">
          {t.rationale && <p className="text-muted"><span className="font-medium text-ink">Why: </span>{t.rationale}</p>}
          <div className="flex flex-wrap gap-2">
            <label className="text-muted">Status
              <select value={t.status} onChange={e => patch({ status: e.target.value as Task['status'] })} className="ml-1 rounded-md bg-paper px-1.5 py-1 text-ink ring-1 ring-line">
                {Object.entries(STATUS_LABEL).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select>
            </label>
            <label className="text-muted">Owner
              <select value={t.owner_name ?? ''} onChange={e => patch({ owner_name: e.target.value })} className="ml-1 rounded-md bg-paper px-1.5 py-1 text-ink ring-1 ring-line">
                <option value="">Unassigned</option>{owners.map(o => <option key={o}>{o}</option>)}
              </select>
            </label>
            <label className="text-muted">Due
              <input type="date" value={t.due_date ?? ''} onChange={e => patch({ due_date: e.target.value })} className="ml-1 rounded-md bg-paper px-1.5 py-0.5 text-ink ring-1 ring-line" />
            </label>
          </div>
          <div className="flex gap-3">
            {onAsk && <button type="button" onClick={() => onAsk(`Help me with this task: "${t.title}". What does the current data say and what should we do next?`)}
              className="inline-flex items-center gap-1 text-muted hover:text-ink">Ask the analyst <ArrowUpRight className="h-3 w-3" /></button>}
            <button type="button" onClick={async () => { await api.deleteTask(t.task_id); onChange() }} className="inline-flex items-center gap-1 text-muted hover:text-stop">
              <Trash2 className="h-3 w-3" /> Delete</button>
          </div>
        </div>
      )}
    </article>
  )
}
