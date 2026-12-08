import { useEffect, useState } from 'react'
import { api, errorMessage } from '../../api/client'
import type { FileChange } from '../../api/types'
import { DiffView } from '../DiffView'

/** File changes of the session with diff view and revert. */
export function ChangesPanel({ sessionId, version }: { sessionId: string; version: number }) {
  const [changes, setChanges] = useState<FileChange[]>([])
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
      (row) => setChanges((rows) => rows.map((r) => (r.id === row.id ? row : r))),
      (e: unknown) => setError(errorMessage(e)),
    )
  }

  return (
    <div className="space-y-2 p-3 text-sm">
      {error && <p role="alert" className="text-red-600 dark:text-red-400">{error}</p>}
      {changes.length === 0 && <p className="text-neutral-500">No file changes yet.</p>}
      {changes.map((change) => (
        <details key={change.id} className="card">
          <summary className="flex cursor-pointer items-center gap-2 px-3 py-2">
            <code className="min-w-0 flex-1 truncate font-mono">{change.path}</code>
            {change.reverted_at ? (
              <span className="text-xs text-neutral-500">reverted</span>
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
          </summary>
          <div className="px-3 pb-3">
            <DiffView diff={change.diff} />
          </div>
        </details>
      ))}
    </div>
  )
}
