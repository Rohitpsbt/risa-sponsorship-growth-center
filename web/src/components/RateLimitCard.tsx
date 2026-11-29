import { useEffect, useState } from 'react'
import { Hourglass } from 'lucide-react'

export default function RateLimitCard({ wait, daily, onRetry }: { wait: number; daily?: boolean; onRetry: () => void }) {
  const [left, setLeft] = useState(daily ? 0 : wait)
  useEffect(() => {
    if (daily || left <= 0) return
    const t = setTimeout(() => setLeft(l => l - 1), 1000)
    return () => clearTimeout(t)
  }, [left, daily])

  return (
    <div className="rounded-2xl border border-line bg-surface p-4" role="status">
      <div className="flex items-start gap-3">
        <Hourglass className="mt-0.5 h-5 w-5 shrink-0 text-marigold" />
        <div className="text-sm leading-relaxed">
          {daily ? (
            <>
              <p className="font-medium">The free Gemini quota for today is used up.</p>
              <p className="mt-1 text-muted">This prototype runs on Google's free tier, which caps requests per model per day.
                Your conversation and tasks are saved. The analyst answers again when the quota resets, or with a paid key.
                The dashboard keeps working meanwhile.</p>
            </>
          ) : (
            <>
              <p className="font-medium">The free Gemini API is rate-limited right now.</p>
              <p className="mt-1 text-muted">This prototype runs on Google's free tier, which allows a few requests per minute
                for each model, and one question can use 2 to 4. The app already tried its backup models. Nothing is broken
                and your conversation is kept.</p>
            </>
          )}
          {!daily && (
            <button type="button" disabled={left > 0} onClick={onRetry}
              className="mt-3 rounded-full bg-ink px-4 py-2 text-sm font-medium text-paper disabled:bg-sunken disabled:text-muted">
              {left > 0 ? `Retry in ${left}s` : 'Retry question'}
            </button>
          )}
        </div>
      </div>
    </div>
  )
}
