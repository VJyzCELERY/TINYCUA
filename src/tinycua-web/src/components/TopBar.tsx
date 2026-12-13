import { useSyncExternalStore } from 'react'
import type { Session } from '../api/types'
import type { StreamStatus } from '../api/useEventStream'
import type { StatusGroup } from '../state/session'
import { shortId } from '../state/agentIds'
import { PathLabel } from './PathLabel'
import { STATUS_GROUPS } from './statusGroups'
import { StatusMark } from './StatusMark'

/** Status counts for the open session and what activating one does. */
export interface StripCounts {
  counts: Record<StatusGroup, number>
  /** Status group the Agents view is filtered to, if any. */
  filter: StatusGroup | null
  onCount: (group: StatusGroup) => void
}

interface Props {
  session: Session | null
  stream: StreamStatus | null
  onToggleSidebar: () => void
  onTogglePanel: () => void
  /** Open the session settings (the mode label leads there). */
  onOpenSettings: () => void
  strip?: StripCounts
  /** Session model profile name; null when the session has none. */
  modelName?: string | null
  onFixModel?: () => void
  /** Interrupted worker ids (FR-047). */
  interrupted?: string[]
  onResumeInterrupted?: () => void
  onShowAgent?: (id: string) => void
  panelOpen?: boolean
}

function subscribeOnline(onChange: () => void) {
  window.addEventListener('online', onChange)
  window.addEventListener('offline', onChange)
  return () => {
    window.removeEventListener('online', onChange)
    window.removeEventListener('offline', onChange)
  }
}

const isOnline = () => navigator.onLine !== false

function Connection({ stream }: { stream: StreamStatus }) {
  const online = useSyncExternalStore(subscribeOnline, isOnline)
  const [label, tone] = !online
    ? ['Offline', 'font-semibold text-danger']
    : stream === 'open'
      ? ['Live', 'text-muted']
      : stream === 'connecting'
        ? ['Connecting…', 'text-muted']
        : ['Reconnecting…', 'font-semibold text-warn']
  return (
    <span role="status" className={`shrink-0 text-xs ${tone}`}>
      {label}
    </span>
  )
}

function Counts({ counts, filter, onCount }: StripCounts) {
  const need = counts.need
  return (
    <div role="group" aria-label="Agents by status" className="flex shrink-0 items-center gap-1">
      {STATUS_GROUPS.filter(({ group }) => counts[group] > 0).map(({ group, status, label }) => {
        const isNeed = group === 'need'
        return (
          <button
            key={group}
            className={`btn btn-xs ${isNeed ? 'btn-active text-action' : filter === group ? 'btn-active' : 'btn-ghost'}`}
            aria-pressed={isNeed ? undefined : filter === group}
            aria-keyshortcuts={isNeed ? 'a' : undefined}
            title={isNeed ? 'Jump to the next approval (A)' : `Show ${label} agents`}
            onClick={() => onCount(group)}
          >
            <span aria-hidden="true" className="inline-flex">
              <StatusMark status={status} hideLabel />
            </span>
            <span className="font-semibold">{counts[group]}</span> {label}
          </button>
        )
      })}
      <span className="sr-only" aria-live="polite">
        {need > 0 ? `${need} ${need === 1 ? 'agent needs' : 'agents need'} you` : ''}
      </span>
    </div>
  )
}

function Interrupted({ ids, onResume, onShow }: { ids: string[]; onResume?: () => void; onShow?: (id: string) => void }) {
  return (
    <div role="group" aria-label="Interrupted workers" className="flex shrink-0 items-center gap-1.5 rounded-lg border border-warn px-2 py-0.5 text-xs text-warn">
      <StatusMark status="interrupted" hideLabel />
      <span className="font-semibold">
        {ids.length} {ids.length === 1 ? 'worker' : 'workers'} interrupted
      </span>
      {ids.map((id) => (
        <button key={id} className="font-mono underline" onClick={() => onShow?.(id)} title={id}>
          W·{shortId(id)}
        </button>
      ))}
      <button className="btn btn-xs" onClick={onResume}>
        Resume all
      </button>
    </div>
  )
}

/** Call strip: session, model and mode labels, agent counts, connection state and view toggles. */
export function TopBar(props: Props) {
  const { session, stream, strip, modelName, interrupted = [], panelOpen = true } = props
  const need = strip?.counts.need ?? 0
  const yolo = session?.approval_mode === 'yolo'
  return (
    <header className="flex min-h-13 flex-wrap items-center gap-x-3 gap-y-1 border-b border-rule bg-sheet px-3 py-1.5">
      <button className="btn btn-ghost btn-xs" onClick={props.onToggleSidebar} aria-label="Toggle sidebar">
        ☰
      </button>
      <div className="min-w-0 flex-1">
        <h1 className="truncate text-base font-semibold">{session ? session.title || 'Untitled' : 'TinyCUA'}</h1>
        {session && <PathLabel label="workdir" path={session.workdir} className="max-w-xl" />}
      </div>
      {session && modelName !== undefined && (
        modelName === null ? (
          <button className="btn btn-xs border-warn text-warn" onClick={props.onFixModel} aria-label="No model profile. Choose one">
            No model profile
          </button>
        ) : (
          <span className="max-w-48 shrink-0 truncate text-xs text-muted" title="Model profile (change it in the message box)">
            {modelName}
          </span>
        )
      )}
      {session &&
        (yolo ? (
          <button
            className="btn btn-xs border-warn text-warn hover:bg-warn/10"
            onClick={props.onOpenSettings}
            aria-label="YOLO: tools run without asking. Open settings"
            title="Approval mode is YOLO. Change it in the session settings."
          >
            YOLO: tools run without asking
          </button>
        ) : (
          <button className="btn btn-ghost btn-xs font-normal text-muted" onClick={props.onOpenSettings} aria-label="Approval mode: Ask. Open session settings">
            Ask
          </button>
        ))}
      {session && strip && <Counts {...strip} />}
      {interrupted.length > 0 && <Interrupted ids={interrupted} onResume={props.onResumeInterrupted} onShow={props.onShowAgent} />}
      {stream && <Connection stream={stream} />}
      {session && (
        <button
          className="relative grid size-8 place-items-center rounded-full bg-ground text-ink hover:bg-action-soft"
          onClick={props.onTogglePanel}
          aria-label={panelOpen ? 'Hide side panel' : need > 0 ? `Show side panel (${need} need you)` : 'Show side panel'}
          aria-pressed={panelOpen}
        >
          ▯
          {!panelOpen && need > 0 && (
            <span aria-hidden className="absolute -top-1 -right-1 rounded-full bg-action px-1 text-[10px] font-semibold text-on-action">
              {need}
            </span>
          )}
        </button>
      )}
    </header>
  )
}
