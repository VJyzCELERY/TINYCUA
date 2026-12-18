import { useEffect, useReducer, useRef } from 'react'
import type { StreamEvent } from '../api/types'
import { api, urls } from '../api/client'
import { useEventStream } from '../api/useEventStream'
import { initialSessionState, sessionReducer } from './session'

/** Live store for one session: REST snapshots + the SSE event stream. */
export function useSessionState(sessionId: string, onEvent?: (event: StreamEvent) => void) {
  const [state, dispatch] = useReducer(sessionReducer, undefined, initialSessionState)
  const listener = useRef(onEvent)
  useEffect(() => {
    listener.current = onEvent
  })
  const stream = useEventStream(urls.events(sessionId), (event) => {
    dispatch({ type: 'event', event })
    listener.current?.(event)
  })

  // A reconnect mid-turn may have dropped live text (FR-054).
  const previous = useRef(stream)
  useEffect(() => {
    if (previous.current === 'reconnecting' && stream === 'open') dispatch({ type: 'reconnected' })
    previous.current = stream
  }, [stream])

  // Refetch on open and after a rewind cleared the store.
  const rewinds = state.rewinds
  useEffect(() => {
    api.listAgents(sessionId).then((agents) => dispatch({ type: 'agents', agents }), () => {})
    api.pendingApprovals(sessionId).then((approvals) => dispatch({ type: 'approvals', approvals }), () => {})
    api.pendingQuestions(sessionId).then((questions) => dispatch({ type: 'questions', questions }), () => {})
  }, [sessionId, rewinds])

  return { state, dispatch, stream }
}
