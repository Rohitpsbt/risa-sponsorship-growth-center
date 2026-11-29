import { useCallback, useEffect, useRef, useState } from 'react'
import { X } from 'lucide-react'

export const STAGE_LABEL: Record<string, string> = {
  prospecting: 'Prospecting', contacted: 'Contacted', proposal_sent: 'Proposal sent', negotiating: 'Negotiating',
  partner_confirmed: 'Confirmed', lost: 'Lost', withdrawn: 'Withdrawn',
}
export const OPEN_STAGES = ['prospecting', 'contacted', 'proposal_sent', 'negotiating']

export const STATUS_STYLE: Record<string, { label: string; dot: string }> = {
  active: { label: 'Active', dot: 'bg-scale' },
  paused: { label: 'Paused', dot: 'bg-change' },
  stopped: { label: 'Stopped', dot: 'bg-stop' },
  completed: { label: 'Completed', dot: 'bg-muted' },
}

export function StatusDot({ status }: { status: string }) {
  const s = STATUS_STYLE[status] ?? STATUS_STYLE.active
  return <span className="inline-flex items-center gap-1.5 text-xs"><span className={`h-2 w-2 rounded-full ${s.dot}`} aria-hidden />{s.label}</span>
}

export type ToastState = { text: string; tone?: 'ok' | 'error'; action?: { label: string; run: () => void } } | null

/** One toast at a time; an action (e.g. Undo) keeps it up longer. */
export function useToast() {
  const [toast, setToast] = useState<ToastState>(null)
  const timer = useRef<number | undefined>(undefined)
  const show = useCallback((t: ToastState, ms?: number) => {
    window.clearTimeout(timer.current)
    setToast(t)
    if (t) timer.current = window.setTimeout(() => setToast(null), ms ?? (t.action ? 6500 : t.tone === 'error' ? 6000 : 3500))
  }, [])
  useEffect(() => () => window.clearTimeout(timer.current), [])
  const node = toast && (
    <div role={toast.tone === 'error' ? 'alert' : 'status'}
      className={`fixed bottom-6 left-1/2 z-50 flex max-w-[92vw] -translate-x-1/2 items-center gap-3 rounded-full px-4 py-2 text-sm shadow-lg ${toast.tone === 'error' ? 'bg-stop text-white' : 'bg-ink text-paper'}`}>
      <span>{toast.text}</span>
      {toast.action && <button type="button" onClick={() => { toast.action!.run(); setToast(null) }} className="font-semibold underline underline-offset-2">{toast.action.label}</button>}
    </div>
  )
  return { show, node }
}

export function Modal({ title, onClose, children, wide }: { title: string; onClose: () => void; children: React.ReactNode; wide?: boolean }) {
  useEffect(() => {
    const on = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    addEventListener('keydown', on)
    return () => removeEventListener('keydown', on)
  }, [onClose])
  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-black/30 p-4" onClick={onClose}>
      <div role="dialog" aria-modal="true" aria-label={title} onClick={e => e.stopPropagation()}
        className={`max-h-[90vh] w-full overflow-y-auto rounded-2xl bg-surface p-5 shadow-2xl ring-1 ring-line ${wide ? 'max-w-2xl' : 'max-w-md'}`}>
        <div className="mb-4 flex items-start justify-between gap-3">
          <h2 className="font-display text-xl font-semibold">{title}</h2>
          <button type="button" onClick={onClose} aria-label="Close" className="rounded-full p-1.5 text-muted hover:bg-sunken"><X className="h-4 w-4" /></button>
        </div>
        {children}
      </div>
    </div>
  )
}

export const field = 'w-full rounded-lg border border-line bg-paper px-3 py-2 text-sm text-ink'
export const primaryBtn = 'rounded-full bg-ink px-4 py-2 text-sm font-medium text-paper disabled:opacity-50'
export const ghostBtn = 'rounded-full px-4 py-2 text-sm text-muted hover:bg-sunken hover:text-ink'
