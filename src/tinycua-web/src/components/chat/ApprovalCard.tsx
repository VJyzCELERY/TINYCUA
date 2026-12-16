import { useState } from 'react'
import { api, errorMessage } from '../../api/client'
import type { AgentSummary } from '../../api/types'
import { decidedHere, rememberDecision } from '../../state/localDecisions'
import type { PendingApproval, Steer } from '../../state/session'
import { steerAgent } from '../../state/steer'
import { CopyButton } from '../CopyButton'
import { JsonBlock } from '../DiffView'
import { StatusMark } from '../StatusMark'
import { SteerStatus } from '../SteerStatus'

interface Props {
  approval: PendingApproval
  agentLabel: string
  /** The requesting agent, when known. */
  agent?: AgentSummary
  onDecided: (id: string, approve: boolean) => void
  /** A deny reason reached the agent as a steering message. */
  onSteerSent?: (agentId: string, text: string) => void
  /** Draft text for the main agent (the requesting agent has ended). */
  onPrefill?: (text: string) => void
  steers?: Steer[]
}

/** Outcome as text; "by you" only for decisions made in this browser (FR-048). */
export function outcomeText(id: string, status: string): string {
  const here = decidedHere(id)
  if (status === 'approved') return here ? 'Approved by you' : 'Approved'
  if (status === 'denied') return here ? 'Denied by you' : 'Denied'
  return status.replaceAll('_', ' ')
}

/** Inline approve/deny card for a tool call waiting on the user. */
export function ApprovalCard({ approval, agentLabel, agent, onDecided, onSteerSent, onPrefill, steers = [] }: Props) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [reason, setReason] = useState('')
  const [sent, setSent] = useState<string | null>(null)
  const pending = approval.status === 'pending'
  const reasonId = `deny-reason-${approval.id}`

  async function sendReason(text: string) {
    try {
      const outcome = await steerAgent(agent, text)
      if (outcome === 'ended') {
        onPrefill?.(text)
        return
      }
      setSent(text)
      onSteerSent?.(agent!.id, text)
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  async function decide(approve: boolean) {
    setBusy(true)
    setError(null)
    try {
      await api.decideApproval(approval.id, approve)
      rememberDecision(approval.id)
      onDecided(approval.id, approve)
      const why = reason.trim()
      if (!approve && why) await sendReason(`The user denied your ${approval.tool} call. Reason: ${why}`)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  const argsText = typeof approval.args === 'string' ? approval.args : JSON.stringify(approval.args ?? {}, null, 2)
  return (
    <section
      aria-label={`Approval for ${approval.tool}`}
      data-pending-approval={pending ? approval.id : undefined}
      tabIndex={-1}
      className={`card my-3 scroll-mt-4 p-4 text-sm focus:outline-2 focus:outline-offset-2 focus:outline-action ${pending ? 'border-2 border-action' : ''}`}
    >
      <div className="mb-1 flex flex-wrap items-center gap-2">
        <span className="font-semibold">{pending ? `Needs you · ${approval.tool}` : approval.tool}</span>
        {!pending && <StatusMark status={approval.status} label={outcomeText(approval.id, approval.status)} />}
        <CopyButton text={argsText} label={`Copy ${approval.tool} arguments`} className="ml-auto" />
      </div>
      <p className="mb-2 text-xs text-muted">
        Requested by {agentLabel}
        {agent?.task_id != null ? ` · task #${agent.task_id}` : ''}
        {agent?.title ? ` · ${agent.title}` : ''}
      </p>
      <JsonBlock value={approval.args} />
      {pending && (
        <>
          <p className="mt-2 text-xs text-muted">Runs outside the sandbox, in the session workdir.</p>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <button className="btn btn-primary" disabled={busy} onClick={() => decide(true)}>
              Approve
            </button>
            <button className="btn btn-danger" disabled={busy} onClick={() => decide(false)}>
              Deny
            </button>
            <label className="sr-only" htmlFor={reasonId}>
              Reason for denying (optional)
            </label>
            <input
              id={reasonId}
              className="input min-h-8 min-w-40 flex-1 py-1"
              placeholder="Reason for denying (optional)"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          </div>
          {agent?.hold && <p className="mt-1 text-xs text-warn">Sending a reason also releases the hold.</p>}
        </>
      )}
      {sent && agent && <SteerStatus agentLabel={agentLabel} agentId={agent.id} text={sent} steers={steers} />}
      {error && (
        <p role="alert" className="mt-2 text-danger">
          {error}
        </p>
      )}
    </section>
  )
}
