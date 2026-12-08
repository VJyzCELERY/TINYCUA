import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import type { Session } from '../api/types'
import { TopBar } from './TopBar'

afterEach(() => vi.unstubAllGlobals())

const session: Session = {
  id: 's1',
  title: 'Fix bug',
  workdir: '/home/me/project',
  model_profile_id: null,
  approval_mode: 'ask',
  created_at: 0,
  updated_at: 0,
}

test('shows the session workdir with a copy button', () => {
  // Condition: a session is open and the user clicks copy.
  // Expected: the path is shown with its full value as a tooltip and copied.
  const writeText = vi.fn(() => Promise.resolve())
  vi.stubGlobal('navigator', { clipboard: { writeText } })
  const noop = vi.fn()
  render(
    <TopBar
      session={session}
      profiles={[]}
      stream="open"
      theme="light"
      onToggleTheme={noop}
      onToggleSidebar={noop}
      onTogglePanel={noop}
      onUpdate={noop}
    />,
  )
  expect(screen.getByText('/home/me/project')).toHaveAttribute('title', '/home/me/project')
  fireEvent.click(screen.getByRole('button', { name: 'Copy workdir path' }))
  expect(writeText).toHaveBeenCalledWith('/home/me/project')
})
