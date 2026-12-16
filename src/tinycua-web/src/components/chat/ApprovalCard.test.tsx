import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { ApprovalCard } from './ApprovalCard'

afterEach(() => vi.unstubAllGlobals())

const approval = { id: 'a1', agentId: 'e1', tool: 'bash', args: { command: 'rm x' }, status: 'pending' }

test.each([
  ['Approve', true],
  ['Deny', false],
])('%s posts the decision and reports it', async (label, approve) => {
  const fetchMock = vi.fn(() => Promise.resolve(Response.json({ id: 'a1', status: 'x' })))
  vi.stubGlobal('fetch', fetchMock)
  const onDecided = vi.fn()
  render(<ApprovalCard approval={approval} agentLabel="task_executor" onDecided={onDecided} />)
  expect(screen.getByText(/rm x/)).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: label }))
  await waitFor(() => expect(onDecided).toHaveBeenCalledWith('a1', approve))
  expect(fetchMock).toHaveBeenCalledWith('/api/approvals/a1/decide', expect.objectContaining({
    body: JSON.stringify({ approve }),
  }))
})

test('shows the server error when the decision fails', async () => {
  vi.stubGlobal('fetch', vi.fn(() =>
    Promise.resolve(Response.json({ error: { code: 'not_found', message: 'Already decided' } }, { status: 404 })),
  ))
  const onDecided = vi.fn()
  render(<ApprovalCard approval={approval} agentLabel="task_executor" onDecided={onDecided} />)
  fireEvent.click(screen.getByRole('button', { name: 'Approve' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('Already decided')
  expect(onDecided).not.toHaveBeenCalled()
})

test('decided approvals show their status without buttons', () => {
  render(<ApprovalCard approval={{ ...approval, id: 'a-elsewhere', status: 'denied' }} agentLabel="task_executor" onDecided={vi.fn()} />)
  expect(screen.queryByRole('button', { name: 'Approve' })).toBeNull()
  expect(screen.getByText('Denied')).toBeInTheDocument()
})

const executor = {
  id: 'e1',
  parent_id: 'w1',
  worker_id: 'w1',
  role: 'task_executor',
  status: 'awaiting_approval' as const,
  hold: false,
  title: null,
  result: null,
  error: null,
  created_at: 0,
  ended_at: null,
  sandbox_dir: null,
  task_id: 4,
}

test('says the call runs outside the sandbox and names the agent task', () => {
  render(<ApprovalCard approval={approval} agentLabel="task_executor" agent={executor} onDecided={vi.fn()} />)
  expect(screen.getByText('Needs you · bash')).toBeInTheDocument()
  expect(screen.getByText(/task #4/)).toBeInTheDocument()
  expect(screen.getByText('Runs outside the sandbox, in the session workdir.')).toBeInTheDocument()
})

test('a decision made here reads "by you"; one made elsewhere does not', async () => {
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(Response.json({ id: 'a-local', status: 'approved' }))))
  const { rerender } = render(<ApprovalCard approval={{ ...approval, id: 'a-local' }} agentLabel="x" onDecided={vi.fn()} />)
  fireEvent.click(screen.getByRole('button', { name: 'Approve' }))
  await waitFor(() => expect(fetch).toHaveBeenCalled())
  rerender(<ApprovalCard approval={{ ...approval, id: 'a-local', status: 'approved' }} agentLabel="x" onDecided={vi.fn()} />)
  expect(await screen.findByText('Approved by you')).toBeInTheDocument()
  rerender(<ApprovalCard approval={{ ...approval, id: 'a-remote', status: 'approved' }} agentLabel="x" onDecided={vi.fn()} />)
  expect(screen.getByText('Approved')).toBeInTheDocument()
})

test('a deny reason is sent to the live agent as a steering message after the denial', async () => {
  const fetchMock = vi.fn((url: string, _init?: RequestInit) =>
    Promise.resolve(Response.json(url.includes('decide') ? { id: 'a1', status: 'denied' } : { ...executor, status: 'running' })),
  )
  vi.stubGlobal('fetch', fetchMock)
  const onSteerSent = vi.fn()
  render(<ApprovalCard approval={approval} agentLabel="task_executor" agent={executor} onDecided={vi.fn()} onSteerSent={onSteerSent} />)
  fireEvent.change(screen.getByRole('textbox', { name: 'Reason for denying (optional)' }), { target: { value: 'use trash instead' } })
  fireEvent.click(screen.getByRole('button', { name: 'Deny' }))
  await waitFor(() => expect(onSteerSent).toHaveBeenCalledWith('e1', 'The user denied your bash call. Reason: use trash instead'))
  expect(fetchMock.mock.calls.map((c) => c[0])).toEqual(['/api/approvals/a1/decide', '/api/agents/e1/control'])
  expect(fetchMock.mock.calls[1][1]).toEqual(expect.objectContaining({
    body: JSON.stringify({ action: 'resume', message: 'The user denied your bash call. Reason: use trash instead' }),
  }))
})

test('a deny reason for an agent that ended becomes a draft for the main agent', async () => {
  const fetchMock = vi.fn((url: string) =>
    Promise.resolve(
      url.includes('decide')
        ? Response.json({ id: 'a1', status: 'denied' })
        : Response.json({ error: { code: 'conflict', message: 'agent ended' } }, { status: 409 }),
    ),
  )
  vi.stubGlobal('fetch', fetchMock)
  const onPrefill = vi.fn()
  render(<ApprovalCard approval={approval} agentLabel="task_executor" agent={executor} onDecided={vi.fn()} onPrefill={onPrefill} />)
  fireEvent.change(screen.getByRole('textbox', { name: 'Reason for denying (optional)' }), { target: { value: 'no' } })
  fireEvent.click(screen.getByRole('button', { name: 'Deny' }))
  await waitFor(() => expect(onPrefill).toHaveBeenCalledWith('The user denied your bash call. Reason: no'))
})

test('notes that a reason releases a held agent', () => {
  render(<ApprovalCard approval={approval} agentLabel="task_executor" agent={{ ...executor, hold: true }} onDecided={vi.fn()} />)
  expect(screen.getByText('Sending a reason also releases the hold.')).toBeInTheDocument()
})
