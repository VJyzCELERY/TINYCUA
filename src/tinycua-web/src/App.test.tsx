import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import App from './App'

const SESSION = { id: 's1', title: 'Fix bug', workdir: '/w', model_profile_id: 'p1', approval_mode: 'ask', created_at: 0, updated_at: 0 }
const PROFILE = { id: 'p1', name: 'Local', base_url: 'http://x/v1', model: 'qwen', max_context: 32000, has_api_key: false }

function serve(routes: Record<string, unknown>) {
  vi.stubGlobal(
    'fetch',
    vi.fn((url: string) => Promise.resolve(Response.json(url in routes ? routes[url] : []))),
  )
}

beforeEach(() => {
  window.location.hash = ''
  localStorage.clear()
})
afterEach(() => vi.unstubAllGlobals())

test('without a model profile it shows the first-run page', async () => {
  // Condition: the server has no model profiles.
  // Expected: the welcome page explains profiles instead of the empty workspace.
  serve({ '/api/sessions': [], '/api/model-profiles': [] })
  render(<App />)
  expect(await screen.findByRole('heading', { name: 'Welcome to TinyCUA' })).toBeInTheDocument()
})

test('lists sessions in the rail and opens one from its route', async () => {
  // Condition: one session and one profile; the URL names the session.
  // Expected: the rail lists it as current, the message box shows the model and approval mode, plus the side panel.
  serve({ '/api/sessions': [SESSION], '/api/model-profiles': [PROFILE] })
  window.location.hash = '#/s/s1'
  render(<App />)
  expect(await screen.findByRole('button', { name: 'Fix bug' })).toHaveAttribute('aria-current', 'page')
  expect(await screen.findByRole('button', { name: 'Model profile: Local' })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Approval mode: Ask. Open session settings' })).toBeInTheDocument()
  expect(screen.getByRole('complementary', { name: 'Side panel' })).toBeInTheDocument()
  expect(screen.getByRole('textbox', { name: 'Message' })).toBeInTheDocument()
})

test('the side panel has no expand or hide button and slides out when hidden', async () => {
  // Condition: a session is open; the user hides the side panel from the top bar.
  // Expected: the panel header carries no expand or hide button; hidden, the panel stays mounted but inert.
  serve({ '/api/sessions': [SESSION], '/api/model-profiles': [PROFILE] })
  window.location.hash = '#/s/s1'
  render(<App />)
  const panel = await screen.findByRole('complementary', { name: 'Side panel' })
  expect(screen.queryByRole('button', { name: /Expand panel|Restore panel|Hide panel/ })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Hide side panel' }))
  const sheet = panel.closest('[data-side-panel]')
  expect(sheet).toHaveAttribute('inert')
  fireEvent.click(screen.getByRole('button', { name: 'Show side panel' }))
  expect(sheet).not.toHaveAttribute('inert')
})

test('the side panel cannot be resized narrower than its table needs', async () => {
  // Condition: a saved width of 300 px, then the user shrinks the panel further with the keyboard.
  // Expected: the width is held at the 560 px minimum, so the Agents columns never overlap.
  localStorage.setItem('tinycua-panel-width', '300')
  serve({ '/api/sessions': [SESSION], '/api/model-profiles': [PROFILE] })
  window.location.hash = '#/s/s1'
  render(<App />)
  const handle = await screen.findByRole('separator', { name: 'Resize side panel' })
  expect(handle).toHaveAttribute('aria-valuemin', '560')
  expect(handle).toHaveAttribute('aria-valuenow', '560')
  fireEvent.keyDown(handle, { key: 'ArrowRight' })
  expect(handle).toHaveAttribute('aria-valuenow', '560')
  fireEvent.keyDown(handle, { key: 'ArrowLeft' })
  expect(handle).toHaveAttribute('aria-valuenow', '592')
})

test('the settings route shows the settings page and Back returns', async () => {
  // Condition: the URL is #/settings/display.
  // Expected: the Settings page opens on Display; Back leaves the settings route.
  serve({ '/api/sessions': [SESSION], '/api/model-profiles': [PROFILE] })
  window.location.hash = '#/settings/display'
  render(<App />)
  expect(await screen.findByRole('heading', { name: 'Settings' })).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: /Back/ }))
  expect(window.location.hash).not.toMatch(/settings/)
})

test('? opens the shortcut sheet and Cmd+K the command palette', async () => {
  serve({ '/api/sessions': [SESSION], '/api/model-profiles': [PROFILE] })
  render(<App />)
  await screen.findByRole('button', { name: 'Fix bug' })
  fireEvent.keyDown(document.body, { key: '?' })
  expect(screen.getByRole('dialog', { name: 'Keyboard shortcuts' })).toBeInTheDocument()
  fireEvent.keyDown(document, { key: 'Escape' })
  fireEvent.keyDown(document.body, { key: 'k', metaKey: true })
  expect(screen.getByRole('dialog', { name: 'Command palette' })).toBeInTheDocument()
})

test('Cmd+B collapses and expands the session rail', async () => {
  serve({ '/api/sessions': [SESSION], '/api/model-profiles': [PROFILE] })
  render(<App />)
  await screen.findByRole('button', { name: 'Fix bug' })
  fireEvent.keyDown(document.body, { key: 'b', metaKey: true })
  expect(screen.getByRole('button', { name: 'Expand sidebar' })).toBeInTheDocument()
  fireEvent.keyDown(document.body, { key: 'b', ctrlKey: true })
  expect(screen.getByRole('button', { name: 'Collapse sidebar' })).toBeInTheDocument()
})

test('on a narrow screen the rail is a drawer that Escape closes', async () => {
  // Condition: the window is narrow; the user opens the drawer, then presses Escape.
  // Expected: the drawer takes focus, Escape closes it without interrupting, focus returns to Open sidebar.
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: query.includes('600px'), addEventListener() {}, removeEventListener() {} }))
  serve({ '/api/sessions': [SESSION], '/api/model-profiles': [PROFILE] })
  render(<App />)
  const open = await screen.findByRole('button', { name: 'Open sidebar' })
  expect(screen.queryByRole('navigation', { name: 'Sessions' })).toBeNull()
  fireEvent.click(open)
  const close = screen.getByRole('button', { name: 'Close sidebar' })
  expect(close).toHaveFocus()
  fireEvent.keyDown(close, { key: 'Escape' })
  expect(screen.queryByRole('navigation', { name: 'Sessions' })).toBeNull()
  expect(screen.getByRole('button', { name: 'Open sidebar' })).toHaveFocus()
})

test('after saving the first profile the first-run page stays to offer Start', async () => {
  // Condition: no profiles; the user saves one.
  // Expected: the page confirms the save and offers to start a session instead of leaving.
  let profiles: unknown[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn((url: string, init?: RequestInit) => {
      if (url === '/api/model-profiles' && init?.method === 'POST') {
        profiles = [PROFILE]
        return Promise.resolve(Response.json(PROFILE))
      }
      if (url === '/api/model-profiles') return Promise.resolve(Response.json(profiles))
      return Promise.resolve(Response.json([]))
    }),
  )
  render(<App />)
  fireEvent.change(await screen.findByRole('textbox', { name: 'Name' }), { target: { value: 'Local' } })
  fireEvent.change(screen.getByRole('combobox', { name: /^Model/ }), { target: { value: 'qwen' } })
  fireEvent.click(screen.getByRole('button', { name: 'Save profile' }))
  expect(await screen.findByText(/Profile "Local" saved/)).toBeInTheDocument()
  expect(screen.getByRole('heading', { name: 'Welcome to TinyCUA' })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Start a session' })).toBeInTheDocument()
})
