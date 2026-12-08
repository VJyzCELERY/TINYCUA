import type { ModelProfile, Session, SessionInput } from '../api/types'
import type { StreamStatus } from '../api/useEventStream'
import { PathLabel } from './PathLabel'

interface Props {
  session: Session | null
  profiles: ModelProfile[]
  stream: StreamStatus | null
  theme: 'light' | 'dark'
  onToggleTheme: () => void
  onToggleSidebar: () => void
  onTogglePanel: () => void
  onUpdate: (patch: SessionInput) => void
}

/** Session title, model profile picker, Ask/YOLO toggle and view toggles. */
export function TopBar(props: Props) {
  const { session, profiles, stream } = props
  return (
    <header className="flex items-center gap-2 border-b border-neutral-200 px-3 py-2 dark:border-neutral-800">
      <button className="btn btn-ghost btn-xs" onClick={props.onToggleSidebar} aria-label="Toggle sidebar">
        ☰
      </button>
      <div className="min-w-0 flex-1">
        <h1 className="truncate font-semibold">{session ? session.title || 'Untitled' : 'TinyCUA'}</h1>
        {session && <PathLabel label="workdir" path={session.workdir} className="max-w-xl" />}
      </div>
      {stream && stream !== 'open' && (
        <span role="status" className="text-xs text-amber-600 dark:text-amber-400">
          {stream === 'connecting' ? 'connecting…' : 'reconnecting…'}
        </span>
      )}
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
          <div role="group" aria-label="Approval mode" className="flex overflow-hidden rounded-lg border border-neutral-300 text-xs dark:border-neutral-700">
            {(['ask', 'yolo'] as const).map((mode) => (
              <button
                key={mode}
                aria-pressed={session.approval_mode === mode}
                className={`px-2 py-1 uppercase ${session.approval_mode === mode ? (mode === 'yolo' ? 'bg-red-600 text-white' : 'bg-neutral-800 text-white dark:bg-neutral-200 dark:text-neutral-900') : ''}`}
                onClick={() => props.onUpdate({ approval_mode: mode })}
              >
                {mode}
              </button>
            ))}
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
