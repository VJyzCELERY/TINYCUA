import type { ReactNode } from 'react'

type Mark = 'ring' | 'half' | 'disc' | 'bar' | 'cross' | 'strike' | 'broken'

interface Look {
  mark: Mark
  tone: string
  label: string
}

// docs/ui-redesign/style.md §5: shape carries the status, colour only reinforces it.
const LOOKS: Record<string, Look> = {
  pending: { mark: 'ring', tone: 'text-muted', label: 'Pending' },
  running: { mark: 'half', tone: 'text-ink', label: 'Running' },
  in_progress: { mark: 'half', tone: 'text-ink', label: 'In progress' },
  awaiting_approval: { mark: 'disc', tone: 'text-action', label: 'Needs you' },
  paused: { mark: 'bar', tone: 'text-ink', label: 'Paused' },
  done: { mark: 'disc', tone: 'text-ink', label: 'Done' },
  approved: { mark: 'disc', tone: 'text-ink', label: 'Approved' },
  failed: { mark: 'cross', tone: 'text-danger', label: 'Failed' },
  denied: { mark: 'cross', tone: 'text-danger', label: 'Denied' },
  cancelled: { mark: 'strike', tone: 'text-muted', label: 'Cancelled' },
  skipped: { mark: 'strike', tone: 'text-muted', label: 'Skipped' },
  interrupted: { mark: 'broken', tone: 'text-warn', label: 'Interrupted' },
}

function look(status: string, hold: boolean): Look {
  if (status === 'paused' && hold) return { ...LOOKS.paused, label: 'Held' }
  return LOOKS[status] ?? { mark: 'ring', tone: 'text-muted', label: status.replaceAll('_', ' ') }
}

const RING = <circle cx="5" cy="5" r="4" fill="none" stroke="currentColor" strokeWidth="1.2" />

const SHAPES: Record<Mark, ReactNode> = {
  ring: <circle cx="5" cy="5" r="4" fill="none" stroke="currentColor" strokeWidth="0.8" />,
  half: (
    <>
      {RING}
      <path d="M5 1a4 4 0 010 8z" fill="currentColor" />
    </>
  ),
  disc: <circle cx="5" cy="5" r="4.6" fill="currentColor" />,
  bar: (
    <>
      {RING}
      <path d="M5 2.6v4.8" stroke="currentColor" strokeWidth="1.6" />
    </>
  ),
  cross: (
    <>
      {RING}
      <path d="M3.2 3.2l3.6 3.6M6.8 3.2L3.2 6.8" stroke="currentColor" strokeWidth="1.3" />
    </>
  ),
  strike: (
    <>
      {RING}
      <path d="M-.5 5h11" stroke="currentColor" strokeWidth="1.3" />
    </>
  ),
  broken: <circle cx="5" cy="5" r="4" fill="none" stroke="currentColor" strokeWidth="1.4" strokeDasharray="3.2 2.1" />,
}

interface Props {
  status: string
  /** A paused agent held by the user reads "Held". */
  hold?: boolean
  /** Keep the label for screen readers only, where no visible label fits. */
  hideLabel?: boolean
  /** Wording that replaces the status label, e.g. "Paused for your message". */
  label?: string
  className?: string
}

/** Printed status mark plus its label: never colour alone (style.md §5). */
export function StatusMark({ status, hold = false, hideLabel = false, label: wording, className = '' }: Props) {
  const { mark, tone, label: base } = look(status, hold)
  const label = wording ?? base
  return (
    <span className={`relative inline-flex shrink-0 items-center gap-1.5 text-xs ${tone} ${className}`}>
      <svg
        viewBox="0 0 10 10"
        width="10"
        height="10"
        aria-hidden="true"
        data-mark={mark}
        className={`shrink-0 overflow-visible ${mark === 'half' ? 'animate-[spin_2s_linear_infinite] motion-reduce:animate-none' : ''}`}
      >
        {SHAPES[mark]}
      </svg>
      <span className={hideLabel ? 'sr-only' : ''}>{label}</span>
    </span>
  )
}
