import { useState, type Dispatch } from 'react'
import type { SessionAction, SessionState, StatusGroup } from '../../state/session'
import { AgentsPanel } from './AgentsPanel'
import { ChangesPanel } from './ChangesPanel'
import { ScreenPanel } from './ScreenPanel'
import { TasksPanel } from './TasksPanel'
import { TracePanel } from './TracePanel'

const TABS = ['Agents', 'Tasks', 'Trace', 'Changes', 'Screen'] as const
type Tab = (typeof TABS)[number]

interface Props {
  sessionId: string
  state: SessionState
  dispatch: Dispatch<SessionAction>
  /** Session workdir: where agents without a sandbox write. */
  workdir: string
  /** Request to show an agent's trace (an agent chip was clicked); n makes repeats distinct. */
  focus?: { id: string; n: number } | null
  /** Session profile's context window, for the Agents context bars. */
  maxContext?: number
  /** Call-strip status filter for the Agents view. */
  filter?: StatusGroup | null
  onClearFilter?: () => void
  /** Request to show the Agents view (a status count was activated); n makes repeats distinct. */
  agentsRequest?: { n: number } | null
}

/** Tabbed side panel: agents, tasks, trace, changes and screen. */
export function RightPanel({ sessionId, state, dispatch, workdir, focus = null, maxContext, filter = null, onClearFilter, agentsRequest = null }: Props) {
  const [tab, setTab] = useState<Tab>('Agents')
  const [selected, setSelected] = useState<string | null>(null)
  const agentId = selected ?? state.mainId
  const showTrace = (id: string) => {
    setSelected(id)
    setTab('Trace')
  }
  // A chip elsewhere asked for an agent's trace: adjust state while rendering.
  const [seenFocus, setSeenFocus] = useState(focus)
  if (focus !== seenFocus) {
    setSeenFocus(focus)
    if (focus) showTrace(focus.id)
  }
  const [seenRequest, setSeenRequest] = useState(agentsRequest)
  if (agentsRequest !== seenRequest) {
    setSeenRequest(agentsRequest)
    if (agentsRequest) setTab('Agents')
  }

  function onKeyDown(event: React.KeyboardEvent) {
    const step = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0
    if (!step) return
    const next = TABS[(TABS.indexOf(tab) + step + TABS.length) % TABS.length]
    setTab(next)
    document.getElementById(`tab-${next}`)?.focus()
  }

  return (
    <aside className="flex h-full min-h-0 flex-col" aria-label="Session details">
      <div role="tablist" className="flex gap-1 border-b border-rule p-2" onKeyDown={onKeyDown}>
        {TABS.map((name) => (
          <button
            key={name}
            id={`tab-${name}`}
            role="tab"
            aria-selected={tab === name}
            aria-controls="side-tabpanel"
            tabIndex={tab === name ? 0 : -1}
            className={`btn btn-xs ${tab === name ? 'btn-active' : 'btn-ghost'}`}
            onClick={() => setTab(name)}
          >
            {name}
          </button>
        ))}
      </div>
      <div id="side-tabpanel" role="tabpanel" aria-labelledby={`tab-${tab}`} className="min-h-0 flex-1 overflow-y-auto">
        {tab === 'Agents' && (
          <AgentsPanel
            state={state}
            dispatch={dispatch}
            selectedId={agentId}
            workdir={workdir}
            maxContext={maxContext}
            onSelect={showTrace}
            filter={filter}
            onClearFilter={onClearFilter}
          />
        )}
        {tab === 'Tasks' && <TasksPanel sessionId={sessionId} state={state} selectedId={agentId} onSelect={showTrace} />}
        {tab === 'Trace' && <TracePanel sessionId={sessionId} state={state} dispatch={dispatch} agentId={agentId} workdir={workdir} />}
        {tab === 'Changes' && <ChangesPanel sessionId={sessionId} version={state.changesVersion} />}
        {tab === 'Screen' && <ScreenPanel sessionId={sessionId} state={state} />}
      </div>
    </aside>
  )
}
