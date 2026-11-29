import { useState } from 'react'
import { Copy, Download, RefreshCw, ThumbsDown, ThumbsUp, Check } from 'lucide-react'
import { api, inr, type Badge, type Msg, type Proposal } from '../lib/api'
import AnswerText from './AnswerText'
import AutoChart from './AutoChart'
import ProposalCard from './ProposalCard'
import ChangeCard from './manage/ChangeCard'
import RateLimitCard from './RateLimitCard'
import ThinkingSteps from './ThinkingSteps'

const BADGE_STYLE: Record<Badge['level'], string> = {
  grounded: 'text-grounded bg-grounded/10',
  judgement: 'text-grounded bg-grounded/10',
  warn: 'text-warn bg-warn/10',
  limit: 'text-limit bg-limit/10',
  none: 'text-muted bg-sunken',
}

const humanize = (label: string) => {
  const t = label.replace(/_inr$/i, '').replace(/_/g, ' ')
  return t.charAt(0).toUpperCase() + t.slice(1)
}

function Spark({ busy }: { busy?: boolean }) {
  return (
    <svg viewBox="0 0 24 24" className={`h-6 w-6 shrink-0 ${busy ? 'animate-spin [animation-duration:3s]' : ''}`} aria-hidden>
      <path d="M12 2c.6 4.8 2.9 7.4 8 8-5.1.6-7.4 3.2-8 8-.6-4.8-2.9-7.4-8-8 5.1-.6 7.4-3.2 8-8Z" fill="var(--color-marigold)" />
    </svg>
  )
}

export default function AssistantMessage({ msg, stale, owners, asOf, actor, onSend, onRerun, onRetry, onUpdate }: {
  msg: Msg; stale: boolean; owners: string[]; asOf?: string; actor?: string
  onSend: (q: string) => void; onRerun: (m: Msg) => void; onRetry: (q: string) => void
  onUpdate: (m: Msg) => void
}) {
  const p = msg.payload
  const [copied, setCopied] = useState(false)
  const live = !!msg.live

  const setProposal = (i: number, np: Proposal) => {
    const proposals = [...(p.proposals ?? [])]
    proposals[i] = np
    onUpdate({ ...msg, payload: { ...p, proposals } })
  }
  const rate = async (r: number) => {
    if (msg.id) await api.feedback(msg.id, r).catch(() => {})
    onUpdate({ ...msg, payload: { ...p, feedback: r } })
  }
  const copy = async () => {
    await navigator.clipboard.writeText(msg.content)
    setCopied(true); setTimeout(() => setCopied(false), 1500)
  }
  const exportMd = () => {
    const md = `# ${p.question ?? 'Answer'}\n\n_As of ${p.as_of}, ${p.badge?.label ?? ''}_\n\n${msg.content}\n`
    const a = document.createElement('a')
    a.href = URL.createObjectURL(new Blob([md], { type: 'text/markdown' }))
    a.download = `analyst-answer-${msg.id ?? 'draft'}.md`
    a.click()
  }

  return (
    <div className="flex gap-3 sm:gap-4">
      <Spark busy={live} />
      <div className="min-w-0 flex-1">
        {live ? (
          <ThinkingSteps steps={msg.live!.steps} live thinking={msg.live!.thinking} />
        ) : p.kind === 'rate_limited' ? (
          <RateLimitCard wait={p.wait ?? 30} daily={p.daily} onRetry={() => onRetry(p.question ?? '')} />
        ) : msg.error ? (
          <p className="rounded-2xl border border-warn/40 bg-warn/5 p-4 text-sm">{msg.content}</p>
        ) : (
          <div className="reveal">
            <div className="mb-1 flex flex-wrap items-center gap-2">
              {p.badge && (
                <span title={p.badge.detail} className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${BADGE_STYLE[p.badge.level]}`}>
                  {p.badge.label}
                </span>
              )}
              {p.as_of && <span className="text-xs text-muted">Data as of {p.as_of}</span>}
            </div>
            <ThinkingSteps steps={p.steps ?? []} />

            {p.changes && (
              <div className="mb-3 rounded-2xl border border-line bg-marigold-soft/60 px-4 py-3 text-sm">
                {p.changes.length ? (
                  <>
                    <p className="font-medium">What changed since the earlier answer</p>
                    <ul className="mt-1 space-y-0.5">
                      {p.changes.map(c => {
                        const money = /inr/i.test(c.label)
                        const f = (v: number) => (money ? inr(v) : v.toLocaleString('en-IN'))
                        return (
                          <li key={c.label}>{humanize(c.label)}: <s className="text-muted">{f(c.old)}</s>{' '}
                            <span className="font-semibold">{f(c.new)}</span></li>
                        )
                      })}
                    </ul>
                  </>
                ) : <p>The figures used in the earlier answer are unchanged.</p>}
              </div>
            )}

            {stale && (
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-marigold/50 bg-marigold-soft/50 px-4 py-2.5 text-sm">
                <span>The sponsorship data has changed since this answer.</span>
                <button type="button" onClick={() => onRerun(msg)} className="inline-flex items-center gap-1.5 rounded-full bg-ink px-3 py-1.5 text-xs font-medium text-paper">
                  <RefreshCw className="h-3.5 w-3.5" /> Re-run with current data
                </button>
              </div>
            )}

            <AnswerText text={msg.content} spans={p.provenance ?? []} />

            {!!p.charts?.length && (
              <div className={`mt-4 grid gap-3 ${p.charts.length > 1 ? 'lg:grid-cols-2' : ''}`}>
                {p.charts.map((c, i) => <AutoChart key={i} chart={c} />)}
              </div>
            )}

            {!!p.proposals?.length && (
              <div className="mt-4 space-y-3">
                {p.proposals.map((pr, i) => pr.type === 'deal_update' || pr.type === 'campaign_change'
                  ? <ChangeCard key={i} proposal={pr} index={i} messageId={msg.id} asOf={asOf ?? pr.effective_date} actor={actor} onChange={np => setProposal(i, np)} />
                  : <ProposalCard key={i} proposal={pr} index={i} messageId={msg.id} owners={owners} onChange={np => setProposal(i, np)} />)}
              </div>
            )}

            <div className="mt-3 flex flex-wrap items-center gap-1 text-muted">
              <IconBtn label={copied ? 'Copied' : 'Copy answer'} onClick={copy}>{copied ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />}</IconBtn>
              <IconBtn label="Good answer" pressed={p.feedback === 1} onClick={() => rate(1)}><ThumbsUp className="h-4 w-4" /></IconBtn>
              <IconBtn label="Bad answer" pressed={p.feedback === -1} onClick={() => rate(-1)}><ThumbsDown className="h-4 w-4" /></IconBtn>
              <IconBtn label="Download as Markdown" onClick={exportMd}><Download className="h-4 w-4" /></IconBtn>
              {p.model && <span className="ml-2 text-[11px] opacity-70">{p.model}</span>}
            </div>

            {!!p.followups?.length && (
              <div className="mt-3 flex flex-wrap gap-2">
                {p.followups.map(f => (
                  <button key={f} type="button" onClick={() => onSend(f)}
                    className="rounded-full border border-line bg-surface px-3 py-1.5 text-sm hover:border-marigold">
                    {f}
                  </button>
                ))}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  )
}

function IconBtn({ label, onClick, pressed, children }: { label: string; onClick: () => void; pressed?: boolean; children: React.ReactNode }) {
  return (
    <button type="button" aria-label={label} title={label} aria-pressed={pressed} onClick={onClick}
      className={`rounded-full p-2 hover:bg-sunken hover:text-ink ${pressed ? 'text-ink bg-sunken' : ''}`}>
      {children}
    </button>
  )
}
