/** Worker selection and status wording shared by the worker row and agent lists. */
import type { AgentSummary } from '../api/types'

export const WORKER_ROLE = 'information_digester'

const ROW_STATUSES = new Set(['pending', 'running', 'paused', 'awaiting_approval'])

/** Workers the row above the composer shows: running, paused or held (FR-028). */
export function rowWorkers(agents: AgentSummary[]): AgentSummary[] {
  return agents.filter((a) => a.role === WORKER_ROLE && (ROW_STATUSES.has(a.status) || a.hold))
}

/**
 * Status wording that depends on the main turn: a worker paused (not held) while
 * the main agent replies was paused by the user's message (FR-043).
 */
export function agentStatusLabel(agent: AgentSummary, mainBusy: boolean): string | undefined {
  if (agent.status !== 'paused') return undefined
  if (agent.hold) return 'Held'
  return mainBusy ? 'Paused for your message' : 'Paused'
}

/** Where resume goes: an interrupted subagent resumes through its worker (FR-046). */
export function resumeTarget(agent: AgentSummary): { id: string; viaWorker: boolean } {
  if (agent.status === 'interrupted' && agent.role !== WORKER_ROLE && agent.worker_id) {
    return { id: agent.worker_id, viaWorker: true }
  }
  return { id: agent.id, viaWorker: false }
}
