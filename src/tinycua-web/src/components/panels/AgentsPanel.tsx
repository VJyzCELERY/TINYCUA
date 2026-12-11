import { useState, type Dispatch } from 'react'
import { api, errorMessage } from '../../api/client'
import type { AgentSummary } from '../../api/types'
import { agentLocation, agentTree, isActive, type AgentNode, type SessionAction, type SessionState } from '../../state/session'
import { AgentIdLabel } from '../AgentRef'
import { PathLabel } from '../PathLabel'
import { ContextBar } from '../ContextBar'
import { StatusMark } from '../StatusMark'

interface Props {
  state: SessionState
  dispatch: Dispatch<SessionAction>
  selectedId: string | null
  onSelect: (id: string) => void
  /** Session workdir: where agents without a sandbox write. */
  workdir: string
  /** Session profile's context window; unknown when absent. */
  maxContext?: number
}

const TERMINAL = new Set(['done', 'failed', 'cancelled'])

/** Live agent tree with status, hold indicator and pause/resume/cancel. */
export function AgentsPanel({ state, dispatch, selectedId, onSelect, workdir, maxContext }: Props) {
  const [error, setError] = useState<string | null>(null)
  const tree = agentTree(state.agentOrder.map((id) => state.agents[id]))

  function control(agent: AgentSummary, action: 'pause' | 'resume' | 'cancel') {
    setError(null)
    api.controlAgent(agent.id, action).then(
      (row) => dispatch({ type: 'agents', agents: [row] }),
      (e: unknown) => setError(errorMessage(e)),
    )
  }

  function renderNode(node: AgentNode) {
    const { agent } = node
    const ended = TERMINAL.has(agent.status)
    const canResume = agent.hold || agent.status === 'paused' || agent.status === 'interrupted'
    const location = agentLocation(agent, workdir)
    return (
      <li key={agent.id}>
        <div className={`rounded-lg px-2 py-1.5 ${selectedId === agent.id ? 'bg-action-soft' : ''}`}>
          <div className="flex items-center gap-2">
            <button
              className="flex min-w-0 flex-1 items-center gap-2 text-left"
              onClick={() => onSelect(agent.id)}
              aria-current={selectedId === agent.id}
              title="Show trace"
            >
              <span className="truncate font-medium">{agent.role}</span>
              <span className="truncate text-xs text-muted">{agent.title}</span>
              {agent.task_id != null && <span className="shrink-0 text-xs text-muted">task #{agent.task_id}</span>}
            </button>
            <AgentIdLabel id={agent.id} />
            {agent.hold && agent.status !== 'paused' && <span className="text-xs text-warn">held</span>}
            <StatusMark status={agent.status} hold={agent.hold} />
            {agent.role !== 'main' && !ended && (
              <span className="flex gap-1">
                {canResume ? (
                  <button className="btn btn-xs" onClick={() => control(agent, 'resume')} aria-label={`Resume ${agent.role}`}>
                    Resume
                  </button>
                ) : (
                  <button className="btn btn-xs" onClick={() => control(agent, 'pause')} aria-label={`Pause ${agent.role}`} disabled={!isActive(agent.status)}>
                    Pause
                  </button>
                )}
                <button className="btn btn-xs btn-danger" onClick={() => control(agent, 'cancel')} aria-label={`Cancel ${agent.role}`}>
                  Cancel
                </button>
              </span>
            )}
          </div>
          <div className="flex items-center gap-3">
            <PathLabel {...location} className="flex-1" />
            <ContextBar used={state.contextUse[agent.id]} window={maxContext} />
          </div>
        </div>
        {node.children.length > 0 && (
          <ul className="ml-4 border-l border-rule pl-2">{node.children.map(renderNode)}</ul>
        )}
      </li>
    )
  }

  return (
    <div className="space-y-2 p-3 text-sm">
      {error && <p role="alert" className="text-danger">{error}</p>}
      {tree.length === 0 ? <p className="text-muted">No agents yet.</p> : <ul>{tree.map(renderNode)}</ul>}
    </div>
  )
}
