import { render, screen } from '@testing-library/react'
import { expect, test } from 'vitest'
import { AgentConversation } from './AgentConversation'

test('a tool call still streaming its arguments shows name, size and tail', () => {
  // Condition: a live draft whose arguments exceed the shown tail.
  // Expected: a labelled "writing" card with the tool name, the full character
  // count and only the end of the argument text.
  const args = `HEAD${'x'.repeat(2992)}TAIL`
  render(<AgentConversation items={[]} live={[{ kind: 'draft', index: 0, id: 'c1', name: 'write', args }]} busy />)
  const card = screen.getByRole('region', { name: 'tool write writing arguments' })
  expect(card).toHaveTextContent('write')
  expect(card).toHaveTextContent('writing arguments… (3000 chars)')
  expect(card).toHaveTextContent(/TAIL$/)
  expect(card).not.toHaveTextContent('HEAD')
  expect(screen.queryByText('Thinking…')).toBeNull()
})
