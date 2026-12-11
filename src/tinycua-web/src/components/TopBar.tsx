import { useSyncExternalStore } from 'react'
import type { ModelProfile, Session, SessionInput } from '../api/types'
import type { StreamStatus } from '../api/useEventStream'
import type { StatusGroup } from '../state/session'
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
  profiles: ModelProfile[]
  stream: StreamStatus | null
  theme: 'light' | 'dark'
  onToggleTheme: () => void
  onToggleSidebar: () => void
  onTogglePanel: () => void
  onUpdate: (patch: SessionInput) => void
  strip?: StripCounts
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

/** Call strip: session, agent counts by status, connection state and view toggles. */
export function TopBar(props: Props) {
  const { session, profiles, stream, strip } = props
  return (
    <header className="flex min-h-13 items-center gap-3 border-b border-rule bg-sheet px-3 py-1.5">
      <button className="btn btn-ghost btn-xs" onClick={props.onToggleSidebar} aria-label="Toggle sidebar">
        ☰
      </button>
      <div className="min-w-0 flex-1">
        <h1 className="truncate font-semibold">{session ? session.title || 'Untitled' : 'TinyCUA'}</h1>
        {session && <PathLabel label="workdir" path={session.workdir} className="max-w-xl" />}
      </div>
      {session && strip && <Counts {...strip} />}
      {stream && <Connection stream={stream} />}
      {session && (
        <>
          <label className="sr-only" htmlFor="profile-picker">
            Model profile
          </label>
          <select
            id="profile-picker"
            className="input w-auto py-1"
            value={session.model_profile_id ?? ''}
            onChange={(e) => props.onUpdate({ model_profile_id: e.target.value || null })}
          >
            <option value="">No model</option>
            {profiles.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
          <div className="flex shrink-0 items-center gap-2">
            <div role="group" aria-label="Approval mode" className="flex overflow-hidden rounded-lg border border-edge text-xs">
              {(['ask', 'yolo'] as const).map((mode) => (
                <button
                  key={mode}
                  aria-pressed={session.approval_mode === mode}
                  className={`px-2 py-1 uppercase ${session.approval_mode === mode ? (mode === 'yolo' ? 'bg-danger text-sheet' : 'bg-ink text-sheet') : ''}`}
                  onClick={() => props.onUpdate({ approval_mode: mode })}
                >
                  {mode}
                </button>
              ))}
            </div>
            {session.approval_mode === 'yolo' && <span className="text-xs font-semibold text-danger">Tools run without asking</span>}
          </div>
          <button className="btn btn-ghost btn-xs" onClick={props.onTogglePanel} aria-label="Toggle side panel">
            ▥
          </button>
        </>
      )}
      <button className="btn btn-ghost btn-xs" onClick={props.onToggleTheme} aria-label={`Switch to ${props.theme === 'dark' ? 'light' : 'dark'} theme`}>
        {props.theme === 'dark' ? '☀' : '☾'}
      </button>
    </header>
  )
}
