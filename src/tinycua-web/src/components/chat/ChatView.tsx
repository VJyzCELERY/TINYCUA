import { useCallback, useEffect, useLayoutEffect, useMemo, useReducer, useRef, useState, type ComponentProps, type Dispatch, type ReactNode } from 'react'
import { api, ApiError, errorMessage } from '../../api/client'
import type { AgentSummary, FileChange } from '../../api/types'
import { turnFiles } from '../../state/changes'
import { unstoredPending } from '../../state/chat'
import { emptyQueue, queueReducer } from '../../state/messageQueue'
import { openQuestions, type SessionAction, type SessionState } from '../../state/session'
import { useAgentConversation } from '../../state/useAgentConversation'
import { WORKER_ROLE } from '../../state/workers'
import { AgentConversation } from './AgentConversation'
import { ApprovalCard } from './ApprovalCard'
import { agentName, ApprovalsList } from './ApprovalsList'
import { Composer, type DraftRequest, type ModelChoice } from './Composer'
import { QuestionCard } from './QuestionCard'
import { QueuedMessages } from './QueuedMessages'
import { WorkerRow } from './WorkerRow'

interface Props {
  sessionId: string
  state: SessionState
  dispatch: Dispatch<SessionAction>
  /** Model picker for the composer; hidden when absent. */
  model?: ModelChoice
  /** Approval mode control beside the model picker. */
  approval?: ComponentProps<typeof Composer>['approval']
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

/** Main-agent conversation: history, live stream, approvals, queue and composer. */
export function ChatView({ sessionId, state, dispatch, model, approval, prefill, summaries = {}, approvalsOpen = false, onCloseApprovals, disabledReason, banner }: Props) {
  const [reload, setReload] = useState(0)
  const [inFlight, setInFlight] = useState(false)
  const [queue, queueDispatch] = useReducer(queueReducer, emptyQueue)
  const [failure, setFailure] = useState<{ text: string; error: string; noModel: boolean } | null>(null)
  const [restore, setRestore] = useState<DraftRequest | null>(null)
  const [ownPrefill, setOwnPrefill] = useState<DraftRequest | null>(null)
  const { items, live, busy: mainBusy, error, setError } = useAgentConversation(state.mainId, state, dispatch, reload)
  const busy = mainBusy || inFlight
  const pending = Object.values(state.approvals).filter((a) => a.status === 'pending')
  const questions = openQuestions(state)
  // While any agent asks, the card is the only place to respond: the chat box is hidden.
  const asking = questions.length > 0
  const composerBox = useRef<HTMLDivElement>(null)
  const wasAsking = useRef(asking)
  useLayoutEffect(() => {
    if (wasAsking.current === asking) return
    wasAsking.current = asking
    // Keep keyboard focus when the element that had it is hidden or removed.
    if (asking && composerBox.current?.contains(document.activeElement)) {
      document.querySelector<HTMLElement>('[data-pending-question]')?.focus()
    } else if (!asking && document.activeElement === document.body) {
      composerBox.current?.querySelector('textarea')?.focus()
    }
  }, [asking])
  const agents = state.agentOrder.map((id) => state.agents[id])
  const [changes, setChanges] = useState<FileChange[]>([])
  useEffect(() => {
    let cancelled = false
    api.listChanges(sessionId).then(
      (rows) => !cancelled && setChanges(rows),
      () => {}, // No cards without the list; the Changes tab shows the error.
    )
    return () => {
      cancelled = true
    }
  }, [sessionId, state.changesVersion])
  // The running turn gets its card once it ends.
  const fileCards = useMemo(() => {
    const cards = turnFiles(items, changes)
    if (mainBusy && items.length > 0) cards.delete(items[items.length - 1].seq)
    return cards
  }, [items, changes, mainBusy])
  const lastSeq = items.at(-1)?.seq ?? -1
  const runningWorkers = agents.filter((a) => a.role === WORKER_ROLE && a.status === 'running')
  const workerRunning = runningWorkers.length > 0

  const post = useCallback(
    (text: string) => {
      setError(null)
      setFailure(null)
      setInFlight(true)
      dispatch({ type: 'send', text, after: lastSeq })
      api
        .sendMessage(sessionId, text)
        .then((result) => {
          dispatch({ type: 'main', id: result.main_id })
          dispatch({ type: 'sent' })
          setReload((n) => n + 1)
        })
        .catch((e: unknown) => {
          dispatch({ type: 'send-failed', text })
          setFailure({ text, error: errorMessage(e), noModel: e instanceof ApiError && e.code === 'no_model_profile' })
          setRestore((r) => ({ text, n: (r?.n ?? 0) + 1 }))
        })
        .finally(() => setInFlight(false))
    },
    [sessionId, dispatch, setError, lastSeq],
  )

  const rewind = useCallback(
    (seq: number, text: string) => {
      setError(null)
      setFailure(null)
      setInFlight(true)
      // The resent message takes the place of message `seq`.
      dispatch({ type: 'send', text, after: seq - 1 })
      api
        .rewind(sessionId, seq, text)
        .then((result) => {
          dispatch({ type: 'main', id: result.main_id })
          dispatch({ type: 'sent' })
          setReload((n) => n + 1)
        })
        .catch((e: unknown) => {
          dispatch({ type: 'send-failed', text })
          setError(`Not rewound: ${errorMessage(e)}`)
        })
        .finally(() => setInFlight(false))
    },
    [sessionId, dispatch, setError],
  )

  // Send queued messages one at a time, each after the previous turn ended; stop on a failure or an open question.
  useEffect(() => {
    if (busy || asking || failure || queue.items.length === 0) return
    const [next] = queue.items
    queueDispatch({ type: 'shift' })
    post(next.text)
  }, [busy, asking, failure, queue.items, post])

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

  /** Interrupt main's turn if it runs and hold every running worker (each resumes from its chip). */
  function stop() {
    if (busy) api.interrupt(sessionId).catch((e: unknown) => setError(errorMessage(e)))
    for (const w of runningWorkers) {
      api.controlAgent(w.id, 'pause').then(onAgentUpdated, (e: unknown) => setError(errorMessage(e)))
    }
  }

  const draftForMain = (text: string) => setOwnPrefill((p) => ({ text, n: (p?.n ?? 0) + 1 }))
  const onSteerSent = (agentId: string, text: string) => dispatch({ type: 'steer-sent', agentId, text })
  const onDecided = (id: string, approve: boolean) => dispatch({ type: 'approval-decided', id, approve })
  const onAgentUpdated = (agent: AgentSummary) => dispatch({ type: 'agents', agents: [agent] })

  // A newer request from outside wins over our own.
  const draftRequest = useLatest(prefill ?? null, ownPrefill)

  return (
    <div className="flex h-full min-h-0 flex-col">
      <AgentConversation
        items={items}
        live={live}
        busy={mainBusy}
        pendingUser={unstoredPending(state.pendingUser, items, state.pendingAfter)}
        emptyText="How can I help?"
        className="mx-auto max-w-3xl px-4 py-6"
        agentId={state.mainId}
        name="Main agent"
        liveReport={mainBusy && !inFlight ? state.lastReport : null}
        gap={state.mainId ? Boolean(state.gaps[state.mainId]) : false}
        onRewind={disabledReason ? undefined : rewind}
        fileCards={fileCards}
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
        {questions.map((question) => (
          <QuestionCard
            key={question.call_id}
            question={question}
            agentLabel={agentName(state.agents, question.agent_run_id)}
            onAnswered={(callId) => dispatch({ type: 'question-answered', callId })}
          />
        ))}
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
            {!asking && (
              <button className="btn btn-xs" onClick={retry}>
                Retry
              </button>
            )}
          </div>
        )}
        <QueuedMessages
          items={queue.items}
          onEdit={(localId, text) => queueDispatch({ type: 'edit', localId, text })}
          onRemove={(localId) => queueDispatch({ type: 'remove', localId })}
        />
        <WorkerRow agents={agents} summaries={summaries} mainBusy={mainBusy} onUpdated={onAgentUpdated} />
        {asking && (
          <div className="flex items-center gap-2 px-2 text-sm text-muted">
            <p className="flex-1">Answer or skip the question above to continue.</p>
            {(busy || workerRunning) && (
              <button type="button" className="btn btn-xs" onClick={stop}>
                Stop
              </button>
            )}
          </div>
        )}
        {/* Hidden, not unmounted: the draft and its attachments stay. */}
        <div ref={composerBox} hidden={asking}>
          <Composer
            sessionId={sessionId}
            busy={busy}
            workersRunning={workerRunning}
            onSend={send}
            onStop={stop}
            model={model}
            approval={approval}
            prefill={draftRequest}
            restore={restore}
            disabledReason={disabledReason}
            note={workerRunning ? <p>Sending pauses running workers until the main agent's reply ends. Held workers stay held.</p> : null}
          />
        </div>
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

