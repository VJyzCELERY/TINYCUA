import { useState } from 'react'
import { diffLineNumbers } from '../state/diffComments'

function lineClass(line: string): string {
  if (line.startsWith('+++') || line.startsWith('---')) return 'text-muted'
  if (line.startsWith('+')) return 'bg-add/12 text-ink'
  if (line.startsWith('-')) return 'bg-danger/10 text-ink'
  if (line.startsWith('@@')) return 'text-muted'
  return ''
}

/** Unified diff with added/removed lines coloured; with `onComment`, each numbered line takes a comment (FR-029). */
export function DiffView({ diff, onComment }: { diff: string; onComment?: (line: number, code: string, comment: string) => Promise<void> | void }) {
  const [open, setOpen] = useState<number | null>(null)
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const lines = diff.split('\n')
  const numbers = onComment ? diffLineNumbers(diff) : []

  async function send(index: number) {
    const n = numbers[index]
    if (!onComment || n === null || n === undefined || !text.trim()) return
    setBusy(true)
    try {
      await onComment(n, lines[index], text)
      setOpen(null)
      setText('')
    } finally {
      setBusy(false)
    }
  }

  return (
    <pre className="code-block" aria-label="Diff">
      {lines.map((line, i) => {
        const n = numbers[i]
        return (
          <div key={i}>
            <div className={`group flex ${lineClass(line)}`}>
              <span className="min-w-0 flex-1">{line || ' '}</span>
              {onComment && n !== null && n !== undefined && (
                <button
                  type="button"
                  className="ml-2 shrink-0 rounded px-1 font-sans text-xs text-action opacity-0 group-hover:opacity-100 focus:opacity-100 [@media(hover:none)]:opacity-100"
                  aria-label={`Comment on line ${n} (${line.slice(0, 40)})`}
                  onClick={() => {
                    setOpen(i)
                    setText('')
                  }}
                >
                  ＋
                </button>
              )}
            </div>
            {open === i && (
              <form
                className="my-1 space-y-1 font-sans whitespace-normal"
                onSubmit={(e) => {
                  e.preventDefault()
                  void send(i)
                }}
              >
                <textarea
                  aria-label="Comment"
                  className="input min-h-16 w-full text-sm"
                  autoFocus
                  value={text}
                  onChange={(e) => setText(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Escape') setOpen(null)
                    if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
                      e.preventDefault()
                      void send(i)
                    }
                  }}
                />
                <div className="flex gap-2">
                  <button type="submit" className="btn btn-primary btn-xs" disabled={busy || !text.trim()} aria-label="Send comment">
                    Send
                  </button>
                  <button type="button" className="btn btn-ghost btn-xs" onClick={() => setOpen(null)}>
                    Cancel
                  </button>
                </div>
              </form>
            )}
          </div>
        )
      })}
    </pre>
  )
}

/** Pretty-print a value as JSON (strings are shown as-is). */
export function JsonBlock({ value }: { value: unknown }) {
  const text = typeof value === 'string' ? value : JSON.stringify(value, null, 2)
  return <pre className="code-block">{text}</pre>
}
