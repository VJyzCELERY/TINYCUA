/** Trace steps: persisted messages with kinds, tools, tokens and speed for filtering (FR-013, FR-014). */
import type { TraceMessage } from '../api/types'
import { textOf } from './chat'
import type { CallRecord } from './session'

export type StepKind = 'system' | 'user' | 'assistant' | 'reasoning' | 'tool_call' | 'tool_result'

export const ALL_KINDS: StepKind[] = ['user', 'assistant', 'reasoning', 'tool_call', 'tool_result', 'system']

export const KIND_LABELS: Record<StepKind, string> = {
  system: 'System',
  user: 'User',
  assistant: 'Assistant',
  reasoning: 'Reasoning',
  tool_call: 'Tool call',
  tool_result: 'Tool result',
}

export interface Step {
  seq: number
  role: TraceMessage['role']
  kinds: StepKind[]
  /** Tools this step calls, or the tool whose result it holds. */
  tools: string[]
  text: string
  reasoning: string
  calls: { id: string; name: string; args: string }[]
  tokensIn: number | null
  tokensOut: number | null
  /** Tokens of this and every earlier step of the agent. */
  total: number
  /** Output tokens per second of the call that produced it, when watched live. */
  tps: number | null
}

const num = (v: unknown) => (typeof v === 'number' && Number.isFinite(v) ? v : null)

export function stepsOf(messages: TraceMessage[], calls: CallRecord[]): Step[] {
  const toolByCall = new Map<string, string>()
  const assistants = messages.filter((m) => m.role === 'assistant').length
  const speeds = assistants === calls.length ? calls.map((c) => c.tps) : []
  let total = 0
  let assistantIndex = 0
  return messages.map((m) => {
    const calls = (m.tool_calls ?? []).map((c) => ({ id: c.id, name: c.function.name, args: c.function.arguments }))
    for (const c of calls) toolByCall.set(c.id, c.name)
    const kinds: StepKind[] = []
    let tools: string[] = []
    if (m.role === 'assistant') {
      kinds.push('assistant')
      if (m.reasoning_content) kinds.push('reasoning')
      if (calls.length) kinds.push('tool_call')
      tools = calls.map((c) => c.name)
    } else if (m.role === 'tool' || m.role === 'tool_result') {
      kinds.push('tool_result')
      const name = toolByCall.get(String(m.tool_call_id ?? m.call_id ?? ''))
      if (name) tools = [name]
    } else {
      kinds.push(m.role)
    }
    const tokensIn = num(m.tokens_in)
    const tokensOut = num(m.tokens_out)
    total += (tokensIn ?? 0) + (tokensOut ?? 0)
    const tps = m.role === 'assistant' ? (speeds[assistantIndex++] ?? null) : null
    return { seq: m.seq, role: m.role, kinds, tools, text: textOf(m.content), reasoning: m.reasoning_content ?? '', calls, tokensIn, tokensOut, total, tps }
  })
}

export function toolNames(steps: Step[]): string[] {
  return [...new Set(steps.flatMap((s) => s.tools))].sort()
}

export interface StepFilter {
  kinds: Set<StepKind>
  tool: string | null
}

export function filterSteps(steps: Step[], filter: StepFilter): Step[] {
  return steps.filter((s) => s.kinds.some((k) => filter.kinds.has(k)) && (!filter.tool || s.tools.includes(filter.tool)))
}

/** Seqs of steps whose text, reasoning or tool calls contain the query. */
export function searchSteps(steps: Step[], query: string): number[] {
  const q = query.trim().toLowerCase()
  if (!q) return []
  return steps
    .filter((s) => [s.text, s.reasoning, ...s.calls.map((c) => `${c.name} ${c.args}`)].some((t) => t.toLowerCase().includes(q)))
    .map((s) => s.seq)
}
