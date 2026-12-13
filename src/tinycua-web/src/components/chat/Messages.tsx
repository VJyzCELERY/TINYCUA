import type { ChatItem, WorkerReport } from '../../state/chat'
import { usePref } from '../../state/prefs'
import { AgentChip } from '../AgentRef'
import { CopyButton } from '../CopyButton'
import { Markdown } from '../Markdown'
import { StatusMark } from '../StatusMark'
import { ToolCallView } from './ToolCallView'

function Avatar({ label }: { label: string }) {
  return (
    <span aria-hidden className="grid size-6 shrink-0 place-items-center rounded-full bg-tile text-[11px] font-semibold text-ink">
      {label}
    </span>
  )
}

/** The user's message: header row, then plain text (style.md §6.4). */
export function UserBubble({ text, queued = false }: { text: string; queued?: boolean }) {
  return (
    <article aria-label="Your message" className="group">
      <div className="mb-1 flex items-center gap-2 text-sm font-semibold">
        <Avatar label="Y" />
        You
        {queued && <span className="text-xs font-normal text-muted">sending…</span>}
        <CopyButton text={text} label="Copy message" className="ml-auto opacity-0 group-hover:opacity-100 focus:opacity-100 pointer-coarse:opacity-100" />
      </div>
      <div className="pl-8 whitespace-pre-wrap">{text}</div>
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

/** Assistant turn as a card: reasoning, markdown text, tool calls and an action row. */
export function AssistantBlock({ text, reasoning, tools = [], reportOn, agentId, live = false, name = 'Agent' }: AssistantProps) {
  const [detail] = usePref('detail')
  return (
    <article aria-label={reportOn ? 'Report turn' : `${name} message`} className="group card p-4">
      <div className="mb-2 flex flex-wrap items-center gap-2 text-sm font-semibold">
        <Avatar label="T" />
        {name}
        {reportOn && (
          <span className="flex items-center gap-1 text-xs font-normal text-muted">
            Report on worker <AgentChip id={reportOn.workerId} /> · <StatusMark status={reportOn.status} />
          </span>
        )}
        {text && (
          <CopyButton text={text} label="Copy message" className="ml-auto opacity-0 group-hover:opacity-100 focus:opacity-100 pointer-coarse:opacity-100" />
        )}
      </div>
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
