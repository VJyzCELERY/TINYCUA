import { useEffect, useState, type Dispatch } from 'react'
import { api, errorMessage } from '../../api/client'
import type { AgentSummary, FileChange } from '../../api/types'
import { commentQuote } from '../../state/diffComments'
import type { SessionAction } from '../../state/session'
import { steerAgent } from '../../state/steer'
import { diffStats } from '../../state/changes'
import { DiffView } from '../DiffView'
import { EditorLink, LineCounts } from '../EditorLink'
import { useWorkspace } from '../workspaceContext'

const agentName = (id: string, agents: Record<string, AgentSummary>) => `${agents[id]?.role ?? id.replace(/-[0-9a-f]+$/, '')} ${id.split('-').pop()}`

/** File changes of the session with diff view and revert. */
interface Props {
  sessionId: string
  version: number
  /** Show only changes of this file (a scoped tab). */
  path?: string
  /** Close the scoped tab whose file is no longer changed. */
  onMissing?: () => void
  /** Session agents, to route line comments to the change's agent. */
  agents?: Record<string, AgentSummary>
  dispatch?: Dispatch<SessionAction>
}

export function ChangesPanel({ sessionId, version, path, onMissing, agents = {}, dispatch }: Props) {
  const { openTab, prefill } = useWorkspace()
  const [note, setNote] = useState<string | null>(null)
  const [all, setChanges] = useState<FileChange[] | null>(null)
  const changes = (all ?? []).filter((c) => !path || c.path === path)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    api.listChanges(sessionId).then(
      (rows) => !cancelled && setChanges(rows),
      (e: unknown) => !cancelled && setError(errorMessage(e)),
    )
    return () => {
      cancelled = true
    }
  }, [sessionId, version])

  function revert(change: FileChange) {
    setError(null)
    api.revertChange(change.id).then(
      (row) => setChanges((rows) => (rows ?? []).map((r) => (r.id === row.id ? row : r))),
      (e: unknown) => setError(errorMessage(e)),
    )
  }

  /** Resume the change's agent with the quoted line; ended agents get a main-agent draft instead (FR-029). */
  async function comment(change: FileChange, line: number, code: string, text: string) {
    const quote = commentQuote(change.path, line, code, text)
    const agent = change.agent_run_id ? agents[change.agent_run_id] : undefined
    setError(null)
    try {
      if ((await steerAgent(agent, quote)) === 'sent' && agent) {
        dispatch?.({ type: 'steer-sent', agentId: agent.id, text: quote })
        setNote(`Sent to ${agentName(agent.id, agents)}.`)
        return
      }
      prefill(quote)
      setNote('That agent has ended, so the comment is drafted for the main agent. Nothing was sent.')
    } catch (e) {
      setError(errorMessage(e))
      throw e
    }
  }

  return (
    <div className="space-y-2 p-3 text-sm">
      {error && <p role="alert" className="text-danger">{error}</p>}
      {note && (
        <p role="status" className="text-muted">
          {note}
        </p>
      )}
      {all && changes.length === 0 && path && (
        <div className="space-y-2">
          <p className="text-muted">File no longer changed in this session.</p>
          {onMissing && (
            <button className="btn btn-xs" onClick={onMissing}>
              Close tab
            </button>
          )}
        </div>
      )}
      {all && changes.length === 0 && !path && (
        <div>
          <p>No file changes yet.</p>
          <p className="text-xs text-muted">Each file an agent writes or edits appears here with its diff and a revert.</p>
        </div>
      )}
      {changes.map((change) => (
        <details key={change.id} className="card" open={Boolean(path)}>
          <summary className="flex cursor-pointer items-center gap-2 px-3 py-2">
            <code className="min-w-0 flex-1 truncate font-mono" title={change.path}>
              {change.path}
            </code>
            <LineCounts {...diffStats(change.diff)} />
            {change.agent_run_id && (
              <button
                className="text-xs text-action underline"
                aria-label={`Trace of ${agentName(change.agent_run_id, agents)}`}
                onClick={(e) => {
                  e.preventDefault()
                  openTab('trace', change.agent_run_id!)
                }}
              >
                {agentName(change.agent_run_id, agents)}
              </button>
            )}
            {change.reverted_at ? (
              <span className="text-xs text-muted">reverted</span>
            ) : (
              <button
                className="btn btn-xs"
                onClick={(e) => {
                  e.preventDefault()
                  revert(change)
                }}
                aria-label={`Revert ${change.path}`}
              >
                Revert
              </button>
            )}
            <EditorLink path={change.path} className="-my-1" />
          </summary>
          <div className="px-3 pb-3">
            <DiffView diff={change.diff} onComment={change.reverted_at ? undefined : (line, code, text) => comment(change, line, code, text)} />
          </div>
        </details>
      ))}
    </div>
  )
}
