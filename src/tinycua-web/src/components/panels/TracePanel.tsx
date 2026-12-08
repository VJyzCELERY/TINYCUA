import { useEffect, useState } from 'react'
import { api, errorMessage, urls } from '../../api/client'
import type { TraceMessage } from '../../api/types'
import { textOf } from '../../state/chat'
import { agentLocation, type SessionState } from '../../state/session'
import { JsonBlock } from '../DiffView'
import { PathLabel } from '../PathLabel'

interface Props {
  sessionId: string
  state: SessionState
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

/** Message timeline of the selected agent with usage and export links. */
export function TracePanel({ sessionId, state, agentId, workdir }: Props) {
  const [messages, setMessages] = useState<TraceMessage[]>([])
  const [error, setError] = useState<string | null>(null)
  const version = agentId ? state.agentVersion[agentId] : 0

  useEffect(() => {
    if (!agentId) return
    let cancelled = false
    api.agentMessages(agentId).then(
      (rows) => !cancelled && setMessages(rows),
      (e: unknown) => !cancelled && setError(errorMessage(e)),
    )
    return () => {
      cancelled = true
    }
  }, [agentId, version])

  const agent = agentId ? state.agents[agentId] : undefined
  const usage = agentId ? state.usage[agentId] : undefined
  const tokensIn = usage?.input ?? tokenCount(messages, 'tokens_in')
  const tokensOut = usage?.output ?? tokenCount(messages, 'tokens_out')

  return (
    <div className="space-y-3 p-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">{agent ? `${agent.role} ${agent.title ?? ''}` : 'Select an agent'}</span>
        <span className="text-xs text-neutral-500">
          tokens in {tokensIn} · out {tokensOut}
        </span>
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
      {error && <p role="alert" className="text-red-600 dark:text-red-400">{error}</p>}
      <ol className="space-y-2">
        {messages.map((m) => (
          <li key={m.seq} className={`border-l-4 pl-2 ${ROLE_STYLE[m.role] ?? ''}`}>
            <div className="label">
              #{m.seq} {m.role}
              {m.tool_call_id ? ` · ${m.tool_call_id}` : ''}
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
    </div>
  )
}
