import { useState } from 'react'
import { api, errorMessage } from '../../api/client'
import type { PendingApproval } from '../../state/session'
import { JsonBlock } from '../DiffView'
import { StatusMark } from '../StatusMark'

interface Props {
  approval: PendingApproval
  agentLabel: string
  onDecided: (id: string, approve: boolean) => void
}

/** Inline approve/deny card for a tool call waiting on the user. */
export function ApprovalCard({ approval, agentLabel, onDecided }: Props) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function decide(approve: boolean) {
    setBusy(true)
    setError(null)
    try {
      await api.decideApproval(approval.id, approve)
      onDecided(approval.id, approve)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section
      aria-label={`Approval for ${approval.tool}`}
      data-pending-approval={approval.status === 'pending' ? approval.id : undefined}
      tabIndex={-1}
      className={`card my-3 scroll-mt-4 p-3 text-sm focus:outline-2 focus:outline-offset-2 focus:outline-action ${approval.status === 'pending' ? 'border-2 border-action' : ''}`}
    >
      <div className="mb-2 flex items-center gap-2">
        <span className="font-medium">
          {agentLabel} wants to run <code className="font-mono">{approval.tool}</code>
        </span>
        {approval.status !== 'pending' && <StatusMark status={approval.status} />}
      </div>
      <JsonBlock value={approval.args} />
      {approval.status === 'pending' && (
        <div className="mt-2 flex gap-2">
          <button className="btn btn-primary" disabled={busy} onClick={() => decide(true)}>
            Approve
          </button>
          <button className="btn btn-danger" disabled={busy} onClick={() => decide(false)}>
            Deny
          </button>
        </div>
      )}
      {error && (
        <p role="alert" className="mt-2 text-danger">
          {error}
        </p>
      )}
    </section>
  )
}
