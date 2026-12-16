import { useState, type Dispatch, type FormEvent } from 'react'
import { api, errorMessage } from '../../api/client'
import type { AgentSummary } from '../../api/types'
import {
  agentLocation,
  agentTree,
  isActive,
  statusGroup,
  type AgentNode,
  type SessionAction,
  type SessionState,
  type StatusGroup,
} from '../../state/session'
import { AgentIdLabel } from '../AgentRef'
import { ContextBar } from '../ContextBar'
import { PathLabel } from '../PathLabel'
import { agentStatusLabel, resumeTarget } from '../../state/workers'
import { shortId } from '../../state/agentIds'
import { SpeedReadout } from '../SpeedReadout'
import { groupLabel } from '../statusGroups'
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
  /** Show only agents of this call-strip status group, as a flat list. */
  filter?: StatusGroup | null
  onClearFilter?: () => void
  /** Task titles by id, for the current-task column. */
  taskTitles?: Record<number, string>
}

const TERMINAL = new Set(['done', 'failed', 'cancelled'])

function flatten(nodes: AgentNode[], depth = 0): { agent: AgentSummary; depth: number }[] {
  return nodes.flatMap((node) => [{ agent: node.agent, depth }, ...flatten(node.children, depth + 1)])
}

/** Agent call sheet: one row per agent with status, context use and pause/resume/cancel. */
export function AgentsPanel({ state, dispatch, selectedId, onSelect, workdir, maxContext, filter = null, onClearFilter, taskTitles = {} }: Props) {
  const [error, setError] = useState<string | null>(null)
  const [resuming, setResuming] = useState<string | null>(null)
  const [message, setMessage] = useState('')
  const agents = state.agentOrder.map((id) => state.agents[id])
  const mainBusy = isActive(state.mainId ? state.agents[state.mainId]?.status : undefined)
  const rows = filter
    ? agents.filter((agent) => statusGroup(agent) === filter).map((agent) => ({ agent, depth: 0 }))
    : flatten(agentTree(agents))

  function control(agent: AgentSummary, action: 'pause' | 'resume' | 'cancel', text?: string) {
    setError(null)
    const target = action === 'resume' ? resumeTarget(agent).id : agent.id
    api.controlAgent(target, action, text).then(
      (row) => {
        dispatch({ type: 'agents', agents: [row] })
        if (action === 'resume') setResuming(null)
        if (action === 'resume' && text) dispatch({ type: 'steer-sent', agentId: target, text })
      },
      (e: unknown) => {
        const via = resumeTarget(agent)
        const hint = action === 'resume' && !via.viaWorker && agent.worker_id && agent.role !== 'information_digester'
        setError(hint ? `${errorMessage(e)} Try resuming its worker ${shortId(agent.worker_id!)}.` : errorMessage(e))
      },
    )
  }

  function openResume(agent: AgentSummary) {
    setMessage('')
    setResuming(agent.id)
  }

  function submitResume(event: FormEvent, agent: AgentSummary) {
    event.preventDefault()
    control(agent, 'resume', message.trim() || undefined)
  }

  function actions(agent: AgentSummary) {
    if (agent.role === 'main' || TERMINAL.has(agent.status)) return null
    const canResume = agent.hold || agent.status === 'paused' || agent.status === 'interrupted'
    return (
      <div className="absolute top-1/2 right-2 flex -translate-y-1/2 gap-1 rounded-lg border border-rule bg-sheet p-0.5 opacity-0 shadow-sm transition-opacity duration-150 group-hover:opacity-100 group-focus-within:opacity-100 pointer-coarse:opacity-100">
        {canResume && resumeTarget(agent).viaWorker ? (
          <button className="btn btn-xs" onClick={() => control(agent, 'resume')} aria-label={`Resume worker ${shortId(agent.worker_id!)}`}>
            Resume worker {shortId(agent.worker_id!)}
          </button>
        ) : canResume ? (
          <button className="btn btn-xs" onClick={() => openResume(agent)} aria-label={`Resume ${agent.role}`} aria-expanded={resuming === agent.id}>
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
      </div>
    )
  }

  function resumeRow(agent: AgentSummary) {
    const fieldId = `resume-${agent.id}`
    return (
      <tr key={`${agent.id}-resume`}>
        <td colSpan={5} className="border-b border-rule px-2 pb-2">
          <form
            className="flex items-center gap-2"
            onSubmit={(e) => submitResume(e, agent)}
            onKeyDown={(e) => e.key === 'Escape' && setResuming(null)}
          >
            <label className="sr-only" htmlFor={fieldId}>
              Message to {agent.role} (optional)
            </label>
            <input
              id={fieldId}
              className="input min-h-8 flex-1 py-1"
              placeholder="Optional message, e.g. what changed"
              value={message}
              onChange={(e) => setMessage(e.target.value)}
              autoFocus
            />
            <button type="submit" className="btn btn-xs btn-primary">
              Resume
            </button>
            <button type="button" className="btn btn-xs btn-ghost" onClick={() => setResuming(null)}>
              Close
            </button>
          </form>
        </td>
      </tr>
    )
  }

  function row({ agent, depth }: { agent: AgentSummary; depth: number }) {
    const ended = TERMINAL.has(agent.status)
    const selected = selectedId === agent.id
    return [
      <tr
        key={agent.id}
        className={`group ${resuming === agent.id ? '' : 'border-b border-rule'} ${selected ? 'bg-action-soft' : 'hover:bg-ground'} ${ended ? 'text-muted' : ''}`}
      >
        <td className="max-w-0 py-1.5 pr-2" style={{ paddingLeft: 8 + depth * 16 }}>
          <button
            className="flex w-full min-w-0 items-center gap-2 text-left"
            onClick={() => onSelect(agent.id)}
            aria-current={selected}
            title={agent.title ? `${agent.title} (show trace)` : 'Show trace'}
          >
            <span className="max-w-full shrink-0 truncate font-medium">{agent.role}</span>
            {agent.title && <span className="min-w-0 truncate text-xs text-muted">{agent.title}</span>}
            {agent.task_id != null && <span className="shrink-0 text-xs text-muted">task #{agent.task_id}</span>}
          </button>
          <div className="flex min-w-0 items-center gap-2">
            <AgentIdLabel id={agent.id} />
            <PathLabel {...agentLocation(agent, workdir)} className="flex-1" />
          </div>
        </td>
        <td className="py-1.5 pr-2 whitespace-nowrap">
          <StatusMark status={agent.status} hold={agent.hold} label={agentStatusLabel(agent, mainBusy)} />
          {agent.hold && agent.status !== 'paused' && <span className="ml-1.5 text-xs text-warn">held</span>}
        </td>
        <td className="py-1.5 pr-2">
          <ContextBar used={agent.context_tokens ?? state.contextUse[agent.id]} window={agent.max_context ?? maxContext} />
          <SpeedReadout calls={state.calls[agent.id]} />
        </td>
        <td className="max-w-0 truncate py-1.5 pr-2 text-xs" title={agent.task_id != null ? taskTitles[agent.task_id] : undefined}>
          {agent.task_id != null ? (
            <>
              <span className="text-muted">#{agent.task_id}</span> {taskTitles[agent.task_id] ?? ''}
            </>
          ) : (
            <span className="text-muted">—</span>
          )}
        </td>
        <td className="relative w-px p-0">{actions(agent)}</td>
      </tr>,
      resuming === agent.id ? resumeRow(agent) : null,
    ]
  }

  const filterBar = filter && (
    <div className="flex items-center gap-2 border-b border-rule px-3 py-2 text-xs">
      <span className="text-muted">
        Showing <span className="font-semibold text-ink">{groupLabel(filter)}</span> agents
      </span>
      <button className="btn btn-xs btn-ghost ml-auto" onClick={onClearFilter}>
        Clear filter
      </button>
    </div>
  )

  return (
    <div className="overflow-x-auto text-sm">
      {filterBar}
      {error && (
        <p role="alert" className="px-3 py-2 text-danger">
          {error}
        </p>
      )}
      {rows.length === 0 ? (
        filter ? (
          <p className="p-3 text-muted">No agents with this status.</p>
        ) : (
          <div className="p-3">
            <p>No agents yet.</p>
            <p className="text-xs text-muted">The main agent appears with your first message. It starts workers for bigger jobs, and each worker starts its own helpers.</p>
          </div>
        )
      ) : (
        <table className="w-full min-w-136 table-fixed border-collapse">
          <colgroup>
            <col />
            <col className="w-24" />
            <col className="w-32" />
            <col className="w-28" />
            <col className="w-px" />
          </colgroup>
          <thead className="sticky top-0 z-10 bg-sheet text-left text-xs text-muted">
            <tr className="border-b border-rule">
              <th scope="col" className="py-1.5 pr-2 pl-2 font-semibold">
                Agent
              </th>
              <th scope="col" className="py-1.5 pr-2 font-semibold">
                Status
              </th>
              <th scope="col" className="py-1.5 pr-2 font-semibold">
                Context
              </th>
              <th scope="col" className="py-1.5 pr-2 font-semibold">
                Task
              </th>
              <th scope="col" className="p-0">
                <span className="sr-only">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody>{rows.flatMap(row)}</tbody>
        </table>
      )}
    </div>
  )
}
