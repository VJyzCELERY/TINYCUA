import type { StatusGroup } from '../state/session'

/** Call-strip status groups in display order: the status whose mark they show and their label. */
export const STATUS_GROUPS: { group: StatusGroup; status: string; label: string }[] = [
  { group: 'need', status: 'awaiting_approval', label: 'needs you' },
  { group: 'running', status: 'running', label: 'running' },
  { group: 'paused', status: 'paused', label: 'paused' },
  { group: 'done', status: 'done', label: 'done' },
  { group: 'stopped', status: 'failed', label: 'failed / stopped' },
]

export const groupLabel = (group: StatusGroup) => STATUS_GROUPS.find((g) => g.group === group)?.label ?? group
