import { useEffect, useId, useMemo, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { api, ApiError, errorMessage } from '../../api/client'
import type { FolderEntry, FolderListing } from '../../api/types'

interface Props {
  /** Absolute folder to open first; the server's home folder when absent. */
  start?: string
  /** Workdirs of recent sessions, labelled by session title, offered as places. */
  recent?: { path: string; label: string }[]
  onUse: (path: string) => void
  onClose: () => void
}

type Sort = 'name' | 'modified'

const STANDARD_PLACES = ['Desktop', 'Documents', 'Downloads']
const DAY_MS = 86_400_000

const baseName = (path: string) => (path === '/' ? '/' : (path.split('/').filter(Boolean).pop() ?? path))

/** The folder and every folder above it, nearest first: the location menu. */
function ancestors(path: string): { label: string; path: string }[] {
  const parts = path.split('/').filter(Boolean)
  const out = parts.map((_, i) => {
    const p = `/${parts.slice(0, parts.length - i).join('/')}`
    return { label: baseName(p), path: p }
  })
  return [...out, { label: '/', path: '/' }]
}

function startOfDay(ms: number) {
  const d = new Date(ms)
  d.setHours(0, 0, 0, 0)
  return d.getTime()
}

/** "Today at 10:56", "Yesterday at 09:18" or "1 Dec 2026 at 20:24". */
function formatModified(seconds: number | null | undefined, now = Date.now()): string {
  if (seconds == null) return '—'
  const ms = seconds * 1000
  const time = new Date(ms).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
  const days = Math.round((startOfDay(now) - startOfDay(ms)) / DAY_MS)
  if (days === 0) return `Today at ${time}`
  if (days === 1) return `Yesterday at ${time}`
  return `${new Date(ms).toLocaleDateString([], { day: 'numeric', month: 'short', year: 'numeric' })} at ${time}`
}

/** Finder-style date groups for the date sort. */
function dateGroup(seconds: number | null | undefined, now = Date.now()): string {
  if (seconds == null) return 'Unknown'
  const days = (startOfDay(now) - startOfDay(seconds * 1000)) / DAY_MS
  if (days < 1) return 'Today'
  if (days < 7) return 'Previous 7 Days'
  if (days < 30) return 'Previous 30 Days'
  return 'Earlier'
}

function FolderIcon({ className = '' }: { className?: string }) {
  return (
    <svg viewBox="0 0 20 20" width="18" height="18" aria-hidden className={`shrink-0 ${className}`}>
      <path d="M2.5 5.5a1.5 1.5 0 0 1 1.5-1.5h3.6l1.6 1.7h6.8a1.5 1.5 0 0 1 1.5 1.5v7.8a1.5 1.5 0 0 1-1.5 1.5H4a1.5 1.5 0 0 1-1.5-1.5Z" fill="currentColor" />
    </svg>
  )
}

function PlaceIcon({ kind }: { kind: 'home' | 'computer' | 'recent' | 'folder' }) {
  const common = { viewBox: '0 0 20 20', width: 18, height: 18, fill: 'none', stroke: 'currentColor', strokeWidth: 1.5, 'aria-hidden': true } as const
  if (kind === 'home') return <svg {...common}><path d="M3 9.5 10 4l7 5.5M5 8v8h4v-4h2v4h4V8" /></svg>
  if (kind === 'computer') return <svg {...common}><rect x="3" y="4.5" width="14" height="9" rx="1.5" /><path d="M2 16h16" /></svg>
  if (kind === 'recent') return <svg {...common}><circle cx="10" cy="10" r="7" /><path d="M10 6v4l2.5 2" /></svg>
  return <FolderIcon className="text-action" />
}

function NewFolderIcon() {
  return (
    <svg viewBox="0 0 20 20" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" aria-hidden>
      <path d="M2.75 6a1.5 1.5 0 0 1 1.5-1.5h3.4l1.6 1.7h6.5a1.5 1.5 0 0 1 1.5 1.5v6.8a1.5 1.5 0 0 1-1.5 1.5H4.25a1.5 1.5 0 0 1-1.5-1.5Z" />
      <path d="M10 8.75v4.5M7.75 11h4.5" />
    </svg>
  )
}

const UNTITLED = 'untitled folder'

/** Why a new folder could not be made, in the picker's words. */
function createError(e: unknown, name: string): string {
  if (e instanceof ApiError && e.status === 409) return `A folder named "${name}" already exists here.`
  if (e instanceof ApiError && e.status === 403) return "TinyCUA can't create a folder here."
  if (e instanceof ApiError && e.status === 405) return "This server can't create folders."
  return errorMessage(e)
}

interface History {
  paths: (string | null)[]
  at: number
}

/** Finder-style picker over the server's folders: places, history, location menu, search, sortable list. */
export function FolderBrowser({ start, recent = [], onUse, onClose }: Props) {
  const titleId = useId()
  const listId = useId()
  const listbox = useRef<HTMLDivElement>(null)
  // An object, so asking for the same folder again reloads it; `select` picks a row once loaded.
  const [request, setRequest] = useState<{ path?: string; select?: string }>({ path: start })
  const [history, setHistory] = useState<History>({ paths: [start ?? null], at: 0 })
  const [listing, setListing] = useState<FolderListing | null>(null)
  const [home, setHome] = useState<FolderListing | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(true)
  const [selected, setSelected] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const [sort, setSort] = useState<Sort>('name')
  // The inline "New folder" row: its draft name, whether it is being made, and why it failed.
  const [creating, setCreating] = useState<{ name: string; busy: boolean; error: string | null } | null>(null)

  // The home folder gives the standard places; it is also the first listing without `start`.
  useEffect(() => {
    if (start === undefined) return
    let live = true
    api.listFolders().then(
      (next) => live && setHome(next),
      () => {},
    )
    return () => {
      live = false
    }
  }, [start])

  useEffect(() => {
    let live = true
    api.listFolders(request.path).then(
      (next) => {
        if (!live) return
        setListing(next)
        if (request.path === undefined) setHome(next)
        setHistory((h) => (h.paths[h.at] === null ? { ...h, paths: h.paths.with(h.at, next.path) } : h))
        setSelected(request.select ?? null)
        if (request.select) {
          const at = next.folders.findIndex((f) => f.path === request.select)
          requestAnimationFrame(() => document.getElementById(`${listId}-${at}`)?.scrollIntoView?.({ block: 'nearest' }))
        }
        setError(null)
        setPending(false)
      },
      (e: unknown) => {
        if (!live) return
        setError(errorMessage(e))
        setPending(false)
      },
    )
    return () => {
      live = false
    }
  }, [request, listId])

  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null
    listbox.current?.focus()
    return () => previous?.focus?.()
  }, [])

  function load(path: string, select?: string) {
    setPending(true)
    setQuery('')
    setCreating(null)
    setRequest({ path, select })
  }

  async function createFolder() {
    if (!creating || creating.busy || !listing) return
    const name = creating.name.trim()
    if (!name) {
      setCreating({ ...creating, error: 'Type a name for the folder.' })
      return
    }
    setCreating({ ...creating, busy: true, error: null })
    try {
      const made = await api.createFolder(listing.path, name)
      load(listing.path, made.path)
    } catch (e) {
      setCreating((c) => c && { ...c, busy: false, error: createError(e, name) })
    }
  }

  function go(path: string) {
    if (path === listing?.path) return
    setHistory((h) => ({ paths: [...h.paths.slice(0, h.at + 1), path], at: h.at + 1 }))
    load(path)
  }

  function step(delta: number) {
    const at = history.at + delta
    const path = history.paths[at]
    if (!path) return
    setHistory({ ...history, at })
    load(path)
  }

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase()
    const rows = (listing?.folders ?? []).filter((f) => !q || f.name.toLowerCase().includes(q))
    if (sort === 'modified') return [...rows].sort((a, b) => (b.modified ?? 0) - (a.modified ?? 0))
    return rows
  }, [listing, query, sort])

  const selectedEntry = shown.find((f) => f.path === selected) ?? null
  const target = selectedEntry?.path ?? listing?.path ?? null
  const targetWritable = selectedEntry ? selectedEntry.writable !== false : !!listing?.writable
  const canUse = !!target && targetWritable && !pending

  function onListKey(event: React.KeyboardEvent) {
    const index = shown.findIndex((f) => f.path === selected)
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      if (event.metaKey && event.key === 'ArrowUp') {
        if (listing?.parent) go(listing.parent)
        return
      }
      if (shown.length === 0) return
      const next = index < 0 ? (event.key === 'ArrowDown' ? 0 : shown.length - 1) : Math.min(shown.length - 1, Math.max(0, index + (event.key === 'ArrowDown' ? 1 : -1)))
      setSelected(shown[next].path)
      document.getElementById(`${listId}-${next}`)?.scrollIntoView?.({ block: 'nearest' })
    } else if (event.key === 'Enter' && selectedEntry) {
      event.preventDefault()
      go(selectedEntry.path)
    }
  }

  function onKeyDown(event: React.KeyboardEvent) {
    if (event.key !== 'Escape') return
    // Close only the picker, not the dialog under it.
    event.preventDefault()
    event.stopPropagation()
    onClose()
  }

  const places: { label: string; path: string; icon: 'home' | 'computer' | 'recent' | 'folder' }[] = []
  if (home) {
    places.push({ label: 'Home', path: home.path, icon: 'home' })
    for (const name of STANDARD_PLACES) {
      const found = home.folders.find((f) => f.name === name)
      if (found) places.push({ label: name, path: found.path, icon: 'folder' })
    }
  }
  const recentPlaces = recent.filter((r, i) => recent.findIndex((o) => o.path === r.path) === i).slice(0, 5)

  const sortHeader = (key: Sort, label: string, className: string) => (
    <div role="columnheader" aria-sort={sort === key ? (key === 'name' ? 'ascending' : 'descending') : 'none'} className={className}>
      <button type="button" className={`flex items-center gap-1 ${sort === key ? 'font-semibold text-ink' : ''}`} onClick={() => setSort(key)}>
        {label}
        {sort === key && <span aria-hidden>{key === 'name' ? '▴' : '▾'}</span>}
      </button>
    </div>
  )

  const rows: ReactNode[] = shown.map((folder: FolderEntry, i) => {
    const group = sort === 'modified' ? dateGroup(folder.modified) : ''
    const header = group && group !== (i > 0 ? dateGroup(shown[i - 1].modified) : '') ? group : null
    const isSelected = folder.path === selected
    return (
      <div key={folder.path} role="presentation">
        {header && <div className="px-4 pt-4 pb-1 text-xs font-semibold text-muted">{header}</div>}
        <div
          id={`${listId}-${i}`}
          role="option"
          aria-selected={isSelected}
          title={folder.path}
          className={`mx-2 grid cursor-default grid-cols-[minmax(0,1fr)_11rem] items-center gap-3 rounded-md px-3 py-1.5 text-sm select-none ${
            isSelected ? 'bg-action text-on-action' : i % 2 ? 'bg-tile/60' : ''
          }`}
          onClick={() => setSelected(isSelected ? null : folder.path)}
          onDoubleClick={() => go(folder.path)}
        >
          <span className="flex min-w-0 items-center gap-2">
            <FolderIcon className={isSelected ? '' : 'text-action'} />
            <span className="truncate">{folder.name}</span>
            {folder.writable === false && <span className={`shrink-0 text-xs ${isSelected ? '' : 'text-muted'}`}>Read-only</span>}
          </span>
          <span className={`truncate text-xs tabular-nums ${isSelected ? '' : 'text-muted'}`}>{formatModified(folder.modified)}</span>
        </div>
      </div>
    )
  })

  const placeButton = (p: { label: string; path: string; icon: 'home' | 'computer' | 'recent' | 'folder' }) => (
    <li key={`${p.icon}-${p.path}`}>
      <button
        type="button"
        title={p.path}
        aria-current={listing?.path === p.path ? 'location' : undefined}
        className={`flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm ${listing?.path === p.path ? 'bg-action-soft font-semibold' : 'hover:bg-action-soft'}`}
        onClick={() => go(p.path)}
      >
        <span className="text-action">
          <PlaceIcon kind={p.icon} />
        </span>
        <span className="truncate">{p.label}</span>
      </button>
    </li>
  )

  return createPortal(
    <div className="fixed inset-0 z-[60] grid place-items-center bg-scrim/40 p-3 sm:p-6" onMouseDown={onClose}>
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-busy={pending}
        className="flex h-[min(40rem,88vh)] w-full max-w-4xl overflow-hidden rounded-2xl border border-rule bg-sheet text-ink shadow-lg"
        onMouseDown={(e) => e.stopPropagation()}
        onKeyDown={onKeyDown}
      >
        <nav aria-label="Places" className="hidden w-52 shrink-0 overflow-y-auto border-r border-rule bg-sidebar p-3 sm:block">
          {recentPlaces.length > 0 && (
            <>
              <h3 className="px-2 pb-1 text-xs font-semibold text-muted">Recent</h3>
              <ul className="mb-4 space-y-0.5">{recentPlaces.map((r) => placeButton({ label: r.label || baseName(r.path), path: r.path, icon: 'recent' }))}</ul>
            </>
          )}
          {places.length > 0 && (
            <>
              <h3 className="px-2 pb-1 text-xs font-semibold text-muted">Favorites</h3>
              <ul className="mb-4 space-y-0.5">{places.map(placeButton)}</ul>
            </>
          )}
          <h3 className="px-2 pb-1 text-xs font-semibold text-muted">Locations</h3>
          <ul className="space-y-0.5">{placeButton({ label: 'Computer', path: '/', icon: 'computer' })}</ul>
        </nav>

        <div className="flex min-w-0 flex-1 flex-col">
          <div className="space-y-3 border-b border-rule px-4 pt-4 pb-3">
            <h2 id={titleId} className="text-base font-semibold">
              Choose a working directory
            </h2>
            <div className="flex flex-wrap items-center gap-2">
              <div className="flex rounded-lg bg-tile p-0.5">
                <button type="button" className="grid size-8 place-items-center rounded-md hover:bg-action-soft disabled:opacity-40" aria-label="Back" disabled={history.at === 0} onClick={() => step(-1)}>
                  ‹
                </button>
                <button
                  type="button"
                  className="grid size-8 place-items-center rounded-md hover:bg-action-soft disabled:opacity-40"
                  aria-label="Forward"
                  disabled={history.at >= history.paths.length - 1}
                  onClick={() => step(1)}
                >
                  ›
                </button>
              </div>
              <button
                type="button"
                className="grid size-9 place-items-center rounded-lg bg-tile hover:bg-action-soft disabled:opacity-40"
                aria-label="Up"
                title="Enclosing folder (⌘↑)"
                disabled={!listing?.parent}
                onClick={() => listing?.parent && go(listing.parent)}
              >
                ↑
              </button>
              <button
                type="button"
                className="grid size-9 place-items-center rounded-lg bg-tile text-action hover:bg-action-soft disabled:opacity-40"
                aria-label="New folder"
                title={listing && !listing.writable ? "Read-only: can't add a folder here" : 'New folder'}
                disabled={!listing || !listing.writable || pending}
                onClick={() => {
                  setQuery('')
                  setSelected(null)
                  setCreating({ name: UNTITLED, busy: false, error: null })
                }}
              >
                <NewFolderIcon />
              </button>
              <label className="relative flex min-w-40 flex-1 items-center">
                <FolderIcon className="pointer-events-none absolute left-2.5 text-action" />
                <select
                  aria-label="Location"
                  className="input min-h-9 w-full appearance-none py-1 pr-8 pl-9 text-sm font-semibold"
                  value={listing?.path ?? ''}
                  onChange={(e) => go(e.target.value)}
                  disabled={!listing}
                >
                  {listing ? (
                    ancestors(listing.path).map((a) => (
                      <option key={a.path} value={a.path}>
                        {a.label}
                      </option>
                    ))
                  ) : (
                    <option value="">Loading…</option>
                  )}
                </select>
                <span aria-hidden className="pointer-events-none absolute right-3 text-xs text-muted">
                  ⌃⌄
                </span>
              </label>
              <label className="relative flex w-full items-center sm:w-56">
                <svg viewBox="0 0 20 20" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden className="pointer-events-none absolute left-2.5 text-muted">
                  <circle cx="8.5" cy="8.5" r="5" />
                  <path d="m12.5 12.5 4 4" />
                </svg>
                <input
                  type="search"
                  aria-label="Search this folder"
                  placeholder="Search"
                  className="input min-h-9 w-full py-1 pl-8 text-sm"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'ArrowDown') {
                      e.preventDefault()
                      listbox.current?.focus()
                      onListKey(e)
                    }
                  }}
                />
              </label>
            </div>
          </div>

          <div role="row" className="grid grid-cols-[minmax(0,1fr)_11rem] gap-3 border-b border-rule px-7 py-1.5 text-xs text-muted">
            {sortHeader('name', 'Name', '')}
            {sortHeader('modified', 'Date Modified', '')}
          </div>

          {error && (
            <p role="alert" className="mx-4 mt-3 rounded-md bg-danger/10 px-3 py-2 text-sm text-danger">
              {error}
            </p>
          )}

            {creating && (
              <div className="mx-2 mt-2 rounded-md bg-action-soft px-3 py-1.5">
                <div className="flex items-center gap-2">
                  <FolderIcon className="text-action" />
                  <input
                    aria-label="New folder name"
                    aria-invalid={!!creating.error}
                    aria-describedby={creating.error ? `${listId}-new-error` : undefined}
                    className="input min-h-8 flex-1 py-0.5 text-sm"
                    value={creating.name}
                    disabled={creating.busy}
                    autoFocus
                    onFocus={(e) => e.target.select()}
                    onChange={(e) => setCreating({ ...creating, name: e.target.value, error: null })}
                    onKeyDown={(e) => {
                      // Keep these keys from the list and from the picker's own Escape.
                      e.stopPropagation()
                      if (e.key === 'Enter') {
                        e.preventDefault()
                        void createFolder()
                      } else if (e.key === 'Escape') {
                        e.preventDefault()
                        setCreating(null)
                        listbox.current?.focus()
                      }
                    }}
                  />
                  <button type="button" className="btn btn-xs btn-primary" disabled={creating.busy} onClick={() => void createFolder()}>
                    Create
                  </button>
                  <button type="button" className="btn btn-xs btn-ghost" disabled={creating.busy} onClick={() => setCreating(null)}>
                    Cancel
                  </button>
                </div>
                {creating.error && (
                  <p id={`${listId}-new-error`} role="alert" className="mt-1 pl-7 text-xs text-danger">
                    {creating.error}
                  </p>
                )}
              </div>
            )}
          <div
            ref={listbox}
            role="listbox"
            tabIndex={0}
            aria-label={`Folders in ${listing?.path ?? '…'}`}
            aria-activedescendant={selectedEntry ? `${listId}-${shown.indexOf(selectedEntry)}` : undefined}
            className="min-h-0 flex-1 overflow-y-auto py-2 outline-none focus-visible:ring-2 focus-visible:ring-action/40 focus-visible:ring-inset"
            onKeyDown={onListKey}
            onClick={(e) => e.target === e.currentTarget && setSelected(null)}
          >
            {rows}
            {listing && shown.length === 0 && !creating && (
              <p className="px-5 py-6 text-sm text-muted">{query.trim() ? 'No folders match.' : 'No sub-folders.'}</p>
            )}
            {listing?.truncated && !query && <p className="px-5 py-2 text-xs text-muted">Only the first 500 folders are shown.</p>}
          </div>

          <div className="flex flex-wrap items-center gap-3 border-t border-rule px-4 py-3">
            <p className="min-w-0 flex-1 text-xs text-muted">
              {target && (
                <span className="block truncate font-mono" title={target}>
                  {target}
                </span>
              )}
              {target && !targetWritable && <span className="text-warn">Read-only: a session can't write here.</span>}
            </p>
            <button type="button" className="btn" onClick={onClose}>
              Cancel
            </button>
            <button type="button" className="btn btn-primary" disabled={!canUse} onClick={() => target && onUse(target)}>
              Use this folder
            </button>
          </div>
        </div>
      </div>
    </div>,
    document.body,
  )
}
