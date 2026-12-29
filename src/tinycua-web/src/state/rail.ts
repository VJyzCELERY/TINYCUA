/** Session rail helpers: times, day groups and the status filter (FR-031). */
import type { Session } from '../api/types'

export type RailFilter = 'all' | 'need' | 'live' | 'ended'

/** Pending approvals and live agents of one session; absent when unknown. */
export interface RailStatus {
  /** Pending approvals plus pending `ask_user` questions. */
  pending: number
  live: number
  /** Its agents stopped while the session was not open, and it was not opened since. */
  finished?: boolean
}

/** Status after a poll: a session whose last live agent stopped is finished until it runs again or needs you. */
export function nextRailStatus(prev: RailStatus | undefined, polled: RailStatus): RailStatus {
  const idle = polled.live === 0 && polled.pending === 0
  const stopped = (prev?.live ?? 0) > 0 || prev?.finished === true
  return { ...polled, finished: idle && stopped }
}

/** Milliseconds from a backend time (epoch seconds), epoch ms or an ISO string. */
export function toMs(value: string | number): number {
  if (typeof value === 'number') return value < 1e12 ? value * 1000 : value
  const n = Number(value)
  return Number.isFinite(n) ? toMs(n) : Date.parse(value)
}

/** "now", "5m", or a short absolute time from an hour on. */
export function relativeTime(value: string | number, now = Date.now()): string {
  const ms = toMs(value)
  const minutes = Math.floor((now - ms) / 60_000)
  if (minutes < 1) return 'now'
  if (minutes < 60) return `${minutes}m`
  const date = new Date(ms)
  const sameDay = new Date(now).toDateString() === date.toDateString()
  return sameDay
    ? date.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })
    : date.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

function dayLabel(ms: number, now: number): string {
  const day = (t: number) => new Date(t).toDateString()
  if (day(ms) === day(now)) return 'Today'
  if (day(ms) === day(now - 86_400_000)) return 'Yesterday'
  return new Date(ms).toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' })
}

/** Sessions grouped by the day of their last activity, newest first. */
export function dayGroups(sessions: Session[], now = Date.now()): { label: string; sessions: Session[] }[] {
  const sorted = [...sessions].sort((a, b) => toMs(b.updated_at) - toMs(a.updated_at))
  const groups: { label: string; sessions: Session[] }[] = []
  for (const s of sorted) {
    const label = dayLabel(toMs(s.updated_at), now)
    const last = groups.at(-1)
    if (last?.label === label) last.sessions.push(s)
    else groups.push({ label, sessions: [s] })
  }
  return groups
}

/** Sessions matching a filter; a session with unknown status is kept under All only. */
export function filterSessions(sessions: Session[], status: Record<string, RailStatus | undefined>, filter: RailFilter): Session[] {
  if (filter === 'all') return sessions
  return sessions.filter((s) => {
    const st = status[s.id]
    if (!st) return false
    if (filter === 'need') return st.pending > 0
    if (filter === 'live') return st.live > 0
    return st.live === 0 && st.pending === 0
  })
}
