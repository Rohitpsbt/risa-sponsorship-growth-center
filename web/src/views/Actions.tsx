import { useEffect, useRef, useState } from 'react'
import { Plus } from 'lucide-react'
import { api, type Suggestion, type Task } from '../lib/api'
import ProposalCard from '../components/ProposalCard'
import { STATUS_LABEL, SuggestionCard, TaskCard } from '../components/actions'

const COLS: Task['status'][] = ['todo', 'in_progress', 'done']

export default function Actions({ asOf, owner, owners, dataVersion, refreshKey, onAsk, onChanged }: {
  asOf: string; owner: string; owners: string[]; dataVersion: string; refreshKey: number
  onAsk: (q: string) => void; onChanged: () => void
}) {
  const [d, setD] = useState<any>(null)
  const [err, setErr] = useState('')
  const [toast, setToast] = useState('')
  const [adding, setAdding] = useState(false)
  const [resolvedOnly, setResolvedOnly] = useState(false)

  // Only the latest request may update the screen: a slower response for an earlier date/owner is dropped.
  const seq = useRef(0)
  const load = () => {
    const my = ++seq.current
    return api.actions(asOf, owner).then(nd => { if (my === seq.current) { setD(nd); setErr('') } })
      .catch(e => { if (my === seq.current) setErr(String(e.message || e)) })
  }
  useEffect(() => { load() }, [asOf, owner, dataVersion, refreshKey]) // eslint-disable-line react-hooks/exhaustive-deps

  const changed = (msg?: string) => {
    if (msg) { setToast(msg); setTimeout(() => setToast(''), 3500) }
    load(); onChanged()
  }

  if (err) return <p className="p-8 text-sm text-warn">Actions could not load ({err}). Check that the API server is running, then refresh.</p>
  if (!d) return <p className="p-8 text-sm text-muted">Loading actions…</p>

  const tasks: Task[] = d.tasks
  const resolvedOpen = tasks.filter(t => t.status !== 'done' && t.evidence?.state === 'resolved').length
  const hidden = d.hidden
  const hiddenText = [hidden.has_task && `${hidden.has_task} already a task`, hidden.snoozed && `${hidden.snoozed} snoozed`,
    hidden.dismissed && `${hidden.dismissed} dismissed`].filter(Boolean).join(', ')

  return (
    <div className="mx-auto w-full max-w-7xl px-4 pb-12 pt-2 sm:px-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="font-display text-3xl font-bold tracking-tight">Actions</h1>
          <p className="mt-1 text-sm text-muted">Suggestions come from the data as of {asOf}. Add one as a task in a click, then track it to done.
            {owner ? ` Showing ${owner}'s work and team-wide items.` : ''}</p>
        </div>
        <button type="button" onClick={() => setAdding(a => !a)} className="inline-flex items-center gap-1.5 rounded-full bg-ink px-4 py-2 text-sm font-medium text-paper">
          <Plus className="h-4 w-4" /> New task</button>
      </div>

      {adding && (
        <div className="mt-4 max-w-3xl">
          <ProposalCard proposal={{ title: '', owner_name: owner || undefined, due_date: asOf, status: 'pending' }} index={0} owners={owners}
            onChange={p => { if (p.status === 'confirmed') { setAdding(false); changed(`Task #${p.task_id} added`) } if (p.status === 'dismissed') setAdding(false) }} />
        </div>
      )}

      <div className="mt-6 grid gap-6 xl:grid-cols-[minmax(320px,1fr)_2.2fr]">
        <section aria-labelledby="suggested" data-tour="suggested">
          <div className="mb-3 flex items-baseline justify-between">
            <h2 id="suggested" className="font-display text-lg font-semibold">Suggested <span className="text-muted">({d.suggestions.length})</span></h2>
          </div>
          <div className="space-y-3">
            {d.suggestions.length === 0 && <p className="rounded-2xl bg-surface p-4 text-sm text-muted ring-1 ring-line">No open suggestions. Everything the data flags already has a task, or was snoozed.</p>}
            {d.suggestions.map((s: Suggestion) => <SuggestionCard key={s.key} s={s} asOf={asOf} owners={owners} onDone={changed} onAsk={onAsk} />)}
          </div>
          {hiddenText && <p className="mt-3 text-xs text-muted">Hidden: {hiddenText}.</p>}
        </section>

        <section aria-labelledby="board" data-tour="board">
          <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
            <h2 id="board" className="font-display text-lg font-semibold">Board</h2>
            {resolvedOpen > 0 && (
              <label className="inline-flex items-center gap-2 rounded-full bg-grounded/10 px-3 py-1 text-xs font-medium text-grounded">
                <input type="checkbox" checked={resolvedOnly} onChange={e => setResolvedOnly(e.target.checked)} className="accent-[var(--color-grounded)]" />
                {resolvedOpen} open task{resolvedOpen > 1 ? 's are' : ' is'} already resolved in the data
              </label>
            )}
          </div>
          <div className="grid gap-4 md:grid-cols-3">
            {COLS.map(col => {
              const items = tasks.filter(t => t.status === col && (!resolvedOnly || t.evidence?.state === 'resolved'))
                .sort((a, b) => Number(!!b.overdue) - Number(!!a.overdue) || (a.due_date || '9').localeCompare(b.due_date || '9'))
              return (
                <div key={col} className="rounded-2xl bg-sunken/50 p-3">
                  <p className="mb-3 px-1 text-sm font-medium">{STATUS_LABEL[col]} <span className="text-muted">{items.length}</span></p>
                  <div className="space-y-2">
                    {items.length === 0 && <p className="px-1 text-xs text-muted">{col === 'todo' ? 'Add a suggestion to start.' : col === 'in_progress' ? 'Move a task here from its menu when work starts.' : 'Finished tasks land here.'}</p>}
                    {items.map(t => <TaskCard key={t.task_id} t={t} owners={owners} onChange={() => changed()} onAsk={onAsk} />)}
                  </div>
                </div>
              )
            })}
          </div>
        </section>
      </div>
      {toast && <div role="status" className="fixed bottom-6 left-1/2 z-50 -translate-x-1/2 rounded-full bg-ink px-4 py-2 text-sm text-paper shadow-lg">{toast}</div>}
    </div>
  )
}
