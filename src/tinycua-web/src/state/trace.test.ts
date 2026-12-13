import { describe, expect, test } from 'vitest'
import type { TraceMessage } from '../api/types'
import type { CallRecord } from './session'
import { ALL_KINDS, filterSteps, searchSteps, stepsOf, toolNames } from './trace'

const msgs: TraceMessage[] = [
  { seq: 1, role: 'system', content: 'You are main' },
  { seq: 2, role: 'user', content: 'Fix the login bug' },
  {
    seq: 3,
    role: 'assistant',
    content: 'Looking',
    reasoning_content: 'think about auth',
    tool_calls: [{ id: 'c1', type: 'function', function: { name: 'read_file', arguments: '{"path":"a.py"}' } }],
    tokens_in: 100,
    tokens_out: 20,
  },
  { seq: 4, role: 'tool', content: 'def login(): pass', tool_call_id: 'c1' },
  { seq: 5, role: 'assistant', content: 'Done, login fixed', tokens_in: 180, tokens_out: 10 },
]

const calls: CallRecord[] = [
  { input: 100, output: 20, tps: 40, at: 1 },
  { input: 180, output: 10, tps: null, at: 2 },
]

describe('trace steps', () => {
  test('classifies kinds, tools, tokens, running total and speed', () => {
    // Condition: a system prompt, a user message, an assistant call with reasoning and a tool call, its result, a reply.
    // Expected: kinds and tool names per step; tokens from the message; running total adds in+out;
    // the i-th assistant step takes the i-th call's speed.
    const steps = stepsOf(msgs, calls)
    expect(steps.map((s) => s.kinds)).toEqual([['system'], ['user'], ['assistant', 'reasoning', 'tool_call'], ['tool_result'], ['assistant']])
    expect(steps[2].tools).toEqual(['read_file'])
    expect(steps[3].tools).toEqual(['read_file'])
    expect(steps[2]).toMatchObject({ tokensIn: 100, tokensOut: 20, total: 120, tps: 40 })
    expect(steps[4]).toMatchObject({ total: 310, tps: null })
    expect(toolNames(steps)).toEqual(['read_file'])
  })

  test('speed is left out when calls and assistant steps do not line up', () => {
    const steps = stepsOf(msgs, calls.slice(0, 1))
    expect(steps[2].tps).toBeNull()
  })

  test('filters by kind and by tool', () => {
    // Condition: only tool results; then all kinds but the read_file tool.
    // Expected: only the matching steps remain.
    const steps = stepsOf(msgs, [])
    expect(filterSteps(steps, { kinds: new Set(['tool_result']), tool: null }).map((s) => s.seq)).toEqual([4])
    expect(filterSteps(steps, { kinds: new Set(ALL_KINDS), tool: 'read_file' }).map((s) => s.seq)).toEqual([3, 4])
  })

  test('search matches text, reasoning and tool arguments, case-insensitive', () => {
    const steps = stepsOf(msgs, [])
    expect(searchSteps(steps, 'LOGIN')).toEqual([2, 4, 5])
    expect(searchSteps(steps, 'auth')).toEqual([3])
    expect(searchSteps(steps, 'a.py')).toEqual([3])
    expect(searchSteps(steps, '  ')).toEqual([])
  })
})
