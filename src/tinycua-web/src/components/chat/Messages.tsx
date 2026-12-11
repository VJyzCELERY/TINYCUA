import type { ChatItem, WorkerReport } from '../../state/chat'
import { AgentChip } from '../AgentRef'
import { Markdown } from '../Markdown'
import { StatusMark } from '../StatusMark'
import { ToolCallView } from './ToolCallView'

/** Right-aligned user bubble. */
export function UserBubble({ text }: { text: string }) {
  return (
    <div className="flex justify-end">
      <div className="max-w-[85%] whitespace-pre-wrap rounded-2xl border border-rule bg-sheet px-4 py-2">
        {text}
      </div>
    </div>
  )
}

/** Assistant turn: collapsible reasoning, markdown text and tool calls. */
export function AssistantBlock({
  text,
  reasoning,
  tools = [],
}: {
  text: string
  reasoning: string
  tools?: { id: string; name: string; arguments: unknown; result?: string }[]
}) {
  return (
    <div>
      {reasoning && (
        <details className="mb-1 text-sm text-muted">
          <summary className="cursor-pointer select-none">Reasoning</summary>
          <div className="whitespace-pre-wrap border-l-2 border-rule pl-3">
            {reasoning}
          </div>
        </details>
      )}
      {text && <Markdown text={text} />}
      {tools.map((tool) => (
        <ToolCallView key={tool.id} {...tool} />
      ))}
    </div>
  )
}

/** System card for a worker's finished report fed back to the main agent. */
export function WorkerReportCard({ report }: { report: WorkerReport }) {
  return (
    <section aria-label="Worker report" className="card p-3 text-sm">
      <div className="mb-1 flex items-center gap-2 font-medium">
        Worker <AgentChip id={report.workerId} /> finished
        <StatusMark status={report.status} />
      </div>
      {report.summary && <Markdown text={report.summary} />}
    </section>
  )
}

/** Render one persisted chat item. */
export function ChatItemView({ item }: { item: ChatItem }) {
  if (item.kind === 'user') return <UserBubble text={item.text} />
  if (item.kind === 'report') return <WorkerReportCard report={item.report} />
  return <AssistantBlock text={item.text} reasoning={item.reasoning} tools={item.tools} />
}
