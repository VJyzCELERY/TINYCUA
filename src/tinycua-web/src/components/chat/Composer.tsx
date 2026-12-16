import { useEffect, useRef, useState, type ClipboardEvent, type DragEvent, type FormEvent, type KeyboardEvent, type ReactNode } from 'react'
import { AttachmentChips, attachedList, useAttachments } from './AttachmentChips'
import type { ApprovalMode } from '../../api/types'
import { ArrowUpIcon, StopIcon } from '../icons'
import { ModelPicker, type ModelChoice } from './ModelPicker'

export type { ModelChoice } from './ModelPicker'

/** A text to put into the draft; `n` makes repeats distinct. */
export interface DraftRequest {
  text: string
  n: number
}

interface Props {
  /** Keeps the draft per session and enables attachments. */
  sessionId?: string
  /** The main turn is running: the Send button becomes Stop, and Enter queues. */
  busy: boolean
  /** Workers run while main is idle: with an empty box the button is Stop, which holds them. */
  workersRunning?: boolean
  onSend: (text: string) => void
  onStop: () => void
  model?: ModelChoice
  /** The session's approval mode; its control opens the session settings. */
  approval?: { mode: ApprovalMode; onOpen: () => void }
  /** Text added to the draft without sending (a quoted comment, a deny reason). */
  prefill?: DraftRequest | null
  /** A message that failed to send: replaces the draft when it is empty or still the last restored text. */
  restore?: DraftRequest | null
  /** Shown under the card, e.g. that sending pauses running workers. */
  note?: ReactNode
  /** Composer is disabled with this reason (e.g. no model profile). */
  disabledReason?: string | null
}

const draftKey = (sessionId: string) => `tinycua-draft-${sessionId}`

/** A click this soon after Send turned into Stop is the tail of a double-click, not a stop. */
const STOP_GUARD_MS = 400

/** LanguageGUI prompt box: chips, message, and a tool row with attach, model, approval mode and Send (style.md §6.3). */
export function Composer({ sessionId, busy, workersRunning = false, onSend, onStop, model, approval, prefill, restore, note, disabledReason }: Props) {
  const [draft, setDraftState] = useState(() => (sessionId && localStorage.getItem(draftKey(sessionId))) || '')
  const [dragging, setDragging] = useState(false)
  const files = useRef<HTMLInputElement>(null)
  const textarea = useRef<HTMLTextAreaElement>(null)
  const attachments = useAttachments(sessionId)
  const vision = model?.profiles.find((p) => p.id === model.profileId)?.supports_vision ?? true

  function setDraft(text: string) {
    setDraftState(text)
    if (!sessionId) return
    if (text) localStorage.setItem(draftKey(sessionId), text)
    else localStorage.removeItem(draftKey(sessionId))
  }

  // Requests from outside: adjust state while rendering (no effect needed).
  const [seenPrefill, setSeenPrefill] = useState(prefill)
  if (prefill !== seenPrefill) {
    setSeenPrefill(prefill)
    if (prefill) setDraft(draft.trim() ? `${draft}\n\n${prefill.text}` : prefill.text)
  }
  const [seenRestore, setSeenRestore] = useState(restore)
  const [restored, setRestored] = useState('')
  if (restore !== seenRestore) {
    setSeenRestore(restore)
    if (restore && (!draft.trim() || draft === restored)) {
      setDraft(restore.text)
      setRestored(restore.text)
    }
  }

  useEffect(() => {
    if (prefill) textarea.current?.focus()
  }, [prefill])

  const uploading = attachments.items.some((a) => a.status !== 'ready')
  const ready = attachments.items.some((a) => a.status === 'ready')
  const canSend = !disabledReason && !uploading && (draft.trim() !== '' || ready)
  // Stop while main runs; while only workers run, Stop until there is something to send.
  const stopping = busy || (workersRunning && draft.trim() === '' && !ready && !uploading)
  const stopTitle = busy
    ? workersRunning
      ? 'Stop the main agent and hold the running workers'
      : 'Stop the main agent (Esc)'
    : 'Hold the running workers'

  const busySince = useRef(-Infinity)
  useEffect(() => {
    if (stopping) busySince.current = performance.now()
  }, [stopping])

  function stop() {
    if (performance.now() - busySince.current < STOP_GUARD_MS) return
    onStop()
  }

  function submit(event?: FormEvent) {
    event?.preventDefault()
    if (!canSend) return
    const text = `${draft.trim()}${attachedList(attachments.items)}`.trim()
    setDraft('')
    attachments.clear()
    onSend(text)
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) submit(event)
  }

  function onPaste(event: ClipboardEvent) {
    if (!attachments.supported) return
    const pasted = [...event.clipboardData.files]
    if (pasted.length) {
      event.preventDefault()
      attachments.add(pasted)
    }
  }

  function onDrop(event: DragEvent) {
    setDragging(false)
    if (!attachments.supported || event.dataTransfer.files.length === 0) return
    event.preventDefault()
    attachments.add(event.dataTransfer.files)
  }

  return (
    <div>
      <form
        onSubmit={submit}
        onDragOver={(e) => attachments.supported && (e.preventDefault(), setDragging(true))}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        className={`flex flex-col gap-2 rounded-2xl border bg-sheet p-3 shadow-md dark:border-rule ${dragging ? 'border-action' : 'border-transparent'}`}
      >
        <AttachmentChips items={attachments.items} noVision={!vision} onRemove={attachments.remove} onRetry={attachments.retry} />
        <textarea
          ref={textarea}
          aria-label="Message"
          rows={2}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={onKeyDown}
          onPaste={onPaste}
          placeholder="Ask the main agent…"
          className="field-sizing-content max-h-52 min-h-12 resize-none bg-transparent px-1 text-base outline-none"
        />
        <div className="flex flex-wrap items-center gap-1">
          {attachments.supported && (
            <>
              <button type="button" className="btn btn-ghost btn-xs size-8 p-0" aria-label="Attach files" title="Attach files" onClick={() => files.current?.click()}>
                <svg viewBox="0 0 20 20" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden>
                  <path d="M13.5 6.5 7.6 12.4a1.7 1.7 0 0 0 2.4 2.4l6-6a3.3 3.3 0 0 0-4.7-4.7l-6.2 6.2a5 5 0 0 0 7 7l4.4-4.4" />
                </svg>
              </button>
              <input
                ref={files}
                type="file"
                multiple
                aria-label="Files to attach"
                tabIndex={-1}
                className="hidden"
                onChange={(e) => {
                  if (e.target.files) attachments.add(e.target.files)
                  e.target.value = ''
                }}
              />
            </>
          )}
          {attachments.supported === false && <span className="sr-only">This server can't receive files</span>}
          <div className="flex min-w-0 flex-1 basis-0 items-center gap-1">
            {model && <ModelPicker {...model} onChange={model.onChange} />}
            {approval &&
              (approval.mode === 'yolo' ? (
                <button
                  type="button"
                  className="btn btn-xs shrink-0 border-warn text-warn hover:bg-warn/10"
                  onClick={approval.onOpen}
                  aria-label="Approval mode: YOLO, tools run without asking. Open session settings"
                  title="Approval mode is YOLO for every session: tools run without asking. Change it in settings."
                >
                  YOLO
                </button>
              ) : (
                <button
                  type="button"
                  className="btn btn-ghost btn-xs shrink-0 font-normal text-muted"
                  onClick={approval.onOpen}
                  aria-label="Approval mode: Ask. Open session settings"
                  title="Approval mode is Ask for every session. Change it in settings."
                >
                  Ask
                </button>
              ))}
          </div>
          {/* One button: Send while idle, Stop while the main turn runs (Enter still queues) or while workers run and there is nothing to send. */}
          <button
            type={stopping ? 'button' : 'submit'}
            onClick={stopping ? stop : undefined}
            disabled={!stopping && !canSend}
            aria-label={stopping ? 'Stop' : 'Send'}
            title={stopping ? stopTitle : 'Send (Enter)'}
            aria-keyshortcuts={busy ? 'Escape' : stopping ? undefined : 'Enter'}
            className={`ml-auto grid size-9 shrink-0 place-items-center rounded-full transition-colors duration-200 ease-standard disabled:cursor-not-allowed disabled:opacity-40 ${stopping ? 'bg-ink text-sheet hover:bg-ink/85' : 'bg-action text-on-action hover:bg-action/85'}`}
          >
            <span aria-hidden className={`col-start-1 row-start-1 transition-[opacity,scale] duration-200 ease-standard ${stopping ? 'scale-50 opacity-0' : 'scale-100 opacity-100'}`}>
              <ArrowUpIcon size={18} />
            </span>
            <span aria-hidden className={`col-start-1 row-start-1 transition-[opacity,scale] duration-200 ease-standard ${stopping ? 'scale-100 opacity-100' : 'scale-50 opacity-0'}`}>
              <StopIcon size={18} />
            </span>
          </button>
        </div>
      </form>
      <div className="mt-1 space-y-0.5 px-2 text-xs text-muted">
        {disabledReason && <p className="text-warn">{disabledReason}</p>}
        {model && model.profiles.length > 0 && <p>Applies from the next turn. Running agents keep their model.</p>}
        {note}
        {attachments.note && (
          <p role="status">
            {attachments.note}{' '}
            <button type="button" className="underline" onClick={attachments.dismissNote}>
              Dismiss
            </button>
          </p>
        )}
      </div>
    </div>
  )
}
