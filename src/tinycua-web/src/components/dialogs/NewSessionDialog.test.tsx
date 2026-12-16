import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { api, ApiError } from '../../api/client'
import type { FolderListing, Session } from '../../api/types'
import { NewSessionDialog } from './NewSessionDialog'

afterEach(() => vi.restoreAllMocks())

const listing = (path: string, folders: string[], writable = true): FolderListing => ({
  path,
  parent: path === '/' ? null : path.slice(0, path.lastIndexOf('/')) || '/',
  writable,
  folders: folders.map((name) => ({ name, path: `${path === '/' ? '' : path}/${name}` })),
  truncated: false,
})

function open() {
  const onCreated = vi.fn()
  render(<NewSessionDialog profiles={[]} onClose={vi.fn()} onCreated={onCreated} />)
  return onCreated
}

test('creates a session without asking for an approval mode', async () => {
  // Condition: the user fills a title and creates the session.
  // Expected: no approval-mode choice is shown and none is sent (the server default applies).
  const create = vi.spyOn(api, 'createSession').mockResolvedValue({ id: 's1' } as Session)
  const onCreated = open()
  expect(screen.queryByRole('radio')).toBeNull()
  fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'Fix bug' } })
  fireEvent.click(screen.getByRole('button', { name: 'Create' }))
  await waitFor(() => expect(onCreated).toHaveBeenCalled())
  expect(create).toHaveBeenCalledWith({ title: 'Fix bug' })
})

test('Browse opens a folder, walks into a sub-folder and uses it', async () => {
  // Condition: the server's default folder is /home/me with "proj"; the user opens it and uses it.
  // Expected: the working directory field holds /home/me/proj and the browser closes.
  const list = vi
    .spyOn(api, 'listFolders')
    .mockImplementation((path) => Promise.resolve(path === '/home/me/proj' ? listing('/home/me/proj', ['src']) : listing('/home/me', ['proj'])))
  open()
  fireEvent.click(screen.getByRole('button', { name: 'Browse…' }))
  expect(list).toHaveBeenCalledWith(undefined)
  fireEvent.doubleClick(await screen.findByRole('option', { name: /proj/ }))
  expect(await screen.findByRole('option', { name: /src/ })).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Use this folder' }))
  expect(screen.getByLabelText(/Working directory/)).toHaveValue('/home/me/proj')
  expect(screen.queryByRole('button', { name: 'Use this folder' })).toBeNull()
})

test('Browse starts at a typed absolute path and goes up', async () => {
  const list = vi.spyOn(api, 'listFolders').mockImplementation((path) => Promise.resolve(listing(path ?? '/', [])))
  open()
  fireEvent.change(screen.getByLabelText(/Working directory/), { target: { value: '/workspace/app' } })
  fireEvent.click(screen.getByRole('button', { name: 'Browse…' }))
  expect(list).toHaveBeenCalledWith('/workspace/app')
  fireEvent.click(await screen.findByRole('button', { name: 'Up' }))
  await waitFor(() => expect(list).toHaveBeenLastCalledWith('/workspace'))
})

test('an unwritable folder cannot be used', async () => {
  vi.spyOn(api, 'listFolders').mockResolvedValue(listing('/etc', ['ssl'], false))
  open()
  fireEvent.click(screen.getByRole('button', { name: 'Browse…' }))
  expect(await screen.findByRole('button', { name: 'Use this folder' })).toBeDisabled()
  await waitFor(() => expect(screen.getByText(/a session can't write here/)).toBeInTheDocument())
})

test('a listing error is shown in the browser', async () => {
  vi.spyOn(api, 'listFolders').mockRejectedValue(new ApiError(403, 'forbidden', 'cannot read this folder'))
  open()
  fireEvent.click(screen.getByRole('button', { name: 'Browse…' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('cannot read this folder')
})

const profile = (id: string, name: string) => ({ id, name, model: 'm', base_url: 'http://x', max_context: 1000 }) as unknown as import('../../api/types').ModelProfile

test('preselects the default profile from Settings, else the last one used', async () => {
  // Condition: two profiles; first the Settings default is p2, then no default but p2 was last used.
  // Expected: p2 is preselected both times; creating remembers the profile as last used.
  localStorage.setItem('tinycua-default-profile', 'p2')
  const profiles = [profile('p1', 'One'), profile('p2', 'Two')]
  const { unmount } = render(<NewSessionDialog profiles={profiles} onClose={vi.fn()} onCreated={vi.fn()} />)
  expect(screen.getByLabelText('Model profile')).toHaveValue('p2')
  unmount()
  localStorage.removeItem('tinycua-default-profile')
  localStorage.setItem('tinycua-last-profile', 'p2')
  render(<NewSessionDialog profiles={profiles} onClose={vi.fn()} onCreated={vi.fn()} />)
  expect(screen.getByLabelText('Model profile')).toHaveValue('p2')
  vi.spyOn(api, 'createSession').mockResolvedValue({ id: 's1' } as Session)
  fireEvent.change(screen.getByLabelText('Model profile'), { target: { value: 'p1' } })
  fireEvent.click(screen.getByRole('button', { name: 'Create' }))
  await waitFor(() => expect(localStorage.getItem('tinycua-last-profile')).toBe('p1'))
  localStorage.clear()
})
