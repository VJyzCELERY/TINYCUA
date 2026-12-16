import { describe, expect, test } from 'vitest'
import { buildChat, isCut, isDiff, parseWorkerReport, textOf, unstoredPending, type ChatItem } from './chat'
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

test('labels assistant turns after a worker report with that report', () => {
  // Condition: a report turn, then a user turn.
  // Expected: only the reply between the report and the next user message is a report turn.
  const items = buildChat([
    { seq: 1, role: 'user', content: '[worker w1 finished: done]\nok' },
    { seq: 2, role: 'assistant', content: 'Worker w1 is done' },
    { seq: 3, role: 'user', content: 'thanks' },
    { seq: 4, role: 'assistant', content: 'welcome' },
  ])
  const [, reply, , answer] = items
  expect(reply.kind === 'assistant' && reply.reportOn).toEqual({ workerId: 'w1', status: 'done', summary: 'ok' })
  expect(answer.kind === 'assistant' && answer.reportOn).toBeUndefined()
})

test('isCut flags results at the live payload cut', () => {
  expect(isCut('x'.repeat(4000))).toBe(true)
  expect(isCut('x'.repeat(3999))).toBe(false)
  expect(isCut(undefined)).toBe(false)
})

describe('unstoredPending', () => {
  const user = (seq: number, text: string): ChatItem => ({ kind: 'user', seq, text })
  const reply = (seq: number): ChatItem => ({ kind: 'assistant', seq, text: 'ok', reasoning: '', tools: [] })

  // Condition: sent messages are shown optimistically while the history may already hold them.
  // Expected: only the sent messages that the history after `after` does not hold are returned.
  test.each([
    ['first message already stored (shown once, not twice)', ['hi'], [user(0, 'hi')], -1, []],
    ['message not stored yet', ['hi'], [], -1, ['hi']],
    ['same text as an earlier turn is still pending', ['hi'], [user(0, 'hi'), reply(1)], 1, ['hi']],
    ['one of two equal messages stored', ['hi', 'hi'], [user(2, 'hi')], 1, ['hi']],
  ])('%s', (_name, pending, items, after, expected) => {
    expect(unstoredPending(pending, items, after)).toEqual(expected)
  })
})
