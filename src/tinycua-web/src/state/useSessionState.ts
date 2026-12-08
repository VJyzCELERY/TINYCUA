import { useEffect, useReducer } from 'react'
import { api, urls } from '../api/client'
import { useEventStream } from '../api/useEventStream'
import { initialSessionState, sessionReducer } from './session'

/** Live store for one session: REST snapshots + the SSE event stream. */
export function useSessionState(sessionId: string) {
  const [state, dispatch] = useReducer(sessionReducer, undefined, initialSessionState)
  const stream = useEventStream(urls.events(sessionId), (event) => dispatch({ type: 'event', event }))

  useEffect(() => {
    api.listAgents(sessionId).then((agents) => dispatch({ type: 'agents', agents }), () => {})
    api.pendingApprovals(sessionId).then((approvals) => dispatch({ type: 'approvals', approvals }), () => {})
  }, [sessionId])

  return { state, dispatch, stream }
}
