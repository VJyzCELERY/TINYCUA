import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import type { AgentSummary } from '../../api/types'
import { initialSessionState } from '../../state/session'
import { AgentsPanel } from './AgentsPanel'

afterEach(() => vi.unstubAllGlobals())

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

function sessionWith(agents: AgentSummary[]) {
  return {
    ...initialSessionState(),
    agents: Object.fromEntries(agents.map((a) => [a.id, a])),
    agentOrder: agents.map((a) => a.id),
  }
}

const crew = () => [
  agent('m1', 'main', null),
  { ...agent('d1', 'information_digester', '/sb/d1', 'm1'), status: 'paused' as const, hold: true },
  { ...agent('e1', 'task_executor', null, 'd1'), status: 'done' as const },
]

test('lays agents out as a table with agent, status and context columns', () => {
  render(<AgentsPanel state={sessionWith(crew())} dispatch={vi.fn()} selectedId={null} onSelect={vi.fn()} workdir="/w" />)
  expect(screen.getByRole('table')).toBeInTheDocument()
  expect(screen.getAllByRole('columnheader').map((h) => h.textContent)).toEqual(['Agent', 'Status', 'Context', 'Task', 'Actions'])
  expect(screen.getAllByRole('row')).toHaveLength(4)
})

test('ended agents recede', () => {
  // Condition: a done Task Executor beside a running main agent.
  // Expected: only the done row uses the muted text colour.
  render(<AgentsPanel state={sessionWith(crew())} dispatch={vi.fn()} selectedId={null} onSelect={vi.fn()} workdir="/w" />)
  expect(screen.getByText('task_executor').closest('tr')).toHaveClass('text-muted')
  expect(screen.getByText('main').closest('tr')).not.toHaveClass('text-muted')
})

test('a status filter lists matching agents and can be cleared', () => {
  // Condition: filter set to paused.
  // Expected: only the held worker is listed, unindented, and Clear filter reports back.
  const onClearFilter = vi.fn()
  render(
    <AgentsPanel state={sessionWith(crew())} dispatch={vi.fn()} selectedId={null} onSelect={vi.fn()} workdir="/w" filter="paused" onClearFilter={onClearFilter} />,
  )
  expect(screen.getAllByRole('row')).toHaveLength(2)
  expect(screen.getByText('information_digester')).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Clear filter' }))
  expect(onClearFilter).toHaveBeenCalled()
})

test('a filter with no match says so', () => {
  render(
    <AgentsPanel state={sessionWith(crew())} dispatch={vi.fn()} selectedId={null} onSelect={vi.fn()} workdir="/w" filter="need" onClearFilter={vi.fn()} />,
  )
  expect(screen.getByText('No agents with this status.')).toBeInTheDocument()
})

test.each([
  ['use the env var', { action: 'resume', message: 'use the env var' }],
  ['   ', { action: 'resume' }],
])('resume with message %j sends %j', async (typed, body) => {
  // Condition: a held worker; the user opens Resume, types a message (or only spaces) and confirms.
  // Expected: the control request carries the trimmed message, or none when empty.
  const row = { ...crew()[1], status: 'running', hold: false }
  const fetchMock = vi.fn(() => Promise.resolve(Response.json(row)))
  vi.stubGlobal('fetch', fetchMock)
  const dispatch = vi.fn()
  render(<AgentsPanel state={sessionWith(crew())} dispatch={dispatch} selectedId={null} onSelect={vi.fn()} workdir="/w" />)
  fireEvent.click(screen.getByRole('button', { name: 'Resume information_digester' }))
  fireEvent.change(screen.getByRole('textbox', { name: 'Message to information_digester (optional)' }), { target: { value: typed } })
  fireEvent.click(screen.getByRole('button', { name: 'Resume' }))
  await waitFor(() => expect(dispatch).toHaveBeenCalledWith({ type: 'agents', agents: [row] }))
  expect(fetchMock).toHaveBeenCalledWith('/api/agents/d1/control', expect.objectContaining({ body: JSON.stringify(body) }))
  expect(screen.queryByRole('textbox')).toBeNull()
})

test('an interrupted subagent offers Resume worker, which resumes its worker', async () => {
  const fetchMock = vi.fn(() => Promise.resolve(Response.json({ ...agent('information_digester-aaaa1111', 'information_digester', null), status: 'running' })))
  vi.stubGlobal('fetch', fetchMock)
  const executor = { ...agent('task_executor-bbbb2222', 'task_executor', '/sb'), status: 'interrupted' as const, worker_id: 'information_digester-aaaa1111' }
  const state = { ...initialSessionState(), agents: { [executor.id]: executor }, agentOrder: [executor.id] }
  render(<AgentsPanel state={state} dispatch={vi.fn()} selectedId={null} onSelect={vi.fn()} workdir="/w" />)
  fireEvent.click(screen.getByRole('button', { name: 'Resume worker aaaa1111' }))
  await waitFor(() => expect(fetchMock).toHaveBeenCalledWith('/api/agents/information_digester-aaaa1111/control', expect.objectContaining({ body: '{"action":"resume"}' })))
})

test('a worker paused by the main turn reads "Paused for your message"', () => {
  const main = agent('m1', 'main', null)
  const worker = { ...agent('d1', 'information_digester', '/sb', 'm1'), status: 'paused' as const }
  const state = { ...initialSessionState(), mainId: 'm1', agents: { m1: main, d1: worker }, agentOrder: ['m1', 'd1'] }
  render(<AgentsPanel state={state} dispatch={vi.fn()} selectedId={null} onSelect={vi.fn()} workdir="/w" />)
  expect(screen.getByText('Paused for your message')).toBeInTheDocument()
})

test('uses the backend context size and window when the agent carries them', () => {
  const a = { ...agent('m1', 'main', null), context_tokens: 9000, max_context: 10000 }
  const state = { ...initialSessionState(), agents: { m1: a }, agentOrder: ['m1'], contextUse: { m1: 100 } }
  render(<AgentsPanel state={state} dispatch={vi.fn()} selectedId={null} onSelect={vi.fn()} workdir="/w" maxContext={50000} />)
  expect(screen.getByLabelText(/Context: 9k \/ 10k tokens, 90%, near full/)).toBeInTheDocument()
})

test('resume with a message records a steering message', async () => {
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(Response.json(agent('d1', 'information_digester', '/sb')))))
  const worker = { ...agent('d1', 'information_digester', '/sb'), status: 'paused' as const, hold: true }
  const state = { ...initialSessionState(), agents: { d1: worker }, agentOrder: ['d1'] }
  const dispatch = vi.fn()
  render(<AgentsPanel state={state} dispatch={dispatch} selectedId={null} onSelect={vi.fn()} workdir="/w" />)
  fireEvent.click(screen.getByRole('button', { name: 'Resume information_digester' }))
  fireEvent.change(screen.getByRole('textbox', { name: /Message to information_digester/ }), { target: { value: 'use port 80' } })
  fireEvent.click(screen.getAllByRole('button', { name: 'Resume' }).at(-1)!)
  await waitFor(() => expect(dispatch).toHaveBeenCalledWith({ type: 'steer-sent', agentId: 'd1', text: 'use port 80' }))
})
