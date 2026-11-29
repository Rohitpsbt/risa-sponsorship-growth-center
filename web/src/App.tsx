import { useCallback, useEffect, useState } from 'react'
import { CalendarDays, CircleHelp, Maximize2, Menu, Moon, Sparkles, Sun, UserRound, X } from 'lucide-react'
import { api, streamChat, type Conversation, type Meta, type Msg } from './lib/api'
import ChatThread from './components/ChatThread'
import { Sidebar } from './components/Shell'
import Home from './views/Home'
import { DEEP_TABS, type DeepTab } from './views/panels'
import Actions from './views/Actions'
import Campaigns from './views/Campaigns'
import Deals from './views/Deals'
import Tour, { useTour } from './components/Tour'

export type View = 'dashboard' | 'actions' | 'campaigns' | 'deals' | 'chat'
type Route = { view: View; tab: DeepTab; id?: string }

let keySeq = 0
const key = () => `m${++keySeq}`

const TAB_ALIASES: Record<string, DeepTab> = { overview: 'pace' }  // old #/analytics/overview links

function parseHash(): Route {
  const [, v, t] = location.hash.replace(/^#/, '').split('/')
  // Old routes keep working: #/today -> dashboard, #/analytics/<tab> -> dashboard/<tab>
  const view: View = v === 'today' || v === 'analytics' ? 'dashboard'
    : (['dashboard', 'actions', 'campaigns', 'deals', 'chat'] as View[]).includes(v as View) ? (v as View) : 'dashboard'
  const tab = (DEEP_TABS.find(x => x.id === (TAB_ALIASES[t] ?? t))?.id ?? 'pace') as DeepTab
  return { view, tab, id: view === 'campaigns' && t ? t : undefined }
}

function fromServer(m: any): Msg {
  const payload = m.payload ?? {}
  // a rate-limit notice reopened from history is old: offer Retry immediately instead of a fresh countdown
  if (payload.kind === 'rate_limited') payload.wait = 0
  return { id: m.id, role: m.role, content: m.content, payload, localKey: key() }
}

const stored = (k: string, fallback: string) => { try { return localStorage.getItem(k) ?? fallback } catch { return fallback } }
const store = (k: string, v: string) => { try { localStorage.setItem(k, v) } catch { /* storage unavailable */ } }

export default function App() {
  const [meta, setMeta] = useState<Meta | null>(null)
  const [asOf, setAsOf] = useState('2025-04-20')
  const [route, setRoute] = useState<Route>(parseHash)
  const [owner, setOwner] = useState(() => stored('view-as', ''))
  const [convs, setConvs] = useState<Conversation[]>([])
  const [cid, setCid] = useState<string | null>(null)
  const [msgs, setMsgs] = useState<Msg[]>([])
  const [busy, setBusy] = useState(false)
  const [dataVersion, setDataVersion] = useState('')
  const [navOpen, setNavOpen] = useState(false)
  const [drawer, setDrawer] = useState(false)
  const [openTasks, setOpenTasks] = useState(0)
  const [refreshKey, setRefreshKey] = useState(0)
  const [theme, setTheme] = useState<'light' | 'dark'>(() => {
    const t = stored('theme', '')
    if (t === 'light' || t === 'dark') return t
    try { return matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light' } catch { return 'light' }
  })

  useEffect(() => { document.documentElement.dataset.theme = theme; store('theme', theme) }, [theme])
  const tour = useTour(route.view)
  const [askUsed, setAskUsed] = useState(() => stored('ask-used', '') === '1')
  const openAsk = () => { setDrawer(true); if (!askUsed) { setAskUsed(true); store('ask-used', '1') } }
  useEffect(() => { store('view-as', owner) }, [owner])

  const navigate = useCallback((hash: string) => {
    if (location.hash !== hash) history.pushState(null, '', hash)
    setRoute(parseHash())
    setNavOpen(false)
  }, [])
  useEffect(() => {  // rewrite legacy URLs in place so the address bar matches the page
    const v = location.hash.replace(/^#/, '').split('/')[1]
    if (v === 'today' || v === 'analytics' || !location.hash) {
      const r = parseHash()
      history.replaceState(null, '', `#/dashboard${r.tab !== 'pace' ? `/${r.tab}` : ''}`)
    }
  }, [])
  useEffect(() => {
    const on = () => setRoute(parseHash())
    addEventListener('hashchange', on); addEventListener('popstate', on)
    return () => { removeEventListener('hashchange', on); removeEventListener('popstate', on) }
  }, [])

  /** Something changed tasks (chat proposal, suggestion accepted, card edited): refresh counts and views. */
  const refreshCounts = useCallback(() => {
    api.tasks().then(t => setOpenTasks(t.filter(x => x.status !== 'done').length)).catch(() => {})
  }, [])
  const tasksChanged = useCallback(() => { refreshCounts(); setRefreshKey(n => n + 1) }, [refreshCounts])

  useEffect(() => {  // initial load: counts only (bumping refreshKey here would make every view fetch twice)
    api.meta().then(m => { setMeta(m); if (m.default_as_of !== asOf) setAsOf(m.default_as_of); setDataVersion(m.data_version) }).catch(() => {})
    api.conversations().then(setConvs).catch(() => {})
    refreshCounts()
  }, [refreshCounts]) // eslint-disable-line react-hooks/exhaustive-deps

  // Watch the data fingerprint: views refetch and old chat answers offer a re-run when data changes.
  useEffect(() => {
    const t = setInterval(() => api.version().then(v => setDataVersion(v.data_version)).catch(() => {}), 5000)
    return () => clearInterval(t)
  }, [])

  // ⌘K / Ctrl+K toggles the analyst drawer from anywhere; Esc closes it.
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); if (route.view !== 'chat') { setDrawer(d => !d); setAskUsed(true); store('ask-used', '1') } }
      if (e.key === 'Escape') setDrawer(false)
    }
    addEventListener('keydown', on)
    return () => removeEventListener('keydown', on)
  }, [route.view])

  const openConversation = async (id: string) => {
    navigate('#/chat'); setDrawer(false)
    const c = await api.conversation(id)
    setCid(id); setMsgs(c.messages.map(fromServer))
  }
  const newChat = () => { setCid(null); setMsgs([]); setDrawer(false); navigate('#/chat') }
  const deleteConversation = async (id: string) => {
    await api.deleteConversation(id)
    if (id === cid) { setCid(null); setMsgs([]) }
    setConvs(await api.conversations())
  }

  const send = async (question: string, rerunOf?: Msg, fresh = false) => {
    if (busy || !question.trim()) return
    setBusy(true)
    const assistantKey = key()
    if (fresh) setCid(null)
    setMsgs(m => [...(fresh ? [] : m),
      { role: 'user', content: rerunOf ? `Re-run with current data: ${question}` : question, payload: {}, localKey: key() },
      { role: 'assistant', content: '', payload: {}, live: { steps: [], thinking: true }, localKey: assistantKey }])
    const patch = (fn: (m: Msg) => Msg) => setMsgs(all => all.map(x => (x.localKey === assistantKey ? fn(x) : x)))
    try {
      await streamChat({ message: question, conversation_id: fresh ? null : cid, as_of: asOf, rerun_of: rerunOf?.id }, e => {
        if (e.type === 'conversation') setCid(e.id)
        else if (e.type === 'thinking') patch(m => ({ ...m, live: { ...m.live!, thinking: true } }))
        else if (e.type === 'step_start') patch(m => ({ ...m, live: { thinking: false, steps: [...m.live!.steps, { tool: e.tool, args: e.args, done: false }] } }))
        else if (e.type === 'step_done') patch(m => {
          const steps = [...m.live!.steps]
          const i = steps.map(s => s.tool).lastIndexOf(e.tool)
          if (i >= 0) steps[i] = { ...steps[i], done: true, ms: e.ms }
          return { ...m, live: { ...m.live!, steps } }
        })
        else if (e.type === 'answer') patch(() => ({ id: e.message_id, role: 'assistant', content: e.text, payload: e, localKey: assistantKey }))
        else if (e.type === 'rate_limited') patch(() => ({ id: e.message_id, role: 'assistant', content: e.text, payload: { ...e, kind: 'rate_limited' }, localKey: assistantKey }))
        else if (e.type === 'error') patch(m => ({ ...m, live: undefined, error: true, content: `Something went wrong on the server: ${e.text}. Try again, or start a new chat.` }))
      })
    } catch (err) {
      patch(m => ({ ...m, live: undefined, error: true, content: `Could not reach the analyst server (${(err as Error).message}). Check that it is running, then resend.` }))
    } finally {
      patch(m => (m.live ? { ...m, live: undefined, error: true, content: 'The answer stopped before it finished. Resend the question.' } : m))
      setBusy(false)
      api.conversations().then(setConvs).catch(() => {})
      tasksChanged()
    }
  }

  /** From any screen: open the analyst drawer (keeps your place) and ask in a fresh conversation. Empty = just open. */
  const askAnalyst = (q: string) => {
    if (route.view !== 'chat') setDrawer(true)
    if (q) send(q, undefined, true)
  }

  const owners = meta?.owners ?? []
  const thread = (compact: boolean) => (
    <ChatThread msgs={msgs} busy={busy} dataVersion={dataVersion} owners={owners} asOf={asOf} actor={owner} compact={compact}
      onSend={q => send(q)} onRerun={am => send(am.payload.question ?? '', am)}
      onUpdate={nm => { setMsgs(all => all.map(x => (x.localKey === nm.localKey ? nm : x))); tasksChanged() }} />
  )

  return (
    <div className="flex h-full">
      <div className={`fixed inset-y-0 left-0 z-30 transition-transform lg:static lg:translate-x-0 ${navOpen ? 'translate-x-0' : '-translate-x-full'}`}>
        <Sidebar view={route.view} onNavigate={navigate} conversations={convs} activeId={cid} taskCount={openTasks}
          onNew={newChat} onOpen={openConversation} onDelete={deleteConversation} onClose={() => setNavOpen(false)} />
      </div>
      {navOpen && <div className="fixed inset-0 z-20 bg-black/20 lg:hidden" onClick={() => setNavOpen(false)} />}

      <main className="flex h-full min-w-0 flex-1 flex-col">
        <header className="flex items-center gap-2 px-3 py-2 sm:px-5">
          <button type="button" onClick={() => setNavOpen(true)} className="rounded-full p-2 hover:bg-sunken lg:hidden" aria-label="Open menu"><Menu className="h-5 w-5" /></button>
          <div className="ml-auto flex items-center justify-end gap-1 sm:gap-1.5">
            {route.view !== 'chat' && (
              <label className="flex items-center gap-1.5 rounded-full bg-surface px-3 py-1.5 text-sm ring-1 ring-line" title="Filter actions, tasks, campaigns and deals to one person's work">
                <UserRound className="hidden h-4 w-4 text-muted sm:block" />
                <span className="sr-only">View as</span>
                <select value={owner} onChange={e => setOwner(e.target.value)} className="max-w-[6.5rem] bg-transparent text-ink outline-none sm:max-w-[9rem]" aria-label="View as">
                  <option value="">Whole team</option>
                  {owners.map(o => <option key={o} value={o}>{o}</option>)}
                </select>
              </label>
            )}
            <label data-tour="as-of" className="flex items-center gap-2 rounded-full bg-surface px-3 py-1.5 text-sm ring-1 ring-line" title="Everything uses data up to the end of this day">
              <CalendarDays className="hidden h-4 w-4 text-muted sm:block" />
              <span className="hidden text-muted sm:inline">Data as of</span>
              <input type="date" value={asOf} min={meta?.as_of_min} max={meta?.as_of_max} onChange={e => e.target.value && setAsOf(e.target.value)}
                className="bg-transparent text-ink outline-none" aria-label="Data as of date" />
            </label>
            <button type="button" onClick={tour.start} className="rounded-full p-2 hover:bg-sunken" aria-label="Show tips for this screen" title="Show tips for this screen">
              <CircleHelp className="h-5 w-5" />
            </button>
            <button type="button" onClick={() => setTheme(t => (t === 'dark' ? 'light' : 'dark'))} className="rounded-full p-2 hover:bg-sunken"
              aria-label={theme === 'dark' ? 'Use light theme' : 'Use dark theme'}>
              {theme === 'dark' ? <Sun className="h-5 w-5" /> : <Moon className="h-5 w-5" />}
            </button>
          </div>
        </header>

        {route.view === 'chat' ? thread(false) : (
          <div className="flex-1 overflow-y-auto">
            {route.view === 'dashboard' && <Home asOf={asOf} owner={owner} owners={owners} dataVersion={dataVersion}
              refreshKey={refreshKey} tab={route.tab} onTab={t => { const h = `#/dashboard/${t}`; if (location.hash !== h) history.replaceState(null, '', h); setRoute(parseHash()) }}
              onAsk={askAnalyst} onNavigate={navigate} onChanged={tasksChanged} />}
            {route.view === 'actions' && <Actions asOf={asOf} owner={owner} owners={owners} dataVersion={dataVersion} refreshKey={refreshKey}
              onAsk={askAnalyst} onChanged={tasksChanged} />}
            {route.view === 'campaigns' && <Campaigns asOf={asOf} owner={owner} owners={owners} dataVersion={dataVersion} refreshKey={refreshKey}
              campaignId={route.id} onNavigate={navigate} onAsk={askAnalyst} onChanged={tasksChanged} />}
            {route.view === 'deals' && <Deals asOf={asOf} owner={owner} owners={owners} dataVersion={dataVersion} refreshKey={refreshKey}
              onAsk={askAnalyst} onChanged={tasksChanged} />}
          </div>
        )}
      </main>

      {route.view !== 'chat' && !drawer && (
        <div className="fixed bottom-5 right-5 z-30 flex flex-col items-end gap-2">
          {!askUsed && !tour.open && (
            <p className="max-w-[230px] rounded-2xl bg-surface px-3 py-2 text-xs leading-snug shadow-lg ring-1 ring-line">
              <span className="font-semibold">Ask AI</span> questions about your data, or tell it to do things: create tasks, move deals, stop campaigns. You confirm first.
            </p>
          )}
          <button type="button" data-tour="ask" onClick={openAsk} aria-label="Ask AI (Command K)"
            className={`relative inline-flex items-center gap-2 rounded-full bg-ink px-4 py-3 text-sm font-medium text-paper shadow-lg hover:shadow-xl ${!askUsed ? 'ring-4 ring-marigold/40' : ''}`}>
            {!askUsed && <span className="pulse-dot absolute -right-0.5 -top-0.5 h-3 w-3 rounded-full bg-marigold" aria-hidden />}
            <Sparkles className="h-4 w-4 text-marigold" /> Ask AI <kbd className="hidden rounded bg-paper/15 px-1.5 text-[10px] sm:inline">⌘K</kbd>
          </button>
        </div>
      )}
      {tour.open && <Tour key={route.view} view={route.view} onClose={tour.close} />}

      {/* Analyst drawer: chat without leaving the current screen */}
      {drawer && route.view !== 'chat' && (
        <>
          <div className="fixed inset-0 z-30 bg-black/10 lg:hidden" onClick={() => setDrawer(false)} />
          <aside className="fixed inset-y-0 right-0 z-40 flex w-full max-w-[520px] flex-col bg-paper shadow-2xl ring-1 ring-line" aria-label="Analyst chat">
            <div className="flex items-center gap-2 border-b border-line px-4 py-3">
              <p className="font-display text-base font-semibold">Analyst</p>
              <span className="text-xs text-muted">as of {asOf}</span>
              <div className="ml-auto flex items-center gap-1">
                <button type="button" onClick={() => { setDrawer(false); navigate('#/chat') }} className="rounded-full p-1.5 text-muted hover:bg-sunken hover:text-ink" aria-label="Open full chat"><Maximize2 className="h-4 w-4" /></button>
                <button type="button" onClick={() => { setCid(null); setMsgs([]) }} className="rounded-full px-2 py-1 text-xs text-muted hover:bg-sunken hover:text-ink">New</button>
                <button type="button" onClick={() => setDrawer(false)} className="rounded-full p-1.5 text-muted hover:bg-sunken hover:text-ink" aria-label="Close analyst"><X className="h-4 w-4" /></button>
              </div>
            </div>
            <div className="flex min-h-0 flex-1 flex-col">{thread(true)}</div>
          </aside>
        </>
      )}
    </div>
  )
}
