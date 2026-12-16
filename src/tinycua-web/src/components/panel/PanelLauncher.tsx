import { useEffect, useMemo, useState } from 'react'
import { api } from '../../api/client'
import type { AgentSummary, FileChange, WorkerWork } from '../../api/types'
import { shortId } from '../../state/agentIds'
import { StatusMark } from '../StatusMark'
import type { PanelKind } from '../workspaceContext'
import { KIND_LABEL, KIND_ORDER, KindIcon } from './icons'

interface Props {
  sessionId: string
  agents: AgentSummary[]
  work: WorkerWork[] | null
  summaries: Record<string, string | null | undefined>
  onOpen: (kind: PanelKind, scope?: string) => void
  onCloseAll: () => void
  onReset: () => void
}

interface Result {
  group: 'Agents' | 'Tasks' | 'Files'
  key: string
  label: string
  detail?: string
  status?: string
  open: () => void
}

/** Search over agents, tasks and changed files of this session (FR-036). */
export function searchSession(
  query: string,
  agents: AgentSummary[],
  work: WorkerWork[] | null,
  changes: FileChange[],
  summaries: Record<string, string | null | undefined>,
  onOpen: (kind: PanelKind, scope?: string) => void,
): Result[] {
  const q = query.trim().toLowerCase()
  if (!q) return []
  const has = (...parts: (string | null | undefined)[]) => parts.some((p) => p?.toLowerCase().includes(q))
  const results: Result[] = []
  for (const a of agents) {
    if (has(a.role, a.id, a.title, summaries[a.id]))
      results.push({ group: 'Agents', key: a.id, label: `${a.role} ${shortId(a.id)}`, detail: a.title ?? summaries[a.id] ?? undefined, status: a.status, open: () => onOpen('trace', a.id) })
  }
  for (const w of work ?? []) {
    for (const t of w.tasks) {
      if (has(t.title, t.description, `#${t.id}`))
        results.push({ group: 'Tasks', key: `${w.worker_id}-${t.id}`, label: `#${t.id} ${t.title}`, detail: w.title, status: t.status, open: () => onOpen('tasks') })
    }
  }
  for (const path of new Set(changes.map((c) => c.path))) {
    if (has(path)) results.push({ group: 'Files', key: path, label: path, open: () => onOpen('changes', path) })
  }
  return results
}

/** New-tab page: search field and the five view tiles. */
export function PanelLauncher({ sessionId, agents, work, summaries, onOpen, onCloseAll, onReset }: Props) {
  const [query, setQuery] = useState('')
  const [changes, setChanges] = useState<FileChange[]>([])
  const [menu, setMenu] = useState(false)

  useEffect(() => {
    let cancelled = false
    api.listChanges(sessionId).then((rows) => !cancelled && setChanges(rows), () => {})
    return () => {
      cancelled = true
    }
  }, [sessionId])

  const results = useMemo(() => searchSession(query, agents, work, changes, summaries, onOpen), [query, agents, work, changes, summaries, onOpen])
  const groups = ['Agents', 'Tasks', 'Files'] as const

  return (
    <div className="flex h-full flex-col px-5 pt-[12vh] pb-5">
      <label className="relative block">
        <span className="sr-only">Search agents, tasks or files</span>
        <svg viewBox="0 0 20 20" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.5" className="absolute top-1/2 left-4 -translate-y-1/2 text-muted" aria-hidden>
          <circle cx="9" cy="9" r="6" />
          <path d="m13.5 13.5 4 4" />
        </svg>
        <input
          type="search"
          autoFocus
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && results[0]?.open()}
          placeholder="Search agents, tasks or files"
          className="h-14 w-full rounded-full border border-rule bg-ground pr-4 pl-12 text-base shadow-sm outline-none focus:border-action"
        />
      </label>
      {query.trim() ? (
        <div className="mt-6 min-h-0 flex-1 overflow-y-auto">
          {results.length === 0 && <p className="text-sm text-muted">No agents, tasks or files match “{query.trim()}”.</p>}
          {groups.map((group) => {
            const rows = results.filter((r) => r.group === group)
            if (rows.length === 0) return null
            return (
              <section key={group} aria-label={group} className="mb-4">
                <h3 className="label mb-1">{group}</h3>
                <ul>
                  {rows.map((r) => (
                    <li key={r.key}>
                      <button className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-sm hover:bg-action-soft" onClick={r.open}>
                        {r.status && <StatusMark status={r.status} hideLabel />}
                        <span className="truncate font-medium">{r.label}</span>
                        {r.detail && <span className="truncate text-xs text-muted">{r.detail}</span>}
                      </button>
                    </li>
                  ))}
                </ul>
              </section>
            )
          })}
        </div>
      ) : (
        <div className="mt-8">
          <div className="relative mb-3 flex items-center">
            <h2 className="text-xl font-semibold text-muted">Open</h2>
            <button className="btn btn-ghost btn-xs ml-auto" aria-label="Panel options" aria-expanded={menu} onClick={() => setMenu((m) => !m)}>
              ⋯
            </button>
            {menu && (
              <div role="menu" className="absolute top-full right-0 z-20 mt-1 w-44 rounded-xl border border-rule bg-sheet p-1 shadow-lg">
                <button role="menuitem" className="w-full rounded-lg px-2 py-1.5 text-left text-sm hover:bg-action-soft" onClick={() => (setMenu(false), onCloseAll())}>
                  Close all tabs
                </button>
                <button role="menuitem" className="w-full rounded-lg px-2 py-1.5 text-left text-sm hover:bg-action-soft" onClick={() => (setMenu(false), onReset())}>
                  Reset panel
                </button>
              </div>
            )}
          </div>
          <div className="grid grid-cols-[repeat(auto-fill,minmax(120px,1fr))] gap-3">
            {KIND_ORDER.map((kind, i) => (
              <button
                key={kind}
                className="flex h-24 flex-col justify-between rounded-2xl bg-tile p-3 text-left text-base text-ink hover:bg-action-soft"
                onClick={() => onOpen(kind)}
                aria-keyshortcuts={String(i + 1)}
              >
                <KindIcon kind={kind} size={20} />
                {KIND_LABEL[kind]}
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
