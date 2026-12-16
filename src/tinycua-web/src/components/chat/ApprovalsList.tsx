import { useState } from 'react'
import { api, errorMessage } from '../../api/client'
import type { AgentSummary } from '../../api/types'
import { rememberDecision } from '../../state/localDecisions'
import type { PendingApproval, Steer } from '../../state/session'
import { useConfirm } from '../dialogs/useConfirm'
import { ApprovalCard } from './ApprovalCard'

interface Props {
  /** Pending approvals, oldest first. */
  approvals: PendingApproval[]
  agents: Record<string, AgentSummary>
  onDecided: (id: string, approve: boolean) => void
  onClose: () => void
  onSteerSent?: (agentId: string, text: string) => void
  onPrefill?: (text: string) => void
  steers?: Steer[]
}

export function agentName(agents: Record<string, AgentSummary>, id: string | null): string {
  if (!id) return 'agent'
  const role = agents[id]?.role ?? id.replace(/-[0-9a-f]+$/, '')
  return `${role} ${id.split('-').pop()}`
}

/** Every pending approval in order, with batch approve per agent (FR-050). */
export function ApprovalsList({ approvals, agents, onDecided, onClose, onSteerSent, onPrefill, steers }: Props) {
  const [error, setError] = useState<string | null>(null)
  const [confirm, confirmDialog] = useConfirm()
  const byAgent = new Map<string, PendingApproval[]>()
  for (const a of approvals) {
    const key = a.agentId ?? ''
    byAgent.set(key, [...(byAgent.get(key) ?? []), a])
  }

  async function approveAll(agentId: string, rows: PendingApproval[]) {
    const label = agentName(agents, agentId || null)
    const tools = rows.map((r) => r.tool).join(', ')
    const ok = await confirm({
      title: `Approve ${rows.length} calls from ${label}?`,
      message: `Tools: ${tools}. Each runs as soon as it is approved.`,
      confirmLabel: `Approve ${rows.length}`,
    })
    if (!ok) return
    setError(null)
    for (const row of rows) {
      try {
        await api.decideApproval(row.id, true)
        rememberDecision(row.id)
        onDecided(row.id, true)
      } catch (e) {
        setError(errorMessage(e))
        return
      }
    }
  }

  return (
    <section aria-label="Pending approvals" className="rounded-2xl border border-rule bg-ground p-3">
      {confirmDialog}
      <div className="mb-2 flex flex-wrap items-center gap-2 text-sm">
        <h2 className="font-semibold">{approvals.length} approvals waiting, oldest first</h2>
        <button className="btn btn-ghost btn-xs ml-auto" onClick={onClose}>
          Close
        </button>
      </div>
      <div className="mb-1 flex flex-wrap gap-2">
        {[...byAgent].map(([agentId, rows]) =>
          rows.length > 1 ? (
            <button key={agentId} className="btn btn-xs" onClick={() => approveAll(agentId, rows)}>
              Approve all {rows.length} from {agentName(agents, agentId || null)}
            </button>
          ) : null,
        )}
      </div>
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      {approvals.map((approval) => (
        <ApprovalCard
          key={approval.id}
          approval={approval}
          agentLabel={agentName(agents, approval.agentId)}
          agent={approval.agentId ? agents[approval.agentId] : undefined}
          onDecided={onDecided}
          onSteerSent={onSteerSent}
          onPrefill={onPrefill}
          steers={steers}
        />
      ))}
    </section>
  )
}
