/** "Since you were away" digest and session totals (FR-061, FR-062). */
import type { StreamEvent } from '../api/types'
import { toMs } from './rail'
import type { SessionState } from './session'
import { averageTps } from './speed'

export interface SeenPoint {
  /** Highest persisted event seq the user has seen. */
  seq: number
  /** That event's time (seconds), to compare file change times with. */
  at: number
}

const key = (sessionId: string) => `tinycua-seen-${sessionId}`

export function readSeen(sessionId: string): SeenPoint | null {
  try {
    const value = JSON.parse(localStorage.getItem(key(sessionId)) ?? 'null') as Partial<SeenPoint> | null
    return value && typeof value.seq === 'number' && typeof value.at === 'number' ? { seq: value.seq, at: value.at } : null
  } catch {
    return null
  }
}

export function writeSeen(sessionId: string, point: SeenPoint): void {
  localStorage.setItem(key(sessionId), JSON.stringify(point))
}

export interface AwayDigest {
  finished: { workerId: string; summary: string }[]
  failed: { workerId: string; summary: string }[]
  /** Approvals requested since and still pending. */
  approvals: { id: string; tool: string; agentId: string | null }[]
  /** `ask_user` calls made since and still open (first question shown). */
  questions: { callId: string; question: string; agentId: string | null }[]
  empty: boolean
}

export function awayDigest(
  events: StreamEvent[],
  sinceSeq: number,
  pendingIds: Set<string>,
  openCallIds: Set<string> = new Set(),
): AwayDigest {
  const after = events.filter((e) => e.seq !== null && e.seq > sinceSeq)
  const reports = after
    .filter((e) => e.type === 'worker.finished')
    .map((e) => ({ workerId: String(e.payload.worker_id ?? e.agent_run_id), status: String(e.payload.status), summary: String(e.payload.summary ?? '') }))
  const finished = reports.filter((r) => r.status === 'done').map(({ workerId, summary }) => ({ workerId, summary }))
  const failed = reports.filter((r) => r.status !== 'done').map(({ workerId, summary }) => ({ workerId, summary }))
  const approvals = after
    .filter((e) => e.type === 'approval.requested' && pendingIds.has(String(e.payload.id)))
    .map((e) => ({ id: String(e.payload.id), tool: String(e.payload.tool ?? 'tool'), agentId: e.agent_run_id }))
  const questions = after
    .filter((e) => e.type === 'question.asked' && openCallIds.has(String(e.payload.call_id)))
    .map((e) => ({
      callId: String(e.payload.call_id),
      question: String((e.payload.questions as { question?: unknown }[] | undefined)?.[0]?.question ?? 'A question'),
      agentId: e.agent_run_id,
    }))
  const count = finished.length + failed.length + approvals.length + questions.length
  return { finished, failed, approvals, questions, empty: count === 0 }
}

export interface SessionTotals {
  durationSeconds: number
  tokens: number
  workers: Record<string, number>
  approvals: number
  /** Average output t/s over calls watched since the page opened. */
  averageTps: number | null
}

export function sessionTotals(state: SessionState, now = Date.now()): SessionTotals {
  const agents = Object.values(state.agents)
  const starts = agents.map((a) => toMs(a.created_at)).filter(Number.isFinite)
  const live = agents.some((a) => a.ended_at == null)
  const ends = agents.map((a) => (a.ended_at == null ? now : toMs(a.ended_at)))
  const durationSeconds = starts.length ? Math.round(((live ? now : Math.max(...ends)) - Math.min(...starts)) / 1000) : 0
  const workers: Record<string, number> = {}
  for (const a of agents) if (a.role === 'information_digester') workers[a.status] = (workers[a.status] ?? 0) + 1
  return {
    durationSeconds,
    tokens: Object.values(state.usage).reduce((sum, u) => sum + u.total, 0),
    workers,
    approvals: Object.keys(state.approvals).length,
    averageTps: averageTps(Object.values(state.calls).flat()),
  }
}

export function formatDuration(seconds: number): string {
  const h = Math.floor(seconds / 3600)
  const m = Math.floor((seconds % 3600) / 60)
  const s = seconds % 60
  return h ? `${h}h ${m}m` : m ? `${m}m ${s}s` : `${s}s`
}
