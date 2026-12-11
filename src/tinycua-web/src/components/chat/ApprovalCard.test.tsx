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
  render(<ApprovalCard approval={{ ...approval, status: 'denied' }} agentLabel="task_executor" onDecided={vi.fn()} />)
  expect(screen.queryByRole('button', { name: 'Approve' })).toBeNull()
  expect(screen.getByText('Denied')).toBeInTheDocument()
})
