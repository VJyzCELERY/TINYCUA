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

function strip(over: Partial<Parameters<typeof TopBar>[0]> = {}) {
  const noop = vi.fn()
  return render(
    <TopBar
      session={session}
      stream="open"
      onToggleSidebar={noop}
      onTogglePanel={noop}
      {...over}
    />,
  )
}

test('shows the session workdir with a copy button', () => {
  // Condition: a session is open and the user clicks copy.
  // Expected: the path is shown with its full value as a tooltip and copied.
  const writeText = vi.fn(() => Promise.resolve())
  vi.stubGlobal('navigator', { clipboard: { writeText } })
  strip()
  expect(screen.getByText('/home/me/project')).toHaveAttribute('title', '/home/me/project')
  fireEvent.click(screen.getByRole('button', { name: 'Copy workdir path' }))
  expect(writeText).toHaveBeenCalledWith('/home/me/project')
})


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
  ['open', 'Online'],
  ['connecting', 'Connecting…'],
  ['reconnecting', 'Reconnecting…'],
] as const)('stream %s reads "%s"', (stream, label) => {
  strip({ stream })
  expect(screen.getByRole('status')).toHaveTextContent(label)
})

test('Online is shown in the status green', () => {
  strip({ stream: 'open' })
  expect(screen.getByRole('status')).toHaveClass('text-online')
})

test('says Offline while the browser has no network', () => {
  vi.stubGlobal('navigator', { onLine: false })
  strip({ stream: 'reconnecting' })
  expect(screen.getByRole('status')).toHaveTextContent('Offline')
})

test('shows neither the model name nor the approval mode', () => {
  // Condition: a YOLO session; both now live beside the model switch in the message box.
  // Expected: the header carries no model label and no Ask/YOLO control.
  strip({ session: { ...session, approval_mode: 'yolo' } })
  expect(screen.queryByText(/without asking/)).toBeNull()
  expect(screen.queryByRole('button', { name: /Approval mode/ })).toBeNull()
  expect(screen.queryByText('No model profile')).toBeNull()
})

test('offers Resume all for interrupted workers', () => {
  const onResumeInterrupted = vi.fn()
  strip({ interrupted: ['information_digester-aaaa1111', 'information_digester-bbbb2222'], onResumeInterrupted })
  expect(screen.getByText('2 workers interrupted')).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Resume all' }))
  expect(onResumeInterrupted).toHaveBeenCalled()
})

test('the panel toggle carries the needs-you count when the panel is hidden', () => {
  strip({ panelOpen: false, strip: { counts: { need: 2, running: 0, paused: 0, done: 0, stopped: 0 }, filter: null, onCount: vi.fn() } })
  expect(screen.getByRole('button', { name: 'Show side panel (2 need you)' })).toBeInTheDocument()
})

test('has no model picker, approval-mode toggle or theme button', () => {
  strip()
  expect(screen.queryByRole('combobox')).toBeNull()
  expect(screen.queryByRole('group', { name: 'Approval mode' })).toBeNull()
  expect(screen.queryByRole('button', { name: /theme/ })).toBeNull()
})

test('shows the sidebar toggle only when the rail is hidden', () => {
  // Condition: by default the rail carries its own toggle; on a narrow screen it is hidden.
  // Expected: no toggle by default; with sidebarToggle an Open sidebar button that reports itself closed.
  const onToggleSidebar = vi.fn()
  const { rerender } = strip({ onToggleSidebar })
  expect(screen.queryByRole('button', { name: 'Open sidebar' })).toBeNull()
  rerender(<TopBar session={session} stream="open" onToggleSidebar={onToggleSidebar} onTogglePanel={vi.fn()} sidebarToggle />)
  const toggle = screen.getByRole('button', { name: 'Open sidebar' })
  expect(toggle).toHaveAttribute('aria-expanded', 'false')
  fireEvent.click(toggle)
  expect(onToggleSidebar).toHaveBeenCalled()
})
