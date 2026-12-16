import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { api, ApiError } from '../../api/client'
import type { AgentSummary } from '../../api/types'
import { initialSessionState, type SessionState } from '../../state/session'
import { ScreenPanel } from './ScreenPanel'

function agent(id: string, role: string): AgentSummary {
  return {
    id,
    parent_id: null,
    worker_id: null,
    role,
    status: 'running',
    hold: false,
    title: null,
    result: null,
    error: null,
    created_at: 0,
    ended_at: null,
    sandbox_dir: null,
  }
}

afterEach(() => vi.restoreAllMocks())

function stateWithFrames(): SessionState {
  const state = initialSessionState()
  return {
    ...state,
    agents: {
      'task_executor-11111111': agent('task_executor-11111111', 'task_executor'),
      'result_reviewer-22222222': agent('result_reviewer-22222222', 'result_reviewer'),
    },
    frames: { 'task_executor-11111111': 'frm-1', 'result_reviewer-22222222': 'frm-2' },
    frameAgent: 'result_reviewer-22222222',
    frameHistory: {
      'task_executor-11111111': [{ id: 'frm-1', at: 1_700_000_000, seq: 3 }],
      'result_reviewer-22222222': [
        { id: 'frm-0', at: 1_700_000_000, seq: 2 },
        { id: 'frm-2', at: 1_700_000_060, seq: 5 },
      ],
    },
  }
}

test('shows the latest screen by default and switches agents with the picker', () => {
  // Condition: two agents have screens; the reviewer captured last.
  // Expected: the reviewer's frame shows; choosing the executor shows its frame.
  render(<ScreenPanel sessionId="s1" state={stateWithFrames()} />)
  const img = () => screen.getByRole('img', { name: /virtual display/i })
  expect(img().getAttribute('src')).toBe('/api/frames/frm-2.png')

  const picker = screen.getByRole('combobox', { name: /screen of/i })
  expect(screen.getByRole('option', { name: /task_executor 11111111/ })).toBeTruthy()
  fireEvent.change(picker, { target: { value: 'task_executor-11111111' } })

  expect(img().getAttribute('src')).toBe('/api/frames/frm-1.png')
})

test('without frames in this page it asks the server for the session latest', () => {
  // Condition: page just loaded, no frame events yet.
  // Expected: the image source is the session screen URL; no picker.
  render(<ScreenPanel sessionId="s1" state={initialSessionState()} />)
  expect(screen.getByRole('img').getAttribute('src')).toMatch(/\/api\/sessions\/s1\/screen\.png/)
  expect(screen.queryByRole('combobox')).toBeNull()
})

test('filmstrip picks an earlier frame, shows a pruned slot and follows latest again', async () => {
  // Condition: older server (no frame list); the reviewer has two frames.
  // Expected: two frame buttons; choosing the first shows it with its capture time and no
  // step link; a 404 marks that slot as pruned; "Latest" follows the newest frame again.
  vi.spyOn(api, 'sessionFrames').mockRejectedValue(new ApiError(404, 'http_error', 'missing'))
  render(<ScreenPanel sessionId="s1" state={stateWithFrames()} />)
  const strip = screen.getByRole('list', { name: 'Frame timeline' })
  const frames = within(strip).getAllByRole('button')
  expect(frames).toHaveLength(2)
  fireEvent.click(frames[0])
  const img = screen.getByRole('img', { name: /virtual display/i })
  expect(img.getAttribute('src')).toBe('/api/frames/frm-0.png')
  expect(screen.getByText(/Captured/)).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /Show step/ })).toBeNull()
  fireEvent.error(img)
  expect(screen.getByText(/This frame was pruned/)).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Latest' }))
  expect(screen.getByRole('img', { name: /virtual display/i }).getAttribute('src')).toBe('/api/frames/frm-2.png')
})

test('uses the backend frame list when the server has one, with a step link', async () => {
  // Condition: the server lists a frame captured by a recorded step.
  // Expected: the frame appears in the filmstrip and offers "Show step in Trace".
  vi.spyOn(api, 'sessionFrames').mockResolvedValue([
    { frame_id: 'frm-9', agent_run_id: 'result_reviewer-22222222', width: 10, height: 10, created_at: 1_700_000_100, event_seq: 9, message_seq: 4 },
  ] as never)
  render(<ScreenPanel sessionId="s1" state={stateWithFrames()} />)
  const strip = screen.getByRole('list', { name: 'Frame timeline' })
  await waitFor(() => expect(within(strip).getAllByRole('button')).toHaveLength(3))
  fireEvent.click(within(strip).getAllByRole('button')[2])
  expect(screen.getByRole('button', { name: 'Show step in Trace' })).toBeInTheDocument()
})
