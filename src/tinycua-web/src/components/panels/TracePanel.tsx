import { useState, type Dispatch } from 'react'
import { urls } from '../../api/client'
import type { TraceMessage } from '../../api/types'
import { textOf } from '../../state/chat'
import { agentLocation, type SessionAction, type SessionState } from '../../state/session'
import { useAgentConversation } from '../../state/useAgentConversation'
import { AgentConversation } from '../chat/AgentConversation'
import { JsonBlock } from '../DiffView'
import { PathLabel } from '../PathLabel'

interface Props {
  sessionId: string
  state: SessionState
  dispatch: Dispatch<SessionAction>
  agentId: string | null
  /** Session workdir: where agents without a sandbox write. */
  workdir: string
}

const ROLE_STYLE: Record<string, string> = {
  system: 'border-purple-500/50',
  user: 'border-sky-500/50',
  assistant: 'border-green-500/50',
  tool: 'border-amber-500/50',
}

function tokenCount(messages: TraceMessage[], key: string): number {
  return messages.reduce((sum, m) => sum + (typeof m[key] === 'number' ? (m[key] as number) : 0), 0)
}

/** Live, formatted conversation of the selected agent with usage and export links. */
export function TracePanel(props: Props) {
  if (!props.agentId) return <p className="p-3 text-sm text-neutral-500">Select an agent</p>
  // Keyed so switching agents starts from a clean conversation and scroll state.
  return <AgentTrace key={props.agentId} {...props} agentId={props.agentId} />
}

function AgentTrace({ sessionId, state, dispatch, agentId, workdir }: Props & { agentId: string }) {
  const [raw, setRaw] = useState(false)
  const { messages, items, live, busy, error } = useAgentConversation(agentId, state, dispatch)
  const agent = state.agents[agentId]
  const usage = state.usage[agentId]
  const tokensIn = usage?.input ?? tokenCount(messages, 'tokens_in')
  const tokensOut = usage?.output ?? tokenCount(messages, 'tokens_out')

  return (
    <div className="flex h-full min-h-0 flex-col text-sm">
      <div className="space-y-1 border-b border-neutral-200 p-3 dark:border-neutral-800">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-medium">{agent ? `${agent.role} ${agent.title ?? ''}` : agentId}</span>
          <span className="text-xs text-neutral-500">
            tokens in {tokensIn} · out {tokensOut}
          </span>
          <span className="ml-auto flex gap-2">
            <button className={`btn btn-xs ${raw ? 'btn-active' : ''}`} aria-pressed={raw} onClick={() => setRaw((r) => !r)}>
              Raw
            </button>
            <a className="btn btn-xs" href={urls.export(sessionId, 'json')} download>
              Export JSON
            </a>
            <a className="btn btn-xs" href={urls.export(sessionId, 'jsonl')} download>
              Export JSONL
            </a>
          </span>
        </div>
        {agent && <PathLabel {...agentLocation(agent, workdir)} />}
        {error && <p role="alert" className="text-red-600 dark:text-red-400">{error}</p>}
      </div>
      {raw ? (
        <RawMessages messages={messages} />
      ) : (
        <AgentConversation items={items} live={live} busy={busy} emptyText="No messages yet." className="p-3" />
      )}
    </div>
  )
}

/** Unformatted persisted messages, one block per row. */
function RawMessages({ messages }: { messages: TraceMessage[] }) {
  return (
    <ol className="min-h-0 flex-1 space-y-2 overflow-y-auto p-3">
      {messages.map((m) => (
        <li key={m.seq} className={`border-l-4 pl-2 ${ROLE_STYLE[m.role] ?? ''}`}>
          <div className="label">
            #{m.seq} {m.role}
            {(m.tool_call_id ?? m.call_id) ? ` · ${m.tool_call_id ?? m.call_id}` : ''}
          </div>
          {m.reasoning_content && (
            <details>
              <summary className="cursor-pointer text-xs text-neutral-500">Reasoning</summary>
              <JsonBlock value={m.reasoning_content} />
            </details>
          )}
          {textOf(m.content) && <JsonBlock value={textOf(m.content)} />}
          {m.tool_calls?.map((call) => (
            <JsonBlock key={call.id} value={`${call.function.name}(${call.function.arguments})`} />
          ))}
        </li>
      ))}
    </ol>
  )
}
