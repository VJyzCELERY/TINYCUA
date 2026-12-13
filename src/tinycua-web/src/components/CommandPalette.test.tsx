import { fireEvent, render, screen } from '@testing-library/react'
import { expect, test, vi } from 'vitest'
import { CommandPalette, matchCommands, type Command } from './CommandPalette'

const commands = (run = vi.fn()): Command[] => [
  { id: 'new', label: 'New session', group: 'Actions', run },
  { id: 's:1', label: 'Fix login bug', group: 'Sessions', run },
  { id: 'v:trace', label: 'Open Trace', group: 'Views', keys: '3', run },
]

test('matches every word of the query, in any order and case', () => {
  // Condition: queries "bug fix" and "open tr" against three commands.
  // Expected: each finds only the command containing all its words.
  expect(matchCommands(commands(), 'bug fix').map((c) => c.id)).toEqual(['s:1'])
  expect(matchCommands(commands(), 'OPEN tr').map((c) => c.id)).toEqual(['v:trace'])
  expect(matchCommands(commands(), '')).toHaveLength(3)
})

test('arrow keys move the active option and Enter runs it, then closes', () => {
  // Condition: the palette is open; the user presses ArrowDown then Enter.
  // Expected: the second command runs once and the palette closes.
  const run = vi.fn()
  const onClose = vi.fn()
  render(<CommandPalette commands={commands(run)} onClose={onClose} />)
  const input = screen.getByRole('combobox', { name: 'Command' })
  fireEvent.keyDown(input, { key: 'ArrowDown' })
  expect(screen.getByRole('option', { name: /Fix login bug/ })).toHaveAttribute('aria-selected', 'true')
  fireEvent.keyDown(input, { key: 'Enter' })
  expect(run).toHaveBeenCalledTimes(1)
  expect(onClose).toHaveBeenCalled()
})

test('says when nothing matches', () => {
  render(<CommandPalette commands={commands()} onClose={vi.fn()} />)
  fireEvent.change(screen.getByRole('combobox', { name: 'Command' }), { target: { value: 'zzz' } })
  expect(screen.getByText('No matching commands')).toBeInTheDocument()
})
