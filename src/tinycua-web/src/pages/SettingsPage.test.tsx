import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { api } from '../api/client'
import type { ModelProfile, Session, Settings } from '../api/types'
import { resetProfileTestProbe } from '../components/settings/ProfileTest'
import { SettingsOverlay, SettingsPage, type SettingsSection } from './SettingsPage'

afterEach(() => {
  vi.restoreAllMocks()
  localStorage.clear()
  resetProfileTestProbe()
})

const settings: Settings = {
  max_parallel_llm: 1,
  searxng_url: null,
  allow_private_fetch: false,
  retention_days: 7,
  retention_max_gb: 2,
  max_iterations: 50,
  max_fix_rounds: 3,
  default_approval_mode: 'ask',
}

const session: Session = { id: 's1', title: 'Fix bug', workdir: '/w', model_profile_id: 'p1', approval_mode: 'ask', created_at: 0, updated_at: 0 }
const profile = { id: 'p1', name: 'Local', model: 'qwen', base_url: 'http://x/v1', supports_vision: false, max_context: 32768, has_api_key: true, created_at: 0 } as ModelProfile

function page(section: SettingsSection, over: Partial<Parameters<typeof SettingsPage>[0]> = {}) {
  vi.spyOn(api, 'getSettings').mockResolvedValue(settings)
  vi.spyOn(api, 'profileTestSupported').mockResolvedValue(false)
  const props = {
    section,
    onSection: vi.fn(),
    onBack: vi.fn(),
    profiles: [profile],
    sessions: [session],
    onProfilesChanged: vi.fn(),
    session: null,
    onUpdateSession: vi.fn(),
    theme: 'dark' as const,
    onThemeChange: vi.fn(),
    ...over,
  }
  render(<SettingsPage {...props} />)
  return props
}

test('lists every section and navigates between them', () => {
  const props = page('session')
  const nav = screen.getByRole('navigation', { name: 'Settings sections' })
  expect(within(nav).getAllByRole('link').map((l) => l.textContent)).toEqual([
    'Session',
    'Model profiles',
    'Limits',
    'Web access',
    'Storage',
    'Notifications',
    'Display',
  ])
  fireEvent.click(within(nav).getByRole('link', { name: 'Limits' }))
  expect(props.onSection).toHaveBeenCalledWith('limits')
})

test('limits state when they apply and save with the same wording', async () => {
  const put = vi.spyOn(api, 'putSettings').mockImplementation((s) => Promise.resolve({ ...settings, ...s }))
  page('limits')
  const iterations = await screen.findByRole('spinbutton', { name: /Max agent iterations/ })
  expect(screen.getByText(/0 = no limit\. Applies to agent runs started after saving\./)).toBeInTheDocument()
  expect(screen.getAllByText(/Applies immediately\./)).toHaveLength(2)
  fireEvent.change(iterations, { target: { value: '0' } })
  fireEvent.click(screen.getByRole('button', { name: 'Save' }))
  await waitFor(() => expect(put).toHaveBeenCalledWith(expect.objectContaining({ max_iterations: 0 })))
  expect(await screen.findByRole('status')).toHaveTextContent('the iteration limit applies to agent runs started from now')
})

test('one approval mode applies to every session, with no per-session copy', async () => {
  const put = vi.spyOn(api, 'putSettings').mockImplementation((s) => Promise.resolve({ ...settings, ...s }))
  const props = page('session', { session, pending: 2, onApprovalModeChange: vi.fn() })
  const group = await screen.findByRole('radiogroup', { name: 'Approval mode' })
  expect(screen.getAllByRole('radiogroup')).toHaveLength(1)
  expect(screen.getByText(/Applies to every session, new and existing/)).toBeInTheDocument()
  fireEvent.click(within(group).getByRole('radio', { name: /YOLO/ }))
  const dialog = screen.getByRole('alertdialog', { name: 'Switch all sessions to YOLO?' })
  expect(dialog).toHaveTextContent(/run without asking.*2 pending approvals stay pending/)
  expect(put).not.toHaveBeenCalled()
  fireEvent.click(within(dialog).getByRole('button', { name: 'Switch to YOLO' }))
  await waitFor(() => expect(put).toHaveBeenCalledWith({ default_approval_mode: 'yolo' }))
  await waitFor(() => expect(props.onApprovalModeChange).toHaveBeenCalledWith('yolo'))
  expect(props.onUpdateSession).not.toHaveBeenCalled()
  expect(within(group).getByRole('radio', { name: /YOLO/ })).toBeChecked()
})

test('the approval mode is shown without an open session', async () => {
  page('session')
  const group = await screen.findByRole('radiogroup', { name: 'Approval mode' })
  expect(within(group).getByRole('radio', { name: /Ask/ })).toBeChecked()
})

test('declining the YOLO confirmation keeps Ask', async () => {
  const put = vi.spyOn(api, 'putSettings')
  page('session', { session })
  const group = await screen.findByRole('radiogroup', { name: 'Approval mode' })
  fireEvent.click(within(group).getByRole('radio', { name: /YOLO/ }))
  fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
  await waitFor(() => expect(screen.queryByRole('alertdialog')).toBeNull())
  expect(put).not.toHaveBeenCalled()
  expect(within(group).getByRole('radio', { name: /Ask/ })).toBeChecked()
})

test('deleting a profile names the sessions that use it', () => {
  const remove = vi.spyOn(api, 'deleteProfile')
  page('profiles')
  expect(screen.getByText(/API key stored/)).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Delete Local' }))
  const dialog = screen.getByRole('alertdialog', { name: 'Delete profile "Local"?' })
  expect(dialog).toHaveTextContent('Sessions using it: "Fix bug". They will have no model until you choose one.')
  expect(within(dialog).getByRole('button', { name: 'Delete profile' })).toBeInTheDocument()
  expect(remove).not.toHaveBeenCalled()
})

test('Display hides speed readouts and switches theme', () => {
  const props = page('display')
  const speed = screen.getByRole('switch', { name: /Show generation speed/ })
  expect(speed).toBeChecked()
  fireEvent.click(speed)
  expect(localStorage.getItem('tinycua-show-tps')).toBe('off')
  fireEvent.click(screen.getByRole('radio', { name: 'Light' }))
  expect(props.onThemeChange).toHaveBeenCalledWith('light')
})

test('Display sets the conversation detail level', () => {
  page('display')
  const group = screen.getByRole('radiogroup', { name: 'Conversation detail' })
  expect(within(group).getByRole('radio', { name: 'Normal' })).toBeChecked()
  fireEvent.click(within(group).getByRole('radio', { name: 'Verbose' }))
  expect(localStorage.getItem('tinycua-chat-detail')).toBe('verbose')
  localStorage.clear()
})

test('Notifications explain why they are off when the browser blocks them', () => {
  vi.stubGlobal('Notification', { permission: 'denied', requestPermission: vi.fn() })
  page('notifications')
  expect(screen.getByRole('switch')).toBeDisabled()
  expect(screen.getByText(/blocked for this site/)).toBeInTheDocument()
  vi.unstubAllGlobals()
})

test('Escape on the YOLO confirmation closes only the confirmation, not the settings sheet', async () => {
  vi.spyOn(api, 'getSettings').mockResolvedValue(settings)
  const put = vi.spyOn(api, 'putSettings')
  const onClose = vi.fn()
  render(<SettingsOverlay onClose={onClose} session={session} onUpdateSession={vi.fn()} profiles={[]} />)
  const group = await screen.findByRole('radiogroup', { name: 'Approval mode' })
  fireEvent.click(within(group).getByRole('radio', { name: /YOLO/ }))
  fireEvent.keyDown(document, { key: 'Escape' })
  await waitFor(() => expect(screen.queryByRole('alertdialog')).toBeNull())
  expect(onClose).not.toHaveBeenCalled()
  expect(put).not.toHaveBeenCalled()
  fireEvent.keyDown(document, { key: 'Escape' })
  expect(onClose).toHaveBeenCalledTimes(1)
})
