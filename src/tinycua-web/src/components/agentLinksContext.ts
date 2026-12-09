import { createContext, useContext } from 'react'
import type { AgentSummary } from '../api/types'

export interface AgentLinksValue {
  agents: Record<string, AgentSummary>
  select: (id: string) => void
}

export const AgentLinksContext = createContext<AgentLinksValue | null>(null)

/** The surrounding AgentLinks value, or null outside a provider. */
export function useAgentLinks(): AgentLinksValue | null {
  return useContext(AgentLinksContext)
}
