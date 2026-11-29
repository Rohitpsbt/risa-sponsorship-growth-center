import { useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import type { Span } from '../lib/api'

/** Wrap each traced number in a markdown link '[24](#n-3)' so react-markdown can render it as a provenance chip. */
function inject(text: string, spans: Span[]) {
  let out = text
  const sorted = spans.map((s, i) => ({ ...s, i })).filter(s => s.kind !== 'trivial').sort((a, b) => b.start - a.start)
  for (const s of sorted) {
    const before = out.slice(0, s.start)
    // skip numbers inside inline code or existing links, where link syntax would break rendering
    if ((before.match(/`/g) || []).length % 2 === 1 || /\]\([^)]*$/.test(before)) continue
    out = before + `[${out.slice(s.start, s.end)}](#n-${s.i})` + out.slice(s.end)
  }
  return out
}

const KIND_TEXT: Record<string, string> = {
  traced: 'From live data',
  derived: 'Calculated in the answer',
  untraced: 'Not found in any data tool result. Verify before using.',
}

function Num({ span, children }: { span: Span; children: React.ReactNode }) {
  const [open, setOpen] = useState(false)
  const src = span.source
  return (
    <span className="relative inline-block">
      <button
        type="button"
        className="num"
        data-kind={span.kind}
        onMouseEnter={() => setOpen(true)}
        onMouseLeave={() => setOpen(false)}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        onClick={() => setOpen(o => !o)}
        aria-label={`${span.text}: ${KIND_TEXT[span.kind]}${src ? `, ${src.label}` : ''}`}
      >
        {children}
      </button>
      {open && (
        <span role="tooltip" className="absolute left-1/2 top-full z-30 mt-2 w-64 -translate-x-1/2 rounded-xl border border-line bg-surface p-3 text-left text-xs leading-relaxed text-ink shadow-lg">
          <span className={`block font-semibold ${span.kind === 'untraced' ? 'text-warn' : 'text-ink'}`}>{KIND_TEXT[span.kind]}</span>
          {src && (
            <>
              <span className="mt-1 block text-muted">{src.label}</span>
              {src.tool && <span className="mt-1 block text-muted">Source: {src.tool}{src.as_of ? `, as of ${src.as_of}` : ''}</span>}
            </>
          )}
        </span>
      )}
    </span>
  )
}

export default function AnswerText({ text, spans }: { text: string; spans: Span[] }) {
  return (
    <div className="answer prose max-w-none prose-p:my-2 prose-li:my-0.5 prose-headings:mb-2 prose-headings:mt-4">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          a: ({ href, children }) => {
            const m = href?.match(/^#n-(\d+)$/)
            if (m && spans[+m[1]]) return <Num span={spans[+m[1]]}>{children}</Num>
            return <a href={href} target="_blank" rel="noreferrer">{children}</a>
          },
        }}
      >
        {inject(text, spans)}
      </ReactMarkdown>
    </div>
  )
}
