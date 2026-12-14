import { useEffect, useRef, useState } from 'react'
import { api, errorMessage, urls } from '../../api/client'
import type { Session } from '../../api/types'
import { usePref } from '../../state/prefs'
import { dayGroups, filterSessions, relativeTime, type RailFilter, type RailStatus } from '../../state/rail'
import { Dialog } from '../dialogs/Dialog'
import { StatusMark } from '../StatusMark'

interface Props {
  sessions: Session[]
  selectedId: string | null
  status: Record<string, RailStatus | undefined>
  onSelect: (id: string) => void
  onNew: () => void
  onSettings: () => void
  onRenamed: (session: Session) => void
  onDeleted: (id: string) => void
  collapsed: boolean
}

const FILTERS: { value: RailFilter; label: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'need', label: 'Needs you' },
  { value: 'live', label: 'Running' },
  { value: 'ended', label: 'Ended' },
]

function rowMark(st: RailStatus | undefined) {
  if (!st) return null
  if (st.pending > 0) return <StatusMark status="awaiting_approval" hideLabel />
  if (st.live > 0) return <StatusMark status="running" hideLabel />
  return null
}

interface MenuProps {
  session: Session
  onClose: () => void
  onRename: () => void
  onDelete: () => void
}

/** Session menu, older-server form: open in tab, rename, export, delete (FR-040). */
function SessionMenu({ session, onClose, onRename, onDelete }: MenuProps) {
  const menu = useRef<HTMLDivElement>(null)
  const [exportOpen, setExportOpen] = useState(false)

  useEffect(() => {
    menu.current?.querySelector<HTMLElement>('[role="menuitem"]')?.focus()
    const away = (event: MouseEvent) => !menu.current?.contains(event.target as Node) && onClose()
    document.addEventListener('mousedown', away)
    return () => document.removeEventListener('mousedown', away)
  }, [onClose])

  function openInTab() {
    window.open(`${window.location.pathname}#/s/${encodeURIComponent(session.id)}`, '_blank', 'noopener')
    onClose()
  }

  function onKeyDown(event: React.KeyboardEvent) {
    const items = [...(menu.current?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? [])]
    const at = items.indexOf(document.activeElement as HTMLElement)
    if (event.key === 'Escape') {
      event.stopPropagation()
      onClose()
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      items[(at + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length]?.focus()
    } else if (event.key.toLowerCase() === 'r') {
      event.preventDefault()
      onRename()
    } else if (event.key === 'Backspace' || event.key === 'Delete') {
      event.preventDefault()
      onDelete()
    }
  }

  const item = 'flex w-full items-center gap-2 rounded-lg px-2 py-2 text-left text-sm hover:bg-action-soft focus:bg-action-soft'
  return (
    <div ref={menu} role="menu" aria-label={session.title || 'Untitled'} onKeyDown={onKeyDown} className="absolute top-full right-1 z-40 mt-1 min-w-60 rounded-xl border border-rule bg-sheet p-2 shadow-lg">
      <button role="menuitem" className={item} onClick={openInTab}>
        Open in new browser tab
      </button>
      <hr className="my-1 border-rule" />
      <button role="menuitem" className={item} onClick={onRename}>
        Rename <span className="ml-auto text-muted">R</span>
      </button>
      <hr className="my-1 border-rule" />
      <button role="menuitem" aria-haspopup="menu" aria-expanded={exportOpen} className={item} onClick={() => setExportOpen((o) => !o)}>
        Export <span className="ml-auto text-muted">›</span>
      </button>
      {exportOpen && (
        <div className="ml-3">
          {(['json', 'jsonl'] as const).map((format) => (
            <a key={format} role="menuitem" className={item} href={urls.export(session.id, format)} download onClick={onClose}>
              {format.toUpperCase()}
            </a>
          ))}
        </div>
      )}
      <hr className="my-1 border-rule" />
      <button role="menuitem" className={`${item} text-danger`} onClick={onDelete}>
        Delete <span className="ml-auto">⌫</span>
      </button>
    </div>
  )
}

/** Left rail: sessions by day with live and pending state, filter, menu and collapse (FR-031, FR-040). */
export function SessionRail({ sessions, selectedId, status, onSelect, onNew, onSettings, onRenamed, onDeleted, collapsed }: Props) {
  const [filter, setFilter] = usePref('railFilter')
  const [filterOpen, setFilterOpen] = useState(false)
  const [menuFor, setMenuFor] = useState<string | null>(null)
  const [renaming, setRenaming] = useState<{ id: string; value: string; error?: string } | null>(null)
  const [deleting, setDeleting] = useState<Session | null>(null)
  const [error, setError] = useState<string | null>(null)
  const shown = filterSessions(sessions, status, filter)

  function rename() {
    if (!renaming) return
    const title = renaming.value.trim()
    if (!title) {
      setRenaming({ ...renaming, error: 'Title cannot be empty' })
      return
    }
    api.updateSession(renaming.id, { title }).then(
      (row) => {
        setRenaming(null)
        onRenamed(row)
      },
      (e: unknown) => setRenaming({ ...renaming, error: errorMessage(e) }),
    )
  }

  function remove(session: Session) {
    setError(null)
    api.deleteSession(session.id).then(
      () => {
        setDeleting(null)
        onDeleted(session.id)
      },
      (e: unknown) => {
        setDeleting(null)
        setError(errorMessage(e))
      },
    )
  }

  if (collapsed) {
    return (
      <nav aria-label="Sessions" className="flex h-full w-16 flex-col items-center gap-1 border-r border-rule bg-sidebar py-3">
        <button className="btn btn-ghost btn-xs size-9 p-0" aria-label="New session" onClick={onNew}>
          +
        </button>
        <ul className="min-h-0 flex-1 space-y-1 overflow-y-auto">
          {shown.map((s) => {
            const st = status[s.id]
            const label = `${s.title || 'Untitled'}${st?.pending ? `, ${st.pending} pending` : ''}`
            return (
              <li key={s.id} className="relative">
                <button
                  className={`grid size-10 place-items-center rounded-lg text-sm font-semibold ${s.id === selectedId ? 'bg-action-soft' : 'hover:bg-action-soft'}`}
                  aria-label={label}
                  aria-current={s.id === selectedId ? 'page' : undefined}
                  title={label}
                  onClick={() => onSelect(s.id)}
                >
                  {(s.title || 'U').charAt(0).toUpperCase()}
                </button>
                {st?.pending ? (
                  <span aria-hidden className="absolute -top-0.5 -right-0.5 rounded-full bg-action px-1 text-[10px] font-semibold text-on-action">
                    {st.pending}
                  </span>
                ) : null}
              </li>
            )
          })}
        </ul>
        <button className="btn btn-ghost btn-xs size-9 p-0" aria-label="Settings" onClick={onSettings}>
          ⚙
        </button>
      </nav>
    )
  }

  return (
    <nav aria-label="Sessions" className="flex h-full w-64 shrink-0 flex-col border-r border-rule bg-sidebar">
      <div className="relative flex items-center gap-1 px-3 pt-3 pb-2">
        <span className="label flex-1">Sessions</span>
        <button
          className="btn btn-ghost btn-xs size-8 p-0"
          aria-label="Filter sessions"
          aria-haspopup="menu"
          aria-expanded={filterOpen}
          title={`Filter: ${FILTERS.find((f) => f.value === filter)?.label}`}
          onClick={() => setFilterOpen((o) => !o)}
        >
          ≡
        </button>
        <button className="btn btn-ghost btn-xs size-8 p-0" aria-label="New session" title="New session" onClick={onNew}>
          +
        </button>
        {filterOpen && (
          <div role="menu" aria-label="Session filter" className="absolute top-full right-3 z-40 w-44 rounded-xl border border-rule bg-sheet p-1 shadow-lg" onKeyDown={(e) => e.key === 'Escape' && setFilterOpen(false)}>
            {FILTERS.map((f) => (
              <button
                key={f.value}
                role="menuitemradio"
                aria-checked={filter === f.value}
                className="flex w-full items-center rounded-lg px-2 py-1.5 text-left text-sm hover:bg-action-soft"
                onClick={() => {
                  setFilter(f.value)
                  setFilterOpen(false)
                }}
              >
                {f.label}
                {filter === f.value && <span className="ml-auto">✓</span>}
              </button>
            ))}
          </div>
        )}
      </div>
      {filter !== 'all' && (
        <p className="px-3 pb-1 text-xs text-muted">
          Showing {FILTERS.find((f) => f.value === filter)?.label.toLowerCase()} ·{' '}
          <button className="underline" onClick={() => setFilter('all')}>
            Show all
          </button>
        </p>
      )}
      {error && (
        <p role="alert" className="px-3 text-xs text-danger">
          {error}
        </p>
      )}
      <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-2">
        {sessions.length === 0 && (
          <div className="px-2 py-4 text-sm">
            <p>No sessions yet.</p>
            <p className="text-xs text-muted">A session is one job with its own folder and agents. Start one with +.</p>
          </div>
        )}
        {sessions.length > 0 && shown.length === 0 && <p className="px-2 py-4 text-sm text-muted">No sessions match this filter.</p>}
        {dayGroups(shown).map((group) => (
          <section key={group.label} aria-label={group.label}>
            <h2 className="px-2 pt-3 pb-1 text-xs font-semibold text-muted">{group.label}</h2>
            <ul className="space-y-0.5">
              {group.sessions.map((s) => {
                const st = status[s.id]
                const title = s.title || 'Untitled'
                const current = s.id === selectedId
                if (renaming?.id === s.id) {
                  return (
                    <li key={s.id} className="px-1">
                      <input
                        aria-label="Session title"
                        className="input min-h-9"
                        autoFocus
                        value={renaming.value}
                        onChange={(e) => setRenaming({ id: s.id, value: e.target.value })}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter') rename()
                          if (e.key === 'Escape') setRenaming(null)
                        }}
                      />
                      {renaming.error && (
                        <p role="alert" className="px-1 text-xs text-danger">
                          {renaming.error}
                        </p>
                      )}
                    </li>
                  )
                }
                return (
                  <li key={s.id} className="group relative">
                    <button
                      className={`flex h-9 w-full items-center gap-2 rounded-lg pr-8 pl-2 text-left text-sm ${current ? 'bg-action-soft' : 'hover:bg-action-soft'}`}
                      aria-current={current ? 'page' : undefined}
                      aria-label={`${title}${st?.pending ? `, ${st.pending} pending` : ''}`}
                      onClick={() => onSelect(s.id)}
                      onContextMenu={(e) => {
                        e.preventDefault()
                        setMenuFor(s.id)
                      }}
                      onKeyDown={(e) => {
                        if (e.key === 'ContextMenu' || (e.shiftKey && e.key === 'F10')) {
                          e.preventDefault()
                          setMenuFor(s.id)
                        }
                      }}
                    >
                      <span className="w-2.5 shrink-0">{rowMark(st)}</span>
                      <span className="min-w-0 flex-1 truncate">{title}</span>
                      {st?.pending ? (
                        <span className="shrink-0 rounded-full bg-action px-1.5 text-[11px] font-semibold text-on-action">{st.pending} pending</span>
                      ) : (
                        <span className="shrink-0 text-xs text-muted">{relativeTime(s.updated_at)}</span>
                      )}
                    </button>
                    <button
                      className="absolute top-1/2 right-1 grid size-7 -translate-y-1/2 place-items-center rounded-md text-muted opacity-0 group-hover:opacity-100 focus:opacity-100 hover:bg-action-soft pointer-coarse:opacity-100"
                      aria-label={`Session menu for ${title}`}
                      aria-haspopup="menu"
                      aria-expanded={menuFor === s.id}
                      onClick={() => setMenuFor(menuFor === s.id ? null : s.id)}
                    >
                      ⋯
                    </button>
                    {menuFor === s.id && (
                      <SessionMenu
                        session={s}
                        onClose={() => setMenuFor(null)}
                        onRename={() => {
                          setMenuFor(null)
                          setRenaming({ id: s.id, value: s.title })
                        }}
                        onDelete={() => {
                          setMenuFor(null)
                          setDeleting(s)
                        }}
                      />
                    )}
                  </li>
                )
              })}
            </ul>
          </section>
        ))}
      </div>
      <div className="border-t border-rule p-3">
        <button className="btn btn-ghost w-full justify-start" onClick={onSettings}>
          Settings
        </button>
      </div>
      {deleting && (
        <Dialog title={`Delete "${deleting.title || 'Untitled'}"?`} onClose={() => setDeleting(null)}>
          <p className="text-sm">Its agents stop and its history is removed. This can't be undone. The workdir and its files are kept.</p>
          <div className="mt-4 flex justify-end gap-2">
            <button className="btn" autoFocus onClick={() => setDeleting(null)}>
              Cancel
            </button>
            <button className="btn border-danger bg-danger text-on-action hover:bg-danger/90" onClick={() => remove(deleting)}>
              Delete
            </button>
          </div>
        </Dialog>
      )}
    </nav>
  )
}
