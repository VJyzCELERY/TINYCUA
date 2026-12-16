import { fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import type { AgentSummary, TraceMessage } from '../../api/types'
import { initialSessionState, type SessionState } from '../../state/session'
import { TracePanel } from './TracePanel'

afterEach(() => vi.unstubAllGlobals())

const worker: AgentSummary = {
  id: 'w1',
  parent_id: 'm1',
  worker_id: 'k1',
  role: 'task_executor',
  status: 'done',
  hold: false,
  title: 'fix it',
  result: null,
  error: null,
  created_at: 0,
  ended_at: null,
  sandbox_dir: '/sb/w1',
}

const messages: TraceMessage[] = [
  { seq: 0, role: 'system', content: 'secret system prompt' },
  { seq: 1, role: 'user', content: 'do the task' },
  {
    seq: 2,
    role: 'assistant',
    content: 'Made a **change**',
    tool_calls: [{ id: 'c1', function: { name: 'edit_file', arguments: '{"path":"a.py"}' } }],
  },
  { seq: 3, role: 'tool', tool_call_id: 'c1', content: 'edited' },
]

function stateWith(extra: Partial<SessionState> = {}): SessionState {
  return { ...initialSessionState(), agents: { w1: worker }, agentOrder: ['w1'], ...extra }
}

function stubMessages() {
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(Response.json(messages))))
}

test('renders a subagent trace with the chat components, not raw JSON', async () => {
  // Condition: the selected task_executor has markdown text and a finished tool call.
  // Expected: markdown is rendered, the tool call is a collapsed <details>, the
  // system prompt and raw call syntax are hidden; its sandbox dir is shown.
  stubMessages()
  render(<TracePanel sessionId="s1" state={stateWith()} dispatch={vi.fn()} agentId="w1" workdir="/w" />)
  expect((await screen.findByText('change')).tagName).toBe('STRONG')
  const tool = screen.getByText('edit_file').closest('details')
  expect(tool).not.toBeNull()
  expect(tool).not.toHaveAttribute('open')
  expect(screen.queryByText('secret system prompt')).toBeNull()
  expect(screen.queryByText(/edit_file\(/)).toBeNull()
  expect(screen.getByText('/sb/w1')).toBeInTheDocument()
  expect(screen.getByText(/sandbox/)).toBeInTheDocument()
})

test('the steps view shows every persisted message', async () => {
  stubMessages()
  render(<TracePanel sessionId="s1" state={stateWith()} dispatch={vi.fn()} agentId="w1" workdir="/w" />)
  await screen.findByText('change')
  fireEvent.click(screen.getByRole('radio', { name: 'Steps' }))
  expect(screen.getByText('secret system prompt')).toBeInTheDocument()
  expect(screen.getByText(/edit_file\(/)).toBeInTheDocument()
})

test('streams the selected subagent live output', async () => {
  // Condition: the running task_executor has streamed text and a running tool call.
  // Expected: both render with the chat components while the run is live.
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(Response.json([]))))
  const state = stateWith({
    agents: { w1: { ...worker, status: 'running' } },
    live: {
      w1: [
        { kind: 'text', content: 'Working *now*', reasoning: '' },
        { kind: 'tool', id: 'c2', name: 'bash', arguments: { command: 'ls' } },
      ],
    },
  })
  render(<TracePanel sessionId="s1" state={state} dispatch={vi.fn()} agentId="w1" workdir="/w" />)
  expect((await screen.findByText('now')).tagName).toBe('EM')
  expect(screen.getByText('running…')).toBeInTheDocument()
})

test('steps filter by kind and tool, and search steps through matches', async () => {
  // Condition: the user opens Steps, keeps only tool results, then searches "a.py" across all kinds.
  // Expected: only the tool result shows; search finds 1 of 1 match and marks that step.
  stubMessages()
  render(<TracePanel sessionId="s1" state={stateWith()} dispatch={vi.fn()} agentId="w1" workdir="/w" />)
  await screen.findByText('change')
  fireEvent.click(screen.getByRole('radio', { name: 'Steps' }))
  const kinds = screen.getByRole('group', { name: 'Message kinds' })
  for (const name of ['User', 'Assistant', 'Reasoning', 'Tool call', 'System']) fireEvent.click(within(kinds).getByRole('checkbox', { name }))
  const list = screen.getByRole('list', { name: 'Steps' })
  expect(within(list).getAllByRole('listitem')).toHaveLength(1)
  expect(within(list).getByText('edited')).toBeInTheDocument()
  fireEvent.click(within(kinds).getByRole('checkbox', { name: 'Tool call' }))
  fireEvent.change(screen.getByRole('combobox', { name: 'Tool' }), { target: { value: 'edit_file' } })
  expect(within(list).getAllByRole('listitem')).toHaveLength(2)
  fireEvent.change(screen.getByRole('searchbox', { name: 'Search steps' }), { target: { value: 'a.py' } })
  expect(screen.getByText('1 of 1')).toBeInTheDocument()
  expect(within(list).getAllByRole('listitem')[0]).toHaveAttribute('aria-current', 'true')
})

test('shows session totals and per-step tokens', async () => {
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(Response.json(messages.map((m) => (m.seq === 2 ? { ...m, tokens_in: 1200, tokens_out: 34 } : m))))))
  render(<TracePanel sessionId="s1" state={stateWith()} dispatch={vi.fn()} agentId="w1" workdir="/w" />)
  expect(screen.getByLabelText('Session totals')).toBeInTheDocument()
  await screen.findByText('change')
  fireEvent.click(screen.getByRole('radio', { name: 'Steps' }))
  expect(screen.getByText(/in 1.2k · out 34 · total 1.2k/)).toBeInTheDocument()
})
