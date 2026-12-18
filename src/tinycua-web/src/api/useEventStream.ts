import { useEffect, useRef, useState } from 'react'
import type { StreamEvent } from './types'

/** Named SSE event types from the contract (EventSource needs one listener each). */
export const EVENT_TYPES = [
  'agent.created',
  'agent.status',
  'llm.delta',
  'llm.tool_delta',
  'llm.usage',
  'tool.started',
  'tool.finished',
  'run.steered',
  'approval.requested',
  'approval.decided',
  'question.asked',
  'question.answered',
  'worker.finished',
  'screen.frame',
  'message',
  'session.rewound',
] as const

export type StreamStatus = 'connecting' | 'open' | 'reconnecting'

/**
 * Subscribe to a session's SSE stream. The browser's EventSource reconnects on
 * its own and sends `Last-Event-ID`, so replay after a drop is automatic.
 */
export function useEventStream(url: string | null, onEvent: (event: StreamEvent) => void) {
  const handler = useRef(onEvent)
  const [status, setStatus] = useState<StreamStatus>('connecting')

  useEffect(() => {
    handler.current = onEvent
  }, [onEvent])

  useEffect(() => {
    if (!url || typeof EventSource === 'undefined') return
    const source = new EventSource(url)
    const listener = (message: MessageEvent<string>) => {
      try {
        handler.current(JSON.parse(message.data) as StreamEvent)
      } catch {
        // Ignore malformed frames; the stream continues.
      }
    }
    source.onopen = () => setStatus('open')
    source.onerror = () => setStatus('reconnecting')
    for (const type of EVENT_TYPES) source.addEventListener(type, listener)
    return () => source.close()
  }, [url])

  return status
}
