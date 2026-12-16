import { useEffect, useId, useRef, useState } from 'react'

export interface Command {
  id: string
  label: string
  group: string
  /** Shortcut shown beside the label. */
  keys?: string
  run: () => void
}

/** Commands whose label (and group) contain every word of the query. */
export function matchCommands(commands: Command[], query: string): Command[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean)
  return commands.filter((c) => {
    const text = `${c.label} ${c.group}`.toLowerCase()
    return words.every((w) => text.includes(w))
  })
}

/** Cmd/Ctrl+K palette: every action, view and session by name (FR-032). */
export function CommandPalette({ commands, onClose }: { commands: Command[]; onClose: () => void }) {
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)
  const listId = useId()
  const input = useRef<HTMLInputElement>(null)
  const shown = matchCommands(commands, query)
  const index = Math.min(active, Math.max(shown.length - 1, 0))

  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null
    input.current?.focus()
    return () => previous?.focus?.()
  }, [])

  function run(command: Command | undefined) {
    if (!command) return
    onClose()
    command.run()
  }

  function onKeyDown(event: React.KeyboardEvent) {
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      const step = event.key === 'ArrowDown' ? 1 : -1
      setActive((index + step + shown.length) % Math.max(shown.length, 1))
    } else if (event.key === 'Enter') {
      event.preventDefault()
      run(shown[index])
    } else if (event.key === 'Escape') {
      event.preventDefault()
      event.stopPropagation()
      onClose()
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-scrim/40 p-4 pt-[12vh]" onMouseDown={onClose}>
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Command palette"
        className="card w-full max-w-xl overflow-hidden rounded-2xl shadow-lg"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <input
          ref={input}
          role="combobox"
          aria-label="Command"
          aria-expanded="true"
          aria-controls={listId}
          aria-activedescendant={shown[index] ? `${listId}-${shown[index].id}` : undefined}
          className="w-full border-b border-rule bg-transparent px-4 py-3 text-base outline-none"
          placeholder="Type a command, view or session…"
          value={query}
          onChange={(e) => {
            setQuery(e.target.value)
            setActive(0)
          }}
          onKeyDown={onKeyDown}
        />
        <ul id={listId} role="listbox" aria-label="Commands" className="max-h-[50vh] overflow-y-auto p-2">
          {shown.length === 0 && <li className="px-3 py-2 text-sm text-muted">No matching commands</li>}
          {shown.map((c, i) => {
            const header = i === 0 || shown[i - 1].group !== c.group ? c.group : null
            return (
              <li key={c.id} role="presentation">
                {header && <div className="px-3 pt-2 pb-1 text-xs font-semibold text-muted">{header}</div>}
                <div
                  id={`${listId}-${c.id}`}
                  role="option"
                  aria-selected={i === index}
                  className={`flex cursor-pointer items-center rounded-lg px-3 py-2 text-sm ${i === index ? 'bg-action-soft' : ''}`}
                  onMouseEnter={() => setActive(i)}
                  onClick={() => run(c)}
                >
                  <span className="min-w-0 flex-1 truncate">{c.label}</span>
                  {c.keys && <kbd className="ml-2 rounded-md border border-edge px-1.5 font-mono text-xs text-muted">{c.keys}</kbd>}
                </div>
              </li>
            )
          })}
        </ul>
      </div>
    </div>
  )
}
