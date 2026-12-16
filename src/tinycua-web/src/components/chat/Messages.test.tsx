import { fireEvent, render, screen } from '@testing-library/react'
import { expect, test, vi } from 'vitest'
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

test('a sent message offers copy and edit, with no separate resend, only when it can be rewound', () => {
  const { rerender } = render(<UserBubble text="Fix it" />)
  expect(screen.queryByRole('button', { name: 'Edit' })).toBeNull()
  rerender(<UserBubble text="Fix it" seq={4} onRewind={vi.fn()} />)
  expect(screen.getByRole('button', { name: 'Copy message' })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Edit' })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Resend' })).toBeNull()
})

test('edit opens the message in the bubble; sending it unchanged resends it', () => {
  const onRewind = vi.fn()
  render(<UserBubble text="Fix it" seq={4} onRewind={onRewind} />)
  fireEvent.click(screen.getByRole('button', { name: 'Edit' }))
  expect(screen.getByRole('textbox', { name: 'Edit message' })).toHaveValue('Fix it')
  expect(screen.getByText(/restores the files changed since/)).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Rewind and send' }))
  expect(onRewind).toHaveBeenCalledWith(4, 'Fix it')
})

test('edit sends the changed text with Enter and Escape cancels', () => {
  const onRewind = vi.fn()
  render(<UserBubble text="Fix it" seq={4} onRewind={onRewind} />)
  fireEvent.click(screen.getByRole('button', { name: 'Edit' }))
  const field = screen.getByRole('textbox', { name: 'Edit message' })
  fireEvent.keyDown(field, { key: 'Escape' })
  expect(screen.queryByRole('textbox', { name: 'Edit message' })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Edit' }))
  const again = screen.getByRole('textbox', { name: 'Edit message' })
  fireEvent.change(again, { target: { value: 'Fix it properly' } })
  fireEvent.keyDown(again, { key: 'Enter' })
  expect(onRewind).toHaveBeenCalledWith(4, 'Fix it properly')
})

test('an edit with no text cannot be sent', () => {
  const onRewind = vi.fn()
  render(<UserBubble text="Fix it" seq={4} onRewind={onRewind} />)
  fireEvent.click(screen.getByRole('button', { name: 'Edit' }))
  fireEvent.change(screen.getByRole('textbox', { name: 'Edit message' }), { target: { value: '  ' } })
  expect(screen.getByRole('button', { name: 'Rewind and send' })).toBeDisabled()
})
