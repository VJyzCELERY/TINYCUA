import { useEffect, useState } from 'react'
import { api } from '../../api/client'
import type { StreamEvent } from '../../api/types'
import { awayDigest, readSeen, writeSeen, type SeenPoint } from '../../state/away'
import { toMs } from '../../state/rail'
import { AgentChip } from '../AgentRef'
import { useWorkspace } from '../workspaceContext'

interface Props {
  sessionId: string
  /** Persisted worker.finished, approval.requested and question.asked events seen on the stream. */
  events: StreamEvent[]
  lastSeq: number
  lastAt: number
  pendingIds: Set<string>
  /** Call ids of the open `ask_user` questions. */
  openCallIds?: Set<string>
}

/** "Since you were away": finished and failed workers, waiting approvals and questions, and new file changes (FR-061). */
export function AwaySummary({ sessionId, events, lastSeq, lastAt, pendingIds, openCallIds }: Props) {
  const { openTab } = useWorkspace()
  const [since, setSince] = useState<SeenPoint | null>(() => readSeen(sessionId))
  const [changes, setChanges] = useState(0)

  // Advance the last-seen point while the tab is visible and no summary waits.
  const digest = since ? awayDigest(events, since.seq, pendingIds, openCallIds) : null
  const showing = digest !== null && (!digest.empty || changes > 0)
  useEffect(() => {
    // Never move the point back while the stream replays older events.
    if (showing || document.hidden || lastSeq === 0 || (since && lastSeq < since.seq)) return
    writeSeen(sessionId, { seq: lastSeq, at: lastAt })
  }, [showing, sessionId, lastSeq, lastAt, since])

  useEffect(() => {
    const onVisible = () => {
      if (!document.hidden) setSince(readSeen(sessionId))
    }
    document.addEventListener('visibilitychange', onVisible)
    return () => document.removeEventListener('visibilitychange', onVisible)
  }, [sessionId])

  useEffect(() => {
    if (!since) return
    let cancelled = false
    api.listChanges(sessionId).then(
      (rows) => !cancelled && setChanges(rows.filter((c) => toMs(c.created_at) > toMs(since.at)).length),
      () => {},
    )
    return () => {
      cancelled = true
    }
  }, [sessionId, since])

  if (!showing || !digest) return null

  function dismiss() {
    writeSeen(sessionId, { seq: lastSeq, at: lastAt })
    setSince(null)
    setChanges(0)
  }

  return (
    <section aria-label="Since you were away" className="rounded-xl border border-rule bg-ground p-4 text-sm">
      <div className="mb-2 flex items-center">
        <h2 className="font-semibold">Since you were away</h2>
        <button className="btn btn-ghost btn-xs ml-auto" onClick={dismiss}>
          Dismiss
        </button>
      </div>
      <ul className="space-y-1">
        {digest.finished.map((w) => (
          <li key={`f-${w.workerId}`}>
            Worker <AgentChip id={w.workerId} /> finished
          </li>
        ))}
        {digest.failed.map((w) => (
          <li key={`x-${w.workerId}`} className="text-danger">
            Worker <AgentChip id={w.workerId} /> failed{w.summary ? `: ${w.summary.slice(0, 120)}` : ''}
          </li>
        ))}
        {digest.approvals.length > 0 && (
          <li>
            <a
              href="#approvals"
              className="text-action underline"
              onClick={(e) => {
                e.preventDefault()
                document.querySelector<HTMLElement>('[data-pending-approval]')?.focus()
              }}
            >
              {digest.approvals.length} {digest.approvals.length === 1 ? 'approval waits' : 'approvals wait'} for you
            </a>
          </li>
        )}
        {digest.questions.length > 0 && (
          <li>
            <a
              href="#questions"
              className="text-action underline"
              onClick={(e) => {
                e.preventDefault()
                document.querySelector<HTMLElement>('[data-pending-question]')?.focus()
              }}
            >
              {digest.questions.length} {digest.questions.length === 1 ? 'question waits' : 'questions wait'} for you
            </a>
          </li>
        )}
        {changes > 0 && (
          <li>
            <button className="text-action underline" onClick={() => openTab('changes')}>
              {changes} new file {changes === 1 ? 'change' : 'changes'}
            </button>
          </li>
        )}
      </ul>
    </section>
  )
}
