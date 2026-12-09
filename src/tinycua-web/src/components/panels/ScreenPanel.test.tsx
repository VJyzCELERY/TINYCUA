import { fireEvent, render, screen } from '@testing-library/react'
import { expect, test } from 'vitest'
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
