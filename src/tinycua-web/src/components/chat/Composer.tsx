import { useState, type FormEvent, type KeyboardEvent } from 'react'

interface Props {
  busy: boolean
  onSend: (text: string) => void
  onStop: () => void
}

/** Message box: Enter sends, Shift+Enter inserts a newline. */
export function Composer({ busy, onSend, onStop }: Props) {
  const [draft, setDraft] = useState('')

  function submit(event?: FormEvent) {
    event?.preventDefault()
    const text = draft.trim()
    if (!text) return
    setDraft('')
    onSend(text)
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) submit(event)
  }

  return (
    <form onSubmit={submit} className="card flex items-end gap-2 p-2">
      <textarea
        aria-label="Message"
        rows={2}
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={onKeyDown}
        placeholder="Send a message (Enter to send, Shift+Enter for a new line)"
        className="max-h-60 min-h-10 flex-1 resize-y bg-transparent px-2 py-1 outline-none"
      />
      {busy && (
        <button type="button" className="btn btn-danger" onClick={onStop}>
          Stop
        </button>
      )}
      <button type="submit" className="btn btn-primary" disabled={!draft.trim()}>
        Send
      </button>
    </form>
  )
}
