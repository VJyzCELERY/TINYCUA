import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { api } from '../../api/client'
import type { AgentSummary } from '../../api/types'
import { WorkerRow } from './WorkerRow'

afterEach(() => vi.restoreAllMocks())

function worker(id: string, patch: Partial<AgentSummary> = {}): AgentSummary {
  return {
    id,
    parent_id: 'main-00000000',
    worker_id: null,
    role: 'information_digester',
    status: 'running',
    hold: false,
    title: `Worker ${id}`,
    result: null,
    error: null,
    created_at: 0,
    ended_at: null,
    sandbox_dir: null,
    ...patch,
  }
}

test('renders nothing without running, paused or held workers', () => {
  const { container } = render(<WorkerRow agents={[worker('w1', { status: 'done' })]} summaries={{}} mainBusy={false} onUpdated={vi.fn()} />)
  expect(container).toBeEmptyDOMElement()
})

test('shows each worker with its status, title and goal summary in script type', () => {
  render(
    <WorkerRow
      agents={[worker('information_digester-3fa1aaaa'), worker('information_digester-9c41bbbb', { status: 'paused' })]}
      summaries={{ 'information_digester-3fa1aaaa': 'Find the port' }}
      mainBusy
      onUpdated={vi.fn()}
    />,
  )
  const row = screen.getByRole('list', { name: 'Workers' })
  const items = within(row).getAllByRole('listitem')
  expect(items).toHaveLength(2)
  expect(items[0]).toHaveTextContent('3fa1aaaa')
  expect(within(items[0]).getByText('Find the port')).toHaveClass('font-script')
  expect(items[1]).toHaveTextContent('Paused for your message')
})

test('pauses a running worker and resumes a held one through control', async () => {
  const control = vi.spyOn(api, 'controlAgent').mockImplementation((id, action) =>
    Promise.resolve(worker(id, { status: action === 'pause' ? 'paused' : 'running', hold: action === 'pause' })),
  )
  const onUpdated = vi.fn()
  render(<WorkerRow agents={[worker('w1'), worker('w2', { status: 'paused', hold: true })]} summaries={{}} mainBusy={false} onUpdated={onUpdated} />)
  fireEvent.click(screen.getByRole('button', { name: 'Pause Worker w1' }))
  fireEvent.click(screen.getByRole('button', { name: 'Resume Worker w2' }))
  expect(control).toHaveBeenCalledWith('w1', 'pause', undefined)
  expect(control).toHaveBeenCalledWith('w2', 'resume', undefined)
  await waitFor(() => expect(onUpdated).toHaveBeenCalledTimes(2))
})

test('a 409 from control shows the reason on the row', async () => {
  const { ApiError } = await import('../../api/client')
  vi.spyOn(api, 'controlAgent').mockRejectedValue(new ApiError(409, 'conflict', 'Agent already ended'))
  render(<WorkerRow agents={[worker('w1')]} summaries={{}} mainBusy={false} onUpdated={vi.fn()} />)
  fireEvent.click(screen.getByRole('button', { name: 'Pause Worker w1' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('Agent already ended')
})
