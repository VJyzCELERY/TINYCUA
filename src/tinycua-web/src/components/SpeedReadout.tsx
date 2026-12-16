import { usePref } from '../state/prefs'
import type { CallRecord } from '../state/session'
import { averageTps, formatTps } from '../state/speed'

const LIVE_TIP = 'Estimated in your browser from stream timing'
const UNKNOWN_TIP = 'Speed is only measured while this page is open'

/** "≈ 42 t/s" for an agent's latest call, average on hover; nothing when the Display setting is off (FR-065, FR-066). */
export function SpeedReadout({ calls, tps, className = '' }: { calls?: CallRecord[]; tps?: number | null; className?: string }) {
  const [show] = usePref('showTps')
  if (show === 'off') return null
  if (calls !== undefined && calls.length === 0) return null
  const value = tps !== undefined ? tps : (calls?.at(-1)?.tps ?? null)
  if (calls === undefined && tps === undefined) return null
  const average = calls ? averageTps(calls) : null
  const tip = value === null ? UNKNOWN_TIP : calls && calls.length > 1 ? `${LIVE_TIP}. Average ${formatTps(average)} over this agent's watched calls.` : LIVE_TIP
  return (
    <span className={`block text-xs text-muted tabular-nums ${className}`} title={tip} aria-label={value === null ? 'Speed unknown' : `${formatTps(value)}, estimated`}>
      {formatTps(value)}
    </span>
  )
}
