import { createContext, useContext } from 'react'
import type { WorkspaceMount } from '../api/types'

export type PanelKind = 'agents' | 'tasks' | 'trace' | 'changes' | 'screen'

/** Cross-view actions of one open session: open a side-panel tab, draft a message for main. */
export interface WorkspaceActions {
  openTab: (kind: PanelKind, scope?: string) => void
  /** Put text into the composer for the main agent without sending it. */
  prefill: (text: string) => void
  /** The session's workdir, for editor links to changed files. */
  workdir?: string
  /** Set when the server runs in Docker: maps its `/workspace` to the host folder. */
  workspaceMount?: WorkspaceMount | null
}

const noop: WorkspaceActions = { openTab: () => {}, prefill: () => {} }

export const WorkspaceContext = createContext<WorkspaceActions>(noop)

export const useWorkspace = () => useContext(WorkspaceContext)
