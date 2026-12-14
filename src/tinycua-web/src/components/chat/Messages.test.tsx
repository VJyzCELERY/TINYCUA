import { render, screen } from '@testing-library/react'
import { expect, test } from 'vitest'
import { AssistantBlock, UserBubble } from './Messages'

test('the user message is a right-aligned bubble without a name header', () => {
  render(<UserBubble text="Fix the login bug" />)
  const message = screen.getByRole('article', { name: 'Your message' })
  expect(message).toHaveTextContent('Fix the login bug')
  expect(screen.queryByText('You')).toBeNull()
  expect(message).toHaveClass('justify-end')
})

test('a queued user message says it is sending', () => {
  render(<UserBubble text="Next step" queued />)
  expect(screen.getByText('sending…')).toBeInTheDocument()
})

test('the agent reply is plain text without a card or name header', () => {
  render(<AssistantBlock text="Done." reasoning="" name="Main agent" />)
  const message = screen.getByRole('article', { name: 'Main agent message' })
  expect(message).toHaveTextContent('Done.')
  expect(message).not.toHaveClass('card')
  expect(screen.queryByText('Main agent')).toBeNull()
})

test('a report turn still names the worker it answers', () => {
  render(<AssistantBlock text="Merged." reasoning="" reportOn={{ workerId: 'abc12345', status: 'completed', summary: '' }} />)
  expect(screen.getByRole('article', { name: 'Report turn' })).toHaveTextContent('Report on worker')
})
