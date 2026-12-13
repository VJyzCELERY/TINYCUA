/** Side-panel tabs per session: open, focus, close and persist (FR-035 to FR-037). */
import type { PanelKind } from '../components/workspaceContext'

export interface PanelTab {
  kind: PanelKind | 'new'
  /** Agent id (Trace, Screen) or file path (Changes). */
  scope?: string
}

export interface PanelState {
  tabs: PanelTab[]
  selected: number
  open: boolean
  expanded: boolean
}

export type PanelAction =
  | { type: 'open'; kind: PanelKind; scope?: string }
  | { type: 'select'; index: number }
  | { type: 'close'; index: number }
  | { type: 'new' }
  | { type: 'close-all' }
  | { type: 'reset' }
  | { type: 'toggle' }
  | { type: 'show' }
  | { type: 'expand' }
  | { type: 'collapse' }

const KINDS = new Set(['agents', 'tasks', 'trace', 'changes', 'screen', 'new'])
const NEW_PAGE: PanelTab = { kind: 'new' }

export const defaultPanel = (): PanelState => ({ tabs: [{ kind: 'agents' }], selected: 0, open: true, expanded: false })

const same = (a: PanelTab, b: PanelTab) => a.kind === b.kind && (a.scope ?? null) === (b.scope ?? null)

function openTab(state: PanelState, tab: PanelTab): PanelState {
  const existing = state.tabs.findIndex((t) => same(t, tab))
  if (existing >= 0) return { ...state, selected: existing, open: true }
  if (state.tabs[state.selected]?.kind === 'new') {
    return { ...state, tabs: state.tabs.with(state.selected, tab), open: true }
  }
  return { ...state, tabs: [...state.tabs, tab], selected: state.tabs.length, open: true }
}

export function panelReducer(state: PanelState, action: PanelAction): PanelState {
  switch (action.type) {
    case 'open':
      return openTab(state, action.scope ? { kind: action.kind, scope: action.scope } : { kind: action.kind })
    case 'select':
      return action.index >= 0 && action.index < state.tabs.length ? { ...state, selected: action.index } : state
    case 'close': {
      const tabs = state.tabs.filter((_, i) => i !== action.index)
      if (tabs.length === 0) return { ...state, tabs: [NEW_PAGE], selected: 0 }
      const selected = action.index < state.selected || state.selected >= tabs.length ? Math.max(0, state.selected - 1) : state.selected
      return { ...state, tabs, selected }
    }
    case 'new': {
      const at = state.tabs.findIndex((t) => t.kind === 'new')
      if (at >= 0) return { ...state, selected: at, open: true }
      return { ...state, tabs: [...state.tabs, NEW_PAGE], selected: state.tabs.length, open: true }
    }
    case 'close-all':
      return { ...state, tabs: [NEW_PAGE], selected: 0 }
    case 'reset':
      return defaultPanel()
    case 'toggle':
      return { ...state, open: !state.open, expanded: state.open ? false : state.expanded }
    case 'show':
      return { ...state, open: true }
    case 'expand':
      return { ...state, open: true, expanded: !state.expanded }
    case 'collapse':
      return state.expanded ? { ...state, expanded: false } : state
  }
}

const key = (sessionId: string) => `tinycua-panel-${sessionId}`

/** Saved panel of a session; unknown kinds are dropped and a corrupt value resets. */
export function loadPanel(sessionId: string): PanelState {
  try {
    const raw = localStorage.getItem(key(sessionId))
    if (!raw) return defaultPanel()
    const value = JSON.parse(raw) as Partial<PanelState>
    const tabs = (Array.isArray(value.tabs) ? value.tabs : [])
      .filter((t): t is PanelTab => !!t && KINDS.has(t.kind) && (t.scope === undefined || typeof t.scope === 'string'))
      .map((t) => (t.scope ? { kind: t.kind, scope: t.scope } : { kind: t.kind }))
    if (tabs.length === 0) return defaultPanel()
    const selected = Number.isInteger(value.selected) ? Math.min(Math.max(0, value.selected as number), tabs.length - 1) : 0
    return { tabs, selected, open: value.open !== false, expanded: value.expanded === true }
  } catch {
    return defaultPanel()
  }
}

export function savePanel(sessionId: string, state: PanelState): void {
  localStorage.setItem(key(sessionId), JSON.stringify(state))
}
