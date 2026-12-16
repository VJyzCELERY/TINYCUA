import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import type { Session } from '../../api/types'
import { SessionRail } from './SessionRail'

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  localStorage.clear()
})

const now = Date.now() / 1000
const sessions: Session[] = [
  { id: 's1', title: 'Login bug', workdir: '/w', model_profile_id: null, approval_mode: 'ask', created_at: now, updated_at: now },
  { id: 's2', title: 'Docs pass', workdir: '/w', model_profile_id: null, approval_mode: 'ask', created_at: now - 60, updated_at: now - 60 },
]

function rail(over: Partial<Parameters<typeof SessionRail>[0]> = {}) {
  const props = {
    sessions,
    selectedId: null,
    status: { s1: { pending: 2, live: 1 }, s2: { pending: 0, live: 0 } },
    onSelect: vi.fn(),
    onNew: vi.fn(),
    onSettings: vi.fn(),
    onRenamed: vi.fn(),
    onDeleted: vi.fn(),
    onToggle: vi.fn(),
    collapsed: false,
    ...over,
  }
  render(<SessionRail {...props} />)
  return props
}

test('groups sessions by day and shows pending counts as text', () => {
  rail()
  expect(screen.getByText('Today')).toBeInTheDocument()
  expect(screen.getByText('2 pending')).toBeInTheDocument()
})

test('a running session shows a pulsing dot and a finished one a still dot', () => {
  rail({ status: { s1: { pending: 0, live: 1 }, s2: { pending: 0, live: 0, finished: true } } })
  const running = screen.getByRole('button', { name: 'Login bug, running' })
  expect(running.querySelector('[data-dot="running"]')).not.toBeNull()
  const done = screen.getByRole('button', { name: 'Docs pass, finished' })
  expect(done.querySelector('[data-dot="finished"]')).not.toBeNull()
})

test('the Needs you filter keeps only sessions with a pending approval', () => {
  rail()
  fireEvent.click(screen.getByRole('button', { name: 'Filter sessions' }))
  fireEvent.click(screen.getByRole('menuitemradio', { name: 'Needs you' }))
  expect(screen.getByText('Login bug')).toBeInTheDocument()
  expect(screen.queryByText('Docs pass')).toBeNull()
  expect(localStorage.getItem('tinycua-rail-filter')).toBe('need')
})

test('the Running filter keeps only sessions with an active agent', () => {
  rail({ status: { s1: { pending: 0, live: 1 }, s2: { pending: 0, live: 0 } } })
  fireEvent.click(screen.getByRole('button', { name: 'Filter sessions' }))
  fireEvent.click(screen.getByRole('menuitemradio', { name: 'Running' }))
  expect(screen.getByText('Login bug')).toBeInTheDocument()
  expect(screen.queryByText('Docs pass')).toBeNull()
  expect(localStorage.getItem('tinycua-rail-filter')).toBe('live')
})

test('the session menu renames inline with R', async () => {
  const fetchMock = vi.fn(() => Promise.resolve(Response.json({ ...sessions[1], title: 'Docs v2' })))
  vi.stubGlobal('fetch', fetchMock)
  const props = rail()
  fireEvent.click(screen.getByRole('button', { name: 'Session menu for Docs pass' }))
  const menu = screen.getByRole('menu', { name: 'Docs pass' })
  fireEvent.keyDown(menu, { key: 'r' })
  const field = screen.getByRole('textbox', { name: 'Session title' })
  fireEvent.change(field, { target: { value: 'Docs v2' } })
  fireEvent.keyDown(field, { key: 'Enter' })
  await waitFor(() => expect(props.onRenamed).toHaveBeenCalledWith(expect.objectContaining({ title: 'Docs v2' })))
  expect(fetchMock).toHaveBeenCalledWith('/api/sessions/s2', expect.objectContaining({ method: 'PATCH', body: '{"title":"Docs v2"}' }))
})

test('an empty title is refused inline', () => {
  rail()
  fireEvent.click(screen.getByRole('button', { name: 'Session menu for Docs pass' }))
  fireEvent.click(screen.getByRole('menuitem', { name: /Rename/ }))
  const field = screen.getByRole('textbox', { name: 'Session title' })
  fireEvent.change(field, { target: { value: ' ' } })
  fireEvent.keyDown(field, { key: 'Enter' })
  expect(screen.getByRole('alert')).toHaveTextContent('Title cannot be empty')
})

test('delete asks for confirmation that names the session', async () => {
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(new Response(null, { status: 204 }))))
  const props = rail()
  fireEvent.contextMenu(screen.getByRole('button', { name: /^Docs pass/ }))
  fireEvent.click(within(screen.getByRole('menu')).getByRole('menuitem', { name: /Delete/ }))
  const dialog = screen.getByRole('dialog', { name: 'Delete "Docs pass"?' })
  expect(dialog).toHaveTextContent("Its agents stop and its history is removed. This can't be undone. The workdir and its files are kept.")
  fireEvent.click(within(dialog).getByRole('button', { name: 'Delete' }))
  await waitFor(() => expect(props.onDeleted).toHaveBeenCalledWith('s2'))
})

test('the sidebar toggle sits in the rail header and collapses it', () => {
  const props = rail()
  const toggle = screen.getByRole('button', { name: 'Collapse sidebar' })
  expect(toggle).toHaveAttribute('aria-expanded', 'true')
  fireEvent.click(toggle)
  expect(props.onToggle).toHaveBeenCalled()
})

test('in a drawer the toggle closes the sidebar', () => {
  rail({ drawer: true })
  expect(screen.getByRole('button', { name: 'Close sidebar' })).toHaveAttribute('aria-expanded', 'true')
})

test('collapsed shows actions, not one letter per session', () => {
  const props = rail({ collapsed: true })
  expect(screen.getByRole('button', { name: 'Expand sidebar' })).toHaveAttribute('aria-expanded', 'false')
  expect(screen.getByRole('button', { name: 'New session' })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Filter sessions' })).toBeNull()
  expect(screen.getByRole('button', { name: 'Settings' })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /Login bug/ })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '2 need you. Open the next session' }))
  expect(props.onSelect).toHaveBeenCalledWith('s1')
})

test('collapsed hides the needs-you button when nothing waits', () => {
  rail({ collapsed: true, status: {} })
  expect(screen.queryByRole('button', { name: /need you/ })).toBeNull()
})
