import { useState } from 'react'
import type { ChatItem, WorkerReport } from '../../state/chat'
import { usePref } from '../../state/prefs'
import { AgentChip } from '../AgentRef'
import { CopyButton } from '../CopyButton'
import { Markdown } from '../Markdown'
import { StatusMark } from '../StatusMark'
import { ToolCallView } from './ToolCallView'

const REVEAL = 'opacity-0 group-hover:opacity-100 focus:opacity-100 pointer-coarse:opacity-100'

const REWIND_NOTE = 'This removes the replies after this message and restores the files changed since.'

interface UserBubbleProps {
  text: string
  queued?: boolean
  /** Main-agent message seq; with `onRewind`, offers Resend and Edit. */
  seq?: number
  /** Rewind to before this message and send `text` in its place. */
  onRewind?: (seq: number, text: string) => void
}

/**
 * The user's message: a right-aligned bubble, so it stands apart from replies
 * (style.md §6.4). Hover shows Copy, and for sent messages Resend and Edit.
 */
export function UserBubble({ text, queued = false, seq, onRewind }: UserBubbleProps) {
  const [mode, setMode] = useState<'idle' | 'confirm' | 'edit'>('idle')
  const [draft, setDraft] = useState(text)
  const rewind = seq !== undefined && onRewind ? (next: string) => onRewind(seq, next) : null

  function startEdit() {
    setDraft(text)
    setMode('edit')
  }

  if (mode === 'edit' && rewind) {
    const send = () => draft.trim() && (setMode('idle'), rewind(draft))
    return (
      <article aria-label="Your message" className="flex justify-end">
        <form
          className="flex w-full max-w-[80%] flex-col gap-2 rounded-2xl border border-edge bg-sheet p-3"
          onSubmit={(e) => {
            e.preventDefault()
            send()
          }}
        >
          <textarea
            aria-label="Edit message"
            autoFocus
            rows={Math.min(8, Math.max(2, draft.split('\n').length))}
            className="w-full resize-y bg-transparent text-ink outline-none"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Escape') setMode('idle')
              else if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault()
                send()
              }
            }}
          />
          <p className="text-xs text-muted">{REWIND_NOTE}</p>
          <div className="flex justify-end gap-2">
            <button type="button" className="btn btn-xs" onClick={() => setMode('idle')}>
              Cancel
            </button>
            <button type="submit" className="btn btn-xs btn-primary" disabled={!draft.trim()}>
              Rewind and send
            </button>
          </div>
        </form>
      </article>
    )
  }

  return (
    <article aria-label="Your message" className="group flex justify-end">
      <div className="flex max-w-[80%] flex-col items-end gap-1">
        <div className="rounded-2xl rounded-br-md bg-tile px-4 py-2.5 whitespace-pre-wrap break-words text-ink">{text}</div>
        {mode === 'confirm' && rewind ? (
          <div role="group" aria-label="Resend this message" className="flex flex-wrap items-center justify-end gap-2 text-xs text-muted">
            <span>{REWIND_NOTE}</span>
            <button type="button" className="btn btn-xs" onClick={() => setMode('idle')}>
              Cancel
            </button>
            <button
              type="button"
              className="btn btn-xs btn-primary"
              autoFocus
              onClick={() => {
                setMode('idle')
                rewind(text)
              }}
            >
              Rewind and resend
            </button>
          </div>
        ) : (
          <div className="flex h-6 items-center gap-1 text-xs text-muted">
            {queued && <span className="mr-1">sending…</span>}
            <CopyButton text={text} label="Copy message" className={REVEAL} />
            {rewind && (
              <>
                <button type="button" className={`btn btn-ghost btn-xs px-1.5 font-normal text-muted ${REVEAL}`} onClick={() => setMode('confirm')}>
                  Resend
                </button>
                <button type="button" className={`btn btn-ghost btn-xs px-1.5 font-normal text-muted ${REVEAL}`} onClick={startEdit}>
                  Edit
                </button>
              </>
            )}
          </div>
        )}
      </div>
    </article>
  )
}

interface AssistantProps {
  text: string
  reasoning: string
  tools?: { id: string; name: string; arguments: unknown; result?: string }[]
  /** The turn answers a worker report rather than the user (FR-045). */
  reportOn?: WorkerReport
  /** Agent whose messages hold the full tool results (cut live results load from there). */
  agentId?: string | null
  /** Live output: tool results may be cut at the payload limit. */
  live?: boolean
  name?: string
}

/** Assistant turn as plain left-aligned text: reasoning, markdown, tool calls and an action row. */
export function AssistantBlock({ text, reasoning, tools = [], reportOn, agentId, live = false, name = 'Agent' }: AssistantProps) {
  const [detail] = usePref('detail')
  return (
    <article aria-label={reportOn ? 'Report turn' : `${name} message`} className="group">
      {reportOn && (
        <div className="mb-2 flex items-center gap-1 text-xs text-muted">
          Report on worker <AgentChip id={reportOn.workerId} /> · <StatusMark status={reportOn.status} />
        </div>
      )}
      {reasoning && (
        <details key={detail} open={detail !== 'normal'} className="mb-2 text-sm text-muted">
          <summary className="cursor-pointer select-none">Reasoning</summary>
          <div className="border-l-2 border-rule pl-3 whitespace-pre-wrap italic">{reasoning}</div>
        </details>
      )}
      {text && <Markdown text={text} />}
      {tools.map((tool) => (
        <ToolCallView key={tool.id} {...tool} callId={tool.id} agentId={agentId} live={live} />
      ))}
      {text && (
        <div className="mt-1 flex h-6 items-center">
          <CopyButton text={text} label="Copy message" className={REVEAL} />
        </div>
      )}
    </article>
  )
}

/** System card for a worker's finished report fed back to the main agent. */
export function WorkerReportCard({ report }: { report: WorkerReport }) {
  return (
    <section aria-label="Worker report" className="rounded-xl border border-rule p-3 text-sm">
      <div className="mb-1 flex items-center gap-2 font-medium">
        Worker <AgentChip id={report.workerId} /> finished
        <StatusMark status={report.status} />
      </div>
      {report.summary && <Markdown text={report.summary} />}
    </section>
  )
}

/** Render one persisted chat item. */
export function ChatItemView({
  item,
  agentId,
  name,
  onRewind,
}: {
  item: ChatItem
  agentId?: string | null
  name?: string
  onRewind?: (seq: number, text: string) => void
}) {
  if (item.kind === 'user') return <UserBubble text={item.text} seq={item.seq} onRewind={onRewind} />
  if (item.kind === 'report') return <WorkerReportCard report={item.report} />
  return (
    <AssistantBlock text={item.text} reasoning={item.reasoning} tools={item.tools} reportOn={item.reportOn} agentId={agentId} name={name} />
  )
}
