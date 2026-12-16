import { describe, expect, test } from 'vitest'
import type { AgentSummary } from '../api/types'
import { agentStatusLabel, resumeTarget, rowWorkers } from './workers'

function agent(id: string, patch: Partial<AgentSummary> = {}): AgentSummary {
  return {
    id,
    parent_id: null,
    worker_id: null,
    role: 'information_digester',
    status: 'running',
    hold: false,
    title: null,
    result: null,
    error: null,
    created_at: 0,
    ended_at: null,
    sandbox_dir: null,
    ...patch,
  }
}

describe('rowWorkers', () => {
  test('keeps running, paused and held workers and drops ended and non-worker agents', () => {
    const agents = [
      agent('w1'),
      agent('w2', { status: 'paused', hold: true }),
      agent('w3', { status: 'done' }),
      agent('w4', { status: 'paused' }),
      agent('m', { role: 'main' }),
      agent('e', { role: 'task_executor' }),
      agent('w5', { status: 'interrupted' }),
    ]
    expect(rowWorkers(agents).map((a) => a.id)).toEqual(['w1', 'w2', 'w4'])
  })

  test('is empty without workers', () => {
    expect(rowWorkers([])).toEqual([])
  })
})

describe('agentStatusLabel', () => {
  test('names a pause by the main turn distinctly from a user hold', () => {
    expect(agentStatusLabel(agent('w', { status: 'paused' }), true)).toBe('Paused for your message')
    expect(agentStatusLabel(agent('w', { status: 'paused', hold: true }), true)).toBe('Held')
    expect(agentStatusLabel(agent('w', { status: 'paused' }), false)).toBe('Paused')
    expect(agentStatusLabel(agent('w'), true)).toBeUndefined()
  })
})

describe('resumeTarget', () => {
  test('routes an interrupted subagent to its worker', () => {
    expect(resumeTarget(agent('e', { role: 'task_executor', status: 'interrupted', worker_id: 'w1' }))).toEqual({
      id: 'w1',
      viaWorker: true,
    })
  })

  test('resumes a worker or a paused agent on itself', () => {
    expect(resumeTarget(agent('w1', { status: 'interrupted' }))).toEqual({ id: 'w1', viaWorker: false })
    expect(resumeTarget(agent('e', { role: 'task_executor', status: 'paused', worker_id: 'w1' }))).toEqual({
      id: 'e',
      viaWorker: false,
    })
  })
})
