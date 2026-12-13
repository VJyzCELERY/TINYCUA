import { useState } from 'react'
import { api, errorMessage } from '../../api/client'
import type { AgentSummary } from '../../api/types'
import { shortId } from '../../state/agentIds'
import { agentStatusLabel, rowWorkers } from '../../state/workers'
import { StatusMark } from '../StatusMark'

interface Props {
  agents: AgentSummary[]
  /** Goal summary per worker id. */
  summaries: Record<string, string | null | undefined>
  /** The main agent's turn is running (paused workers were paused by it). */
  mainBusy: boolean
  onUpdated: (agent: AgentSummary) => void
}

/** One chip per running, paused or held worker, directly above the composer (FR-028). */
export function WorkerRow({ agents, summaries, mainBusy, onUpdated }: Props) {
  const [error, setError] = useState<string | null>(null)
  const workers = rowWorkers(agents)
  if (workers.length === 0) return null

  function control(agent: AgentSummary, action: 'pause' | 'resume') {
    setError(null)
    api.controlAgent(agent.id, action, undefined).then(onUpdated, (e: unknown) => setError(errorMessage(e)))
  }

  return (
    <div className="mb-2">
      <ul aria-label="Workers" className="flex gap-2 overflow-x-auto pb-1">
        {workers.map((w) => {
          const name = w.title || `Worker ${shortId(w.id)}`
          const summary = summaries[w.id]
          const paused = w.status === 'paused' || w.hold
          return (
            <li key={w.id} className="flex max-w-80 min-w-56 shrink-0 items-center gap-2 rounded-lg border border-rule bg-sheet px-2 py-1 text-xs">
              <StatusMark status={w.status} hold={w.hold} label={agentStatusLabel(w, mainBusy)} hideLabel={!paused} />
              <span className="shrink-0 font-mono text-muted" title={w.id}>
                W·{shortId(w.id)}
              </span>
              <span
                tabIndex={0}
                className="min-w-0 flex-1 truncate font-script text-ink focus:whitespace-normal"
                title={summary || name}
              >
                {summary || name}
              </span>
              <button
                type="button"
                className="btn btn-ghost btn-xs shrink-0 px-1.5"
                aria-label={`${paused ? 'Resume' : 'Pause'} ${name}`}
                onClick={() => control(w, paused ? 'resume' : 'pause')}
              >
                {paused ? 'Resume' : 'Pause'}
              </button>
            </li>
          )
        })}
      </ul>
      {error && (
        <p role="alert" className="text-xs text-danger">
          {error}
        </p>
      )}
    </div>
  )
}
