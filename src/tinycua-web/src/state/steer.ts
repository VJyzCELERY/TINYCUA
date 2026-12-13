/** Sending a steering message to one agent, with the main-agent fallback (FR-029, FR-049). */
import { api, ApiError } from '../api/client'
import type { AgentSummary } from '../api/types'

const ENDED = new Set(['done', 'failed', 'cancelled'])

export type SteerOutcome = 'sent' | 'ended'

/**
 * Resume an agent with a message. Resolves 'ended' (nothing delivered) when the agent
 * is unknown, has ended, or the server answers 409; other errors reject.
 */
export async function steerAgent(agent: AgentSummary | undefined | null, text: string): Promise<SteerOutcome> {
  if (!agent || ENDED.has(agent.status)) return 'ended'
  try {
    await api.controlAgent(agent.id, 'resume', text)
    return 'sent'
  } catch (e) {
    if (e instanceof ApiError && e.status === 409) return 'ended'
    throw e
  }
}
