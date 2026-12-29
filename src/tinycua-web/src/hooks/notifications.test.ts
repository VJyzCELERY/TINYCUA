import { expect, test } from 'vitest'
import type { StreamEvent } from '../api/types'
import { notificationFor, shouldNotify } from './notifications'

const ev = (type: string, payload: Record<string, unknown> = {}): StreamEvent => ({
  seq: 1,
  session_id: 's1',
  agent_run_id: 'task_executor-aaaa1111',
  type,
  payload,
  created_at: 0,
})

test('names the session and the event for the three notified kinds', () => {
  expect(notificationFor(ev('approval.requested', { tool: 'bash' }), 'Fix bug')).toEqual({
    title: 'Fix bug: approval needed',
    body: 'task_executor aaaa1111 wants to run bash',
    tag: 'tinycua-s1',
  })
  expect(notificationFor(ev('worker.finished', { worker_id: 'information_digester-bbbb2222', status: 'done' }), 'Fix bug')?.title).toBe('Fix bug: worker finished')
  expect(notificationFor(ev('agent.status', { status: 'failed' }), 'Fix bug')?.title).toBe('Fix bug: agent failed')
})

test('ignores other events and other statuses', () => {
  expect(notificationFor(ev('agent.status', { status: 'running' }), 'x')).toBeNull()
  expect(notificationFor(ev('tool.started'), 'x')).toBeNull()
})

test('fires only when enabled, permitted and hidden, at most once per 10 s per session', () => {
  const base = { enabled: true, permission: 'granted' as NotificationPermission, hidden: true, lastAt: undefined, now: 100_000 }
  expect(shouldNotify(base)).toBe(true)
  expect(shouldNotify({ ...base, enabled: false })).toBe(false)
  expect(shouldNotify({ ...base, permission: 'denied' })).toBe(false)
  expect(shouldNotify({ ...base, hidden: false })).toBe(false)
  expect(shouldNotify({ ...base, lastAt: 95_000 })).toBe(false)
  expect(shouldNotify({ ...base, lastAt: 89_000 })).toBe(true)
})

test('a question asked by an agent notifies like an approval request', () => {
  const event = ev('question.asked', { call_id: 'c1', questions: [{ question: 'Which file?' }, { question: 'More?' }] })
  expect(notificationFor(event, 'Fix bug')).toEqual({
    title: 'Fix bug: question for you',
    body: 'task_executor aaaa1111 asks: Which file?',
    tag: 'tinycua-s1',
  })
})
