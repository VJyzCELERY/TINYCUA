import type { ChatItem, WorkerReport } from '../../state/chat'
import { usePref } from '../../state/prefs'
import { AgentChip } from '../AgentRef'
import { CopyButton } from '../CopyButton'
import { Markdown } from '../Markdown'
import { StatusMark } from '../StatusMark'
import { ToolCallView } from './ToolCallView'

const REVEAL = 'opacity-0 group-hover:opacity-100 focus:opacity-100 pointer-coarse:opacity-100'

/** The user's message: a right-aligned bubble, so it stands apart from replies (style.md §6.4). */
export function UserBubble({ text, queued = false }: { text: string; queued?: boolean }) {
  return (
    <article aria-label="Your message" className="group flex justify-end">
      <div className="flex max-w-[80%] flex-col items-end gap-1">
        <div className="rounded-2xl rounded-br-md bg-tile px-4 py-2.5 whitespace-pre-wrap break-words text-ink">{text}</div>
        <div className="flex h-6 items-center gap-2 text-xs text-muted">
          {queued && <span>sending…</span>}
          <CopyButton text={text} label="Copy message" className={REVEAL} />
        </div>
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
export function ChatItemView({ item, agentId, name }: { item: ChatItem; agentId?: string | null; name?: string }) {
  if (item.kind === 'user') return <UserBubble text={item.text} />
  if (item.kind === 'report') return <WorkerReportCard report={item.report} />
  return (
    <AssistantBlock text={item.text} reasoning={item.reasoning} tools={item.tools} reportOn={item.reportOn} agentId={agentId} name={name} />
  )
}
