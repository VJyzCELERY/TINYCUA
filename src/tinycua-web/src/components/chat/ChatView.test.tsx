import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { initialSessionState } from '../../state/session'
import { ChatView } from './ChatView'

afterEach(() => vi.unstubAllGlobals())

test('Enter sends the message; Shift+Enter does not', async () => {
  // Condition: user types and presses Shift+Enter, then Enter.
  // Expected: one POST with the text; optimistic + main id dispatched; input cleared.
  const fetchMock = vi.fn(() => Promise.resolve(Response.json({ reply: 'ok', main_id: 'm1' })))
  vi.stubGlobal('fetch', fetchMock)
  const dispatch = vi.fn()
  render(<ChatView sessionId="s1" state={initialSessionState()} dispatch={dispatch} />)

  const input = screen.getByRole('textbox', { name: 'Message' })
  fireEvent.change(input, { target: { value: 'build it' } })
  fireEvent.keyDown(input, { key: 'Enter', shiftKey: true })
  expect(fetchMock).not.toHaveBeenCalled()

  fireEvent.keyDown(input, { key: 'Enter' })
  expect(dispatch).toHaveBeenCalledWith({ type: 'send', text: 'build it' })
  await waitFor(() => expect(dispatch).toHaveBeenCalledWith({ type: 'main', id: 'm1' }))
  expect(fetchMock).toHaveBeenCalledWith('/api/sessions/s1/messages', expect.objectContaining({
    method: 'POST',
    body: '{"text":"build it"}',
  }))
  expect(input).toHaveValue('')
})

test('a failed send shows the server message and drops the optimistic text', async () => {
  vi.stubGlobal('fetch', vi.fn(() =>
    Promise.resolve(Response.json({ error: { code: 'no_model_profile', message: 'Pick a model first' } }, { status: 409 })),
  ))
  const dispatch = vi.fn()
  render(<ChatView sessionId="s1" state={initialSessionState()} dispatch={dispatch} />)
  const input = screen.getByRole('textbox', { name: 'Message' })
  fireEvent.change(input, { target: { value: 'hi' } })
  fireEvent.click(screen.getByRole('button', { name: 'Send' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('Pick a model first')
  expect(dispatch).toHaveBeenCalledWith({ type: 'send-failed', text: 'hi' })
})

test('renders streamed main output and pending approvals', () => {
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(Response.json([]))))
  const state = {
    ...initialSessionState(),
    mainId: 'm1',
    live: { m1: [{ kind: 'text' as const, content: '**bold** reply', reasoning: 'why' }] },
    approvals: { a1: { id: 'a1', agentId: 'e1', tool: 'bash', args: { command: 'ls' }, status: 'pending' } },
  }
  render(<ChatView sessionId="s1" state={state} dispatch={vi.fn()} />)
  expect(screen.getByText('bold').tagName).toBe('STRONG')
  expect(screen.getByText('Reasoning')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Approve' })).toBeInTheDocument()
})
