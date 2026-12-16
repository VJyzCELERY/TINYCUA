import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import type { AgentSummary, WorkerWork } from '../../api/types'
import { initialSessionState, type SessionState } from '../../state/session'
import { AgentLinks } from '../AgentRef'
import { TasksPanel } from './TasksPanel'

afterEach(() => {
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

const executor: AgentSummary = {
  id: 'e1',
  parent_id: 'd1',
  worker_id: 'd1',
  role: 'task_executor',
  status: 'done',
  hold: false,
  title: null,
  result: null,
  error: null,
  created_at: 0,
  ended_at: null,
  sandbox_dir: null,
}

const work: WorkerWork[] = [
  {
    worker_id: 'd1',
    title: 'Find the port',
    status: 'running',
    goal: 'objective: **find** the port',
    goal_version: 2,
    goal_summary: 'Find the port the app listens on.',
    tasks: [
      { id: 1, parent_id: null, title: 'Search config', description: '', status: 'in_progress', result: '' },
      { id: 2, parent_id: 1, title: 'Grep toml', description: 'look in app.toml', status: 'done', result: 'port is 8080' },
    ],
    facts: [{ id: 7, agent_run_id: 'e1', statement: 'Port is 8080', source: 'app.toml', created_at: 0 }],
  },
]

function stubWork(rows: WorkerWork[] = work) {
  const fetch = vi.fn(() => Promise.resolve(Response.json(rows)))
  vi.stubGlobal('fetch', fetch)
  return fetch
}

function state(): SessionState {
  return { ...initialSessionState(), agents: { e1: executor }, agentOrder: ['e1'] }
}

test('renders each worker goal, nested task tree and facts', async () => {
  // Condition: one worker with goal v2, a task with a done subtask, one fact.
  // Expected: the goal summary, nested tasks with status marks and result,
  // and the fact with its source and the agent that found it.
  const fetch = stubWork()
  render(<TasksPanel sessionId="s1" state={state()} selectedId={null} onSelect={vi.fn()} />)
  expect(await screen.findByText('Goal v2 — Find the port the app listens on.')).toBeInTheDocument()
  expect(fetch).toHaveBeenCalledWith('/api/sessions/s1/work', { method: 'GET' })
  const parent = screen.getByText('Search config').closest('li') as HTMLElement
  expect(within(parent).getByText('In progress')).toBeInTheDocument()
  expect(within(parent).getByText('#1')).toBeInTheDocument()
  expect(screen.getByRole('list', { name: 'Tasks' }).children).toHaveLength(1)
  const child = within(parent).getByText('Grep toml').closest('li') as HTMLElement
  expect(within(child).getByText('Done')).toBeInTheDocument()
  expect(within(child).getByText('port is 8080')).toBeInTheDocument()
  const fact = screen.getByText('Port is 8080').closest('li') as HTMLElement
  expect(within(fact).getByText(/app\.toml/)).toBeInTheDocument()
  expect(within(fact).getByText(/e1/)).toBeInTheDocument()
})

test('shows the goal summary collapsed and the full goal when expanded', async () => {
  // Condition: a worker with goal v2 and its summary.
  // Expected: the collapsed line reads "Goal v2 — <summary>"; the details
  // start closed and open on click, holding the full goal in its revision band.
  stubWork()
  render(<TasksPanel sessionId="s1" state={state()} selectedId={null} onSelect={vi.fn()} />)
  const line = await screen.findByText('Goal v2 — Find the port the app listens on.')
  const details = line.closest('details') as HTMLDetailsElement
  expect(details.open).toBe(false)
  fireEvent.click(line)
  expect(details.open).toBe(true)
  const band = within(details).getByRole('region', { name: /Goal, revision 2/ })
  expect(band).toHaveAttribute('data-revision', 'Pink')
  expect(band).toHaveTextContent('objective: **find** the port')
})

test('clicking a worker selects it for the trace', async () => {
  stubWork()
  const onSelect = vi.fn()
  render(<TasksPanel sessionId="s1" state={state()} selectedId={null} onSelect={onSelect} />)
  fireEvent.click(await screen.findByRole('button', { name: /Find the port/ }))
  expect(onSelect).toHaveBeenCalledWith('d1')
})

test('shows an empty state without workers', async () => {
  stubWork([])
  render(<TasksPanel sessionId="s1" state={state()} selectedId={null} onSelect={vi.fn()} />)
  expect(await screen.findByText('No workers yet.')).toBeInTheDocument()
})

test('refetches once, debounced, when the work version changes', async () => {
  // Condition: the panel loads, then workVersion bumps twice quickly.
  // Expected: one immediate load, then a single refetch after the debounce.
  vi.useFakeTimers()
  const fetch = stubWork()
  const { rerender } = render(<TasksPanel sessionId="s1" state={state()} selectedId={null} onSelect={vi.fn()} />)
  await act(() => vi.advanceTimersByTimeAsync(0))
  expect(fetch).toHaveBeenCalledTimes(1)
  rerender(<TasksPanel sessionId="s1" state={{ ...state(), workVersion: 1 }} selectedId={null} onSelect={vi.fn()} />)
  await act(() => vi.advanceTimersByTimeAsync(200))
  rerender(<TasksPanel sessionId="s1" state={{ ...state(), workVersion: 2 }} selectedId={null} onSelect={vi.fn()} />)
  await act(() => vi.advanceTimersByTimeAsync(400))
  expect(fetch).toHaveBeenCalledTimes(1)
  await act(() => vi.advanceTimersByTimeAsync(200))
  expect(fetch).toHaveBeenCalledTimes(2)
})

test('facts link to the recording agent and tasks to the agents that worked on them', async () => {
  // Condition: executor e1 recorded the fact and works on task 2 under worker d1.
  // Expected: the fact and task 2 each offer an e1 chip that selects that agent; task 1 has none.
  stubWork()
  const select = vi.fn()
  const st = { ...state(), agents: { e1: { ...executor, task_id: 2 } } }
  render(
    <AgentLinks agents={st.agents} select={select}>
      <TasksPanel sessionId="s1" state={st} selectedId={null} onSelect={vi.fn()} />
    </AgentLinks>,
  )
  const fact = (await screen.findByText('Port is 8080')).closest('li') as HTMLElement
  fireEvent.click(within(fact).getByRole('button', { name: /e1/ }))
  expect(select).toHaveBeenCalledWith('e1')
  const task2 = screen.getByText('Grep toml').closest('li') as HTMLElement
  expect(within(task2).getByRole('button', { name: /e1/ })).toBeInTheDocument()
  const task1Row = screen.getByText('Search config').closest('div') as HTMLElement
  expect(within(task1Row).queryByRole('button')).toBeNull()
})
