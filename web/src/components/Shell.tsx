import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { ArrowUp, Handshake, LayoutDashboard, ListChecks, Megaphone, MessageSquare, Plus, Sparkles, Trash2, X } from 'lucide-react'
import { api, type Conversation } from '../lib/api'

type NavView = 'dashboard' | 'actions' | 'campaigns' | 'deals' | 'chat'
const NAV: { view: NavView; hash: string; label: string; Icon: typeof Sparkles }[] = [
  { view: 'dashboard', hash: '#/dashboard', label: 'Dashboard', Icon: LayoutDashboard },
  { view: 'actions', hash: '#/actions', label: 'Actions', Icon: ListChecks },
  { view: 'campaigns', hash: '#/campaigns', label: 'Campaigns', Icon: Megaphone },
  { view: 'deals', hash: '#/deals', label: 'Deals', Icon: Handshake },
  { view: 'chat', hash: '#/chat', label: 'GOD mode', Icon: Sparkles },
]

export function Sidebar({ view, onNavigate, conversations, activeId, taskCount, onNew, onOpen, onDelete, onClose }: {
  view: NavView; onNavigate: (hash: string) => void
  conversations: Conversation[]; activeId: string | null; taskCount: number
  onNew: () => void; onOpen: (id: string) => void; onDelete: (id: string) => void; onClose: () => void
}) {
  return (
    <nav className="flex h-full w-64 flex-col gap-1 bg-sunken/60 p-3" aria-label="Main">
      <div className="mb-3 flex items-center justify-between px-2 pt-1">
        <span className="font-display text-lg font-semibold">Sponsorship Center</span>
        <button type="button" onClick={onClose} className="rounded-full p-1.5 hover:bg-surface lg:hidden" aria-label="Close menu"><X className="h-4 w-4" /></button>
      </div>
      {NAV.map(({ view: v, hash, label, Icon }) => (
        <button key={v} type="button" onClick={() => onNavigate(hash)} aria-current={view === v ? 'page' : undefined}
          className={`flex items-center gap-3 rounded-xl px-3 py-2 text-sm ${view === v ? 'bg-surface font-medium shadow-sm' : 'hover:bg-surface'}`}>
          <Icon className={`h-4 w-4 ${view === v ? 'text-marigold' : 'text-muted'}`} /> {label}
          {v === 'actions' && taskCount > 0 && <span className="ml-auto rounded-full bg-marigold-soft px-2 text-xs" aria-label={`${taskCount} open tasks`}>{taskCount}</span>}
          {v === 'chat' && <kbd className="ml-auto text-[10px] text-muted">⌘K</kbd>}
        </button>
      ))}

      <div className="mt-6 flex items-center justify-between px-3 pb-1">
        <p className="text-xs text-muted">Recent chats</p>
        <button type="button" onClick={onNew} className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs text-muted hover:bg-surface hover:text-ink">
          <Plus className="h-3 w-3" /> New</button>
      </div>
      <div className="-mx-1 flex-1 overflow-y-auto px-1">
        {conversations.length === 0 && <p className="px-3 text-sm text-muted">Your chats appear here.</p>}
        {conversations.map(c => (
          <div key={c.id} className={`group flex items-center rounded-xl ${c.id === activeId && view === 'chat' ? 'bg-surface' : 'hover:bg-surface/70'}`}>
            <button type="button" onClick={() => onOpen(c.id)} className="flex min-w-0 flex-1 items-center gap-3 px-3 py-1.5 text-left text-sm">
              <MessageSquare className="h-3.5 w-3.5 shrink-0 text-muted" />
              <span className="truncate">{c.title}</span>
            </button>
            <button type="button" onClick={() => onDelete(c.id)} aria-label={`Delete chat ${c.title}`}
              className="mr-1 rounded-full p-1.5 text-muted opacity-0 hover:text-warn focus:opacity-100 group-hover:opacity-100">
              <Trash2 className="h-3.5 w-3.5" />
            </button>
          </div>
        ))}
      </div>
      <ResetData />
      <p className="px-3 pt-2 text-[11px] leading-snug text-muted">
        GOD mode runs on a free Gemini API tier, which can rate-limit. Dashboards and tasks don't depend on it.
      </p>
    </nav>
  )
}

function ResetData() {
  const [open, setOpen] = useState(false)
  return (
    <div className="px-3 pt-3">
      <button type="button" onClick={() => setOpen(true)} className="text-[11px] text-muted underline decoration-dotted hover:text-ink">Data: upload, reset, samples…</button>
      {/* portal: the sidebar's transform would otherwise trap this fixed overlay inside the sidebar */}
      {open && createPortal(<DataSheet onClose={() => setOpen(false)} />, document.body)}
    </div>
  )
}

function DataSheet({ onClose }: { onClose: () => void }) {
  const [active, setActive] = useState<any>(null)
  const [demo, setDemo] = useState<any>(null)
  const [report, setReport] = useState<any>(null)
  const [keep, setKeep] = useState(true)
  const [busy, setBusy] = useState('')
  const [msg, setMsg] = useState('')
  const load = () => { api.activeDataset().then(setActive).catch(() => {}); api.demoWorkspace().then(setDemo).catch(() => {}) }
  useEffect(() => { load() }, [])
  const run = async (key: string, fn: () => Promise<any>, done: string) => {
    setBusy(key); setMsg('')
    try { await fn(); setMsg(done); load() } catch (e) { setMsg((e as Error).message) } finally { setBusy('') }
  }
  const upload = async (f?: File) => {
    if (!f) return
    setReport(null)
    await run('upload', async () => setReport(await api.uploadDataset(f)), '')
  }
  const btn = 'rounded-full px-3 py-1.5 text-xs ring-1 ring-line hover:ring-marigold disabled:opacity-50'
  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-black/30 p-4" onClick={onClose}>
      <div role="dialog" aria-modal="true" aria-label="Data" onClick={e => e.stopPropagation()} className="max-h-[90vh] w-full max-w-lg overflow-y-auto rounded-2xl bg-surface p-5 text-sm shadow-2xl ring-1 ring-line">
        <div className="flex items-start justify-between"><h2 className="font-display text-xl font-semibold">Data</h2>
          <button type="button" onClick={onClose} aria-label="Close" className="rounded-full p-1.5 text-muted hover:bg-sunken"><X className="h-4 w-4" /></button></div>

        <p className="mt-3 text-xs text-muted">Active dataset</p>
        <p className="font-medium">{active?.name ?? '…'}</p>
        {active && <p className="text-xs text-muted">{active.counts.brands} brands, {active.counts.interactions} interactions, {active.counts.opportunities} deals{active.applied_at ? `, applied ${active.applied_at}` : ''}</p>}

        <h3 className="mt-5 font-medium">Upload a changed dataset</h3>
        <p className="mt-1 text-xs text-muted">An .xlsx with the same sheets and columns as the provided workbook, or a .zip of its CSV files. It is checked first; nothing changes until you switch.</p>
        <input type="file" accept=".xlsx,.zip" onChange={e => upload(e.target.files?.[0])} className="mt-2 block w-full text-xs" aria-label="Choose dataset file" />
        {busy === 'upload' && <p className="mt-2 text-xs text-muted">Checking the file…</p>}
        {report && (
          <div className={`mt-3 rounded-xl p-3 ring-1 ${report.ok ? 'ring-grounded/40' : 'ring-stop/40'}`}>
            <p className={`font-medium ${report.ok ? 'text-grounded' : 'text-stop'}`}>{report.ok ? 'Looks good' : 'This file cannot be used yet'}</p>
            {report.errors.map((e: string) => <p key={e} className="mt-1 text-xs text-stop">{e}</p>)}
            {report.warnings.map((w: string) => <p key={w} className="mt-1 text-xs text-change">{w}</p>)}
            {report.ok && <p className="mt-1 text-xs text-muted">{report.tables.map((t: any) => `${t.sheet} ${t.rows}`).join(', ')}</p>}
            {report.ok && (
              <>
                <label className="mt-2 flex items-center gap-2 text-xs"><input type="checkbox" checked={keep} onChange={e => setKeep(e.target.checked)} /> Keep campaign settings, decisions and cash records</label>
                <button type="button" disabled={!!busy} onClick={() => run('apply', () => api.applyDataset(report.dataset_id, keep), `Switched to ${report.name}. Every screen now uses it; older chat answers offer a re-run.`)}
                  className="mt-2 rounded-full bg-ink px-4 py-2 text-xs font-medium text-paper">{busy === 'apply' ? 'Switching…' : 'Switch to this dataset'}</button>
              </>
            )}
          </div>
        )}

        <h3 className="mt-5 font-medium">Reset</h3>
        <div className="mt-2 flex flex-wrap gap-2">
          <button type="button" className={btn} disabled={!!busy} onClick={() => confirm('Remove deal moves, new deals and value edits made in the app? Campaign settings, tasks and chats are kept.') && run('reset', () => api.resetData(false), 'Deal edits removed.')}>Reset deal edits</button>
          <button type="button" className={`${btn} text-stop`} disabled={!!busy} onClick={() => confirm('Restore the original dataset and clear campaign settings, decisions, budgets edits and cash records? Tasks and chats are kept.') && run('orig', () => api.restoreOriginal(), 'Original dataset restored.')}>Restore original dataset</button>
        </div>

        <h3 className="mt-5 font-medium">Demo workspace</h3>
        <p className="mt-1 text-xs text-muted">Fills the empty areas with sample team activity: a task board across To do, In progress and Done (several tied to real deals), three past campaign decisions and campaign goals. It is sample data, not part of the dataset, and can be removed.</p>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <button type="button" className={btn} disabled={!!busy} onClick={() => run('demo', () => api.loadDemoWorkspace(), 'Demo workspace loaded. Look at Actions and Campaigns.')}>{demo?.loaded ? 'Reload demo workspace' : 'Load demo workspace'}</button>
          <button type="button" className={btn} disabled={!!busy || !demo?.loaded} onClick={() => run('undemo', () => api.removeDemoWorkspace(), 'Demo workspace removed.')}>Remove</button>
          {demo?.loaded && <span className="text-xs text-muted">{demo.tasks} tasks, {demo.decisions} decision events loaded</span>}
        </div>

        <h3 className="mt-5 font-medium">Cash collection sample</h3>
        <p className="mt-1 text-xs text-muted">The dataset has no payment data. Load a clearly labelled simulated scenario to explore the Cash view, or remove it.</p>
        <div className="mt-2 flex flex-wrap gap-2">
          <button type="button" className={btn} disabled={!!busy} onClick={() => run('sample', () => api.loadSampleCollections(), 'Simulated collections loaded.')}>Load simulated sample</button>
          <button type="button" className={btn} disabled={!!busy} onClick={() => run('unsample', () => api.clearSampleCollections(), 'Simulated collections removed.')}>Remove sample</button>
        </div>
        {msg && <p role="status" className="mt-4 rounded-lg bg-sunken px-3 py-2 text-xs">{msg}</p>}
      </div>
    </div>
  )
}

export function Composer({ onSend, busy, autoFocus }: { onSend: (q: string) => void; busy: boolean; autoFocus?: boolean }) {
  const [text, setText] = useState('')
  const ref = useRef<HTMLTextAreaElement>(null)
  useEffect(() => { if (autoFocus) ref.current?.focus() }, [autoFocus])
  useEffect(() => {
    const el = ref.current
    if (el) { el.style.height = 'auto'; el.style.height = Math.min(el.scrollHeight, 200) + 'px' }
  }, [text])
  const send = () => {
    const q = text.trim()
    if (!q || busy) return
    onSend(q); setText('')
  }
  return (
    <div className="rounded-[28px] border border-line bg-surface p-2 pl-5 shadow-sm focus-within:border-marigold/70">
      <div className="flex items-end gap-2">
        <label htmlFor="composer" className="sr-only">Ask about sponsors</label>
        <textarea id="composer" ref={ref} rows={1} value={text} onChange={e => setText(e.target.value)}
          onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send() } }}
          placeholder="Ask about sponsors, campaigns, deals or targets"
          className="max-h-[200px] flex-1 resize-none bg-transparent py-2.5 text-[15px] outline-none placeholder:text-muted" />
        <button type="button" onClick={send} disabled={!text.trim() || busy} aria-label="Send"
          className="grid h-10 w-10 shrink-0 place-items-center rounded-full bg-ink text-paper disabled:bg-sunken disabled:text-muted">
          <ArrowUp className="h-5 w-5" />
        </button>
      </div>
    </div>
  )
}

const SUGGESTIONS = [
  { q: 'Are we on pace to hit our confirmed partnership target?', hint: 'Targets vs actuals, with the gap per week' },
  { q: 'Which sponsor campaigns are underperforming, and what should we stop?', hint: 'Campaign funnel comparison' },
  { q: 'Which deals are stalled and who owns them?', hint: 'Open pipeline, days in stage' },
  { q: 'How much sponsorship cash has actually reached our bank?', hint: 'See how it handles missing data' },
]

export function EmptyState({ onSend }: { onSend: (q: string) => void }) {
  return (
    <div className="mx-auto flex w-full max-w-3xl flex-1 flex-col justify-center px-4 pb-8 pt-4">
      <h1 className="font-display text-4xl font-bold leading-[1.1] tracking-tight sm:text-5xl">
        <span className="greeting">Hello, team.</span>
        <br />
        <span className="text-muted">What should we know about our sponsors?</span>
      </h1>
      <p className="mt-4 max-w-xl text-[15px] leading-relaxed text-muted">
        I answer from the live CampusFest 2025 sponsorship data. Every figure links to where it came from, and I tell you when the data can't answer.
      </p>
      <div className="mt-8 grid gap-3 sm:grid-cols-2">
        {SUGGESTIONS.map(s => (
          <button key={s.q} type="button" onClick={() => onSend(s.q)}
            className="rounded-2xl bg-surface p-4 text-left shadow-sm ring-1 ring-line transition hover:ring-marigold">
            <span className="block text-[15px] font-medium leading-snug">{s.q}</span>
            <span className="mt-2 block text-xs text-muted">{s.hint}</span>
          </button>
        ))}
      </div>
    </div>
  )
}
