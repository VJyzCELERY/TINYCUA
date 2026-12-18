import { describe, expect, test } from 'vitest'
import type { StreamEvent } from '../api/types'
import { awayDigest, readSeen, sessionTotals } from './away'
import { initialSessionState } from './session'

const ev = (seq: number, type: string, payload: Record<string, unknown>, agent = 'information_digester-aaaa1111'): StreamEvent => ({
  seq,
  session_id: 's1',
  agent_run_id: agent,
  type,
  payload,
  created_at: seq,
})

describe('awayDigest', () => {
  const events = [
    ev(1, 'worker.finished', { worker_id: 'w-old', status: 'done' }),
    ev(5, 'worker.finished', { worker_id: 'w1', status: 'done', summary: 'ok' }),
    ev(6, 'worker.finished', { worker_id: 'w2', status: 'failed', summary: 'boom' }),
    ev(7, 'approval.requested', { id: 'a1', tool: 'bash' }),
    ev(8, 'approval.requested', { id: 'a2', tool: 'write' }),
  ]

  test('lists what happened after the last-seen point', () => {
    const d = awayDigest(events, 4, new Set(['a2']))
    expect(d.finished.map((f) => f.workerId)).toEqual(['w1'])
    expect(d.failed.map((f) => f.workerId)).toEqual(['w2'])
    expect(d.approvals).toEqual([{ id: 'a2', tool: 'write', agentId: 'information_digester-aaaa1111' }])
    expect(d.empty).toBe(false)
  })

  test('is empty when nothing relevant happened', () => {
    expect(awayDigest(events, 8, new Set()).empty).toBe(true)
  })
})

test('readSeen accepts the stored point or nothing', () => {
  localStorage.setItem('tinycua-seen-s1', JSON.stringify({ seq: 4, at: 10 }))
  expect(readSeen('s1')).toEqual({ seq: 4, at: 10 })
  localStorage.setItem('tinycua-seen-s2', 'junk')
  expect(readSeen('s2')).toBeNull()
  expect(readSeen('s3')).toBeNull()
  localStorage.clear()
})

test('sessionTotals sums tokens, workers by outcome and approvals', () => {
  const agent = (id: string, role: string, status: string, created: number, ended: number | null) =>
    ({ id, role, status, created_at: created, ended_at: ended }) as never
  const state = {
    ...initialSessionState(),
    agents: {
      m: agent('m', 'main', 'done', 100, 160),
      w1: agent('w1', 'information_digester', 'done', 110, 150),
      w2: agent('w2', 'information_digester', 'failed', 120, 130),
    },
    agentOrder: ['m', 'w1', 'w2'],
    usage: { m: { input: 10, output: 5, total: 15 }, w1: { input: 100, output: 20, total: 120 } },
    approvals: { a: { id: 'a', agentId: null, tool: 't', args: {}, status: 'approved' } },
    calls: { m: [{ input: 1, output: 1, tps: 10, at: 0 }, { input: 1, output: 1, tps: 30, at: 0 }] },
  }
  const t = sessionTotals(state, 200_000)
  expect(t.durationSeconds).toBe(60)
  expect(t.tokens).toBe(135)
  expect(t.workers).toEqual({ done: 1, failed: 1 })
  expect(t.approvals).toBe(1)
  expect(t.averageTps).toBe(20)
})

test('awayDigest lists questions asked since and still open', () => {
  const asked = [
    ev(9, 'question.asked', { call_id: 'c1', questions: [{ question: 'Which file?' }] }, 'task_analyzer-cccc3333'),
    ev(10, 'question.asked', { call_id: 'c2', questions: [{ question: 'Answered already?' }] }),
  ]
  const d = awayDigest(asked, 4, new Set(), new Set(['c1']))
  expect(d.questions).toEqual([{ callId: 'c1', question: 'Which file?', agentId: 'task_analyzer-cccc3333' }])
  expect(d.empty).toBe(false)
  expect(awayDigest(asked, 4, new Set(), new Set()).empty).toBe(true)
})
