import { fireEvent, render, screen } from '@testing-library/react'
import { expect, test } from 'vitest'
import { GoalRevisions } from './GoalRevisions'

test('bands the goal in its revision colour and names the revision', () => {
  render(<GoalRevisions workerId="w-band" goal="Do it" version={2} />)
  expect(screen.getByRole('region', { name: /Goal/ })).toHaveAttribute('data-revision', 'Pink')
  expect(screen.getByText('Rev 2 · Pink')).toBeInTheDocument()
})

test('says changes are unavailable when the previous version was never seen', () => {
  render(<GoalRevisions workerId="w-missing" goal="Do it" version={3} />)
  expect(screen.getByText('Changes from v2 unavailable')).toBeInTheDocument()
  expect(screen.queryAllByLabelText('Changed line')).toHaveLength(0)
})

test('marks lines changed from the previous version seen in this page', () => {
  const { rerender } = render(<GoalRevisions workerId="w-live" goal={'Build\nUse React'} version={0} />)
  rerender(<GoalRevisions workerId="w-live" goal={'Build\nUse Vue'} version={1} />)
  const marked = screen.getAllByLabelText('Changed line')
  expect(marked).toHaveLength(1)
  expect(marked[0].closest('li')).toHaveTextContent('Use Vue')
})

test('uses the backend goal history when present and steps through versions', () => {
  const history = [
    { version: 0, goal: 'First', goal_summary: '', created_at: 1 },
    { version: 1, goal: 'Second', goal_summary: '', created_at: 2 },
  ]
  render(<GoalRevisions workerId="w-backend" goal="Second" version={1} history={history} />)
  const chips = screen.getByRole('group', { name: 'Goal versions' })
  expect(chips).toHaveTextContent('v0')
  fireEvent.click(screen.getByRole('button', { name: /v0 White/ }))
  expect(screen.getByText('Rev 0 · White')).toBeInTheDocument()
  expect(screen.getByText('First')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: /v0 White/ })).toHaveAttribute('aria-pressed', 'true')
})
