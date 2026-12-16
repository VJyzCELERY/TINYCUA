import type { Steer } from '../state/session'

/** "Sent to <agent>" until the matching `run.steered` arrives, then "Delivered" (FR-051). */
export function SteerStatus({ agentLabel, agentId, text, steers }: { agentLabel: string; agentId: string; text: string; steers: Steer[] }) {
  const entry = steers.findLast((s) => s.agentId === agentId && s.text === text)
  const delivered = entry?.status === 'delivered'
  return (
    <p role="status" className="mt-1 text-xs text-muted">
      {delivered ? `Delivered to ${agentLabel}` : `Sent to ${agentLabel}`}
    </p>
  )
}
