import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { api, ApiError } from '../../api/client'
import type { FolderListing } from '../../api/types'
import { FolderBrowser } from './FolderBrowser'

afterEach(() => vi.restoreAllMocks())

const DAY = 86_400
const now = Date.now() / 1000

const TREE: Record<string, FolderListing> = {
  '/home/me': {
    path: '/home/me',
    parent: '/home',
    writable: true,
    folders: [
      { name: 'Desktop', path: '/home/me/Desktop', modified: now - 3 * DAY, writable: true },
      { name: 'Documents', path: '/home/me/Documents', modified: now - 60, writable: true },
      { name: 'locked', path: '/home/me/locked', modified: now - 9 * DAY, writable: false },
    ],
    truncated: false,
  },
  '/home/me/Documents': {
    path: '/home/me/Documents',
    parent: '/home/me',
    writable: true,
    folders: [{ name: 'proj', path: '/home/me/Documents/proj', modified: now - 2 * DAY, writable: true }],
    truncated: false,
  },
  '/home/me/Documents/proj': { path: '/home/me/Documents/proj', parent: '/home/me/Documents', writable: true, folders: [], truncated: false },
}

function open(props: Partial<Parameters<typeof FolderBrowser>[0]> = {}) {
  const list = vi.spyOn(api, 'listFolders').mockImplementation((path) => Promise.resolve(TREE[path ?? '/home/me']))
  const onUse = vi.fn()
  const onClose = vi.fn()
  render(<FolderBrowser onUse={onUse} onClose={onClose} {...props} />)
  return { list, onUse, onClose }
}

const rows = () => within(screen.getByRole('listbox', { name: /Folders in/ })).getAllByRole('option')

test('opens as a dialog at the home folder with places that exist there', async () => {
  // Condition: home holds Desktop and Documents but no Downloads.
  // Expected: a modal picker; the sidebar lists Home, Desktop, Documents and Computer, not Downloads;
  // rows show the folder name and when it changed.
  open()
  expect(screen.getByRole('dialog', { name: 'Choose a working directory' })).toHaveAttribute('aria-modal', 'true')
  const places = await screen.findByRole('navigation', { name: 'Places' })
  await waitFor(() => expect(within(places).getByRole('button', { name: 'Documents' })).toBeInTheDocument())
  expect(within(places).getByRole('button', { name: 'Home' })).toBeInTheDocument()
  expect(within(places).getByRole('button', { name: 'Computer' })).toBeInTheDocument()
  expect(within(places).queryByRole('button', { name: 'Downloads' })).toBeNull()
  expect(rows()).toHaveLength(3)
  expect(rows()[1]).toHaveTextContent(/Documents.*Today at/)
})

test('a click selects a folder, a double click opens it, and Use takes the selection', async () => {
  const { onUse } = open()
  await waitFor(() => expect(rows()).toHaveLength(3))
  fireEvent.click(rows()[1])
  expect(rows()[1]).toHaveAttribute('aria-selected', 'true')
  fireEvent.doubleClick(rows()[1])
  await waitFor(() => expect(rows()[0]).toHaveTextContent('proj'))
  fireEvent.click(rows()[0])
  fireEvent.click(screen.getByRole('button', { name: 'Use this folder' }))
  expect(onUse).toHaveBeenCalledWith('/home/me/Documents/proj')
})

test('without a selection Use takes the current folder; a read-only selection cannot be used', async () => {
  const { onUse } = open()
  await waitFor(() => expect(rows()).toHaveLength(3))
  fireEvent.click(rows()[2])
  expect(screen.getByRole('button', { name: 'Use this folder' })).toBeDisabled()
  expect(screen.getByText(/a session can't write here/)).toBeInTheDocument()
  fireEvent.click(rows()[2])
  fireEvent.click(screen.getByRole('button', { name: 'Use this folder' }))
  expect(onUse).toHaveBeenCalledWith('/home/me')
})

test('back, forward and the location menu move through folders', async () => {
  const { list } = open()
  await waitFor(() => expect(rows()).toHaveLength(3))
  fireEvent.doubleClick(rows()[1])
  await waitFor(() => expect(list).toHaveBeenLastCalledWith('/home/me/Documents'))
  fireEvent.click(screen.getByRole('button', { name: 'Back' }))
  await waitFor(() => expect(list).toHaveBeenLastCalledWith('/home/me'))
  fireEvent.click(screen.getByRole('button', { name: 'Forward' }))
  await waitFor(() => expect(list).toHaveBeenLastCalledWith('/home/me/Documents'))
  const location = screen.getByRole('combobox', { name: 'Location' })
  await waitFor(() => expect(within(location).getAllByRole('option').map((o) => o.textContent)).toEqual(['Documents', 'me', 'home', '/']))
  fireEvent.change(location, { target: { value: '/home' } })
  await waitFor(() => expect(list).toHaveBeenLastCalledWith('/home'))
})

test('search filters the current folder and the keyboard opens the active row', async () => {
  const { list } = open()
  await waitFor(() => expect(rows()).toHaveLength(3))
  fireEvent.change(screen.getByRole('searchbox', { name: 'Search this folder' }), { target: { value: 'doc' } })
  expect(rows()).toHaveLength(1)
  const box = screen.getByRole('listbox', { name: /Folders in/ })
  fireEvent.keyDown(box, { key: 'ArrowDown' })
  expect(rows()[0]).toHaveAttribute('aria-selected', 'true')
  fireEvent.keyDown(box, { key: 'Enter' })
  await waitFor(() => expect(list).toHaveBeenLastCalledWith('/home/me/Documents'))
})

test('recent workdirs are offered as places and Escape cancels', async () => {
  // Condition: a recent session "Fix login" used /home/me/Documents/proj.
  // Expected: the place is named after the session and opens its folder.
  const { list, onClose } = open({ recent: [{ path: '/home/me/Documents/proj', label: 'Fix login' }] })
  const places = await screen.findByRole('navigation', { name: 'Places' })
  fireEvent.click(within(places).getByRole('button', { name: 'Fix login' }))
  await waitFor(() => expect(list).toHaveBeenLastCalledWith('/home/me/Documents/proj'))
  fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' })
  expect(onClose).toHaveBeenCalled()
})

test('New folder makes a folder here, selects it, and Use takes its path', async () => {
  // Condition: the user adds "Work" inside their home folder.
  // Expected: the server is asked for /home/me + Work, the list reloads with it selected, Use returns its path.
  const { list, onUse } = open()
  await waitFor(() => expect(rows()).toHaveLength(3))
  const work = { name: 'Work', path: '/home/me/Work', modified: now, writable: true }
  const create = vi.spyOn(api, 'createFolder').mockImplementation(async () => {
    TREE['/home/me'] = { ...TREE['/home/me'], folders: [...TREE['/home/me'].folders, work] }
    return work
  })
  fireEvent.click(screen.getByRole('button', { name: 'New folder' }))
  const name = screen.getByRole('textbox', { name: 'New folder name' })
  expect(name).toHaveValue('untitled folder')
  fireEvent.change(name, { target: { value: 'Work' } })
  fireEvent.keyDown(name, { key: 'Enter' })
  expect(create).toHaveBeenCalledWith('/home/me', 'Work')
  await waitFor(() => expect(rows().find((r) => r.textContent?.includes('Work'))).toHaveAttribute('aria-selected', 'true'))
  expect(list).toHaveBeenLastCalledWith('/home/me')
  expect(screen.queryByRole('textbox', { name: 'New folder name' })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Use this folder' }))
  expect(onUse).toHaveBeenCalledWith('/home/me/Work')
  TREE['/home/me'] = { ...TREE['/home/me'], folders: TREE['/home/me'].folders.filter((f) => f !== work) }
})

test('a taken name keeps the new-folder row with the reason, and Escape cancels only that row', async () => {
  const { onClose } = open()
  await waitFor(() => expect(rows()).toHaveLength(3))
  vi.spyOn(api, 'createFolder').mockRejectedValue(new ApiError(409, 'conflict', 'a file or folder with this name exists'))
  fireEvent.click(screen.getByRole('button', { name: 'New folder' }))
  const name = screen.getByRole('textbox', { name: 'New folder name' })
  fireEvent.change(name, { target: { value: 'Documents' } })
  fireEvent.keyDown(name, { key: 'Enter' })
  expect(await screen.findByText('A folder named "Documents" already exists here.')).toBeInTheDocument()
  expect(name).toHaveValue('Documents')
  fireEvent.keyDown(name, { key: 'Escape' })
  expect(screen.queryByRole('textbox', { name: 'New folder name' })).toBeNull()
  expect(onClose).not.toHaveBeenCalled()
})

test('New folder is off in a read-only folder and for an empty name', async () => {
  // Condition: the user opens the read-only "locked" folder, then a writable one with a blank name.
  // Expected: New folder is disabled in "locked"; a blank name is never sent.
  TREE['/home/me/locked'] = { path: '/home/me/locked', parent: '/home/me', writable: false, folders: [], truncated: false }
  const create = vi.spyOn(api, 'createFolder')
  const { list } = open()
  await waitFor(() => expect(rows()).toHaveLength(3))
  fireEvent.doubleClick(rows()[2])
  await waitFor(() => expect(list).toHaveBeenLastCalledWith('/home/me/locked'))
  await waitFor(() => expect(screen.getByRole('button', { name: 'New folder' })).toBeDisabled())
  fireEvent.click(screen.getByRole('button', { name: 'Back' }))
  await waitFor(() => expect(screen.getByRole('button', { name: 'New folder' })).toBeEnabled())
  fireEvent.click(screen.getByRole('button', { name: 'New folder' }))
  const name = screen.getByRole('textbox', { name: 'New folder name' })
  fireEvent.change(name, { target: { value: '   ' } })
  fireEvent.keyDown(name, { key: 'Enter' })
  expect(create).not.toHaveBeenCalled()
  delete TREE['/home/me/locked']
})
