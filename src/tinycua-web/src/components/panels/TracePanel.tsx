import { useEffect, useMemo, useRef, useState, type Dispatch } from 'react'
import { api, isMissingRoute, urls } from '../../api/client'
import type { FileChange, TraceMessage } from '../../api/types'
import { agentLocation, type CallRecord, type SessionAction, type SessionState } from '../../state/session'
import { formatTps } from '../../state/speed'
import { ALL_KINDS, filterSteps, KIND_LABELS, searchSteps, stepsOf, toolNames, type Step, type StepKind } from '../../state/trace'
import { useAgentConversation } from '../../state/useAgentConversation'
import { AgentConversation } from '../chat/AgentConversation'
import { formatTokens } from '../ContextBar'
import { CopyButton } from '../CopyButton'
import { JsonBlock } from '../DiffView'
import { PathLabel } from '../PathLabel'
import { SessionTotals } from '../SessionTotals'
import { SpeedReadout } from '../SpeedReadout'
import { useWorkspace } from '../workspaceContext'

interface Props {
  sessionId: string
  state: SessionState
  dispatch: Dispatch<SessionAction>
  agentId: string | null
  /** Session workdir: where agents without a sandbox write. */
  workdir: string
}

const ROLE_STYLE: Record<string, string> = {
  system: 'border-rule',
  user: 'border-ink',
  assistant: 'border-edge',
  tool: 'border-muted',
}

function tokenCount(messages: TraceMessage[], key: string): number {
  return messages.reduce((sum, m) => sum + (typeof m[key] === 'number' ? (m[key] as number) : 0), 0)
}

const shortLabel = (state: SessionState, id: string) => `${state.agents[id]?.role ?? 'agent'} ${id.split('-').pop()}`

/** Live, formatted conversation of the selected agent with usage and export links. */
export function TracePanel(props: Props) {
  if (!props.agentId)
    return (
      <div className="space-y-3 p-3 text-sm">
        <SessionTotals state={props.state} />
        <p className="text-muted">Select an agent</p>
      </div>
    )
  // Keyed so switching agents starts from a clean conversation and scroll state.
  return <AgentTrace key={props.agentId} {...props} agentId={props.agentId} />
}

function AgentTrace({ sessionId, state, dispatch, agentId, workdir }: Props & { agentId: string }) {
  const { openTab } = useWorkspace()
  const [mode, setMode] = useState<'conversation' | 'steps'>('conversation')
  const { messages, items, live, busy, error } = useAgentConversation(agentId, state, dispatch)
  const agent = state.agents[agentId]
  const usage = state.usage[agentId]
  const calls = state.calls[agentId] ?? []
  const tokensIn = usage?.input ?? tokenCount(messages, 'tokens_in')
  const tokensOut = usage?.output ?? tokenCount(messages, 'tokens_out')
  const changes = useAgentChanges(sessionId, agentId, state.changesVersion)
  const frameSteps = useFrameSteps(sessionId, agentId, state.frameHistory[agentId]?.length ?? 0)
  const frameCount = state.frameHistory[agentId]?.length ?? 0
  const roles = [...new Set(state.agentOrder.map((id) => state.agents[id]?.role).filter(Boolean))] as string[]
  const [role, setRole] = useState<string>('')
  const pickable = state.agentOrder.filter((id) => !role || state.agents[id]?.role === role || id === agentId)

  return (
    <div className="flex h-full min-h-0 flex-col text-sm">
      <div className="space-y-2 border-b border-rule p-3">
        <SessionTotals state={state} />
        <div className="flex flex-wrap items-center gap-2">
          {roles.length > 1 && (
            <label className="flex items-center gap-1 text-xs">
              <span className="text-muted">Role</span>
              <select
                className="select select-xs"
                value={role}
                onChange={(e) => {
                  setRole(e.target.value)
                  const first = state.agentOrder.find((id) => state.agents[id]?.role === e.target.value)
                  if (first && first !== agentId) openTab('trace', first)
                }}
              >
                <option value="">All roles</option>
                {roles.map((r) => (
                  <option key={r} value={r}>
                    {r}
                  </option>
                ))}
              </select>
            </label>
          )}
          {state.agentOrder.length > 1 ? (
            <label className="flex items-center gap-1 text-xs">
              <span className="text-muted">Agent</span>
              <select className="select select-xs" value={agentId} onChange={(e) => openTab('trace', e.target.value)}>
                {pickable.map((id) => (
                  <option key={id} value={id}>
                    {shortLabel(state, id)}
                    {state.agents[id]?.title ? ` · ${state.agents[id]?.title}` : ''}
                  </option>
                ))}
              </select>
            </label>
          ) : (
            <span className="font-medium">{agent ? `${agent.role} ${agent.title ?? ''}` : agentId}</span>
          )}
          <span className="text-xs text-muted tabular-nums" title={`${tokensIn.toLocaleString()} in, ${tokensOut.toLocaleString()} out`}>
            tokens in {formatTokens(tokensIn)} · out {formatTokens(tokensOut)}
          </span>
          <SpeedReadout calls={calls} className="inline" />
          <span className="ml-auto flex gap-2">
            <a className="btn btn-xs" href={urls.export(sessionId, 'json')} download>
              Export JSON
            </a>
            <a className="btn btn-xs" href={urls.export(sessionId, 'jsonl')} download>
              Export JSONL
            </a>
          </span>
        </div>
        {agent && <PathLabel {...agentLocation(agent, workdir)} />}
        <ContextCurve calls={calls} />
        {(changes.length > 0 || frameCount > 0) && (
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
            {changes.length > 0 && <span className="text-muted">Changed:</span>}
            {changes.map((path) => (
              <button key={path} className="font-mono text-action underline" onClick={() => openTab('changes', path)}>
                {path.split('/').pop()}
              </button>
            ))}
            {frameCount > 0 && (
              <button className="text-action underline" onClick={() => openTab('screen', agentId)}>
                Screen ({frameCount} {frameCount === 1 ? 'frame' : 'frames'})
              </button>
            )}
          </div>
        )}
        <div role="radiogroup" aria-label="Trace view" className="flex gap-1">
          {(['conversation', 'steps'] as const).map((m) => (
            <button
              key={m}
              role="radio"
              aria-checked={mode === m}
              className={`btn btn-xs ${mode === m ? 'btn-active' : 'btn-ghost'}`}
              onClick={() => setMode(m)}
            >
              {m === 'conversation' ? 'Conversation' : 'Steps'}
            </button>
          ))}
        </div>
        {error && <p role="alert" className="text-danger">{error}</p>}
      </div>
      {mode === 'steps' ? (
        <Steps messages={messages} calls={calls} frameSteps={frameSteps} onFrame={() => openTab('screen', agentId)} />
      ) : (
        <AgentConversation items={items} live={live} busy={busy} emptyText="No messages yet." className="p-3" />
      )}
    </div>
  )
}

/** Paths this agent changed (Changes links back by agent). */
function useAgentChanges(sessionId: string, agentId: string, version: number): string[] {
  const [rows, setRows] = useState<FileChange[]>([])
  useEffect(() => {
    let cancelled = false
    api.listChanges(sessionId).then(
      (r) => !cancelled && setRows(r),
      () => {},
    )
    return () => {
      cancelled = true
    }
  }, [sessionId, version])
  return useMemo(() => [...new Set(rows.filter((c) => c.agent_run_id === agentId && !c.reverted_at).map((c) => c.path))], [rows, agentId])
}

/** Message seqs that captured a frame; only the backend frame list knows (BE-FR-004). */
function useFrameSteps(sessionId: string, agentId: string, frameCount: number): Set<number> {
  const [seqs, setSeqs] = useState<Set<number>>(() => new Set())
  const missing = useRef(false)
  useEffect(() => {
    if (missing.current) return
    let cancelled = false
    api.sessionFrames(sessionId).then(
      (rows) => !cancelled && setSeqs(new Set(rows.filter((f) => f.agent_run_id === agentId && f.message_seq !== null).map((f) => f.message_seq as number))),
      (e: unknown) => {
        if (isMissingRoute(e)) missing.current = true
      },
    )
    return () => {
      cancelled = true
    }
  }, [sessionId, agentId, frameCount])
  return seqs
}

/** Input tokens of each call: how the context grew (FR-014). */
function ContextCurve({ calls }: { calls: CallRecord[] }) {
  if (calls.length < 2) return null
  const max = Math.max(...calls.map((c) => c.input), 1)
  const w = 240
  const h = 32
  const points = calls.map((c, i) => `${((i / (calls.length - 1)) * w).toFixed(1)},${(h - (c.input / max) * (h - 2) - 1).toFixed(1)}`).join(' ')
  const last = calls.at(-1)!.input
  return (
    <figure className="flex items-center gap-2 text-xs text-muted">
      <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} role="img" aria-label={`Context per call: ${calls.length} calls, from ${formatTokens(calls[0].input)} to ${formatTokens(last)} tokens`}>
        <polyline points={points} fill="none" stroke="currentColor" strokeWidth="1.5" className="text-action" />
      </svg>
      <figcaption>
        Context {formatTokens(calls[0].input)} → {formatTokens(last)}
      </figcaption>
    </figure>
  )
}

/** Filterable, searchable persisted steps with per-step tokens (FR-013, FR-014). */
function Steps({ messages, calls, frameSteps, onFrame }: { messages: TraceMessage[]; calls: CallRecord[]; frameSteps: Set<number>; onFrame: () => void }) {
  const [kinds, setKinds] = useState<Set<StepKind>>(() => new Set(ALL_KINDS))
  const [tool, setTool] = useState<string>('')
  const [query, setQuery] = useState('')
  const [at, setAt] = useState(0)
  const list = useRef<HTMLOListElement>(null)
  const all = useMemo(() => stepsOf(messages, calls), [messages, calls])
  const tools = useMemo(() => toolNames(all), [all])
  const shown = useMemo(() => filterSteps(all, { kinds, tool: tool || null }), [all, kinds, tool])
  const matches = useMemo(() => searchSteps(shown, query), [shown, query])
  const current = matches.length ? matches[Math.min(at, matches.length - 1)] : null

  useEffect(() => {
    if (current === null) return
    list.current?.querySelector(`[data-seq="${current}"]`)?.scrollIntoView?.({ block: 'center' })
  }, [current])

  function toggle(kind: StepKind) {
    setKinds((prev) => {
      const next = new Set(prev)
      if (next.has(kind)) next.delete(kind)
      else next.add(kind)
      return next
    })
  }

  const step = (d: number) => matches.length && setAt((i) => (Math.min(i, matches.length - 1) + d + matches.length) % matches.length)

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="space-y-2 border-b border-rule p-3 text-xs">
        <div role="group" aria-label="Message kinds" className="flex flex-wrap gap-x-3 gap-y-1">
          {ALL_KINDS.map((k) => (
            <label key={k} className="flex items-center gap-1">
              <input type="checkbox" checked={kinds.has(k)} onChange={() => toggle(k)} />
              {KIND_LABELS[k]}
            </label>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <label className="flex items-center gap-1">
            <span className="text-muted">Tool</span>
            <select className="select select-xs" value={tool} onChange={(e) => setTool(e.target.value)}>
              <option value="">Any tool</option>
              {tools.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
          </label>
          <input
            type="search"
            aria-label="Search steps"
            placeholder="Search steps"
            className="input min-h-8 w-40 flex-1 py-1 text-xs"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value)
              setAt(0)
            }}
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                e.preventDefault()
                step(e.shiftKey ? -1 : 1)
              }
            }}
          />
          {query.trim() && (
            <>
              <span aria-live="polite" className="text-muted tabular-nums">
                {matches.length ? `${Math.min(at, matches.length - 1) + 1} of ${matches.length}` : 'No matches'}
              </span>
              <button className="btn btn-xs" aria-label="Previous match" disabled={!matches.length} onClick={() => step(-1)}>
                ↑
              </button>
              <button className="btn btn-xs" aria-label="Next match" disabled={!matches.length} onClick={() => step(1)}>
                ↓
              </button>
            </>
          )}
        </div>
      </div>
      <ol ref={list} aria-label="Steps" className="min-h-0 flex-1 space-y-2 overflow-y-auto p-3">
        {shown.length === 0 && <li className="text-muted">No steps match these filters.</li>}
        {shown.map((s) => (
          <StepRow key={s.seq} step={s} current={s.seq === current} hasFrame={frameSteps.has(s.seq)} onFrame={onFrame} />
        ))}
      </ol>
    </div>
  )
}

function StepRow({ step: s, current, hasFrame, onFrame }: { step: Step; current: boolean; hasFrame: boolean; onFrame: () => void }) {
  return (
    <li
      data-seq={s.seq}
      aria-current={current ? 'true' : undefined}
      className={`border-l-4 pl-2 [contain-intrinsic-size:auto_80px] [content-visibility:auto] ${ROLE_STYLE[s.role] ?? ''} ${current ? 'bg-action-soft' : ''}`}
    >
      <div className="label flex flex-wrap items-center gap-x-2">
        <span>
          #{s.seq} {s.kinds.map((k) => KIND_LABELS[k]).join(' · ')}
          {s.tools.length ? ` · ${s.tools.join(', ')}` : ''}
        </span>
        {(s.tokensIn !== null || s.tokensOut !== null) && (
          <span className="font-normal normal-case tabular-nums">
            in {formatTokens(s.tokensIn ?? 0)} · out {formatTokens(s.tokensOut ?? 0)} · total {formatTokens(s.total)}
            {s.tps !== null ? ` · ${formatTps(s.tps)}` : ''}
          </span>
        )}
        {hasFrame && (
          <button className="font-normal normal-case text-action underline" onClick={onFrame}>
            Frame
          </button>
        )}
        {s.text && <CopyButton text={s.text} label="Copy step" className="ml-auto" />}
      </div>
      {s.reasoning && (
        <details>
          <summary className="cursor-pointer text-xs text-muted">Reasoning</summary>
          <JsonBlock value={s.reasoning} />
        </details>
      )}
      {s.text && <JsonBlock value={s.text} />}
      {s.calls.map((call) => (
        <JsonBlock key={call.id} value={`${call.name}(${call.args})`} />
      ))}
    </li>
  )
}
