import { formatDuration, sessionTotals } from '../state/away'
import { usePref } from '../state/prefs'
import type { SessionState } from '../state/session'
import { formatTps } from '../state/speed'
import { formatTokens } from './ContextBar'

/** Duration, tokens, workers by outcome, approvals and average t/s of the session (FR-062, FR-065). */
export function SessionTotals({ state }: { state: SessionState }) {
  const [showTps] = usePref('showTps')
  const t = sessionTotals(state)
  const workers = Object.entries(t.workers)
    .map(([status, n]) => `${n} ${status}`)
    .join(', ')
  return (
    <dl aria-label="Session totals" className="flex flex-wrap gap-x-4 gap-y-0.5 text-xs text-muted">
      <div>
        <dt className="inline">Duration </dt>
        <dd className="inline font-semibold text-ink">{formatDuration(t.durationSeconds)}</dd>
      </div>
      <div>
        <dt className="inline">Tokens </dt>
        <dd className="inline font-semibold text-ink" title={t.tokens.toLocaleString()}>
          {formatTokens(t.tokens)}
        </dd>
      </div>
      <div>
        <dt className="inline">Workers </dt>
        <dd className="inline font-semibold text-ink">{workers || 'none'}</dd>
      </div>
      <div>
        <dt className="inline">Approvals </dt>
        <dd className="inline font-semibold text-ink">{t.approvals}</dd>
      </div>
      {showTps === 'on' && (
        <div title="Estimated in your browser from stream timing, over calls watched since this page opened">
          <dt className="inline">Avg speed </dt>
          <dd className="inline font-semibold text-ink">{formatTps(t.averageTps)} since this page opened</dd>
        </div>
      )}
    </dl>
  )
}
