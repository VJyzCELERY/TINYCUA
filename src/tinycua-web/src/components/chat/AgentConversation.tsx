import { useEffect, useRef, type ReactNode } from 'react'
import type { FileSummary } from '../../state/changes'
import type { ChatItem, WorkerReport } from '../../state/chat'
import type { LiveSegment } from '../../state/session'
import { ChangedFiles } from './ChangedFiles'
import { AssistantBlock, ChatItemView, UserBubble } from './Messages'
import { ToolDraftView } from './ToolCallView'

interface Props {
  items: ChatItem[]
  live: LiveSegment[]
  busy: boolean
  /** Optimistic user messages not yet persisted (main chat only). */
  pendingUser?: string[]
  emptyText?: string
  /** Layout classes for the inner column. */
  className?: string
  /** Extra content after the conversation, e.g. approval cards. */
  children?: ReactNode
  /** Agent shown, for loading full tool results. */
  agentId?: string | null
  /** Name in message headers. */
  name?: string
  /** The live turn answers this worker report (FR-045). */
  liveReport?: WorkerReport | null
  /** The stream reconnected mid-turn; live text may be missing (FR-054). */
  gap?: boolean
  /** Rewind to before a user message and send text in its place (main chat only). */
  onRewind?: (seq: number, text: string) => void
  /** Files each turn changed, by the seq of the item the card follows (main chat only). */
  fileCards?: Map<number, FileSummary[]>
}

/** Pixels from the bottom within which the view keeps following new output. */
const FOLLOW_SLACK = 48

/**
 * Formatted, auto-scrolling conversation of one agent: persisted items followed
 * by its live stream. Follows new output unless the user scrolled up.
 */
export function AgentConversation({
  items,
  live,
  busy,
  pendingUser = [],
  emptyText,
  className = '',
  children,
  agentId,
  name,
  liveReport,
  gap = false,
  onRewind,
  fileCards,
}: Props) {
  const scroller = useRef<HTMLDivElement>(null)
  const following = useRef(true)

  useEffect(() => {
    const el = scroller.current
    if (el && following.current) el.scrollTop = el.scrollHeight
  })

  function onScroll() {
    const el = scroller.current
    if (el) following.current = el.scrollHeight - el.scrollTop - el.clientHeight < FOLLOW_SLACK
  }

  const empty = items.length === 0 && live.length === 0 && pendingUser.length === 0
  return (
    <div ref={scroller} onScroll={onScroll} className="min-h-0 flex-1 overflow-y-auto" aria-live="polite">
      <div className={`space-y-4 ${className}`}>
        {empty && emptyText && <p className="pt-20 text-center text-muted">{emptyText}</p>}
        {items.map((item) => {
          const files = fileCards?.get(item.seq)
          return (
            <div key={item.seq}>
              <ChatItemView item={item} agentId={agentId} name={name} onRewind={onRewind} />
              {files && <ChangedFiles files={files} />}
            </div>
          )
        })}
        {pendingUser.map((text, i) => (
          <UserBubble key={`pending-${i}`} text={text} queued />
        ))}
        {gap && live.length > 0 && (
          <p role="status" className="text-xs text-warn">
            Reconnected; some live output may be missing.
          </p>
        )}
        {live.map((segment, i) => {
          const report = i === 0 ? (liveReport ?? undefined) : undefined
          if (segment.kind === 'text')
            return <AssistantBlock key={`live-${i}`} text={segment.content} reasoning={segment.reasoning} reportOn={report} agentId={agentId} name={name} live />
          if (segment.kind === 'draft') return <ToolDraftView key={`live-${i}`} name={segment.name} args={segment.args} />
          return <AssistantBlock key={`live-${i}`} text="" reasoning="" tools={[segment]} reportOn={report} agentId={agentId} name={name} live />
        })}
        {busy && live.length === 0 && <p className="animate-pulse text-sm text-muted">Thinking…</p>}
        {children}
      </div>
    </div>
  )
}
