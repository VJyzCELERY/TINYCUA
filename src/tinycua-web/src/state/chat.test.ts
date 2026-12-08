import { describe, expect, test } from 'vitest'
import { buildChat, isDiff, parseWorkerReport, textOf } from './chat'
import type { TraceMessage } from '../api/types'

describe('worker reports', () => {
  test.each([
    ['[worker w1 finished: done]\nAll good', { workerId: 'w1', status: 'done', summary: 'All good' }],
    ['[worker abc finished: failed]\n', { workerId: 'abc', status: 'failed', summary: '' }],
    ['hello [worker x finished: done]', null],
  ])('parses %j', (text, expected) => {
    expect(parseWorkerReport(text)).toEqual(expected)
  })
})

test('textOf flattens content parts', () => {
  expect(textOf([{ type: 'text', text: 'a' }, { type: 'file' }, { type: 'text', text: 'b' }])).toBe('a\nb')
  expect(textOf(null)).toBe('')
})

test('isDiff detects unified diffs', () => {
  expect(isDiff('--- a/x\n+++ b/x\n@@ -1 +1 @@\n-a\n+b')).toBe(true)
  expect(isDiff('plain output')).toBe(false)
})

test('buildChat pairs tool calls with results and classifies user messages', () => {
  // Condition: system, user, assistant with a tool call, its result, a worker report.
  // Expected: system/tool rows hidden, tool result attached, report recognised.
  const messages: TraceMessage[] = [
    { seq: 0, role: 'system', content: 'sys' },
    { seq: 1, role: 'user', content: 'hi' },
    {
      seq: 2,
      role: 'assistant',
      content: 'checking',
      reasoning_content: 'hmm',
      tool_calls: [{ id: 'c1', function: { name: 'ls', arguments: '{"path":"."}' } }],
    },
    { seq: 3, role: 'tool', tool_call_id: 'c1', content: 'a.txt' },
    { seq: 4, role: 'user', content: '[worker w1 finished: done]\nok' },
  ]
  const items = buildChat(messages)
  expect(items.map((i) => i.kind)).toEqual(['user', 'assistant', 'report'])
  const assistant = items[1]
  expect(assistant.kind === 'assistant' && assistant.tools).toEqual([
    { id: 'c1', name: 'ls', arguments: { path: '.' }, result: 'a.txt' },
  ])
})

test('attaches stored tool_result rows (role tool_result, call_id) to their calls', () => {
  const items = buildChat([
    { seq: 1, role: 'assistant', content: '', tool_calls: [{ id: 'c9', function: { name: 'start_worker', arguments: '{}' } }] },
    { seq: 2, role: 'tool_result', call_id: 'c9', content: 'started worker w1' },
  ])
  expect(items).toHaveLength(1)
  const assistant = items[0]
  expect(assistant.kind === 'assistant' && assistant.tools[0].result).toBe('started worker w1')
})
