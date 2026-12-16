import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { ApprovalsList } from './ApprovalsList'

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

const approvals = [
  { id: 'x1', agentId: 'task_executor-0000e1e1', tool: 'bash', args: { command: 'ls' }, status: 'pending' },
  { id: 'x2', agentId: 'task_executor-0000e2e2', tool: 'write', args: { path: 'a' }, status: 'pending' },
  { id: 'x3', agentId: 'task_executor-0000e1e1', tool: 'edit', args: { path: 'b' }, status: 'pending' },
]

test('lists pending approvals oldest first', () => {
  render(<ApprovalsList approvals={approvals} agents={{}} onDecided={vi.fn()} onClose={vi.fn()} />)
  const cards = screen.getAllByRole('region', { name: /Approval for/ })
  expect(cards.map((c) => c.getAttribute('aria-label'))).toEqual(['Approval for bash', 'Approval for write', 'Approval for edit'])
})

test('approve all from one agent confirms the count and tools first', async () => {
  const fetchMock = vi.fn(() => Promise.resolve(Response.json({ status: 'approved' })))
  vi.stubGlobal('fetch', fetchMock)
  const onDecided = vi.fn()
  render(<ApprovalsList approvals={approvals} agents={{}} onDecided={onDecided} onClose={vi.fn()} />)
  fireEvent.click(screen.getByRole('button', { name: 'Approve all 2 from task_executor 0000e1e1' }))
  const dialog = screen.getByRole('alertdialog', { name: 'Approve 2 calls from task_executor 0000e1e1?' })
  expect(dialog).toHaveTextContent('Tools: bash, edit.')
  expect(fetchMock).not.toHaveBeenCalled()
  fireEvent.click(within(dialog).getByRole('button', { name: 'Approve 2' }))
  await waitFor(() => expect(onDecided).toHaveBeenCalledTimes(2))
  expect(fetchMock.mock.calls.map((c) => (c as unknown[])[0])).toEqual(['/api/approvals/x1/decide', '/api/approvals/x3/decide'])
})
