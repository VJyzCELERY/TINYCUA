import type { PanelKind } from '../workspaceContext'

const PATHS: Record<PanelKind, string> = {
  agents: 'M6 7a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5ZM1.5 14c0-2.5 2-4 4.5-4s4.5 1.5 4.5 4M11 7.5a2 2 0 1 0 0-4M12 10c1.6.4 2.8 1.7 2.8 3.5',
  tasks: 'M2 4l1.2 1.2L5.5 3M2 9l1.2 1.2L5.5 8M7.5 4h6.5M7.5 9h6.5M7.5 13.5h6.5M2.5 13.5h2',
  trace: 'M2 3.5h12M2 6.5h9M2 9.5h12M2 12.5h7',
  changes: 'M2.5 2.5h11v11h-11zM8 5v4M6 7h4M6 11h4',
  screen: 'M1.5 2.5h13v8.5h-13zM5.5 14h5M8 11v3',
}

/** 16 px outline icon of a side-panel view kind (style.md §6.7). */
export function KindIcon({ kind, size = 16 }: { kind: PanelKind; size?: number }) {
  return (
    <svg viewBox="0 0 16 16" width={size} height={size} fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d={PATHS[kind]} />
    </svg>
  )
}

export const KIND_LABEL: Record<PanelKind, string> = {
  agents: 'Agents',
  tasks: 'Tasks',
  trace: 'Trace',
  changes: 'Changes',
  screen: 'Screen',
}

export const KIND_ORDER: PanelKind[] = ['agents', 'tasks', 'trace', 'changes', 'screen']
