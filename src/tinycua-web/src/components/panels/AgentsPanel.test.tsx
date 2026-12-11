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
  expect(screen.getAllByRole('button', { name: /^Copy .* path$/ })).toHaveLength(2)
})

test('shows each agent short id with the full id and a copy button', () => {
  // Condition: a Result Reviewer with a role-prefixed id.
  // Expected: its 8-hex suffix is shown, the full id is the tooltip, and it can be copied.
  const reviewer = agent('result_reviewer-a516681a', 'result_reviewer', '/sb/r')
  const state = {
    ...initialSessionState(),
    agents: { [reviewer.id]: reviewer },
    agentOrder: [reviewer.id],
  }
  render(<AgentsPanel state={state} dispatch={vi.fn()} selectedId={null} onSelect={vi.fn()} workdir="/w" />)
  expect(screen.getByText('a516681a')).toHaveAttribute('title', 'result_reviewer-a516681a')
  expect(screen.getByRole('button', { name: 'Copy agent id result_reviewer-a516681a' })).toBeInTheDocument()
})

test('shows each agent status mark label and context bar', () => {
  // Condition: a running main agent at 27.5k of a 32,768-token profile, and a
  // held paused worker with no usage reported yet.
  // Expected: "Running" with a near-full bar; "Held" with an unknown bar.
  const main = agent('m1', 'main', null)
  const worker = { ...agent('d1', 'information_digester', '/sb/d1', 'm1'), status: 'paused' as const, hold: true }
  const state = {
    ...initialSessionState(),
    agents: { m1: main, d1: worker },
    agentOrder: ['m1', 'd1'],
    contextUse: { m1: 27500 },
  }
  render(<AgentsPanel state={state} dispatch={vi.fn()} selectedId={null} onSelect={vi.fn()} workdir="/w" maxContext={32768} />)
  expect(screen.getByText('Running')).toBeInTheDocument()
  expect(screen.getByText('Held')).toBeInTheDocument()
  expect(screen.getByLabelText('Context: 27.5k / 32.8k tokens, 84%, near full')).toBeInTheDocument()
  expect(screen.getByLabelText('Context: no token usage reported')).toBeInTheDocument()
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
