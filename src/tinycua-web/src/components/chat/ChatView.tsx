import { useEffect, useMemo, useRef, useState, type Dispatch } from 'react'
import { api, errorMessage } from '../../api/client'
import type { TraceMessage } from '../../api/types'
import { buildChat } from '../../state/chat'
import { isActive, type SessionAction, type SessionState } from '../../state/session'
import { ApprovalCard } from './ApprovalCard'
import { Composer } from './Composer'
import { AssistantBlock, ChatItemView, UserBubble } from './Messages'

interface Props {
  sessionId: string
  state: SessionState
  dispatch: Dispatch<SessionAction>
}

/** Main-agent conversation: persisted history + live stream + approvals. */
export function ChatView({ sessionId, state, dispatch }: Props) {
  const [messages, setMessages] = useState<TraceMessage[]>([])
  const [error, setError] = useState<string | null>(null)
  const [reload, setReload] = useState(0)
  const { mainId } = state
  const busy = isActive(mainId ? state.agents[mainId]?.status : undefined)
  const busyRef = useRef(busy)
  const bottom = useRef<HTMLDivElement>(null)

  useEffect(() => {
    busyRef.current = busy
  }, [busy])

  useEffect(() => {
    if (!mainId) return
    let cancelled = false
    api
      .agentMessages(mainId)
      .then((rows) => {
        if (cancelled) return
        setMessages(rows)
        if (!busyRef.current) dispatch({ type: 'synced' })
      })
      .catch((e: unknown) => !cancelled && setError(errorMessage(e)))
    return () => {
      cancelled = true
    }
  }, [mainId, state.mainSettled, reload, dispatch])

  const items = useMemo(() => buildChat(messages), [messages])
  const persistedCalls = useMemo(
    () => new Set(messages.flatMap((m) => (m.tool_calls ?? []).map((c) => c.id))),
    [messages],
  )
  const live = state.live.filter((s) => s.kind === 'text' || !persistedCalls.has(s.id))
  const approvals = Object.values(state.approvals).filter((a) => a.status === 'pending')

  useEffect(() => {
    bottom.current?.scrollIntoView?.({ block: 'end' })
  }, [items.length, state.live, approvals.length])

  function send(text: string) {
    setError(null)
    dispatch({ type: 'send', text })
    api
      .sendMessage(sessionId, text)
      .then((result) => {
        dispatch({ type: 'main', id: result.main_id })
        setReload((n) => n + 1)
      })
      .catch((e: unknown) => {
        dispatch({ type: 'send-failed', text })
        setError(errorMessage(e))
      })
  }

  function stop() {
    api.interrupt(sessionId).catch((e: unknown) => setError(errorMessage(e)))
  }

  const agentLabel = (id: string | null) => (id && state.agents[id]?.role) || 'agent'
  const empty = items.length === 0 && live.length === 0 && state.pendingUser.length === 0

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex-1 overflow-y-auto" aria-live="polite">
        <div className="mx-auto max-w-3xl space-y-4 px-4 py-6">
          {empty && <p className="pt-20 text-center text-neutral-500">How can I help?</p>}
          {items.map((item) => (
            <ChatItemView key={item.seq} item={item} />
          ))}
          {state.pendingUser.map((text, i) => (
            <UserBubble key={`pending-${i}`} text={text} />
          ))}
          {live.map((segment, i) =>
            segment.kind === 'text' ? (
              <AssistantBlock key={`live-${i}`} text={segment.content} reasoning={segment.reasoning} />
            ) : (
              <AssistantBlock key={`live-${i}`} text="" reasoning="" tools={[segment]} />
            ),
          )}
          {busy && live.length === 0 && <p className="animate-pulse text-sm text-neutral-500">Thinking…</p>}
          {approvals.map((approval) => (
            <ApprovalCard
              key={approval.id}
              approval={approval}
              agentLabel={agentLabel(approval.agentId)}
              onDecided={(id, approve) => dispatch({ type: 'approval-decided', id, approve })}
            />
          ))}
          <div ref={bottom} />
        </div>
      </div>
      <div className="mx-auto w-full max-w-3xl px-4 pb-4">
        {error && (
          <p role="alert" className="mb-2 text-sm text-red-600 dark:text-red-400">
            {error}
          </p>
        )}
        <Composer busy={busy} onSend={send} onStop={stop} />
      </div>
    </div>
  )
}
