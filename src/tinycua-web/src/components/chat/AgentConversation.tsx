import { useEffect, useRef, type ReactNode } from 'react'
import type { ChatItem } from '../../state/chat'
import type { LiveSegment } from '../../state/session'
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
}

/** Pixels from the bottom within which the view keeps following new output. */
const FOLLOW_SLACK = 48

/**
 * Formatted, auto-scrolling conversation of one agent: persisted items followed
 * by its live stream. Follows new output unless the user scrolled up.
 */
export function AgentConversation({ items, live, busy, pendingUser = [], emptyText, className = '', children }: Props) {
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
        {empty && emptyText && <p className="pt-20 text-center text-neutral-500">{emptyText}</p>}
        {items.map((item) => (
          <ChatItemView key={item.seq} item={item} />
        ))}
        {pendingUser.map((text, i) => (
          <UserBubble key={`pending-${i}`} text={text} />
        ))}
        {live.map((segment, i) => {
          if (segment.kind === 'text')
            return <AssistantBlock key={`live-${i}`} text={segment.content} reasoning={segment.reasoning} />
          if (segment.kind === 'draft') return <ToolDraftView key={`live-${i}`} name={segment.name} args={segment.args} />
          return <AssistantBlock key={`live-${i}`} text="" reasoning="" tools={[segment]} />
        })}
        {busy && live.length === 0 && <p className="animate-pulse text-sm text-neutral-500">Thinking…</p>}
        {children}
      </div>
    </div>
  )
}
