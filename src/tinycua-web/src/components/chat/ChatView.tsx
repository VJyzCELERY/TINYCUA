import { useState, type Dispatch } from 'react'
import { api, errorMessage } from '../../api/client'
import type { SessionAction, SessionState } from '../../state/session'
import { useAgentConversation } from '../../state/useAgentConversation'
import { AgentConversation } from './AgentConversation'
import { ApprovalCard } from './ApprovalCard'
import { Composer } from './Composer'

interface Props {
  sessionId: string
  state: SessionState
  dispatch: Dispatch<SessionAction>
}

/** Main-agent conversation: persisted history + live stream + approvals. */
export function ChatView({ sessionId, state, dispatch }: Props) {
  const [reload, setReload] = useState(0)
  const { items, live, busy, error, setError } = useAgentConversation(state.mainId, state, dispatch, reload)
  const approvals = Object.values(state.approvals).filter((a) => a.status === 'pending')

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

  return (
    <div className="flex h-full min-h-0 flex-col">
      <AgentConversation
        items={items}
        live={live}
        busy={busy}
        pendingUser={state.pendingUser}
        emptyText="How can I help?"
        className="mx-auto max-w-3xl px-4 py-6"
      >
        {approvals.map((approval) => (
          <ApprovalCard
            key={approval.id}
            approval={approval}
            agentLabel={agentLabel(approval.agentId)}
            onDecided={(id, approve) => dispatch({ type: 'approval-decided', id, approve })}
          />
        ))}
      </AgentConversation>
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
