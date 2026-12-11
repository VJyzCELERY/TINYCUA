import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { initialSessionState } from '../../state/session'
import { RightPanel } from './RightPanel'

afterEach(() => vi.unstubAllGlobals())

test('a focus request opens the Trace tab', () => {
  // Condition: the panel shows Agents; then an agent chip requests focus on an agent.
  // Expected: the Trace tab becomes the selected tab.
  vi.stubGlobal('fetch', vi.fn(() => new Promise(() => {})))
  const props = { sessionId: 's1', state: initialSessionState(), dispatch: vi.fn(), workdir: '/w' }
  const { rerender } = render(<RightPanel {...props} />)
  expect(screen.getByRole('tab', { name: 'Agents' })).toHaveAttribute('aria-selected', 'true')

  rerender(<RightPanel {...props} focus={{ id: 'result_reviewer-a516681a', n: 1 }} />)

  expect(screen.getByRole('tab', { name: 'Trace' })).toHaveAttribute('aria-selected', 'true')
})

test('an Agents request selects the Agents tab', () => {
  // Condition: the panel shows Trace; then a call-strip count requests Agents.
  // Expected: the Agents tab becomes the selected tab.
  vi.stubGlobal('fetch', vi.fn(() => new Promise(() => {})))
  const props = { sessionId: 's1', state: initialSessionState(), dispatch: vi.fn(), workdir: '/w' }
  const { rerender } = render(<RightPanel {...props} />)
  fireEvent.click(screen.getByRole('tab', { name: 'Trace' }))
  expect(screen.getByRole('tab', { name: 'Trace' })).toHaveAttribute('aria-selected', 'true')

  rerender(<RightPanel {...props} agentsRequest={{ n: 1 }} filter="paused" />)

  expect(screen.getByRole('tab', { name: 'Agents' })).toHaveAttribute('aria-selected', 'true')
})
