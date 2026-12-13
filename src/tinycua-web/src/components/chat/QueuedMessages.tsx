import { useState } from 'react'
import type { QueuedMessage } from '../../state/messageQueue'

interface Props {
  items: QueuedMessage[]
  onEdit: (localId: number, text: string) => void
  onRemove: (localId: number) => void
}

/** Messages waiting for the running turn to end, in send order (FR-044). */
export function QueuedMessages({ items, onEdit, onRemove }: Props) {
  const [editing, setEditing] = useState<number | null>(null)
  if (items.length === 0) return null
  return (
    <section aria-label="Queued messages" className="mb-2 rounded-xl border border-rule bg-sheet p-2 text-sm">
      <p className="px-1 text-xs text-muted">Queued. Each is sent after the turn before it ends.</p>
      <ol className="mt-1 space-y-1">
        {items.map((item, i) => (
          <li key={item.localId} className="flex items-start gap-2 rounded-lg px-1 py-0.5 hover:bg-ground">
            <span className="w-4 shrink-0 pt-1 text-xs text-muted">{i + 1}</span>
            {editing === item.localId ? (
              <textarea
                aria-label={`Edit queued message ${i + 1}`}
                className="input min-h-8 flex-1 py-1"
                autoFocus
                defaultValue={item.text}
                onBlur={(e) => {
                  onEdit(item.localId, e.target.value)
                  setEditing(null)
                }}
                onKeyDown={(e) => {
                  if (e.key === 'Escape') setEditing(null)
                  if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault()
                    e.currentTarget.blur()
                  }
                }}
              />
            ) : (
              <span className="min-w-0 flex-1 pt-0.5 whitespace-pre-wrap">{item.text}</span>
            )}
            <button className="btn btn-ghost btn-xs" onClick={() => setEditing(item.localId)} aria-label={`Edit queued message ${i + 1}`} hidden={editing === item.localId}>
              Edit
            </button>
            <button className="btn btn-ghost btn-xs" onClick={() => onRemove(item.localId)} aria-label={`Remove queued message ${i + 1}`}>
              Remove
            </button>
          </li>
        ))}
      </ol>
    </section>
  )
}
