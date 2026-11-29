import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { X } from 'lucide-react'

type Step = { target: string; title: string; body: string }

const ASK: Step = {
  target: 'ask', title: 'Ask AI, or tell it to act',
  body: 'Ask anything about sponsors, campaigns, deals or cash: answers come from live data, and every number links to its source. You can also say "create a task…", "move this deal…" or "stop this campaign": it prepares the change and applies it only when you confirm. Shortcut: ⌘K / Ctrl+K.',
}

/** 2–3 step tips per screen, shown on the first visit (and again from the "?" button). */
export const TOURS: Record<string, Step[]> = {
  dashboard: [
    { target: 'kpis', title: 'Your numbers at a glance', body: 'Confirmed vs goal, qualified brands, cash collected, open pipeline and the projection at event day. Click any tile to open its deep dive below.' },
    { target: 'do-next', title: 'What to do next', body: 'The data raises these automatically (stalled deals, pace, campaigns to review). One click on "Add task" turns a suggestion into an owned, dated task.' },
    ASK,
  ],
  actions: [
    { target: 'suggested', title: 'Suggestions become tasks', body: 'Add one as a task in a click, edit it first, snooze it or dismiss it. Suggestions that already have a task are hidden.' },
    { target: 'board', title: 'Tasks that check themselves', body: 'Each task re-checks the data behind it, e.g. "4 of 5 stalled deals moved", and offers Mark done when the problem is resolved.' },
    ASK,
  ],
  campaigns: [
    { target: 'campaign-list', title: 'Campaigns needing a decision come first', body: 'Each row shows status, the scale / change / stop flag from the team\'s rules, budget used and open tasks. Open one to edit its status, owner, dates, goal or budget, and to record a decision with its reason.' },
    { target: 'new-campaign', title: 'Start something new', body: 'New campaigns appear immediately in the dashboard and the AI analyst can see them.' },
    ASK,
  ],
  deals: [
    { target: 'deal-board', title: 'Move sponsors through the pipeline', body: 'Drag a card or use "Move to…". Confirming asks for the value, lost asks for a reason, and every move can be undone. Red day counts mean the deal is stalled.' },
    { target: 'deal-tools', title: 'Find and add deals', body: 'Search, filter by campaign or show only stalled deals, switch to a table, or add a new deal. On confirmed deals, record the PO and payments to track cash collected.' },
    ASK,
  ],
  chat: [
    { target: 'composer', title: 'Ask, then act', body: 'Ask questions in plain language ("which campaigns should we stop and why?") or request an action ("create a task for Riya to chase stalled deals"). Changes show as a card and happen only when you click Confirm.' },
    { target: 'as-of', title: 'Answers use this date', body: 'The analyst answers with data up to the end of this day. Dotted numbers show their source when you hover; orange ones could not be traced to data.' },
  ],
}

const seenKey = (v: string) => `tour-seen-${v}`
const hasSeen = (v: string) => { try { return localStorage.getItem(seenKey(v)) === '1' } catch { return true } }
const markSeen = (v: string) => { try { localStorage.setItem(seenKey(v), '1') } catch { /* storage unavailable */ } }

export function useTour(view: string) {
  const [open, setOpen] = useState(false)
  useEffect(() => {
    setOpen(false)
    if (!TOURS[view] || hasSeen(view)) return
    const t = setTimeout(() => setOpen(true), 1200)  // let the screen render first
    return () => clearTimeout(t)
  }, [view])
  const close = useCallback(() => { markSeen(view); setOpen(false) }, [view])
  return { open, start: () => setOpen(true), close }
}

export default function Tour({ view, onClose }: { view: string; onClose: () => void }) {
  const steps = TOURS[view] ?? []
  const [i, setI] = useState(0)
  const [rect, setRect] = useState<DOMRect | null>(null)
  const [cardH, setCardH] = useState(260)
  const cardRef = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => { if (cardRef.current) setCardH(cardRef.current.offsetHeight) })
  const step = steps[i]

  const measure = useCallback(() => {
    const el = step && document.querySelector(`[data-tour="${step.target}"]`)
    setRect(el ? el.getBoundingClientRect() : null)
  }, [step])

  useLayoutEffect(() => {
    const el = step && document.querySelector(`[data-tour="${step.target}"]`)
    el?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
    const t = setTimeout(measure, 350)
    measure()
    return () => clearTimeout(t)
  }, [step, measure])
  useEffect(() => {
    const on = () => measure()
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    addEventListener('resize', on); addEventListener('scroll', on, true); addEventListener('keydown', key)
    return () => { removeEventListener('resize', on); removeEventListener('scroll', on, true); removeEventListener('keydown', key) }
  }, [measure, onClose])

  if (!step) return null
  const W = 340, pad = 8
  // place the card below the target if there is room, otherwise above; keep it on screen
  // place the card on the side of the target with room for it; otherwise keep it fully on screen
  const H = cardH + 16
  let pos: React.CSSProperties = { top: 120, left: Math.max(16, (innerWidth - W) / 2) }
  if (rect) {
    const left = Math.min(Math.max(16, rect.left + rect.width / 2 - W / 2), innerWidth - W - 16)
    const below = innerHeight - rect.bottom - pad, above = rect.top - pad
    const top = below >= H ? rect.bottom + pad + 12 : above >= H ? rect.top - pad - 12 - cardH
      : Math.min(Math.max(16, innerHeight - cardH - 16), Math.max(16, rect.top))
    pos = { top, left }
  }
  const last = i === steps.length - 1
  return createPortal(
    <div className="fixed inset-0 z-[60]" aria-live="polite">
      {rect ? (
        <div className="pointer-events-none fixed rounded-2xl ring-2 ring-marigold transition-all duration-200"
          style={{ top: rect.top - pad, left: rect.left - pad, width: rect.width + pad * 2, height: rect.height + pad * 2,
            boxShadow: '0 0 0 9999px rgba(15, 14, 40, 0.45)' }} />
      ) : <div className="fixed inset-0 bg-black/40" />}
      <div ref={cardRef} role="dialog" aria-label={`Tip ${i + 1} of ${steps.length}: ${step.title}`}
        className="fixed max-h-[80vh] overflow-y-auto rounded-2xl bg-surface p-4 shadow-2xl ring-1 ring-line" style={{ ...pos, width: W }}>
        <div className="flex items-start justify-between gap-2">
          <p className="text-xs text-muted">Tip {i + 1} of {steps.length}</p>
          <button type="button" onClick={onClose} aria-label="Close tips" className="-m-1 rounded-full p-1 text-muted hover:bg-sunken"><X className="h-4 w-4" /></button>
        </div>
        <p className="mt-1 font-display text-lg font-semibold">{step.title}</p>
        <p className="mt-1 text-sm leading-relaxed text-muted">{step.body}</p>
        <div className="mt-4 flex items-center gap-2">
          <button type="button" onClick={onClose} className="text-sm text-muted hover:text-ink">Skip</button>
          <div className="ml-auto flex gap-2">
            {i > 0 && <button type="button" onClick={() => setI(i - 1)} className="rounded-full px-3 py-1.5 text-sm ring-1 ring-line">Back</button>}
            <button type="button" autoFocus onClick={() => (last ? onClose() : setI(i + 1))} className="rounded-full bg-ink px-4 py-1.5 text-sm font-medium text-paper">
              {last ? 'Got it' : 'Next'}</button>
          </div>
        </div>
      </div>
    </div>,
    document.body,
  )
}
