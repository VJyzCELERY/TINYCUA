import { useState, type Dispatch } from 'react'
import type { SessionAction, SessionState } from '../../state/session'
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
}

/** Tabbed side panel: agents, tasks, trace, changes and screen. */
export function RightPanel({ sessionId, state, dispatch, workdir }: Props) {
  const [tab, setTab] = useState<Tab>('Agents')
  const [selected, setSelected] = useState<string | null>(null)
  const agentId = selected ?? state.mainId
  const showTrace = (id: string) => {
    setSelected(id)
    setTab('Trace')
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
      <div role="tablist" className="flex gap-1 border-b border-neutral-200 p-2 dark:border-neutral-800" onKeyDown={onKeyDown}>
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
            onSelect={showTrace}
          />
        )}
        {tab === 'Tasks' && <TasksPanel sessionId={sessionId} state={state} selectedId={agentId} onSelect={showTrace} />}
        {tab === 'Trace' && <TracePanel sessionId={sessionId} state={state} dispatch={dispatch} agentId={agentId} workdir={workdir} />}
        {tab === 'Changes' && <ChangesPanel sessionId={sessionId} version={state.changesVersion} />}
        {tab === 'Screen' && <ScreenPanel sessionId={sessionId} frameId={state.frameId} />}
      </div>
    </aside>
  )
}
