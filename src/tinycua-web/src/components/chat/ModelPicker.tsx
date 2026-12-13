import { useEffect, useRef, useState } from 'react'
import type { ModelProfile } from '../../api/types'
import { formatTokens } from '../ContextBar'

/** The session's model profile and how to change it. */
export interface ModelChoice {
  profiles: ModelProfile[]
  profileId: string | null
  onChange: (profileId: string | null) => void
  /** Open Settings at the model profiles. */
  onManage?: () => void
}

/** Composer model menu: profiles with model, vision and window, plus "Manage profiles…" (FR-034). */
export function ModelPicker({ profiles, profileId, onChange, onManage }: ModelChoice) {
  const [open, setOpen] = useState(false)
  const root = useRef<HTMLDivElement>(null)
  const current = profiles.find((p) => p.id === profileId)

  useEffect(() => {
    if (!open) return
    const close = (event: MouseEvent) => !root.current?.contains(event.target as Node) && setOpen(false)
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [open])

  if (profiles.length === 0) {
    return (
      <button type="button" className="btn btn-ghost btn-xs" onClick={onManage}>
        Add a model profile
      </button>
    )
  }

  function choose(id: string) {
    setOpen(false)
    if (id !== profileId) onChange(id)
  }

  function onKeyDown(event: React.KeyboardEvent) {
    if (event.key === 'Escape') {
      setOpen(false)
      root.current?.querySelector<HTMLElement>('button')?.focus()
      return
    }
    if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return
    event.preventDefault()
    const items = [...(root.current?.querySelectorAll<HTMLElement>('[role="option"], [data-manage]') ?? [])]
    const at = items.indexOf(document.activeElement as HTMLElement)
    items[(at + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length]?.focus()
  }

  return (
    <div ref={root} className="relative max-w-64 min-w-0" onKeyDown={onKeyDown}>
      <button
        type="button"
        className="btn btn-ghost btn-xs max-w-full min-w-0"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={`Model profile: ${current ? current.name : 'none'}`}
        onClick={() => setOpen((o) => !o)}
      >
        <span className="min-w-0 truncate">{current ? `${current.name} · ${current.model}` : 'No model'}</span>
        <span aria-hidden>▾</span>
      </button>
      {open && (
        <div className="absolute bottom-full left-0 z-30 mb-1 w-72 rounded-xl border border-rule bg-sheet p-1 shadow-lg">
          <ul role="listbox" aria-label="Model profiles" className="max-h-72 overflow-y-auto">
            {profiles.map((p) => (
              <li
                key={p.id}
                role="option"
                aria-selected={p.id === profileId}
                tabIndex={0}
                className="cursor-pointer rounded-lg px-2 py-1.5 text-sm hover:bg-action-soft focus:bg-action-soft aria-selected:font-semibold"
                onClick={() => choose(p.id)}
                onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && (e.preventDefault(), choose(p.id))}
              >
                <span className="block truncate">{p.name}</span>
                <span className="block truncate text-xs font-normal text-muted">
                  {[p.model, p.supports_vision ? 'vision' : 'text only', `${formatTokens(p.max_context)} context`].join(' · ')}
                </span>
              </li>
            ))}
          </ul>
          {onManage && (
            <button
              type="button"
              data-manage
              className="mt-1 w-full rounded-lg border-t border-rule px-2 py-1.5 text-left text-sm hover:bg-action-soft"
              onClick={() => {
                setOpen(false)
                onManage()
              }}
            >
              Manage profiles…
            </button>
          )}
        </div>
      )}
    </div>
  )
}
