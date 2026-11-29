import { useEffect, useRef } from 'react'
import type { Msg } from '../lib/api'
import AssistantMessage from './AssistantMessage'
import { Composer, EmptyState } from './Shell'

const DRAWER_SUGGESTIONS = [
  'What should the team focus on this week?',
  'Which deals are closest to confirming?',
  "What's overdue on the task board?",
]

/** The conversation itself. Rendered full-page (Analyst view) or inside the right-side drawer. */
export default function ChatThread({ msgs, busy, dataVersion, owners, asOf, actor, compact, onSend, onRerun, onUpdate }: {
  msgs: Msg[]; busy: boolean; dataVersion: string; owners: string[]; asOf: string; actor?: string; compact?: boolean
  onSend: (q: string) => void; onRerun: (m: Msg) => void; onUpdate: (m: Msg) => void
}) {
  const bottom = useRef<HTMLDivElement>(null)
  useEffect(() => { bottom.current?.scrollIntoView({ behavior: 'smooth', block: 'end' }) }, [msgs])
  const width = compact ? 'max-w-none' : 'max-w-3xl'

  if (msgs.length === 0) {
    return compact ? (
      <div className="flex h-full flex-col">
        <div className="flex-1 overflow-y-auto px-5 py-6">
          <p className="font-display text-2xl font-semibold"><span className="greeting">Ask the analyst</span></p>
          <p className="mt-2 text-sm text-muted">Answers come from live sponsorship data as of {asOf}. Every figure links to its source.</p>
          <div className="mt-5 space-y-2">
            {DRAWER_SUGGESTIONS.map(q => (
              <button key={q} type="button" onClick={() => onSend(q)}
                className="block w-full rounded-xl bg-surface px-4 py-3 text-left text-sm ring-1 ring-line hover:ring-marigold">{q}</button>
            ))}
          </div>
        </div>
        <div className="px-4 pb-4"><Composer onSend={onSend} busy={busy} autoFocus /></div>
      </div>
    ) : (
      <>
        <div className="flex flex-1 flex-col overflow-y-auto"><EmptyState onSend={onSend} /></div>
        <div data-tour="composer" className="mx-auto w-full max-w-3xl px-4 pb-6 pt-2"><Composer onSend={onSend} busy={busy} autoFocus /></div>
      </>
    )
  }

  return (
    <>
      <div className="flex-1 overflow-y-auto">
        <div className={`mx-auto flex w-full ${width} flex-col gap-8 px-4 py-6 ${compact ? 'sm:px-5' : ''}`}>
          {msgs.map(m => m.role === 'user' ? (
            <div key={m.localKey} className="flex justify-end">
              <p className="max-w-[85%] whitespace-pre-wrap rounded-3xl rounded-br-lg bg-sunken px-5 py-3 text-[15px] leading-relaxed">{m.content}</p>
            </div>
          ) : (
            <AssistantMessage key={m.localKey} msg={m} owners={owners} asOf={asOf} actor={actor}
              stale={!!m.payload.data_version && !!dataVersion && m.payload.data_version !== dataVersion && !m.live}
              onSend={onSend} onRetry={onSend} onRerun={onRerun} onUpdate={onUpdate} />
          ))}
          <div ref={bottom} />
        </div>
      </div>
      <div data-tour="composer" className={`mx-auto w-full ${width} px-4 pb-5 pt-2`}>
        <Composer onSend={onSend} busy={busy} />
        <p className="mt-2 text-center text-[11px] text-muted">Answers use sponsorship data up to {asOf}. Dotted figures show their source; orange ones could not be traced.</p>
      </div>
    </>
  )
}
