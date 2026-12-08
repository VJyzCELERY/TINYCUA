import { render, screen } from '@testing-library/react'
import { expect, test, vi } from 'vitest'
import type { AgentSummary } from '../../api/types'
import { initialSessionState } from '../../state/session'
import { AgentsPanel } from './AgentsPanel'

function agent(id: string, role: string, sandbox: string | null, parent: string | null = null): AgentSummary {
  return {
    id,
    parent_id: parent,
    worker_id: null,
    role,
    status: 'running',
    hold: false,
    title: null,
    result: null,
    error: null,
    created_at: 0,
    ended_at: null,
    sandbox_dir: sandbox,
  }
}

test('shows each agent sandbox copy or the session workdir', () => {
  // Condition: main writes the workdir; an Information Digester has a private sandbox.
  // Expected: main shows "workdir" + session path, the Information Digester its sandbox path.
  const agents = [agent('m1', 'main', null), agent('d1', 'information_digester', '/sb/d1', 'm1')]
  const state = {
    ...initialSessionState(),
    agents: Object.fromEntries(agents.map((a) => [a.id, a])),
    agentOrder: ['m1', 'd1'],
  }
  render(<AgentsPanel state={state} dispatch={vi.fn()} selectedId={null} onSelect={vi.fn()} workdir="/home/me/proj" />)
  expect(screen.getByText('/home/me/proj')).toHaveAttribute('title', '/home/me/proj')
  expect(screen.getByText('/sb/d1')).toBeInTheDocument()
  expect(screen.getByText('workdir:')).toBeInTheDocument()
  expect(screen.getByText('sandbox:')).toBeInTheDocument()
  expect(screen.getAllByRole('button', { name: /^Copy/ })).toHaveLength(2)
})

test('tags agents of a task chain with their task number', () => {
  // Condition: an executor belongs to task 3; the worker belongs to no task.
  // Expected: one "task #3" tag, on the executor only.
  const agents = [agent('d1', 'information_digester', '/sb/d1'), { ...agent('e1', 'task_executor', null, 'd1'), task_id: 3 }]
  const state = {
    ...initialSessionState(),
    agents: Object.fromEntries(agents.map((a) => [a.id, a])),
    agentOrder: ['d1', 'e1'],
  }
  render(<AgentsPanel state={state} dispatch={vi.fn()} selectedId={null} onSelect={vi.fn()} workdir="/w" />)
  expect(screen.getAllByText(/^task #/)).toHaveLength(1)
  expect(screen.getByText('task #3')).toBeInTheDocument()
})
