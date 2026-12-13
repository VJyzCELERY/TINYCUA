import { useCallback, useEffect, useReducer, useState, type Dispatch, type ReactNode } from 'react'
import { api, ApiError, errorMessage } from '../../api/client'
import type { AgentSummary } from '../../api/types'
import { emptyQueue, queueReducer } from '../../state/messageQueue'
import { usePref, type ChatDetail } from '../../state/prefs'
import { type SessionAction, type SessionState } from '../../state/session'
import { useAgentConversation } from '../../state/useAgentConversation'
import { WORKER_ROLE } from '../../state/workers'
import { AgentConversation } from './AgentConversation'
import { ApprovalCard } from './ApprovalCard'
import { agentName, ApprovalsList } from './ApprovalsList'
import { Composer, type DraftRequest, type ModelChoice } from './Composer'
import { QueuedMessages } from './QueuedMessages'
import { WorkerRow } from './WorkerRow'

interface Props {
  sessionId: string
  state: SessionState
  dispatch: Dispatch<SessionAction>
  /** Model picker for the composer; hidden when absent. */
  model?: ModelChoice
  /** Text to draft for the main agent (a diff comment, a deny reason). */
  prefill?: DraftRequest | null
  /** Goal summary per worker, for the worker row. */
  summaries?: Record<string, string | null | undefined>
  /** Show every pending approval in one list (the call strip asked). */
  approvalsOpen?: boolean
  onCloseApprovals?: () => void
  /** Why messages can't be sent (e.g. no model profile). */
  disabledReason?: string | null
  /** Content shown above the conversation, e.g. the away summary. */
  banner?: ReactNode
}

const DETAILS: { value: ChatDetail; label: string }[] = [
  { value: 'normal', label: 'Normal' },
  { value: 'reasoning', label: 'Reasoning' },
  { value: 'verbose', label: 'Verbose' },
]

function DetailControl() {
  const [detail, setDetail] = usePref('detail')
  return (
    <div role="radiogroup" aria-label="Conversation detail" className="flex rounded-lg border border-rule p-0.5 text-xs">
      {DETAILS.map((d) => (
        <button
          key={d.value}
          role="radio"
          aria-checked={detail === d.value}
          className={`rounded-md px-2 py-0.5 ${detail === d.value ? 'bg-tile font-semibold text-ink' : 'text-muted hover:bg-action-soft'}`}
          onClick={() => setDetail(d.value)}
        >
          {d.label}
        </button>
      ))}
    </div>
  )
}

/** Main-agent conversation: history, live stream, approvals, queue and composer. */
export function ChatView({ sessionId, state, dispatch, model, prefill, summaries = {}, approvalsOpen = false, onCloseApprovals, disabledReason, banner }: Props) {
  const [reload, setReload] = useState(0)
  const [inFlight, setInFlight] = useState(false)
  const [queue, queueDispatch] = useReducer(queueReducer, emptyQueue)
  const [failure, setFailure] = useState<{ text: string; error: string; noModel: boolean } | null>(null)
  const [restore, setRestore] = useState<DraftRequest | null>(null)
  const [ownPrefill, setOwnPrefill] = useState<DraftRequest | null>(null)
  const { items, live, busy: mainBusy, error, setError } = useAgentConversation(state.mainId, state, dispatch, reload)
  const busy = mainBusy || inFlight
  const pending = Object.values(state.approvals).filter((a) => a.status === 'pending')
  const agents = state.agentOrder.map((id) => state.agents[id])
  const workerRunning = agents.some((a) => a.role === WORKER_ROLE && a.status === 'running')

  const post = useCallback(
    (text: string) => {
      setError(null)
      setFailure(null)
      setInFlight(true)
      dispatch({ type: 'send', text })
      api
        .sendMessage(sessionId, text)
        .then((result) => {
          dispatch({ type: 'main', id: result.main_id })
          setReload((n) => n + 1)
        })
        .catch((e: unknown) => {
          dispatch({ type: 'send-failed', text })
          setFailure({ text, error: errorMessage(e), noModel: e instanceof ApiError && e.code === 'no_model_profile' })
          setRestore((r) => ({ text, n: (r?.n ?? 0) + 1 }))
        })
        .finally(() => setInFlight(false))
    },
    [sessionId, dispatch, setError],
  )

  // Send queued messages one at a time, each after the previous turn ended; stop on a failure.
  useEffect(() => {
    if (busy || failure || queue.items.length === 0) return
    const [next] = queue.items
    queueDispatch({ type: 'shift' })
    post(next.text)
  }, [busy, failure, queue.items, post])

  useEffect(() => {
    if (queue.items.length === 0) return
    const warn = (event: BeforeUnloadEvent) => event.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [queue.items.length])

  function send(text: string) {
    if (busy || queue.items.length > 0) queueDispatch({ type: 'enqueue', text })
    else post(text)
  }

  function retry() {
    if (!failure) return
    setRestore((r) => ({ text: '', n: (r?.n ?? 0) + 1 }))
    post(failure.text)
  }

  function stop() {
    api.interrupt(sessionId).catch((e: unknown) => setError(errorMessage(e)))
  }

  const draftForMain = (text: string) => setOwnPrefill((p) => ({ text, n: (p?.n ?? 0) + 1 }))
  const onSteerSent = (agentId: string, text: string) => dispatch({ type: 'steer-sent', agentId, text })
  const onDecided = (id: string, approve: boolean) => dispatch({ type: 'approval-decided', id, approve })
  const onAgentUpdated = (agent: AgentSummary) => dispatch({ type: 'agents', agents: [agent] })

  // A newer request from outside wins over our own.
  const draftRequest = useLatest(prefill ?? null, ownPrefill)

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex flex-wrap items-center gap-2 border-b border-rule bg-ground px-4 py-1.5">
        <span className="text-xs font-semibold text-muted">Main agent</span>
        <span className="ml-auto" />
        <DetailControl />
      </div>
      <AgentConversation
        items={items}
        live={live}
        busy={mainBusy}
        pendingUser={state.pendingUser}
        emptyText="How can I help?"
        className="mx-auto max-w-3xl px-4 py-6"
        agentId={state.mainId}
        name="Main agent"
        liveReport={mainBusy && !inFlight ? state.lastReport : null}
        gap={state.mainId ? Boolean(state.gaps[state.mainId]) : false}
      >
        {banner}
        {approvalsOpen && pending.length > 0 ? (
          <ApprovalsList
            approvals={pending}
            agents={state.agents}
            onDecided={onDecided}
            onClose={() => onCloseApprovals?.()}
            onSteerSent={onSteerSent}
            onPrefill={draftForMain}
            steers={state.steers}
          />
        ) : (
          pending.map((approval) => (
            <ApprovalCard
              key={approval.id}
              approval={approval}
              agentLabel={agentName(state.agents, approval.agentId)}
              agent={approval.agentId ? state.agents[approval.agentId] : undefined}
              onDecided={onDecided}
              onSteerSent={onSteerSent}
              onPrefill={draftForMain}
              steers={state.steers}
            />
          ))
        )}
      </AgentConversation>
      <div className="mx-auto w-full max-w-3xl px-4 pb-4">
        {error && (
          <p role="alert" className="mb-2 text-sm text-danger">
            {error}
          </p>
        )}
        {failure && (
          <div role="alert" className="mb-2 flex flex-wrap items-center gap-2 rounded-lg border border-danger px-3 py-2 text-sm text-danger">
            <span className="flex-1">Not sent: {failure.error}</span>
            {failure.noModel && model?.onManage && (
              <button className="btn btn-xs" onClick={model.onManage}>
                Choose a model profile
              </button>
            )}
            <button className="btn btn-xs" onClick={retry}>
              Retry
            </button>
          </div>
        )}
        <QueuedMessages
          items={queue.items}
          onEdit={(localId, text) => queueDispatch({ type: 'edit', localId, text })}
          onRemove={(localId) => queueDispatch({ type: 'remove', localId })}
        />
        <WorkerRow agents={agents} summaries={summaries} mainBusy={mainBusy} onUpdated={onAgentUpdated} />
        <Composer
          sessionId={sessionId}
          busy={busy}
          onSend={send}
          onStop={stop}
          model={model}
          prefill={draftRequest}
          restore={restore}
          disabledReason={disabledReason}
          note={
            workerRunning ? (
              <p>Sending pauses running workers until the main agent's reply ends. Held workers stay held.</p>
            ) : null
          }
        />
      </div>
    </div>
  )
}

/** The more recently changed of two draft requests. */
function useLatest(a: DraftRequest | null, b: DraftRequest | null): DraftRequest | null {
  const [state, setState] = useState<{ a: DraftRequest | null; b: DraftRequest | null; last: DraftRequest | null }>({ a, b, last: null })
  if (state.a !== a || state.b !== b) {
    const last = state.a !== a ? a : b
    setState({ a, b, last })
    return last
  }
  return state.last
}

