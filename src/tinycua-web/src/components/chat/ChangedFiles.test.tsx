import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { WorkspaceContext } from '../workspaceContext'
import { ChangedFiles } from './ChangedFiles'

afterEach(() => localStorage.clear())

const files = [
  { path: 'src/app/main.py', added: 12, removed: 3 },
  { path: 'README.md', added: 1, removed: 0 },
  { path: 'a.ts', added: 0, removed: 4 },
  { path: 'b.ts', added: 2, removed: 2 },
]

function show() {
  const openTab = vi.fn()
  render(
    <WorkspaceContext.Provider value={{ openTab, prefill: vi.fn(), workdir: '/w' }}>
      <ChangedFiles files={files} />
    </WorkspaceContext.Provider>,
  )
  return openTab
}

test('lists edited files with added and removed counts and a total', () => {
  show()
  expect(screen.getByRole('region', { name: 'Edited 4 files' })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Show changes of src/app/main.py, 12 added, 3 removed' })).toBeInTheDocument()
  expect(screen.getByText('+15')).toBeInTheDocument()
  expect(screen.getByText('−9')).toBeInTheDocument()
})

test('shows three files until Show more is pressed', () => {
  show()
  expect(screen.queryByText('b.ts')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Show 1 more' }))
  expect(screen.getByText('b.ts')).toBeInTheDocument()
})

test('a file opens its diff in the Changes tab; View changes opens them all', () => {
  const openTab = show()
  fireEvent.click(screen.getByRole('button', { name: /^Show changes of README.md/ }))
  expect(openTab).toHaveBeenCalledWith('changes', 'README.md')
  fireEvent.click(screen.getByRole('button', { name: 'View changes' }))
  expect(openTab).toHaveBeenLastCalledWith('changes')
})

test('each file links to the chosen editor', () => {
  localStorage.setItem('tinycua-editor', 'cursor')
  show()
  expect(screen.getByRole('link', { name: 'Open README.md in Cursor' })).toHaveAttribute('href', 'cursor://file/w/README.md')
})

test('no editor link when the editor is Off', () => {
  localStorage.setItem('tinycua-editor', 'off')
  show()
  expect(screen.queryByRole('link', { name: /^Open .* in / })).toBeNull()
})
