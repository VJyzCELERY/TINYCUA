import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { api } from '../../api/client'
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
