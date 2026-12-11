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

function strip(over: Partial<Parameters<typeof TopBar>[0]> = {}) {
  const noop = vi.fn()
  return render(
    <TopBar
      session={session}
      profiles={[]}
      stream="open"
      theme="light"
      onToggleTheme={noop}
      onToggleSidebar={noop}
      onTogglePanel={noop}
      onUpdate={noop}
      {...over}
    />,
  )
}

test('shows a button per non-empty status group and reports which one was activated', () => {
  // Condition: one approval waiting, two running, three done, none paused or stopped;
  // the Agents view is filtered to done.
  // Expected: three count buttons, done pressed, empty groups hidden; clicking reports the group.
  const onCount = vi.fn()
  strip({ strip: { counts: { need: 1, running: 2, paused: 0, done: 3, stopped: 0 }, filter: 'done', onCount } })
  expect(screen.getByRole('button', { name: '1 needs you' })).toHaveClass('text-action')
  expect(screen.getByRole('button', { name: '2 running' })).toHaveAttribute('aria-pressed', 'false')
  expect(screen.getByRole('button', { name: '3 done' })).toHaveAttribute('aria-pressed', 'true')
  expect(screen.queryByRole('button', { name: /paused/ })).toBeNull()
  expect(screen.queryByRole('button', { name: /stopped/ })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '2 running' }))
  expect(onCount).toHaveBeenCalledWith('running')
})

test.each([
  ['open', 'Live'],
  ['connecting', 'Connecting…'],
  ['reconnecting', 'Reconnecting…'],
] as const)('stream %s reads "%s"', (stream, label) => {
  strip({ stream })
  expect(screen.getByRole('status')).toHaveTextContent(label)
})

test('says Offline while the browser has no network', () => {
  vi.stubGlobal('navigator', { onLine: false })
  strip({ stream: 'reconnecting' })
  expect(screen.getByRole('status')).toHaveTextContent('Offline')
})

test('warns that YOLO runs tools without asking', () => {
  strip({ session: { ...session, approval_mode: 'yolo' } })
  expect(screen.getByText('Tools run without asking')).toBeInTheDocument()
})
