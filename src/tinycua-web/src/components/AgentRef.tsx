import { useState, type ReactNode } from 'react'
import { roleOf, shortId } from '../state/agentIds'
import { AgentLinksContext, useAgentLinks, type AgentLinksValue } from './agentLinksContext'
import { StatusMark } from './StatusMark'

/** Lets agent ids rendered below it become chips that select that agent. */
export function AgentLinks({ children, ...links }: AgentLinksValue & { children: ReactNode }) {
  return <AgentLinksContext.Provider value={links}>{children}</AgentLinksContext.Provider>
}

/** An agent id as a chip (role, short id, status mark); clicking opens its trace.
 * Plain text when no AgentLinks provider is around. */
export function AgentChip({ id }: { id: string }) {
  const links = useAgentLinks()
  if (!links) return <>{id}</>
  const agent = links.agents[id]
  const status = agent?.status ?? 'unknown'
  const details = [id, status, agent?.task_id != null ? `task #${agent.task_id}` : '', agent?.title ?? '']
  return (
    <button
      type="button"
      className="inline-flex items-center gap-1 rounded-full border border-edge px-1.5 align-baseline font-mono text-xs hover:bg-action-soft"
      title={details.filter(Boolean).join(' · ')}
      onClick={() => links.select(id)}
    >
      <span aria-hidden className="inline-flex">
        <StatusMark status={status} hold={agent?.hold} hideLabel />
      </span>
      {roleOf(id)} {shortId(id)}
    </button>
  )
}

/** Short agent id in monospace (full id in the tooltip) with a copy button. */
export function AgentIdLabel({ id }: { id: string }) {
  const [copied, setCopied] = useState(false)

  function copy() {
    navigator.clipboard?.writeText(id).then(
      () => {
        setCopied(true)
        setTimeout(() => setCopied(false), 1500)
      },
      () => {},
    )
  }

  return (
    <span className="flex shrink-0 items-center font-mono text-xs text-muted">
      <span title={id}>{shortId(id)}</span>
      <button className="btn btn-ghost px-1 py-0 text-xs" onClick={copy} aria-label={`Copy agent id ${id}`} title="Copy agent id">
        {copied ? '✓' : '⧉'}
      </button>
    </span>
  )
}
