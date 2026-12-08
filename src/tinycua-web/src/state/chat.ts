/** Pure helpers that turn persisted agent messages into chat items. */
import type { ContentPart, TraceMessage } from '../api/types'

export interface ToolItem {
  id: string
  name: string
  arguments: unknown
  result?: string
}

export interface WorkerReport {
  workerId: string
  status: string
  summary: string
}

export type ChatItem =
  | { kind: 'user'; seq: number; text: string }
  | { kind: 'report'; seq: number; report: WorkerReport }
  | { kind: 'assistant'; seq: number; text: string; reasoning: string; tools: ToolItem[] }

const REPORT = /^\[worker (\S+) finished: (\w+)\]\n?([\s\S]*)$/

/** Parse a `[worker <id> finished: <status>]` follow-up message, else null. */
export function parseWorkerReport(text: string): WorkerReport | null {
  const match = REPORT.exec(text)
  return match ? { workerId: match[1], status: match[2], summary: match[3] } : null
}

/** Flatten message content (string or parts) to plain text. */
export function textOf(content: string | ContentPart[] | null | undefined): string {
  if (typeof content === 'string') return content
  if (!Array.isArray(content)) return ''
  return content
    .map((part) => part.text)
    .filter((text): text is string => typeof text === 'string')
    .join('\n')
}

/** True when text looks like a unified diff. */
export function isDiff(text: string): boolean {
  return /^@@ .* @@/m.test(text) && /^(---|\+\+\+) /m.test(text)
}

/** Parse JSON tool arguments, returning the raw string when not JSON. */
export function parseArgs(raw: unknown): unknown {
  if (typeof raw !== 'string') return raw
  try {
    return JSON.parse(raw)
  } catch {
    return raw
  }
}

/** Build chat items: hide system/tool rows, attach tool results to calls. */
export function buildChat(messages: TraceMessage[]): ChatItem[] {
  const results = new Map<string, string>()
  for (const m of messages) {
    const id = m.role === 'tool' ? m.tool_call_id : m.role === 'tool_result' ? m.call_id : null
    if (id) results.set(id, textOf(m.content))
  }
  const items: ChatItem[] = []
  for (const m of messages) {
    const text = textOf(m.content)
    if (m.role === 'user') {
      const report = parseWorkerReport(text)
      items.push(report ? { kind: 'report', seq: m.seq, report } : { kind: 'user', seq: m.seq, text })
    } else if (m.role === 'assistant') {
      const tools = (m.tool_calls ?? []).map((call) => ({
        id: call.id,
        name: call.function.name,
        arguments: parseArgs(call.function.arguments),
        ...(results.has(call.id) ? { result: results.get(call.id) } : {}),
      }))
      items.push({ kind: 'assistant', seq: m.seq, text, reasoning: m.reasoning_content ?? '', tools })
    }
  }
  return items
}
