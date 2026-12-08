import type { Session } from '../api/types'

interface Props {
  sessions: Session[]
  selectedId: string | null
  onSelect: (id: string) => void
  onNew: () => void
  onSettings: () => void
}

/** Left navigation: new session, session list, settings. */
export function Sidebar({ sessions, selectedId, onSelect, onNew, onSettings }: Props) {
  return (
    <nav aria-label="Sessions" className="flex h-full w-64 flex-col border-r border-neutral-200 bg-neutral-100 dark:border-neutral-800 dark:bg-neutral-900">
      <div className="p-3">
        <button className="btn w-full justify-start" onClick={onNew}>
          + New session
        </button>
      </div>
      <ul className="min-h-0 flex-1 space-y-0.5 overflow-y-auto px-2">
        {sessions.map((s) => (
          <li key={s.id}>
            <button
              className={`w-full truncate rounded-lg px-3 py-2 text-left text-sm hover:bg-neutral-200 dark:hover:bg-neutral-800 ${s.id === selectedId ? 'bg-neutral-200 font-medium dark:bg-neutral-800' : ''}`}
              aria-current={s.id === selectedId ? 'page' : undefined}
              onClick={() => onSelect(s.id)}
            >
              {s.title || 'Untitled'}
            </button>
          </li>
        ))}
      </ul>
      <div className="border-t border-neutral-200 p-3 dark:border-neutral-800">
        <button className="btn btn-ghost w-full justify-start" onClick={onSettings}>
          Settings
        </button>
      </div>
    </nav>
  )
}
