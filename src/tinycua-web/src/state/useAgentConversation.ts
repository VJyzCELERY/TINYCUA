import { useEffect, useMemo, useRef, useState, type Dispatch } from 'react'
import { api, errorMessage } from '../api/client'
import type { TraceMessage } from '../api/types'
import { buildChat } from './chat'
import { isActive, type LiveSegment, type SessionAction, type SessionState } from './session'

const NO_SEGMENTS: LiveSegment[] = []

/**
 * One agent's conversation: persisted messages plus its live stream.
 *
 * Messages are refetched whenever the agent settles (or `reloadKey` changes);
 * a fetch while the agent is idle clears its live buffer. Live segments up to
 * the last tool call already persisted are dropped, since the history covers them.
 */
export function useAgentConversation(
  agentId: string | null,
  state: SessionState,
  dispatch: Dispatch<SessionAction>,
  reloadKey = 0,
) {
  const [messages, setMessages] = useState<TraceMessage[]>([])
  const [error, setError] = useState<string | null>(null)
  const busy = isActive(agentId ? state.agents[agentId]?.status : undefined)
  const busyRef = useRef(busy)
  const settled = agentId ? (state.settled[agentId] ?? 0) : 0

  useEffect(() => {
    busyRef.current = busy
  }, [busy])

  useEffect(() => {
    if (!agentId) return
    let cancelled = false
    api
      .agentMessages(agentId)
      .then((rows) => {
        if (cancelled) return
        setMessages(rows)
        if (!busyRef.current) dispatch({ type: 'synced', agentId })
      })
      .catch((e: unknown) => !cancelled && setError(errorMessage(e)))
    return () => {
      cancelled = true
    }
  }, [agentId, settled, reloadKey, state.rewinds, dispatch])

  const items = useMemo(() => buildChat(messages), [messages])
  const segments = (agentId && state.live[agentId]) || NO_SEGMENTS
  const live = useMemo(() => {
    const persisted = new Set(messages.flatMap((m) => (m.tool_calls ?? []).map((c) => c.id)))
    return segments.slice(segments.findLastIndex((s) => s.kind === 'tool' && persisted.has(s.id)) + 1)
  }, [messages, segments])

  return { messages, items, live, busy, error, setError }
}
