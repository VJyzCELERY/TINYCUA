import { useCallback, useMemo, useRef, type Dispatch, type ReactNode } from 'react'
import type { WorkerWork } from '../../api/types'
import { roleOf, shortId } from '../../state/agentIds'
import type { PanelAction, PanelState, PanelTab } from '../../state/panelTabs'
import type { SessionAction, SessionState, StatusGroup } from '../../state/session'
import { AgentsPanel } from '../panels/AgentsPanel'
import { ChangesPanel } from '../panels/ChangesPanel'
import { ScreenPanel } from '../panels/ScreenPanel'
import { TasksPanel } from '../panels/TasksPanel'
import { TracePanel } from '../panels/TracePanel'
import type { PanelKind } from '../workspaceContext'
import { KIND_LABEL, KindIcon } from './icons'
import { PanelLauncher } from './PanelLauncher'

const ROLE_SHORT: Record<string, string> = {
  main: 'Main',
  information_digester: 'W',
  fact_finder: 'FF',
  task_analyzer: 'TA',
  task_assessor: 'TS',
  task_executor: 'TE',
  result_reviewer: 'RR',
}

/** "Trace · W·3fa1", "Changes · app.py". */
export function tabLabel(tab: PanelTab): { label: string; full: string } {
  if (tab.kind === 'new') return { label: 'New tab', full: 'New tab' }
  const kind = KIND_LABEL[tab.kind]
  if (!tab.scope) return { label: kind, full: kind }
  const scope = tab.kind === 'changes' ? (tab.scope.split('/').pop() ?? tab.scope) : `${ROLE_SHORT[roleOf(tab.scope)] ?? roleOf(tab.scope)}·${shortId(tab.scope)}`
  const short = scope.length > 24 ? `${scope.slice(0, 23)}…` : scope
  return { label: `${kind} · ${short}`, full: `${kind} · ${tab.scope}` }
}

interface Props {
  sessionId: string
  state: SessionState
  dispatch: Dispatch<SessionAction>
  workdir: string
  maxContext?: number
  panel: PanelState
  panelDispatch: Dispatch<PanelAction>
  work: WorkerWork[] | null
  summaries: Record<string, string | null | undefined>
  filter: StatusGroup | null
  onClearFilter: () => void
}

function Missing({ text, onClose }: { text: string; onClose: () => void }) {
  return (
    <div className="space-y-2 p-4 text-sm">
      <p className="text-muted">{text}</p>
      <button className="btn btn-xs" onClick={onClose}>
        Close tab
      </button>
    </div>
  )
}

/** Codex-style side panel: closable tabs of focused views, a new-tab page, expand and hide (FR-035 to FR-037). */
export function SidePanel({ sessionId, state, dispatch, workdir, maxContext, panel, panelDispatch, work, summaries, filter, onClearFilter }: Props) {
  const strip = useRef<HTMLDivElement>(null)
  const tab = panel.tabs[panel.selected] ?? { kind: 'new' }
  const openTab = useCallback((kind: PanelKind, scope?: string) => panelDispatch({ type: 'open', kind, scope }), [panelDispatch])
  const close = (index: number) => panelDispatch({ type: 'close', index })
  const showTrace = (id: string) => openTab('trace', id)

  function onKeyDown(event: React.KeyboardEvent) {
    if (event.key === 'Delete' || event.key === 'Backspace') {
      event.preventDefault()
      close(panel.selected)
      return
    }
    const step = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0
    if (!step) return
    const next = (panel.selected + step + panel.tabs.length) % panel.tabs.length
    panelDispatch({ type: 'select', index: next })
    strip.current?.querySelectorAll<HTMLElement>('[role="tab"]')[next]?.focus()
  }

  const taskTitles = useMemo(() => Object.fromEntries((work ?? []).flatMap((w) => w.tasks.map((t) => [t.id, t.title]))), [work])
  let view: ReactNode
  const agents = state.agentOrder.map((id) => state.agents[id])
  const scopeMissing = tab.scope && tab.kind !== 'changes' && state.agentOrder.length > 0 && !state.agents[tab.scope]
  if (tab.kind === 'new') {
    view = (
      <PanelLauncher
        sessionId={sessionId}
        agents={agents}
        work={work}
        summaries={summaries}
        onOpen={openTab}
        onCloseAll={() => panelDispatch({ type: 'close-all' })}
        onReset={() => panelDispatch({ type: 'reset' })}
      />
    )
  } else if (scopeMissing) {
    view = <Missing text="Agent no longer in this session." onClose={() => close(panel.selected)} />
  } else if (tab.kind === 'agents') {
    view = (
      <AgentsPanel
        state={state}
        dispatch={dispatch}
        selectedId={null}
        workdir={workdir}
        maxContext={maxContext}
        onSelect={showTrace}
        filter={filter}
        onClearFilter={onClearFilter}
        taskTitles={taskTitles}
      />
    )
  } else if (tab.kind === 'tasks') {
    view = <TasksPanel sessionId={sessionId} state={state} selectedId={null} onSelect={showTrace} />
  } else if (tab.kind === 'trace') {
    view = <TracePanel sessionId={sessionId} state={state} dispatch={dispatch} agentId={tab.scope ?? state.mainId} workdir={workdir} />
  } else if (tab.kind === 'changes') {
    view = <ChangesPanel sessionId={sessionId} version={state.changesVersion} path={tab.scope} onMissing={() => close(panel.selected)} agents={state.agents} dispatch={dispatch} />
  } else {
    view = <ScreenPanel sessionId={sessionId} state={state} agentId={tab.scope} />
  }

  return (
    <aside className="flex h-full min-h-0 flex-col bg-sheet" aria-label="Side panel">
      <div className="flex min-h-13 items-center gap-1 border-b border-rule px-2">
        <div ref={strip} role="tablist" aria-label="Open views" className="flex min-w-0 flex-1 items-center gap-1 overflow-x-auto py-1.5" onKeyDown={onKeyDown}>
          {panel.tabs.map((t, i) => {
            const { label, full } = tabLabel(t)
            const selected = i === panel.selected
            return (
              <div
                key={`${t.kind}-${t.scope ?? ''}-${i}`}
                className={`group flex h-9 shrink-0 items-center rounded-xl pr-1 pl-2.5 text-sm font-semibold ${selected ? 'bg-tile text-ink' : 'text-muted hover:bg-action-soft'}`}
              >
                <button
                  role="tab"
                  id={`panel-tab-${i}`}
                  aria-selected={selected}
                  aria-controls="panel-view"
                  tabIndex={selected ? 0 : -1}
                  title={full}
                  className="flex items-center gap-1.5 whitespace-nowrap"
                  onClick={() => panelDispatch({ type: 'select', index: i })}
                  ref={(el) => {
                    if (selected) el?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' })
                  }}
                >
                  {t.kind !== 'new' && <KindIcon kind={t.kind} />}
                  {label}
                </button>
                <button
                  className={`ml-1 grid size-6 place-items-center rounded-md text-xs hover:bg-action-soft ${selected ? '' : 'opacity-0 group-hover:opacity-100 focus:opacity-100'}`}
                  aria-label={`Close ${full}`}
                  tabIndex={-1}
                  onClick={() => close(i)}
                >
                  ✕
                </button>
              </div>
            )
          })}
          <button className="btn btn-ghost btn-xs size-8 shrink-0 p-0" aria-label="New tab" onClick={() => panelDispatch({ type: 'new' })}>
            +
          </button>
        </div>
        <button
          className="grid size-9 shrink-0 place-items-center rounded-full text-ink hover:bg-action-soft"
          aria-label={panel.expanded ? 'Restore panel' : 'Expand panel'}
          aria-pressed={panel.expanded}
          title={panel.expanded ? 'Restore panel (Esc)' : 'Expand panel'}
          onClick={() => panelDispatch({ type: 'expand' })}
        >
          ⤢
        </button>
        <button
          className="grid size-9 shrink-0 place-items-center rounded-full bg-ground text-ink hover:bg-action-soft"
          aria-label="Hide panel"
          onClick={() => panelDispatch({ type: 'toggle' })}
        >
          ▯
        </button>
      </div>
      <div id="panel-view" role="tabpanel" aria-labelledby={`panel-tab-${panel.selected}`} className="min-h-0 flex-1 overflow-y-auto">
        {view}
      </div>
    </aside>
  )
}
