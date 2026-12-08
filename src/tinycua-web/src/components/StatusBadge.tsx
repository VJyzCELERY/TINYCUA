const COLORS: Record<string, string> = {
  running: 'bg-sky-500/15 text-sky-700 dark:text-sky-300',
  in_progress: 'bg-sky-500/15 text-sky-700 dark:text-sky-300',
  pending: 'bg-neutral-500/15 text-neutral-600 dark:text-neutral-300',
  awaiting_approval: 'bg-amber-500/20 text-amber-700 dark:text-amber-300',
  paused: 'bg-amber-500/15 text-amber-700 dark:text-amber-300',
  interrupted: 'bg-amber-500/15 text-amber-700 dark:text-amber-300',
  done: 'bg-green-500/15 text-green-700 dark:text-green-300',
  approved: 'bg-green-500/15 text-green-700 dark:text-green-300',
  failed: 'bg-red-500/15 text-red-700 dark:text-red-300',
  denied: 'bg-red-500/15 text-red-700 dark:text-red-300',
  cancelled: 'bg-neutral-500/15 text-neutral-500',
  skipped: 'bg-neutral-500/15 text-neutral-500',
}

/** Small coloured pill for an agent, approval or task status. */
export function StatusBadge({ status }: { status: string }) {
  return (
    <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${COLORS[status] ?? COLORS.pending}`}>
      {status.replace('_', ' ')}
    </span>
  )
}
