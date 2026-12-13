import { useCallback, useEffect, useRef, useState } from 'react'
import { api, ApiError, errorMessage } from '../../api/client'

export interface DraftAttachment {
  localId: number
  file: File
  status: 'uploading' | 'ready' | 'failed'
  progress: number
  path?: string
  isImage: boolean
  error?: string
}

const REMOVED_NOTE = 'Removed from the message. The file stays in the session folder.'

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`
}

/** Draft attachments of one composer: upload, retry, remove (FR-033). */
export function useAttachments(sessionId: string | undefined) {
  const [items, setItems] = useState<DraftAttachment[]>([])
  const [supported, setSupported] = useState<boolean | null>(null)
  const [note, setNote] = useState<string | null>(null)
  const nextId = useRef(1)
  const uploads = useRef(new Map<number, AbortController>())

  useEffect(() => {
    if (!sessionId) return
    let cancelled = false
    api.attachmentsSupported(sessionId).then((ok) => !cancelled && setSupported(ok))
    return () => {
      cancelled = true
    }
  }, [sessionId])

  const patch = (localId: number, change: Partial<DraftAttachment>) =>
    setItems((rows) => rows.map((r) => (r.localId === localId ? { ...r, ...change } : r)))

  const upload = useCallback(
    (localId: number, file: File) => {
      if (!sessionId) return
      const controller = new AbortController()
      uploads.current.set(localId, controller)
      api
        .uploadAttachment(sessionId, file, (fraction) => patch(localId, { progress: fraction }), controller.signal)
        .then(
          (stored) => patch(localId, { status: 'ready', progress: 1, path: stored.path, isImage: stored.is_image }),
          (e: unknown) => !controller.signal.aborted && patch(localId, { status: 'failed', error: errorMessage(e) }),
        )
        .finally(() => uploads.current.delete(localId))
    },
    [sessionId],
  )

  function add(files: Iterable<File>) {
    const added = [...files].map((file) => ({
      localId: nextId.current++,
      file,
      status: 'uploading' as const,
      progress: 0,
      isImage: file.type.startsWith('image/'),
    }))
    setItems((rows) => [...rows, ...added])
    for (const item of added) upload(item.localId, item.file)
  }

  function retry(item: DraftAttachment) {
    patch(item.localId, { status: 'uploading', progress: 0, error: undefined })
    upload(item.localId, item.file)
  }

  function remove(item: DraftAttachment) {
    setItems((rows) => rows.filter((r) => r.localId !== item.localId))
    uploads.current.get(item.localId)?.abort()
    if (item.status === 'ready' && item.path && sessionId) {
      api.deleteAttachment(sessionId, item.path).catch((e: unknown) => {
        if (!(e instanceof ApiError && e.status === 404 && e.code !== 'http_error')) setNote(REMOVED_NOTE)
      })
    }
  }

  const clear = () => setItems([])
  return { items, supported, note, dismissNote: () => setNote(null), add, retry, remove, clear }
}

interface ChipsProps {
  items: DraftAttachment[]
  /** The session's model can't view images. */
  noVision: boolean
  onRemove?: (item: DraftAttachment) => void
  onRetry?: (item: DraftAttachment) => void
}

/** Attachment chips above the composer text; read-only when `onRemove` is absent. */
export function AttachmentChips({ items, noVision, onRemove, onRetry }: ChipsProps) {
  const list = useRef<HTMLUListElement>(null)
  if (items.length === 0) return null

  function removeAt(index: number) {
    if (!onRemove) return
    onRemove(items[index])
    // Focus the next chip, or the message box when none is left.
    requestAnimationFrame(() => {
      const chips = list.current?.querySelectorAll<HTMLElement>('[data-chip]')
      const next = chips?.[Math.min(index, (chips?.length ?? 1) - 1)]
      ;(next ?? document.querySelector<HTMLElement>('textarea[aria-label="Message"]'))?.focus()
    })
  }

  return (
    <ul ref={list} aria-label="Attachments" className="flex flex-wrap gap-2 px-1">
      {items.map((item, i) => {
        const name = item.file.name
        const short = name.length > 24 ? `${name.slice(0, 23)}…` : name
        return (
          <li key={item.localId} className="flex flex-col">
            <span
              data-chip
              tabIndex={0}
              title={item.path ?? name}
              onKeyDown={(e) => (e.key === 'Delete' || e.key === 'Backspace') && (e.preventDefault(), removeAt(i))}
              onContextMenu={(e) => {
                if (!onRemove) return
                e.preventDefault()
                removeAt(i)
              }}
              className={`group relative inline-flex h-7 items-center gap-1.5 rounded-lg border bg-ground px-2 text-xs ${item.status === 'failed' ? 'border-danger text-danger' : 'border-rule text-ink'}`}
            >
              <span aria-hidden>{item.isImage ? '▣' : '▤'}</span>
              <span>{short}</span>
              <span className="text-muted">{formatSize(item.file.size)}</span>
              {item.status === 'uploading' && (
                <span className="text-muted" aria-live="polite">
                  Uploading {Math.round(item.progress * 100)}%
                </span>
              )}
              {item.status === 'failed' && onRetry && (
                <button type="button" className="underline" aria-label={`Retry ${name}`} onClick={() => onRetry(item)}>
                  Retry
                </button>
              )}
              {onRemove && (
                <button
                  type="button"
                  aria-label={`Remove ${name}`}
                  title="Remove"
                  onClick={() => removeAt(i)}
                  className={`absolute -top-2 -right-2 grid size-5 place-items-center rounded-full border border-rule bg-sheet text-[10px] text-muted shadow-sm hover:text-danger focus:opacity-100 group-hover:opacity-100 group-focus-within:opacity-100 pointer-coarse:opacity-100 ${item.status === 'ready' ? 'opacity-0' : ''}`}
                >
                  ✕
                </button>
              )}
            </span>
            {item.status === 'failed' && item.error && <span className="mt-0.5 text-xs text-danger">{item.error}</span>}
            {item.isImage && noVision && (
              <span className="mt-0.5 text-xs text-warn">This model can't view images; the agent gets the file path only.</span>
            )}
          </li>
        )
      })}
    </ul>
  )
}

/** The "Attached:" list appended to a message, from ready uploads in order. */
export function attachedList(items: DraftAttachment[]): string {
  const paths = items.filter((i) => i.status === 'ready' && i.path).map((i) => `- ${i.path}`)
  return paths.length ? `\n\nAttached:\n${paths.join('\n')}` : ''
}
